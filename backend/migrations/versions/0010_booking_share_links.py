"""Add booking_share_links table for secure read-only booking tracking."""

revision = "0010_booking_share_links"
down_revision = "0009_worker_verification_and_uniqueness"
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
