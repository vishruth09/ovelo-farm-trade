"""Daily operations: /farms/{id}/mortality, /birds, /feed, /water, /environment, /weight, /cleaning."""
from datetime import date, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select

from app.api.deps import DB, FarmAccess, hide_money
from app.api.v1.farms import farm_access
from app.services.operations import (
    OP_TYPES, BirdIn, CleaningIn, EnvironmentIn, FeedIn, MortalityIn, WaterIn, WeightIn, create_operation,
)

router = APIRouter(tags=["operations"])


def _out(rec, access: FarmAccess | None = None) -> dict:
    d = {}
    for c in rec.__table__.columns:
        v = getattr(rec, c.key)
        d[c.key] = str(v) if isinstance(v, Decimal) else v.isoformat() if isinstance(v, (date, datetime)) else v
    d["data_category"] = "observed"
    if access is not None:
        hide_money(access, d, "unit_cost", "total_cost")
    return d


def _make(kind: str, schema):
    model = OP_TYPES[kind][1]

    def create(body: schema, response: Response, db: DB, access: FarmAccess = Depends(farm_access)):  # type: ignore[valid-type]
        rec, created = create_operation(db, access, kind, body)
        db.commit()
        response.status_code = 201 if created else 200
        return _out(rec, access)

    def list_(db: DB, access: FarmAccess = Depends(farm_access), batch_id: int | None = None,
              shed_id: int | None = None, date_from: date | None = None, date_to: date | None = None,
              limit: int = Query(100, le=500), offset: int = 0):
        stmt = select(model).where(model.farm_id == access.farm.id)
        if batch_id:
            stmt = stmt.where(model.batch_id == batch_id)
        if shed_id:
            access.check_shed(shed_id)
            stmt = stmt.where(model.shed_id == shed_id)
        if access.shed_ids is not None:
            stmt = stmt.where(model.shed_id.in_(access.shed_ids))
        if date_from:
            stmt = stmt.where(model.record_date >= date_from)
        if date_to:
            stmt = stmt.where(model.record_date <= date_to)
        rows = db.scalars(stmt.order_by(model.record_date.desc(), model.id.desc()).limit(limit).offset(offset)).all()
        return [_out(r, access) for r in rows]

    create.__name__ = f"create_{kind}"
    list_.__name__ = f"list_{kind}"
    router.add_api_route(f"/farms/{{farm_id}}/{kind}", create, methods=["POST"], status_code=201,
                         summary=f"Record {kind}")
    router.add_api_route(f"/farms/{{farm_id}}/{kind}", list_, methods=["GET"], summary=f"List {kind} records")


for _kind, _schema in (("mortality", MortalityIn), ("birds", BirdIn), ("feed", FeedIn), ("water", WaterIn),
                       ("environment", EnvironmentIn), ("weight", WeightIn), ("cleaning", CleaningIn)):
    _make(_kind, _schema)


@router.get("/farms/{farm_id}/operations/today")
def today_summary(db: DB, access: FarmAccess = Depends(farm_access)):
    """What has been recorded today, per shed — drives the worker 'Today' screen."""
    from app.models import Batch, Shed
    today = date.today()
    sheds = db.scalars(select(Shed).where(Shed.farm_id == access.farm.id, Shed.status == "active")
                       .order_by(Shed.name)).all()
    if access.shed_ids is not None:
        sheds = [s for s in sheds if s.id in access.shed_ids]
    out = []
    for s in sheds:
        batch = db.scalar(select(Batch).where(Batch.shed_id == s.id, Batch.status == "active"))
        done = {}
        for kind, (_, model, _) in OP_TYPES.items():
            done[kind] = bool(db.scalar(select(model.id).where(model.shed_id == s.id, model.record_date == today)
                                        .limit(1)))
        out.append({"shed_id": s.id, "shed_name": s.name, "batch_id": batch.id if batch else None,
                    "batch_code": batch.code if batch else None, "recorded": done})
    return {"date": today.isoformat(), "sheds": out}
