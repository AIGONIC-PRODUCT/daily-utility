"""Add completion_otp_attempts column for separate Completion OTP rate limiting."""
from alembic import op

from app.db.session import Base, migrate_existing_schema
from app import models  # noqa: F401


revision = "0005_completion_otp_attempts"
down_revision = "0004_arrival_otp_attempts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)
    migrate_existing_schema(bind)


def downgrade() -> None:
    pass
