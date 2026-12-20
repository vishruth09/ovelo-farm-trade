"""Helpers for creating batches: suggested batch codes, known breeds and preset integrator companies.

All deterministic; no AI involved.
"""
import re
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.company import Company, CompanyRelationship
from app.models.farm import Batch

# Keep in sync with frontend/src/lib/batchOptions.ts
BREEDS = ("Cobb 500", "Ross 308", "Hubbard", "Vencobb 400", "Arbor Acres")
PRESET_COMPANIES = (
    "Sneha Farms",
    "Srinivasa Hatcheries",
    "Suguna Poultry",
    "Venky's (Venkateshwara Hatcheries)",
)

_STOP_WORDS = {"and", "the", "of", "&"}


def normalize_breed(value: str | None) -> str | None:
    """Known breeds are stored with their canonical spelling; anything else ("Other") is kept as typed."""
    if value is None:
        return None
    v = " ".join(value.split())
    if not v:
        return None
    squashed = v.replace(" ", "").lower()
    for b in BREEDS:
        if b.replace(" ", "").lower() == squashed:
            return b
    return v


def farm_code(name: str) -> str:
    """Short uppercase code from a farm name: initials of each word ("Sri Poultry Farm" -> "SPF");
    a one-word name uses its first three letters ("Greenfield" -> "GRE")."""
    words = [w for w in re.findall(r"[A-Za-z0-9]+", name or "") if w.lower() not in _STOP_WORDS]
    if not words:
        return "BAT"
    if len(words) == 1:
        return words[0][:3].upper()
    return "".join(w[0] for w in words[:4]).upper()


def suggest_batch_code(db: Session, farm_id: int, farm_name: str, on: date) -> str:
    """"{FARMCODE}-{YYMM}-{NN}": NN is one more than the highest number already used that month on this farm,
    skipping any code that is taken (codes are unique per farm)."""
    prefix = f"{farm_code(farm_name)}-{on:%y%m}-"
    used = set(db.scalars(select(Batch.code).where(Batch.farm_id == farm_id, Batch.code.like(f"{prefix}%"))).all())
    nums = [int(m.group(1)) for c in used if (m := re.fullmatch(re.escape(prefix) + r"(\d+)", c))]
    n = max(nums, default=0) + 1
    while f"{prefix}{n:02d}" in used:
        n += 1
    return f"{prefix}{n:02d}"


def ensure_preset_companies(db: Session) -> None:
    """Idempotent: make sure every preset company exists (the 0004 migration seeds them too)."""
    have = {n.lower() for n in db.scalars(select(Company.name).where(Company.is_preset)).all()}
    added = False
    for name in PRESET_COMPANIES:
        if name.lower() not in have:
            db.add(Company(name=name, is_preset=True))
            added = True
    if added:
        db.flush()


def link_company(db: Session, farm_id: int, company_id: int) -> None:
    if not db.scalar(select(CompanyRelationship.id).where(CompanyRelationship.farm_id == farm_id,
                                                          CompanyRelationship.company_id == company_id)):
        db.add(CompanyRelationship(company_id=company_id, farm_id=farm_id, started_on=date.today()))
        db.flush()


def find_or_create_company(db: Session, farm_id: int, name: str, user_id: int) -> Company:
    """For "Other": reuse a preset or a company already linked to this farm with the same name, else create one."""
    clean = " ".join(name.split())
    key = clean.lower()
    c = db.scalar(select(Company).where(Company.is_preset, func.lower(Company.name) == key))
    if c is None:
        c = db.scalar(select(Company).join(CompanyRelationship, CompanyRelationship.company_id == Company.id)
                      .where(CompanyRelationship.farm_id == farm_id, func.lower(Company.name) == key))
    if c is None:
        c = Company(name=clean, created_by_id=user_id)
        db.add(c)
        db.flush()
    link_company(db, farm_id, c.id)
    return c
