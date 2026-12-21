"""Create the initial Daily Utility core schema."""
from alembic import op
import sqlalchemy as sa


revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("users"):
        op.create_table(
            "users",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("name", sa.String(length=160), nullable=False),
            sa.Column("email", sa.String(length=254), nullable=True),
            sa.Column("mobile", sa.String(length=24), nullable=False),
            sa.Column("role", sa.String(length=20), nullable=False),
            sa.Column("password_hash", sa.String(length=255), nullable=True),
            sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_users_email", "users", ["email"], unique=True)
        op.create_index("ix_users_mobile", "users", ["mobile"], unique=True)
        op.create_index("ix_users_role", "users", ["role"])

    if not inspector.has_table("worker_profiles"):
        op.create_table(
            "worker_profiles",
            sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("category", sa.String(length=100), nullable=False),
            sa.Column("skills", sa.Text(), nullable=False, server_default=""),
            sa.Column("experience_years", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("daily_pay", sa.Numeric(10, 2), nullable=False, server_default="0"),
            sa.Column("availability", sa.String(length=120), nullable=False, server_default="Available"),
            sa.Column("location", sa.String(length=240), nullable=False, server_default=""),
            sa.Column("verification_status", sa.String(length=20), nullable=False, server_default="Pending"),
            sa.Column("rejection_reason", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_worker_profiles_category", "worker_profiles", ["category"])
        op.create_index("ix_worker_profiles_verification_status", "worker_profiles", ["verification_status"])

    if not inspector.has_table("worker_documents"):
        op.create_table(
            "worker_documents",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("worker_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("filename", sa.String(length=255), nullable=False),
            sa.Column("storage_path", sa.String(length=500), nullable=False),
            sa.Column("content_type", sa.String(length=120), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_worker_documents_worker_id", "worker_documents", ["worker_id"])

    if not inspector.has_table("otp_codes"):
        op.create_table(
            "otp_codes",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("mobile", sa.String(length=24), nullable=False),
            sa.Column("purpose", sa.String(length=20), nullable=False),
            sa.Column("code_hash", sa.String(length=64), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("consumed", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
        op.create_index("ix_otp_codes_mobile", "otp_codes", ["mobile"])

    if not inspector.has_table("services"):
        op.create_table(
            "services",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("name", sa.String(length=160), nullable=False),
            sa.Column("category", sa.String(length=100), nullable=False),
            sa.Column("worker_category", sa.String(length=100), nullable=False),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("base_price", sa.Numeric(10, 2), nullable=False),
            sa.Column("duration", sa.String(length=80), nullable=False, server_default="1 hour"),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        )
        op.create_index("ix_services_category", "services", ["category"])
        op.create_index("ix_services_worker_category", "services", ["worker_category"])

    if not inspector.has_table("saved_addresses"):
        op.create_table(
            "saved_addresses",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("label", sa.String(length=80), nullable=False, server_default="Home"),
            sa.Column("address", sa.Text(), nullable=False),
            sa.Column("latitude", sa.Numeric(10, 7), nullable=True),
            sa.Column("longitude", sa.Numeric(10, 7), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_saved_addresses_user_id", "saved_addresses", ["user_id"])

    if not inspector.has_table("bookings"):
        op.create_table(
            "bookings",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("code", sa.String(length=32), nullable=False),
            sa.Column("customer_id", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("worker_id", sa.String(length=36), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("service_id", sa.Integer(), sa.ForeignKey("services.id"), nullable=False),
            sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("address", sa.Text(), nullable=False),
            sa.Column("instructions", sa.Text(), nullable=False, server_default=""),
            sa.Column("base_amount", sa.Numeric(10, 2), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_bookings_code", "bookings", ["code"], unique=True)
        op.create_index("ix_bookings_customer_id", "bookings", ["customer_id"])
        op.create_index("ix_bookings_worker_id", "bookings", ["worker_id"])
        op.create_index("ix_bookings_status", "bookings", ["status"])

    if not inspector.has_table("booking_events"):
        op.create_table(
            "booking_events",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("booking_id", sa.String(length=36), sa.ForeignKey("bookings.id", ondelete="CASCADE"), nullable=False),
            sa.Column("actor_id", sa.String(length=36), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("event_type", sa.String(length=50), nullable=False),
            sa.Column("from_status", sa.String(length=24), nullable=True),
            sa.Column("to_status", sa.String(length=24), nullable=True),
            sa.Column("note", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_booking_events_booking_id", "booking_events", ["booking_id"])

    if not inspector.has_table("booking_locations"):
        op.create_table(
            "booking_locations",
            sa.Column("booking_id", sa.String(length=36), sa.ForeignKey("bookings.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("worker_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("latitude", sa.Numeric(10, 7), nullable=False),
            sa.Column("longitude", sa.Numeric(10, 7), nullable=False),
            sa.Column("accuracy_m", sa.Numeric(8, 2), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )

    if not inspector.has_table("charge_requests"):
        op.create_table(
            "charge_requests",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("booking_id", sa.String(length=36), sa.ForeignKey("bookings.id", ondelete="CASCADE"), nullable=False),
            sa.Column("worker_id", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("items", sa.JSON(), nullable=False),
            sa.Column("labour_amount", sa.Numeric(10, 2), nullable=False, server_default="0"),
            sa.Column("requested_amount", sa.Numeric(10, 2), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
            sa.Column("decision_note", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_charge_requests_booking_id", "charge_requests", ["booking_id"])
        op.create_index("ix_charge_requests_status", "charge_requests", ["status"])

    if not inspector.has_table("invoices"):
        op.create_table(
            "invoices",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("invoice_number", sa.String(length=64), nullable=False, unique=True),
            sa.Column("booking_id", sa.String(length=36), sa.ForeignKey("bookings.id", ondelete="CASCADE"), nullable=False, unique=True),
            sa.Column("base_amount", sa.Numeric(10, 2), nullable=False),
            sa.Column("approved_addons", sa.JSON(), nullable=False),
            sa.Column("total_amount", sa.Numeric(10, 2), nullable=False),
            sa.Column("payment_status", sa.String(length=20), nullable=False, server_default="unpaid"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )

    if not inspector.has_table("notifications"):
        op.create_table(
            "notifications",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("title", sa.String(length=180), nullable=False),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("kind", sa.String(length=40), nullable=False, server_default="general"),
            sa.Column("booking_id", sa.String(length=36), sa.ForeignKey("bookings.id", ondelete="CASCADE"), nullable=True),
            sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_notifications_user_id", "notifications", ["user_id"])

    if not inspector.has_table("reviews"):
        op.create_table(
            "reviews",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("booking_id", sa.String(length=36), sa.ForeignKey("bookings.id", ondelete="CASCADE"), nullable=False, unique=True),
            sa.Column("customer_id", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("worker_id", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("rating", sa.Integer(), nullable=False),
            sa.Column("comment", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )


def downgrade() -> None:
    for table_name in (
        "reviews",
        "notifications",
        "invoices",
        "charge_requests",
        "booking_locations",
        "booking_events",
        "bookings",
        "saved_addresses",
        "services",
        "otp_codes",
        "worker_documents",
        "worker_profiles",
        "users",
    ):
        op.drop_table(table_name)
