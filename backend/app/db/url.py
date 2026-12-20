"""Database URL helpers so the same code runs against local PostgreSQL and hosted providers
(Neon, Supabase, AWS RDS, Render, Railway, ...)."""
from sqlalchemy.engine import URL, make_url

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "db", "postgres"}  # "db" = docker-compose service


def normalize_database_url(raw: str) -> str:
    """Accept the URL exactly as a provider shows it and make it usable by SQLAlchemy + psycopg 3.

    - postgres:// and postgresql:// become postgresql+psycopg://
    - a remote host without an sslmode gets sslmode=require (data is encrypted in transit)
    """
    raw = raw.strip()
    for prefix in ("postgres://", "postgresql://"):
        if raw.startswith(prefix):
            raw = "postgresql+psycopg://" + raw[len(prefix):]
            break
    url = make_url(raw)
    if url.get_backend_name() != "postgresql":
        raise ValueError("DATABASE_URL must point to a PostgreSQL database")
    if is_remote(url) and "sslmode" not in url.query:
        url = url.update_query_dict({"sslmode": "require"})
    return url.render_as_string(hide_password=False)


def is_remote(url: URL | str) -> bool:
    u = make_url(url) if isinstance(url, str) else url
    return bool(u.host) and u.host not in LOCAL_HOSTS


def uses_transaction_pooler(url: URL | str) -> bool:
    """PgBouncer-style poolers in transaction mode (Supabase port 6543, Neon "-pooler" hosts) do not support
    server-side prepared statements, so psycopg must not create them."""
    u = make_url(url) if isinstance(url, str) else url
    return u.port == 6543 or "pooler" in (u.host or "")


def safe_display(url: URL | str) -> str:
    """URL with the password hidden, for logs and console output."""
    u = make_url(url) if isinstance(url, str) else url
    return u.render_as_string(hide_password=True)
