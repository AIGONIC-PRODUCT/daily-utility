"""Add BOW agent HITL pending actions and verified user memory tables."""
from alembic import op
import sqlalchemy as sa


revision = "0004_agent_memory"
down_revision = "0003_idempotency_and_org_scope"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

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


def downgrade() -> None:
    op.drop_table("agent_user_memories")
    op.drop_table("agent_pending_actions")
