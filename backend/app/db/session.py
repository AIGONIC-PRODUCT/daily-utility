from sqlalchemy import create_engine
from sqlalchemy import inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import settings


connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(
    settings.database_url,
    connect_args=connect_args,
    pool_pre_ping=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def migrate_existing_schema() -> None:
    additions = {
        "users": {
            "organization_id": "VARCHAR(64)",
        },
        "worker_profiles": {
            "is_available": "BOOLEAN NOT NULL DEFAULT FALSE",
        },
        "services": {
            "is_free": "BOOLEAN NOT NULL DEFAULT FALSE",
        },
        "bookings": {
            "booking_type": "VARCHAR(16) NOT NULL DEFAULT 'scheduled'",
            "service_latitude": "NUMERIC(10, 7)",
            "service_longitude": "NUMERIC(10, 7)",
            "organization_id": "VARCHAR(64)",
        },
        "invoices": {
            "payment_method": "VARCHAR(20)",
        },
    }
    with engine.begin() as connection:
        inspector = inspect(connection)
        for table_name, columns in additions.items():
            if not inspector.has_table(table_name):
                continue
            existing_columns = {column["name"] for column in inspector.get_columns(table_name)}
            for column_name, definition in columns.items():
                if column_name not in existing_columns:
                    connection.execute(text(f'ALTER TABLE "{table_name}" ADD COLUMN "{column_name}" {definition}'))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
