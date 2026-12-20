"""AI endpoints: voice interpretation (confirm-before-save), farm assistant, insights."""
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.ai import assistant as assistant_mod
from app.ai.insights import generate_for_farm
from app.ai.voice import parse_transcript
from app.api.deps import DB, CurrentUser, FarmAccess, resolve_farm_access
from app.core.errors import Conflict, DomainError, NotFound
from app.core.permissions import CAP_MANAGE, CAP_READ
from app.models import AIEvent, AIInsight, MaintenanceIssue, MaintenanceHistory, Shed
from app.services import audit
from app.services.operations import OP_TYPES, create_operation

router = APIRouter(prefix="/ai", tags=["ai"])


class VoiceIn(BaseModel):
    farm_id: int
    transcript: str = Field(min_length=2, max_length=1000)


@router.post("/voice/interpret")
def voice_interpret(body: VoiceIn, user: CurrentUser, db: DB):
    access = resolve_farm_access(db, user, body.farm_id).require(CAP_READ)
    stmt = select(Shed.id, Shed.name).where(Shed.farm_id == body.farm_id, Shed.status == "active")
    if access.shed_ids is not None:
        stmt = stmt.where(Shed.id.in_(access.shed_ids))
    proposal = parse_transcript(body.transcript, dict(db.execute(stmt).all()))
    out = proposal.as_dict()
    ev = AIEvent(user_id=user.id, farm_id=body.farm_id, event_type="voice_parse", provider="internal",
                 model="rule-parser-v1", input_text=body.transcript, output=out,
                 confidence=out["overall_confidence"], status="needs_confirmation" if proposal.intent else "error")
    db.add(ev)
    db.commit()
    return {"event_id": ev.id, **out}


class VoiceConfirmIn(BaseModel):
    farm_id: int
    event_id: int
    kind: Literal["mortality", "feed", "water", "environment", "weight", "cleaning", "maintenance"]
    payload: dict = Field(description="The fields as reviewed/edited by the user")


@router.post("/voice/confirm", status_code=201)
def voice_confirm(body: VoiceConfirmIn, user: CurrentUser, db: DB):
    """Save a reviewed voice proposal. The user-confirmed payload is validated like any manual entry."""
    access = resolve_farm_access(db, user, body.farm_id)
    ev = db.get(AIEvent, body.event_id)
    if not ev or ev.user_id != user.id or ev.event_type != "voice_parse" or ev.farm_id != body.farm_id:
        raise NotFound("Voice interpretation not found")
    if ev.status == "confirmed":
        raise Conflict("Already saved")
    payload = {**body.payload, "source": "voice", "client_ref": f"voice-{ev.id}"}
    if body.kind == "maintenance":
        from app.core.permissions import CAP_OPS
        access.require(CAP_OPS)
        title = str(payload.get("title") or "").strip()
        if len(title) < 2:
            raise DomainError("Title is required")
        issue = MaintenanceIssue(farm_id=body.farm_id, shed_id=payload.get("shed_id"), title=title[:150],
                                 description=ev.input_text, priority=payload.get("priority", "medium"),
                                 source="voice", created_by_id=user.id)
        db.add(issue)
        db.flush()
        db.add(MaintenanceHistory(issue_id=issue.id, to_status="open", note="Reported by voice", actor_id=user.id))
        rec_type, rec_id = "maintenance_issue", issue.id
    else:
        if body.kind == "weight" and "average_weight_kg" in payload and "total_weight_kg" not in payload:
            from decimal import Decimal
            payload["total_weight_kg"] = str(Decimal(str(payload.pop("average_weight_kg"))) *
                                             int(payload.get("sample_size", 0) or 0))
        payload.pop("bags", None)
        schema = OP_TYPES[body.kind][0]
        data = schema.model_validate(payload)
        rec, _ = create_operation(db, access, body.kind, data)
        rec_type, rec_id = rec.__tablename__, rec.id
    ev.status, ev.resulting_entity_type, ev.resulting_entity_id = "confirmed", rec_type, rec_id
    audit.record(db, user_id=user.id, action="voice.confirm", entity_type=rec_type, entity_id=rec_id,
                 farm_id=body.farm_id)
    db.commit()
    return {"saved": True, "entity_type": rec_type, "entity_id": rec_id}


class AskIn(BaseModel):
    farm_id: int
    question: str = Field(min_length=2, max_length=500)


@router.post("/assistant")
def ask(body: AskIn, user: CurrentUser, db: DB):
    access = resolve_farm_access(db, user, body.farm_id).require(CAP_READ)
    started = datetime.now()
    res = assistant_mod.answer(db, access, body.question)
    db.add(AIEvent(user_id=user.id, farm_id=body.farm_id, event_type="assistant_query",
                   provider=res.get("source", "deterministic"), model=res.get("model"), input_text=body.question,
                   output={"intent": res["intent"], "answer": res["answer"], "data_available": res["data_available"]},
                   status="ok" if res["data_available"] else "unavailable",
                   latency_ms=int((datetime.now() - started).total_seconds() * 1000)))
    db.commit()
    return res


class InsightOut(BaseModel):
    id: int
    farm_id: int
    batch_id: int | None
    shed_id: int | None
    insight_type: str
    category: str
    method: str
    title: str
    body: str
    data: dict | None
    confidence: str | None
    provider: str
    generated_at: datetime


def _ins(i: AIInsight) -> InsightOut:
    return InsightOut(id=i.id, farm_id=i.farm_id, batch_id=i.batch_id, shed_id=i.shed_id, insight_type=i.insight_type,
                      category=i.category, method=i.method, title=i.title, body=i.body, data=i.data,
                      confidence=str(i.confidence) if i.confidence is not None else None, provider=i.provider,
                      generated_at=i.generated_at)


@router.get("/insights", response_model=list[InsightOut])
def list_insights(farm_id: int, user: CurrentUser, db: DB, batch_id: int | None = None,
                  limit: int = Query(50, le=200)):
    resolve_farm_access(db, user, farm_id).require(CAP_READ)
    stmt = select(AIInsight).where(AIInsight.farm_id == farm_id, AIInsight.status == "active")
    if batch_id:
        stmt = stmt.where(AIInsight.batch_id == batch_id)
    return [_ins(i) for i in db.scalars(stmt.order_by(AIInsight.generated_at.desc()).limit(limit))]


@router.post("/insights/generate", response_model=list[InsightOut])
def gen_insights(farm_id: int, user: CurrentUser, db: DB):
    resolve_farm_access(db, user, farm_id).require(CAP_READ)
    out = generate_for_farm(db, farm_id)
    db.add(AIEvent(user_id=user.id, farm_id=farm_id, event_type="insight_generation", provider="internal",
                   output={"count": len(out)}, status="ok"))
    db.commit()
    return [_ins(i) for i in out]


@router.post("/insights/{insight_id}/dismiss", status_code=204)
def dismiss(insight_id: int, user: CurrentUser, db: DB):
    i = db.get(AIInsight, insight_id)
    if not i:
        raise NotFound("Insight not found")
    resolve_farm_access(db, user, i.farm_id).require(CAP_READ)
    i.status = "dismissed"
    db.commit()
