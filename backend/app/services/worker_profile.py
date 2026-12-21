"""Link a worker farm member (a login) to a Worker profile, which tasks and attendance hang off."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import FarmMember, User, Worker, WorkerShed


def ensure_worker_profile(db: Session, farm_id: int, user: User, shed_ids: list[int] | None = None,
                          active: bool = True) -> Worker:
    """Find or create the Worker row for this user on this farm. When shed_ids is given, the profile's shed
    links follow the member's shed access (an empty list means all sheds)."""
    w = db.scalar(select(Worker).where(Worker.farm_id == farm_id, Worker.user_id == user.id))
    if w is None:
        w = Worker(farm_id=farm_id, user_id=user.id, full_name=user.full_name, phone=user.phone, is_active=active)
        db.add(w)
        db.flush()
    else:
        w.is_active = active
    if shed_ids is not None:
        w.shed_links = [WorkerShed(worker_id=w.id, shed_id=s) for s in sorted(set(shed_ids))]
    db.flush()
    return w


def worker_for_member(db: Session, farm_id: int, user: User, create: bool = True) -> Worker:
    """The worker profile of a worker member, created on first use (for members added before profiles existed).
    An admin previewing the worker role gets an unsaved stand-in for reading, and can't record worker actions."""
    w = db.scalar(select(Worker).where(Worker.farm_id == farm_id, Worker.user_id == user.id))
    if w is not None:
        return w
    if user.__dict__.get("_switch") is not None:
        if create:
            from app.core.errors import Forbidden
            raise Forbidden("Preview mode can't record worker actions. Use 'Log in as' on a real worker to try this.")
        return Worker(id=-1, farm_id=farm_id, user_id=user.id, full_name=user.full_name, is_active=True)
    member = db.scalar(select(FarmMember).where(FarmMember.farm_id == farm_id, FarmMember.user_id == user.id))
    sheds = [s.shed_id for s in member.shed_access] if member else []
    return ensure_worker_profile(db, farm_id, user, sheds)
