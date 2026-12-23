"""Create conversation_session, message, and message_metadata tables."""
from alembic import op
import sqlalchemy as sa


revision = "0012_conversation_tables"
down_revision = "0011_merge_heads_and_sync_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("conversation_session"):
        op.create_table(
            "conversation_session",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("scoped_thread_id", sa.String(length=180), nullable=False),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("thread_id", sa.String(length=120), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=True),
            sa.Column("mode", sa.String(length=16), nullable=False, server_default="text"),
            sa.Column("language", sa.String(length=8), nullable=False, server_default="en"),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="active"),
            sa.Column("rolling_summary", sa.Text(), nullable=False, server_default=""),
            sa.Column("summary_through_seq", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("summary_token_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("summary_updated_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("active_state", sa.JSON(), nullable=False, server_default="{}"),
            sa.Column("message_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("total_input_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("total_output_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("total_cached_input_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("total_tool_calls", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("total_iterations", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("estimated_cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
            sa.Column("last_model", sa.String(length=100), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_conversation_session_scoped_thread_id", "conversation_session", ["scoped_thread_id"], unique=True)
        op.create_index("ix_conversation_session_user_id", "conversation_session", ["user_id"])
        op.create_index("ix_conversation_session_thread_id", "conversation_session", ["thread_id"])
        op.create_index("ix_conversation_session_organization_id", "conversation_session", ["organization_id"])
        op.create_index("ix_conversation_session_status", "conversation_session", ["status"])
        op.create_index("ix_conversation_session_user_updated", "conversation_session", ["user_id", "updated_at"])

    if not inspector.has_table("message"):
        op.create_table(
            "message",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column(
                "session_id",
                sa.String(length=36),
                sa.ForeignKey("conversation_session.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("seq", sa.Integer(), nullable=False),
            sa.Column("role", sa.String(length=24), nullable=False),
            sa.Column("content", sa.Text(), nullable=False, server_default=""),
            sa.Column("spoken_text", sa.Text(), nullable=True),
            sa.Column("tool_name", sa.String(length=120), nullable=True),
            sa.Column("tool_call_id", sa.String(length=120), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="completed"),
            sa.Column("token_estimate", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("is_summarized", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("is_pruned", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.UniqueConstraint("session_id", "seq", name="uq_message_session_seq"),
        )
        op.create_index("ix_message_session_id", "message", ["session_id"])
        op.create_index("ix_message_role", "message", ["role"])
        op.create_index("ix_message_is_summarized", "message", ["is_summarized"])
        op.create_index("ix_message_session_summarized_seq", "message", ["session_id", "is_summarized", "seq"])

    if not inspector.has_table("message_metadata"):
        op.create_table(
            "message_metadata",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column(
                "message_id",
                sa.String(length=36),
                sa.ForeignKey("message.id", ondelete="CASCADE"),
                nullable=False,
                unique=True,
            ),
            sa.Column(
                "session_id",
                sa.String(length=36),
                sa.ForeignKey("conversation_session.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("request_id", sa.String(length=64), nullable=False, server_default=""),
            sa.Column("model", sa.String(length=100), nullable=False, server_default=""),
            sa.Column("intent", sa.String(length=48), nullable=False, server_default="general"),
            sa.Column("sentiment", sa.String(length=24), nullable=False, server_default="neutral"),
            sa.Column("fast_path_used", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("cached_input_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("agent_iterations", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("tool_call_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("tools_used", sa.JSON(), nullable=False, server_default="[]"),
            sa.Column("latency_ms", sa.Numeric(10, 2), nullable=False, server_default="0"),
            sa.Column("estimated_cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
            sa.Column("cache_hits", sa.JSON(), nullable=False, server_default="{}"),
            sa.Column("budget_snapshot", sa.JSON(), nullable=False, server_default="{}"),
            sa.Column("ui_card", sa.JSON(), nullable=True),
            sa.Column("pending_action", sa.JSON(), nullable=True),
            sa.Column("task_succeeded", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("error_code", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        )
        op.create_index("ix_message_metadata_session_id", "message_metadata", ["session_id"])
        op.create_index("ix_message_metadata_request_id", "message_metadata", ["request_id"])
        op.create_index("ix_message_metadata_intent", "message_metadata", ["intent"])
        op.create_index("ix_message_metadata_session_created", "message_metadata", ["session_id", "created_at"])


def downgrade() -> None:
    op.drop_table("message_metadata")
    op.drop_table("message")
    op.drop_table("conversation_session")
