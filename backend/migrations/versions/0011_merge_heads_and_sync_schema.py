"""Merge divergent Alembic branches and ensure full PostgreSQL schema alignment."""
from alembic import op
import sqlalchemy as sa

from app.db.session import Base, migrate_existing_schema
from app import models  # noqa: F401


revision = "0011_merge_heads_and_sync_schema"
down_revision = ("0004_agent_memory", "0010_booking_share_links")
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)
    migrate_existing_schema(bind)

    inspector = sa.inspect(bind)
    for table_name in ("users", "bookings"):
        if inspector.has_table(table_name):
            cols = {col["name"] for col in inspector.get_columns(table_name)}
            idxs = {idx["name"] for idx in inspector.get_indexes(table_name)}
            with op.batch_alter_table(table_name) as batch_op:
                if "organization_id" not in cols:
                    batch_op.add_column(sa.Column("organization_id", sa.String(length=64), nullable=True))
                if f"ix_{table_name}_organization_id" not in idxs:
                    batch_op.create_index(f"ix_{table_name}_organization_id", ["organization_id"])


def downgrade() -> None:
    pass
