"""Administrative CLI.

    python -m app.cli create-admin --name "Ops Admin" --email ops@example.com
    python -m app.cli copy-data          # copy everything from DATABASE_URL into another database (e.g. online)
    python -m app.cli check-db           # test the connection in DATABASE_URL
Passwords and database URLs are read interactively or from the environment, never from the command line."""
import os
import argparse
import getpass

from sqlalchemy import func, select

from app.api.v1.auth import grant_role
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models import User


def create_admin(name: str, email: str, password: str | None) -> None:
    password = password or getpass.getpass("Password: ")
    if len(password) < 10:
        raise SystemExit("Admin password must be at least 10 characters")
    with SessionLocal() as db:
        user = db.scalar(select(User).where(func.lower(User.email) == email.lower()))
        if not user:
            user = User(full_name=name, email=email.lower(), password_hash=hash_password(password))
            db.add(user)
            db.flush()
        grant_role(db, user, "admin")
        db.commit()
        print(f"Admin ready: user #{user.id} ({email})")


def check_db() -> None:
    from sqlalchemy import text

    from app.core.config import settings
    from app.db.session import engine
    from app.db.url import safe_display

    with engine.connect() as c:
        version = c.execute(text("select version()")).scalar()
        # Ask the client side: hosted providers (e.g. Neon) terminate TLS at a proxy, so the server can't tell.
        pgconn = c.connection.dbapi_connection.pgconn
        ssl = bool(pgconn.ssl_in_use)
        try:
            rev = c.execute(text("select version_num from alembic_version")).scalar()
        except Exception:
            rev = "none (run: alembic upgrade head)"
    print(f"Connected: {safe_display(settings.DATABASE_URL)}")
    print(f"Server:    {str(version).split(',')[0]}")
    print(f"Encrypted: {'yes (SSL)' if ssl else 'no'}")
    print(f"Schema:    migration {rev}")


def copy_data_cmd() -> None:
    from app.core.config import settings
    from app.db.copy_data import copy_data

    target = os.environ.get("TARGET_DATABASE_URL") or getpass.getpass("Paste the TARGET database URL (input hidden): ")
    if not target.strip():
        raise SystemExit("No target URL given")
    copy_data(settings.DATABASE_URL, target)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-admin")
    c.add_argument("--name", required=True)
    c.add_argument("--email", required=True)
    c.add_argument("--password", help=argparse.SUPPRESS)  # for automated setup only
    sub.add_parser("copy-data", help="copy all data from DATABASE_URL to another database")
    sub.add_parser("check-db", help="test the DATABASE_URL connection")
    a = p.parse_args()
    if a.cmd == "create-admin":
        create_admin(a.name, a.email, a.password)
    elif a.cmd == "copy-data":
        copy_data_cmd()
    elif a.cmd == "check-db":
        check_db()
