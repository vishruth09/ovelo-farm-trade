"""Natural-language farm assistant.

1. The question is mapped to an intent (deterministic keyword matching).
2. The intent runs SQL over data the user is authorised to see and produces *facts* plus a deterministic answer.
3. Optionally an AI provider rephrases the answer using only those facts. If the rephrased text contains any number
   not present in the facts, it is discarded (anti-fabrication guard) and the deterministic answer is used.
If there is no data, the answer is exactly "Data unavailable."."""
import re
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.providers import AIUnavailable, get_provider
from app.api.deps import FarmAccess
from app.core.permissions import CAP_FINANCE
from app.models import Alert, Batch, Expense, FeedRecord, MaintenanceIssue, MortalityRecord, Revenue, Shed
from app.services.metrics import batch_stats
from app.services.profit import batch_totals, compute_profit, money

UNAVAILABLE = "Data unavailable."

INTENT_PATTERNS = [
    ("attention", r"attention|alert|problem|worry|urgent|needs? (help|attention)"),
    ("profit_change", r"profit.*(decreas|drop|fall|down|less|change|why)|why.*profit"),
    ("compare_batches", r"compar|last batches|previous batch"),
    ("expenses", r"expense|spend|spent|cost"),
    ("feed", r"feed|fcr|dana"),
    ("maintenance", r"maintenance|repair|broken|pending fix"),
    ("birds", r"how many birds|active birds|bird count|birds (are )?(alive|active)|live birds"),
    ("mortality", r"mortality|died|deaths?|dead"),
    ("week_change", r"this week|changed|last 7 days|weekly"),
    ("farm_today", r"how is|today|summary|status|overview|doing"),
]


def detect_intent(question: str) -> str | None:
    q = question.lower()
    for intent, pat in INTENT_PATTERNS:
        if re.search(pat, q):
            return intent
    return None


def _active(db: Session, access: FarmAccess) -> list[Batch]:
    stmt = select(Batch).where(Batch.farm_id == access.farm.id, Batch.status == "active")
    if access.shed_ids is not None:
        stmt = stmt.where(Batch.shed_id.in_(access.shed_ids))
    return list(db.scalars(stmt))


def _sheds(db: Session, farm_id: int) -> dict[int, str]:
    return dict(db.execute(select(Shed.id, Shed.name).where(Shed.farm_id == farm_id)).all())


def answer(db: Session, access: FarmAccess, question: str) -> dict:
    intent = detect_intent(question)
    handler = HANDLERS.get(intent)
    if not handler:
        return {"intent": None, "answer": "I can answer questions about birds, mortality, feed, alerts, maintenance, "
                                          "expenses, profit and batch comparisons for this farm.",
                "facts": {}, "data_available": False, "source": "deterministic"}
    text, facts = handler(db, access)
    result = {"intent": intent, "answer": text, "facts": facts, "data_available": text != UNAVAILABLE,
              "source": "deterministic", "data_category": "observed"}
    if text != UNAVAILABLE and facts:
        rephrased = _rephrase(question, text, facts)
        if rephrased:
            result.update(answer=rephrased["text"], source=rephrased["provider"], model=rephrased["model"],
                          data_category="ai_interpretation")
    return result


def _numbers(s: str) -> set[str]:
    return {n.rstrip("0").rstrip(".") if "." in n else n for n in re.findall(r"\d+(?:\.\d+)?", s.replace(",", ""))}


def _rephrase(question: str, deterministic: str, facts: dict) -> dict | None:
    provider = get_provider()
    if provider.name == "none":
        return None
    system = ("You are Ovelo's farm assistant for poultry farmers. Rewrite the given answer in simple, friendly "
              "language. Use ONLY the facts provided. Do not add, estimate or calculate any number. Do not give a "
              "disease diagnosis; suggest consulting a veterinarian for health concerns. Keep it under 80 words.")
    prompt = f"Question: {question}\nFacts: {facts}\nAnswer to rewrite: {deterministic}"
    try:
        res = provider.complete(system, prompt, max_tokens=600)
    except AIUnavailable:
        return None
    allowed = _numbers(deterministic) | _numbers(str(facts))
    if not _numbers(res.text) <= allowed:
        return None  # possible fabricated number -> keep deterministic answer
    return {"text": res.text, "provider": res.provider, "model": res.model}


# ------------------------------------------------------------------ intent handlers


def h_farm_today(db, access):
    batches = _active(db, access)
    if not batches:
        return UNAVAILABLE, {}
    st = batch_stats(db, batches)
    live = sum(s.live_birds for s in st.values())
    mort = sum(s.mortality_today for s in st.values())
    feed = sum((s.feed_consumed_today_kg for s in st.values()), Decimal(0))
    alerts = db.scalar(select(func.count(Alert.id)).where(Alert.farm_id == access.farm.id,
                                                          Alert.status != "resolved")) or 0
    facts = {"active_batches": len(batches), "live_birds": live, "mortality_today": mort,
             "feed_consumed_today_kg": str(feed), "open_alerts": alerts}
    text = (f"{access.farm.name} has {len(batches)} active batch(es) with {live} live birds. Today: {mort} birds "
            f"died, {feed} kg feed consumed (recorded). {alerts} open alert(s).")
    return text, facts


