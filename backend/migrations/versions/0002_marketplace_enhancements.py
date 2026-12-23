"""Add core marketplace enhancements and remove obsolete Care/Rewards/Wallet tables if present."""
from alembic import op

from app.db.session import Base, migrate_existing_schema
from app import models  # noqa: F401


revision = "0002_marketplace_enhancements"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)
    migrate_existing_schema(bind)


def downgrade() -> None:
    for table_name in (
        "platform_settings",
        "promotional_campaigns",
        "complaints",
        "device_tokens",
        "booking_messages",
        "booking_work_photos",
        "booking_items",
        "favorite_workers",
        "worker_payouts",
        "worker_bank_accounts",
        "worker_portfolio_items",
        "worker_leaves",
        "agency_branches",
        "service_subcategories",
        "service_categories",
    ):
        op.execute(f'DROP TABLE IF EXISTS "{table_name}" CASCADE')
