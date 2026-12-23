"""Add booking platform-fee confirmation and payment workflow tracking columns."""

revision = "0007_payment_confirmation_workflow"
down_revision = "0006_integer_platform_fee"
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
