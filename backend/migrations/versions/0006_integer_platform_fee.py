"""Ensure invoices.platform_fee_amount uses an integer whole-rupee column."""
from alembic import op
from sqlalchemy import text

from app.db.session import Base, migrate_existing_schema
from app import models  # noqa: F401


revision = "0006_integer_platform_fee"
down_revision = "0005_completion_otp_attempts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)
    migrate_existing_schema(bind)
    if bind.dialect.name == "postgresql":
        bind.execute(
            text(
                "ALTER TABLE invoices ALTER COLUMN platform_fee_amount "
                "TYPE INTEGER USING ROUND(COALESCE(platform_fee_amount, 0))::INTEGER"
            )
        )


def downgrade() -> None:
    pass
