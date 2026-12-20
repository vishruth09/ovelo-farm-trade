"""Background jobs entry point (run via cron / a process manager):

    python -m app.workers alerts     # evaluate alert rules for every active farm
    python -m app.workers insights   # regenerate statistical insights/forecasts
"""
import sys

from sqlalchemy import select

from app.db.session import SessionLocal


def main(job: str) -> None:
    with SessionLocal() as db:
        if job == "alerts":
            from app.services.alerts import evaluate_all
            evaluate_all(db)
        elif job == "insights":
            from app.ai.insights import generate_for_farm
            from app.models import Farm
            for fid in db.scalars(select(Farm.id).where(Farm.status == "active")).all():
                generate_for_farm(db, fid)
                db.commit()
        else:
            raise SystemExit(f"unknown job {job}")
    print(f"{job}: done")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "alerts")
