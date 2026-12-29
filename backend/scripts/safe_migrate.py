"""Non-destructive Alembic migration runner for existing Daily Utility databases.

Safely handles pre-Alembic legacy schemas (existing application tables without
an ``alembic_version`` table) by stamping the pre-merge revisions and applying
only the additive schema-sync migrations (0011 and 0012), never running
0001_initial_schema over existing tables or dropping data.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.engine import make_url

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings  # noqa: E402
from app.db.session import engine  # noqa: E402

PRE_MERGE_REVISIONS = ("0004_agent_memory", "0010_booking_share_links")


def _redacted_target(url_str: str) -> str:
    try:
        u = make_url(url_str)
        return f"{u.drivername}://{u.username or ''}@{u.host or ''}:{u.port or ''}/{u.database or ''}"
    except Exception:
        return "<invalid database URL>"


def _ensure_wide_alembic_version(conn) -> None:
    if conn.dialect.name == "postgresql":
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS alembic_version ("
                "version_num VARCHAR(64) NOT NULL, "
                "CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num))"
            )
        )
        conn.execute(text("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(64)"))
    else:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS alembic_version ("
                "version_num VARCHAR(64) NOT NULL PRIMARY KEY)"
            )
        )


def main() -> int:
    url_str = settings.database_url
    pw_present = "POSTGRES_PASSWORD" in os.environ
    pw_non_empty = bool((os.environ.get("POSTGRES_PASSWORD") or "").strip())
    docker_url_present = bool((os.environ.get("DOCKER_DATABASE_URL") or "").strip())

    if not url_str:
        print(
            "[DB Config Diagnostic] source=missing "
            f"POSTGRES_PASSWORD_present={pw_present} POSTGRES_PASSWORD_non_empty={pw_non_empty} "
            f"DOCKER_DATABASE_URL_present={docker_url_present}",
            file=sys.stderr,
            flush=True,
        )
        raise RuntimeError(
            "No database configuration found. Create a root .env file next to docker-compose.yml "
            "(Copy-Item .env.example .env) and set POSTGRES_PASSWORD for user 'worker_connect'."
        )

    is_sqlite = url_str.startswith("sqlite")
    parsed = make_url(url_str)
    if not is_sqlite and parsed.drivername.startswith("postgresql") and not parsed.password:
        print(
            f"[DB Config Diagnostic] source={settings.database_config_source or 'unknown'} "
            f"host={parsed.host or ''} port={parsed.port or ''} db={parsed.database or ''} "
            f"user={parsed.username or ''} "
            f"POSTGRES_PASSWORD_present={pw_present} POSTGRES_PASSWORD_non_empty={pw_non_empty} "
            f"DOCKER_DATABASE_URL_present={docker_url_present}",
            file=sys.stderr,
            flush=True,
        )
        raise RuntimeError(
            f"No PostgreSQL password configured for {_redacted_target(url_str)}. "
            "Set POSTGRES_PASSWORD (or DOCKER_DATABASE_URL) in root .env."
        )

    alembic_cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    with engine.begin() as conn:
        inspector = inspect(conn)
        tables = set(inspector.get_table_names(schema="public") if not is_sqlite else inspector.get_table_names())
        has_alembic_version = "alembic_version" in tables
        app_tables = sorted(t for t in tables if t != "alembic_version")
        db_name = conn.execute(text("SELECT current_database()")).scalar() if not is_sqlite else "sqlite"
        db_user = conn.execute(text("SELECT current_user")).scalar() if not is_sqlite else "local"
        print(
            f"[Safe Migrate] source={settings.database_config_source or 'unknown'} "
            f"database={db_name} user={db_user} existing_tables={len(app_tables)} "
            f"alembic_version_present={has_alembic_version}",
            flush=True,
        )

        if not has_alembic_version and app_tables:
            print(
                f"[Safe Migrate] Existing pre-Alembic schema detected ({len(app_tables)} tables). "
                "Preserving all tables/records, stamping pre-merge revisions, and applying only "
                "non-destructive additive migrations (0011 + 0012).",
                flush=True,
            )
            _ensure_wide_alembic_version(conn)
            for rev in PRE_MERGE_REVISIONS:
                conn.execute(
                    text("INSERT INTO alembic_version (version_num) VALUES (:rev) ON CONFLICT DO NOTHING")
                    if not is_sqlite
                    else text("INSERT OR IGNORE INTO alembic_version (version_num) VALUES (:rev)"),
                    {"rev": rev},
                )

    command.upgrade(alembic_cfg, "head")
    print("[Safe Migrate] Alembic upgrade head completed cleanly.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
