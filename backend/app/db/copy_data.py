"""Copy all application data from one PostgreSQL database to another (e.g. local → hosted).

    python -m app.cli copy-data            # from DATABASE_URL to a target URL you paste (hidden input)

Safe by design:
- the target schema is created/upgraded with Alembic first (same migrations as always);
- rows are inserted with ON CONFLICT DO NOTHING, so nothing in the target is overwritten or deleted and the
  command can be re-run; tables are copied parent-first so foreign keys always resolve;
- id sequences are moved past the copied ids so new records never collide;
- row counts are compared at the end.
"""
from collections.abc import Callable
from pathlib import Path

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.dialects.postgresql import insert

from app.db.base import Base
from app.db.session import connect_args
from app.db.url import normalize_database_url, safe_display

BATCH = 1000


def _migrate(url: str) -> None:
    from alembic import command
    from alembic.config import Config

    root = Path(__file__).resolve().parents[2]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "migrations"))
    cfg.attributes["db_url"] = url
    command.upgrade(cfg, "head")


def copy_data(source_url: str, target_url: str, log: Callable[[str], None] = print) -> dict[str, tuple[int, int]]:
    import app.models  # noqa: F401  (register every table on Base.metadata)

    source_url, target_url = normalize_database_url(source_url), normalize_database_url(target_url)
    src = create_engine(source_url, connect_args=connect_args(source_url))
    dst = create_engine(target_url, connect_args=connect_args(target_url))
    with src.connect() as s, dst.connect() as d:
        same = s.execute(text("select current_database(), inet_server_addr()::text, inet_server_port()")).one() == \
            d.execute(text("select current_database(), inet_server_addr()::text, inet_server_port()")).one()
    if same:
        raise SystemExit("Source and target are the same database; nothing to do.")

    log(f"Source: {safe_display(source_url)}")
    log(f"Target: {safe_display(target_url)}")
    log("Creating/upgrading tables on the target (Alembic)...")
    _migrate(target_url)

    tables = [t for t in Base.metadata.sorted_tables]
    report: dict[str, tuple[int, int]] = {}
    with src.connect() as s, dst.begin() as d:
        for table in tables:
            total = s.scalar(select(func.count()).select_from(table)) or 0
            if total:
                pk = list(table.primary_key.columns)
                offset = 0
                while offset < total:
                    rows = [dict(r._mapping) for r in s.execute(select(table).order_by(*pk).offset(offset).limit(BATCH))]
                    if not rows:
                        break
                    d.execute(insert(table).values(rows).on_conflict_do_nothing())
                    offset += len(rows)
            # keep id sequences ahead of the copied ids
            for col in table.primary_key.columns:
                if col.autoincrement is not False and col.type.python_type is int:
                    seq = d.scalar(text("select pg_get_serial_sequence(:t, :c)"), {"t": table.name, "c": col.name})
                    if seq:
                        d.execute(text(f"select setval(:seq, greatest(coalesce((select max({col.name}) from {table.name}), 0), 1), "
                                       f"(select max({col.name}) from {table.name}) is not null)"), {"seq": seq})
            report[table.name] = (total, 0)
        for table in tables:
            report[table.name] = (report[table.name][0], d.scalar(select(func.count()).select_from(table)) or 0)

    missing = {n: c for n, c in report.items() if c[1] < c[0]}
    for name, (a, b) in report.items():
        if a or b:
            log(f"  {name:<32} source {a:>7}   target {b:>7}")
    if missing:
        log("WARNING: some rows were not copied because the target already had conflicting rows: " + ", ".join(missing))
    else:
        log("Done. Every row from the source is present in the target.")
    return report
