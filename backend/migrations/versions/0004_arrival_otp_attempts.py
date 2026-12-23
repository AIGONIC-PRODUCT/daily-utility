"""Add booking_otp_attempts column for Arrival OTP rate limiting."""
from alembic import op

from app.db.session import Base, migrate_existing_schema
from app import models  # noqa: F401


revision = "0004_arrival_otp_attempts"
down_revision = "0003_platform_fee_and_otp_tracking"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)
    migrate_existing_schema(bind)


def downgrade() -> None:
    pass