def h_attention(db, access):
    alerts = db.scalars(select(Alert).where(Alert.farm_id == access.farm.id, Alert.status != "resolved")
                        .order_by(Alert.last_seen_at.desc()).limit(20)).all()
    if not alerts:
        return "No open alerts. Nothing needs urgent attention right now.", {"open_alerts": 0}
    rank = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
    alerts = sorted(alerts, key=lambda a: rank[a.priority])[:5]
    sheds = _sheds(db, access.farm.id)
    lines = [f"{a.priority.upper()}: {a.title}" for a in alerts]
    by_shed = {}
    for a in alerts:
        if a.shed_id:
            by_shed[sheds.get(a.shed_id)] = by_shed.get(sheds.get(a.shed_id), 0) + 1
    top = max(by_shed, key=by_shed.get) if by_shed else None
    text = (f"{top} needs the most attention. " if top else "") + " | ".join(lines)
    return text, {"alerts": lines, "shed_with_most_alerts": top}


def h_birds(db, access):
    batches = _active(db, access)
    if not batches:
        return UNAVAILABLE, {}
    st = batch_stats(db, batches)
    sheds = _sheds(db, access.farm.id)
    per = {sheds.get(b.shed_id): st[b.id].live_birds for b in batches}
    total = sum(per.values())
    return (f"{total} birds are active: " + ", ".join(f"{k}: {v}" for k, v in per.items()) + ".",
            {"live_birds_total": total, "per_shed": per})


def h_mortality(db, access):
    batches = _active(db, access)
    if not batches:
        return UNAVAILABLE, {}
    st = batch_stats(db, batches)
    sheds = _sheds(db, access.farm.id)
    parts = [f"{sheds.get(b.shed_id)} (batch {b.code}): {st[b.id].mortality_today} today, {st[b.id].mortality_7d} "
             f"in 7 days, {st[b.id].mortality_pct}% cumulative" for b in batches]
    return "; ".join(parts) + ".", {"per_batch": parts}


def h_feed(db, access):
    batches = _active(db, access)
    if not batches:
        return UNAVAILABLE, {}
    st = batch_stats(db, batches)
    sheds = _sheds(db, access.farm.id)
    parts, facts = [], {}
    for b in batches:
        s = st[b.id]
        if s.feed_consumed_kg == 0:
            continue
        p = f"{sheds.get(b.shed_id)}: {s.feed_consumed_kg} kg used so far, {s.feed_consumed_today_kg} kg today"
        if s.fcr is not None:
            p += f", FCR {s.fcr} ({s.fcr_basis})"
        if s.expected_feed_today_kg is not None:
            p += f", plan today {s.expected_feed_today_kg} kg (estimate)"
        parts.append(p)
        facts[b.code] = p
    if not parts:
        return UNAVAILABLE, {}
    return "; ".join(parts) + ".", facts


def h_maintenance(db, access):
    issues = db.scalars(select(MaintenanceIssue).where(MaintenanceIssue.farm_id == access.farm.id,
                                                       MaintenanceIssue.status.in_(("open", "assigned", "in_progress")))
                        .order_by(MaintenanceIssue.created_at)).all()
    if not issues:
        return "No pending maintenance.", {"pending": 0}
    lines = [f"{i.title} ({i.priority}, {i.status.replace('_', ' ')})" for i in issues[:8]]
    return f"{len(issues)} pending: " + "; ".join(lines) + ".", {"pending": len(issues), "items": lines}


def _finance_guard(access):
    return None if access.can(CAP_FINANCE) else ("You do not have permission to view this farm's finances.", {})


def h_expenses(db, access):
    if g := _finance_guard(access):
        return g
    since = date.today() - timedelta(days=90)
    rows = db.execute(select(Expense.category, func.sum(Expense.amount)).where(
        Expense.farm_id == access.farm.id, Expense.expense_date >= since).group_by(Expense.category)
        .order_by(func.sum(Expense.amount).desc())).all()
    if not rows:
        return UNAVAILABLE, {}
    parts = [f"{c}: ₹{money(a)}" for c, a in rows[:5]]
    return "Biggest expenses in the last 90 days — " + ", ".join(parts) + ".", {"top": parts}


