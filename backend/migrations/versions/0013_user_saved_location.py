"""Add persistent saved location columns to users (non-destructive)."""
from alembic import op
import sqlalchemy as sa


revision = "0013_user_saved_location"
down_revision = "0012_conversation_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("users"):
        return
    existing = {col["name"] for col in inspector.get_columns("users")}
    new_cols = (
        ("location_latitude", sa.Numeric(10, 7)),
        ("location_longitude", sa.Numeric(10, 7)),
        ("location_address", sa.Text()),
        ("location_updated_at", sa.DateTime(timezone=True)),
    )
    with op.batch_alter_table("users") as batch_op:
        for name, col_type in new_cols:
            if name not in existing:
                batch_op.add_column(sa.Column(name, col_type, nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("users"):
        return
    existing = {col["name"] for col in inspector.get_columns("users")}
    with op.batch_alter_table("users") as batch_op:
        for name in ("location_updated_at", "location_address", "location_longitude", "location_latitude"):
            if name in existing:
                batch_op.drop_column(name)
