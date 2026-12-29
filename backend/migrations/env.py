import os
import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

from app.core.config import settings
from app.db.session import Base
from app import models  # noqa: F401


config = context.config
if settings.database_url:
    config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
if config.config_file_name:
    fileConfig(config.config_file_name)
target_metadata = Base.metadata


def _ensure_wide_alembic_version(connection) -> None:
    if connection.dialect.name != "postgresql":
        return
    connection.execute(
        text(
            "CREATE TABLE IF NOT EXISTS alembic_version ("
            "version_num VARCHAR(64) NOT NULL, "
            "CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num))"
        )
    )
    connection.execute(
        text("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(64)")
    )
    connection.commit()


def run_migrations_offline() -> None:
    context.configure(url=settings.database_url, target_metadata=target_metadata, literal_binds=True, dialect_opts={"paramstyle": "named"}, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


def _redacted_target(url_str: str) -> str:
    try:
        u = make_url(url_str)
        return f"{u.drivername}://{u.username or ''}@{u.host or ''}:{u.port or ''}/{u.database or ''}"
    except Exception:
        return "<invalid database URL>"


def _print_db_diagnostic(url_str: str) -> tuple[bool, str]:
    """Print credential-redacted DB configuration status; return (is_missing_pg_password, target)."""
    pw_env_present = "POSTGRES_PASSWORD" in os.environ
    pw_env_non_empty = bool((os.environ.get("POSTGRES_PASSWORD") or "").strip())
    docker_url_present = bool((os.environ.get("DOCKER_DATABASE_URL") or "").strip())
    if not url_str:
        print(
            f"[DB Config Diagnostic] source={settings.database_config_source or 'missing'} "
            f"host={settings.postgres_host or '(unset)'} port={settings.postgres_port or '(unset)'} "
            f"db={settings.postgres_db or '(unset)'} user={settings.postgres_user or '(unset)'} "
            f"POSTGRES_PASSWORD_present={pw_env_present} "
            f"POSTGRES_PASSWORD_non_empty={pw_env_non_empty} "
            f"DOCKER_DATABASE_URL_present={docker_url_present}",
            file=sys.stderr,
            flush=True,
        )
        return True, "<unconfigured>"
    target = _redacted_target(url_str)
    is_missing_pg_pw = False
    try:
        parsed = make_url(url_str)
        if parsed.drivername.startswith("postgresql"):
            is_missing_pg_pw = not bool(parsed.password)
            print(
                f"[DB Config Diagnostic] source={settings.database_config_source or 'unknown'} "
                f"host={parsed.host or ''} port={parsed.port or ''} db={parsed.database or ''} "
                f"user={parsed.username or ''} "
                f"POSTGRES_PASSWORD_present={pw_env_present} "
                f"POSTGRES_PASSWORD_non_empty={pw_env_non_empty} "
                f"DOCKER_DATABASE_URL_present={docker_url_present}",
                file=sys.stderr,
                flush=True,
            )
    except Exception:
        print(f"[DB Config Diagnostic] Invalid database URL (source={settings.database_config_source or 'unknown'})", file=sys.stderr, flush=True)
    return is_missing_pg_pw, target


def run_migrations_online() -> None:
    if not settings.database_url:
        _print_db_diagnostic("")
        raise RuntimeError(
            "No database configuration found. Create a root .env file next to docker-compose.yml:\n"
            "  Copy-Item .env.example .env\n"
            "Then set POSTGRES_PASSWORD (and confirm POSTGRES_PORT) in .env before running docker compose up."
        )
    is_sqlite = settings.database_url.startswith("sqlite")
    connect_args = {} if is_sqlite else {"connect_timeout": 10}
    target = _redacted_target(settings.database_url)
    if not is_sqlite:
        is_missing_pg_pw, target = _print_db_diagnostic(settings.database_url)
        if is_missing_pg_pw:
            raise RuntimeError(
                f"No PostgreSQL password configured for {target}. "
                "Create a .env file next to docker-compose.yml (Copy-Item .env.example .env) "
                "and set POSTGRES_PASSWORD=<your-password> or DOCKER_DATABASE_URL=..."
            )
    connectable = engine_from_config(
        {"sqlalchemy.url": settings.database_url},
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )
    try:
        with connectable.connect() as connection:
            if not is_sqlite:
                row = connection.execute(text("SELECT current_database(), current_user")).fetchone()
                if row:
                    print(
                        f"[Alembic DB Connected] database={row[0]} user={row[1]}",
                        file=sys.stderr,
                        flush=True,
                    )
            _ensure_wide_alembic_version(connection)
            context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
            with context.begin_transaction():
                context.run_migrations()
    except OperationalError as exc:
        err_text = str(exc).lower()
        if "password authentication failed" in err_text:
            hint = "Verify POSTGRES_PASSWORD / DOCKER_DATABASE_URL in .env matches the target PostgreSQL instance."
        elif "fe_sendauth" in err_text or "no password supplied" in err_text:
            hint = "No password was supplied. Set POSTGRES_PASSWORD or DOCKER_DATABASE_URL in .env."
        elif "does not exist" in err_text:
            hint = "Target database does not exist yet. Create it with: CREATE DATABASE wrkconnect;"
        else:
            hint = "Verify POSTGRES_HOST, POSTGRES_PORT, and that PostgreSQL is reachable from this container."
        print(
            f"[Alembic DB Error] Failed connecting to {target}. {hint}",
            file=sys.stderr,
            flush=True,
        )
        raise


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
