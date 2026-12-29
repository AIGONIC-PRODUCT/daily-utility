"""Add booking_id link to conversation_session (non-destructive)."""
from alembic import op
import sqlalchemy as sa


revision = "0014_conversation_booking_link"
down_revision = "0013_user_saved_location"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("conversation_session"):
        return
    cols = {col["name"] for col in inspector.get_columns("conversation_session")}
    idxs = {idx["name"] for idx in inspector.get_indexes("conversation_session")}
    with op.batch_alter_table("conversation_session") as batch_op:
        if "booking_id" not in cols:
            batch_op.add_column(sa.Column("booking_id", sa.String(length=36), nullable=True))
        if "ix_conversation_session_booking_id" not in idxs:
            batch_op.create_index("ix_conversation_session_booking_id", ["booking_id"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("conversation_session"):
        return
    cols = {col["name"] for col in inspector.get_columns("conversation_session")}
    idxs = {idx["name"] for idx in inspector.get_indexes("conversation_session")}
    with op.batch_alter_table("conversation_session") as batch_op:
        if "ix_conversation_session_booking_id" in idxs:
            batch_op.drop_index("ix_conversation_session_booking_id")
        if "booking_id" in cols:
            batch_op.drop_column("booking_id")
