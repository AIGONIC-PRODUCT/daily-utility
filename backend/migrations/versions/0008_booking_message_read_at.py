"""Add read_at column to booking_messages for unread count tracking."""

revision = "0008_booking_message_read_at"
down_revision = "0007_payment_confirmation_workflow"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from alembic import op
    from app.db.session import Base, migrate_existing_schema

    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)
    migrate_existing_schema(bind)


def downgrade() -> None:
    pass
