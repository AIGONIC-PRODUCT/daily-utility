"""Add worker verification fields and case-insensitive email uniqueness."""

revision = "0009_worker_verification_and_uniqueness"
down_revision = "0008_booking_message_read_at"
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
