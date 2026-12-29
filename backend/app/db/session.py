from sqlalchemy import create_engine
from sqlalchemy import inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import settings


if not settings.database_url:
    raise RuntimeError(
        "Database configuration is missing (source=missing). "
        "Create a root .env file from .env.example (Copy-Item .env.example .env) "
        "and set POSTGRES_PASSWORD (or DOCKER_DATABASE_URL / DATABASE_URL)."
    )

connect_args = (
    {"check_same_thread": False}
    if settings.database_url.startswith("sqlite")
    else {"connect_timeout": 10}
)
engine = create_engine(
    settings.database_url,
    connect_args=connect_args,
    pool_pre_ping=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def migrate_existing_schema(bind=None) -> None:
    if bind is not None:
        _migrate_on_connection(bind)
        return
    with engine.begin() as connection:
        _migrate_on_connection(connection)


def _migrate_on_connection(connection) -> None:
    additions = {
        "users": {
            "location_latitude": "NUMERIC(10, 7)",
            "location_longitude": "NUMERIC(10, 7)",
            "location_address": "TEXT",
            "location_updated_at": "TIMESTAMPTZ",
        },
        "worker_profiles": {
            "is_available": "BOOLEAN NOT NULL DEFAULT FALSE",
            "service_radius_km": "INTEGER NOT NULL DEFAULT 15",
            "working_hours": "VARCHAR(120) NOT NULL DEFAULT '08:00-20:00'",
            "bio": "TEXT NOT NULL DEFAULT ''",
            "agency_branch_id": "VARCHAR(36)",
            "id_document_type": "VARCHAR(80)",
            "id_document_number": "VARCHAR(80)",
            "profile_photo_path": "VARCHAR(500)",
            "reviewed_by": "VARCHAR(36)",
            "reviewed_at": "TIMESTAMPTZ",
        },
        "worker_documents": {
            "doc_kind": "VARCHAR(32) NOT NULL DEFAULT 'identity'",
            "document_type": "VARCHAR(80)",
            "expiry_date": "TIMESTAMPTZ",
        },
        "services": {
            "is_free": "BOOLEAN NOT NULL DEFAULT FALSE",
            "subcategory": "VARCHAR(100) NOT NULL DEFAULT 'General'",
            "is_featured": "BOOLEAN NOT NULL DEFAULT FALSE",
            "offer_label": "VARCHAR(80)",
            "discount_percent": "INTEGER NOT NULL DEFAULT 0",
        },
        "bookings": {
            "booking_type": "VARCHAR(16) NOT NULL DEFAULT 'scheduled'",
            "priority": "VARCHAR(16) NOT NULL DEFAULT 'normal'",
            "service_latitude": "NUMERIC(10, 7)",
            "service_longitude": "NUMERIC(10, 7)",
            "estimated_duration_minutes": "INTEGER NOT NULL DEFAULT 60",
            "booking_otp": "VARCHAR(6)",
            "completion_otp": "VARCHAR(6)",
            "booking_otp_attempts": "INTEGER NOT NULL DEFAULT 0",
            "completion_otp_attempts": "INTEGER NOT NULL DEFAULT 0",
            "booking_otp_verified_at": "TIMESTAMPTZ",
            "completion_otp_verified_at": "TIMESTAMPTZ",
            "no_show_reported_by": "VARCHAR(20)",
            "offer_expires_at": "TIMESTAMPTZ",
            "parent_booking_id": "VARCHAR(36)",
            "platform_fee_amount": "INTEGER",
            "platform_fee_saved_at": "TIMESTAMPTZ",
            "platform_fee_saved_by": "VARCHAR(36)",
            "platform_fee_confirmed_at": "TIMESTAMPTZ",
            "platform_fee_confirmed_by": "VARCHAR(36)",
            "payment_method": "VARCHAR(20)",
            "payment_status": "VARCHAR(24) NOT NULL DEFAULT 'not_initiated'",
            "payment_confirmed_at": "TIMESTAMPTZ",
            "payment_confirmed_by": "VARCHAR(36)",
        },
        "invoices": {
            "payment_method": "VARCHAR(20)",
            "platform_fee_amount": "INTEGER NOT NULL DEFAULT 0",
            "platform_fee_set_at": "TIMESTAMPTZ",
            "platform_fee_set_by": "VARCHAR(36)",
            "paid_at": "TIMESTAMPTZ",
            "confirmed_by": "VARCHAR(36)",
        },
        "booking_messages": {
            "read_at": "TIMESTAMPTZ",
        },
        "conversation_session": {
            "booking_id": "VARCHAR(36)",
        },
    }
    # Legacy/obsolete tables are intentionally preserved; never auto-drop tables on startup.
    inspector = inspect(connection)
    for table_name, columns in additions.items():
        if not inspector.has_table(table_name):
            continue
        existing_columns = {column["name"] for column in inspector.get_columns(table_name)}
        for column_name, definition in columns.items():
            if column_name not in existing_columns:
                col_def = definition.replace("TIMESTAMPTZ", "TIMESTAMP") if settings.database_url.startswith("sqlite") else definition
                connection.execute(text(f'ALTER TABLE "{table_name}" ADD COLUMN "{column_name}" {col_def}'))
        if table_name == "invoices" and not settings.database_url.startswith("sqlite"):
            col_meta = next((c for c in inspector.get_columns("invoices") if c["name"] == "platform_fee_amount"), None)
            if col_meta is not None and "INT" not in str(col_meta.get("type", "")).upper():
                connection.execute(
                    text(
                        'ALTER TABLE "invoices" ALTER COLUMN "platform_fee_amount" '
                        'TYPE INTEGER USING ROUND(COALESCE("platform_fee_amount", 0))::INTEGER'
                    )
                )
    if inspector.has_table("users"):
        user_indexes = {idx.get("name") for idx in inspector.get_indexes("users")}
        if "uq_users_email_lower" not in user_indexes:
            connection.execute(
                text(
                    'CREATE UNIQUE INDEX IF NOT EXISTS "uq_users_email_lower" '
                    'ON "users" (lower("email")) WHERE "email" IS NOT NULL'
                )
            )


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
