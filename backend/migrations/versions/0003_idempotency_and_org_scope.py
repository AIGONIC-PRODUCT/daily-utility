"""Add organization_id multi-tenant scoping and idempotency_records table."""
from alembic import op
import sqlalchemy as sa


revision = "0003_idempotency_and_org_scope"
down_revision = "0002_marketplace_offers_payments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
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

    if not inspector.has_table("idempotency_records"):
        op.create_table(
            "idempotency_records",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("endpoint", sa.String(length=120), nullable=False),
            sa.Column("idempotency_key", sa.String(length=128), nullable=False),
            sa.Column("request_hash", sa.String(length=64), nullable=False),
            sa.Column("status_code", sa.Integer(), nullable=False),
            sa.Column("response_payload", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("user_id", "endpoint", "idempotency_key", name="uq_idempotency_user_endpoint_key"),
        )
        op.create_index("ix_idempotency_records_user_id", "idempotency_records", ["user_id"])


def downgrade() -> None:
    op.drop_table("idempotency_records")
    for table_name in ("bookings", "users"):
        with op.batch_alter_table(table_name) as batch_op:
            batch_op.drop_index(f"ix_{table_name}_organization_id")
            batch_op.drop_column("organization_id")
