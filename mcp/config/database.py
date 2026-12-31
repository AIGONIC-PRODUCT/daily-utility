from collections.abc import Generator
import os

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from config.settings import settings


class Base(DeclarativeBase):
    """Base class for SQLAlchemy ORM models."""


def create_db_engine(database_url: str | None = None) -> Engine | None:
    """Create a SQLAlchemy engine from the configured database URL."""
    url = database_url or settings.sqlalchemy_database_url
    if not url:
        return None
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False}, pool_pre_ping=True)
    is_vercel = os.getenv("VERCEL") == "1"
    return create_engine(
        url,
        connect_args={"connect_timeout": 10},
        pool_size=2 if is_vercel else 5,
        max_overflow=3 if is_vercel else 10,
        pool_recycle=300 if is_vercel else 1800,
        pool_pre_ping=True,
    )


engine = create_db_engine()
SessionLocal = (
    sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    if engine is not None
    else None
)


def get_db() -> Generator[Session, None, None]:
    """Yield a SQLAlchemy database session."""
    if SessionLocal is None:
        raise RuntimeError("DATABASE_URL is not configured in ../bow/.env")
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
