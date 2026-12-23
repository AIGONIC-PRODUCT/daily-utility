"""Add invoice platform fee fields and booking OTP verification timestamps."""
from alembic import op

from app.db.session import Base, migrate_existing_schema
from app import models  # noqa: F401


revision = "0003_platform_fee_and_otp_tracking"
down_revision = "0002_marketplace_enhancements"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)
    migrate_existing_schema(bind)


def downgrade() -> None:
    # Columns remain backward compatible across SQLite and PostgreSQL.
    pass
