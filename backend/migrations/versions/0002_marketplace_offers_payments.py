"""Add marketplace offers, worker availability/locations, audit logs, and payment tables."""
from alembic import op
import sqlalchemy as sa


revision = "0002_marketplace_offers_payments"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def _column_names(inspector: sa.Inspector, table_name: str) -> set[str]:
    if not inspector.has_table(table_name):
        return set()
    return {col["name"] for col in inspector.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if inspector.has_table("worker_profiles") and "is_available" not in _column_names(inspector, "worker_profiles"):
        with op.batch_alter_table("worker_profiles") as batch_op:
            batch_op.add_column(sa.Column("is_available", sa.Boolean(), nullable=False, server_default=sa.false()))

    if inspector.has_table("services") and "is_free" not in _column_names(inspector, "services"):
        with op.batch_alter_table("services") as batch_op:
            batch_op.add_column(sa.Column("is_free", sa.Boolean(), nullable=False, server_default=sa.false()))

    booking_cols = _column_names(inspector, "bookings")
    if booking_cols:
        with op.batch_alter_table("bookings") as batch_op:
            if "booking_type" not in booking_cols:
                batch_op.add_column(
                    sa.Column("booking_type", sa.String(length=16), nullable=False, server_default="scheduled")
                )
            if "service_latitude" not in booking_cols:
                batch_op.add_column(sa.Column("service_latitude", sa.Numeric(10, 7), nullable=True))
            if "service_longitude" not in booking_cols:
                batch_op.add_column(sa.Column("service_longitude", sa.Numeric(10, 7), nullable=True))

    if inspector.has_table("invoices") and "payment_method" not in _column_names(inspector, "invoices"):
        with op.batch_alter_table("invoices") as batch_op:
            batch_op.add_column(sa.Column("payment_method", sa.String(length=20), nullable=True))

    if not inspector.has_table("admin_audit_logs"):
        op.create_table(
            "admin_audit_logs",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("admin_id", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("target_user_id", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("action", sa.String(length=40), nullable=False),
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_admin_audit_logs_admin_id", "admin_audit_logs", ["admin_id"])
        op.create_index("ix_admin_audit_logs_target_user_id", "admin_audit_logs", ["target_user_id"])

    if not inspector.has_table("worker_service_categories"):
        op.create_table(
            "worker_service_categories",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("worker_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("category", sa.String(length=100), nullable=False),
            sa.UniqueConstraint("worker_id", "category", name="uq_worker_service_category"),
        )
        op.create_index("ix_worker_service_categories_worker_id", "worker_service_categories", ["worker_id"])

    if not inspector.has_table("worker_profile_locations"):
        op.create_table(
            "worker_profile_locations",
            sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("latitude", sa.Numeric(10, 7), nullable=False),
            sa.Column("longitude", sa.Numeric(10, 7), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )

    if not inspector.has_table("booking_offers"):
        op.create_table(
            "booking_offers",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("booking_id", sa.String(length=36), sa.ForeignKey("bookings.id", ondelete="CASCADE"), nullable=False),
            sa.Column("worker_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("booking_id", "worker_id", name="uq_booking_offer_worker"),
        )
        op.create_index("ix_booking_offers_booking_id", "booking_offers", ["booking_id"])
        op.create_index("ix_booking_offers_worker_id", "booking_offers", ["worker_id"])
        op.create_index("ix_booking_offers_status", "booking_offers", ["status"])

    if not inspector.has_table("payment_orders"):
        op.create_table(
            "payment_orders",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("booking_id", sa.String(length=36), sa.ForeignKey("bookings.id", ondelete="CASCADE"), nullable=False, unique=True),
            sa.Column("provider_order_id", sa.String(length=80), nullable=False, unique=True),
            sa.Column("provider_payment_id", sa.String(length=80), nullable=True, unique=True),
            sa.Column("amount_paise", sa.Integer(), nullable=False),
            sa.Column("currency", sa.String(length=3), nullable=False, server_default="INR"),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="created"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_payment_orders_status", "payment_orders", ["status"])

    if not inspector.has_table("payment_webhook_events"):
        op.create_table(
            "payment_webhook_events",
            sa.Column("provider_event_id", sa.String(length=128), primary_key=True),
            sa.Column("event_type", sa.String(length=80), nullable=False),
            sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        )

    if not inspector.has_table("payment_refunds"):
        op.create_table(
            "payment_refunds",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("payment_order_id", sa.String(length=36), sa.ForeignKey("payment_orders.id", ondelete="CASCADE"), nullable=False),
            sa.Column("initiated_by", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("provider_refund_id", sa.String(length=80), nullable=True, unique=True),
            sa.Column("idempotency_key", sa.String(length=80), nullable=False, unique=True),
            sa.Column("receipt", sa.String(length=40), nullable=False, unique=True),
            sa.Column("request_amount_paise", sa.Integer(), nullable=True),
            sa.Column("amount_paise", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_payment_refunds_payment_order_id", "payment_refunds", ["payment_order_id"])
        op.create_index("ix_payment_refunds_status", "payment_refunds", ["status"])


def downgrade() -> None:
    for table_name in (
        "payment_refunds",
        "payment_webhook_events",
        "payment_orders",
        "booking_offers",
        "worker_profile_locations",
        "worker_service_categories",
        "admin_audit_logs",
    ):
        op.drop_table(table_name)

    with op.batch_alter_table("invoices") as batch_op:
        batch_op.drop_column("payment_method")
    with op.batch_alter_table("bookings") as batch_op:
        batch_op.drop_column("service_longitude")
        batch_op.drop_column("service_latitude")
        batch_op.drop_column("booking_type")
    with op.batch_alter_table("services") as batch_op:
        batch_op.drop_column("is_free")
    with op.batch_alter_table("worker_profiles") as batch_op:
        batch_op.drop_column("is_available")