def h_profit_change(db, access):
    if g := _finance_guard(access):
        return g
    done = db.scalars(select(Batch).where(Batch.farm_id == access.farm.id, Batch.status.in_(("completed", "closed")))
                      .order_by(Batch.actual_end_date.desc()).limit(2)).all()
    if len(done) < 2:
        return UNAVAILABLE, {}
    tot = batch_totals(db, [b.id for b in done])
    cur, prev = done[0], done[1]
    pc = compute_profit(tot[cur.id]["revenue"], tot[cur.id]["costs"], cur.chicks_placed, tot[cur.id]["birds_sold"],
                        tot[cur.id]["kg_sold"])
    pp = compute_profit(tot[prev.id]["revenue"], tot[prev.id]["costs"], prev.chicks_placed,
                        tot[prev.id]["birds_sold"], tot[prev.id]["kg_sold"])
    reasons = []
    if pc.revenue < pp.revenue:
        reasons.append(f"revenue fell from ₹{pp.revenue} to ₹{pc.revenue}")
    cats = set(tot[cur.id]["costs_by_category"]) | set(tot[prev.id]["costs_by_category"])
    for c in sorted(cats):
        a = Decimal(tot[cur.id]["costs_by_category"].get(c, "0"))
        b = Decimal(tot[prev.id]["costs_by_category"].get(c, "0"))
        if a > b:
            reasons.append(f"{c} cost rose from ₹{b} to ₹{a}")
    st = batch_stats(db, [cur, prev])
    if st[cur.id].mortality_pct and st[prev.id].mortality_pct and st[cur.id].mortality_pct > st[prev.id].mortality_pct:
        reasons.append(f"mortality rose from {st[prev.id].mortality_pct}% to {st[cur.id].mortality_pct}%")
    direction = "decreased" if pc.profit < pp.profit else "increased" if pc.profit > pp.profit else "did not change"
    text = (f"Profit {direction}: batch {cur.code} ₹{pc.profit} vs batch {prev.code} ₹{pp.profit}. "
            + ("Main differences: " + "; ".join(reasons) + "." if reasons else ""))
    return text, {"current": cur.code, "current_profit": str(pc.profit), "previous": prev.code,
                  "previous_profit": str(pp.profit), "differences": reasons}


def h_compare(db, access):
    batches = db.scalars(select(Batch).where(Batch.farm_id == access.farm.id)
                         .order_by(Batch.placement_date.desc()).limit(3)).all()
    if len(batches) < 2:
        return UNAVAILABLE, {}
    st = batch_stats(db, list(batches))
    parts = []
    for b in batches:
        s = st[b.id]
        parts.append(f"{b.code}: mortality {s.mortality_pct}%, avg weight {s.latest_avg_weight_kg or 'n/a'} kg, "
                     f"FCR {s.fcr or 'n/a'}{' (' + s.fcr_basis + ')' if s.fcr_basis else ''}")
    return "; ".join(parts) + ".", {"batches": parts}


def h_week(db, access):
    today = date.today()
    this_start, last_start = today - timedelta(days=6), today - timedelta(days=13)
    def total(model, col, start, end):
        return db.scalar(select(func.coalesce(func.sum(col), 0)).where(
            model.farm_id == access.farm.id, model.record_date >= start, model.record_date <= end)) or 0
    m1, m0 = total(MortalityRecord, MortalityRecord.count, this_start, today), total(
        MortalityRecord, MortalityRecord.count, last_start, this_start - timedelta(days=1))
    f1 = db.scalar(select(func.coalesce(func.sum(FeedRecord.quantity_kg), 0)).where(
        FeedRecord.farm_id == access.farm.id, FeedRecord.entry_type == "consumed", FeedRecord.record_date >= this_start))
    f0 = db.scalar(select(func.coalesce(func.sum(FeedRecord.quantity_kg), 0)).where(
        FeedRecord.farm_id == access.farm.id, FeedRecord.entry_type == "consumed",
        FeedRecord.record_date >= last_start, FeedRecord.record_date < this_start))
    new_alerts = db.scalar(select(func.count(Alert.id)).where(Alert.farm_id == access.farm.id,
                                                              func.date(Alert.first_seen_at) >= this_start)) or 0
    if not any([m1, m0, f1, f0, new_alerts]):
        return UNAVAILABLE, {}
    text = (f"Last 7 days vs previous 7: mortality {m1} vs {m0}; feed consumed {f1} kg vs {f0} kg; "
            f"{new_alerts} new alert(s).")
    return text, {"mortality_this_week": int(m1), "mortality_last_week": int(m0), "feed_this_week_kg": str(f1),
                  "feed_last_week_kg": str(f0), "new_alerts": new_alerts}


HANDLERS = {
    "farm_today": h_farm_today, "attention": h_attention, "birds": h_birds, "mortality": h_mortality,
    "feed": h_feed, "maintenance": h_maintenance, "expenses": h_expenses, "profit_change": h_profit_change,
    "compare_batches": h_compare, "week_change": h_week,
}
