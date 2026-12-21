"""Add agent memory/HITL tables, idempotency records, and organization_id columns."""
from alembic import op
import sqlalchemy as sa


revision = "0002_agent_org_idempotency"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    for table_name in ("users", "bookings"):
        if inspector.has_table(table_name):
            cols = {col["name"] for col in inspector.get_columns(table_name)}
            if "organization_id" not in cols:
                op.add_column(table_name, sa.Column("organization_id", sa.String(length=64), nullable=True))
                op.create_index(f"ix_{table_name}_organization_id", table_name, ["organization_id"])

    if not inspector.has_table("agent_pending_actions"):
        op.create_table(
            "agent_pending_actions",
            sa.Column("scoped_thread_id", sa.String(length=180), primary_key=True),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("thread_id", sa.String(length=120), nullable=False),
            sa.Column("action_id", sa.String(length=120), nullable=False),
            sa.Column("tool_name", sa.String(length=120), nullable=False),
            sa.Column("summary", sa.Text(), nullable=False),
            sa.Column("arguments", sa.JSON(), nullable=False),
            sa.Column("last_status", sa.String(length=32), nullable=False),
            sa.Column("last_model", sa.String(length=100), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_agent_pending_actions_user_id", "agent_pending_actions", ["user_id"])

    if not inspector.has_table("agent_user_memories"):
        op.create_table(
            "agent_user_memories",
            sa.Column("user_id", sa.String(length=36), primary_key=True),
            sa.Column("preferred_category", sa.String(length=100), nullable=True),
            sa.Column("preferred_address", sa.Text(), nullable=True),
            sa.Column("last_booking_code", sa.String(length=32), nullable=True),
            sa.Column("preferences", sa.JSON(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )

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
    op.drop_table("agent_user_memories")
    op.drop_table("agent_pending_actions")
    op.drop_index("ix_bookings_organization_id", table_name="bookings")
    op.drop_column("bookings", "organization_id")
    op.drop_index("ix_users_organization_id", table_name="users")
    op.drop_column("users", "organization_id")
