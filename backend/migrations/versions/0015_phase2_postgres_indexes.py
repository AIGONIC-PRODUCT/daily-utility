"""Phase 2: Add composite and lookup indexes for hot Daily Utility queries (additive only)."""
from alembic import op
import sqlalchemy as sa


revision = "0015_phase2_postgres_indexes"
down_revision = "0014_conversation_booking_link"
branch_labels = None
depends_on = None


INDEX_DEFINITIONS: list[tuple[str, str, list[str]]] = [
    ("otp_codes", "ix_otp_codes_lookup", ["mobile", "purpose", "consumed", "created_at"]),
    ("bookings", "ix_bookings_customer_created", ["customer_id", "created_at"]),
    ("bookings", "ix_bookings_worker_status_sched", ["worker_id", "status", "scheduled_at"]),
    ("bookings", "ix_bookings_status_created", ["status", "created_at"]),
    ("bookings", "ix_bookings_scheduled_at", ["scheduled_at"]),
    ("notifications", "ix_notifications_user_read_created", ["user_id", "read_at", "created_at"]),
    ("booking_messages", "ix_booking_messages_booking_created", ["booking_id", "created_at"]),
    ("booking_offers", "ix_booking_offers_worker_status", ["worker_id", "status"]),
    ("reviews", "ix_reviews_worker_id", ["worker_id"]),
    ("worker_profiles", "ix_worker_profiles_match", ["verification_status", "is_available", "category"]),
    ("services", "ix_services_active_category", ["active", "category"]),
    ("worker_leaves", "ix_worker_leaves_worker_dates", ["worker_id", "status", "start_date", "end_date"]),
    ("conversation_session", "ix_conversation_session_user_status_upd", ["user_id", "status", "updated_at"]),
    ("payment_webhook_events", "ix_payment_webhook_events_processed", ["processed_at", "received_at"]),
    ("invoices", "ix_invoices_payment_status_created", ["payment_status", "created_at"]),
]


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for table_name, index_name, columns in INDEX_DEFINITIONS:
        if not inspector.has_table(table_name):
            continue
        existing_cols = {col["name"] for col in inspector.get_columns(table_name)}
        if not all(col in existing_cols for col in columns):
            continue
        existing_indexes = {idx["name"] for idx in inspector.get_indexes(table_name)}
        if index_name not in existing_indexes:
            op.create_index(index_name, table_name, columns, unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for table_name, index_name, _columns in reversed(INDEX_DEFINITIONS):
        if not inspector.has_table(table_name):
            continue
        existing_indexes = {idx["name"] for idx in inspector.get_indexes(table_name)}
        if index_name in existing_indexes:
            op.drop_index(index_name, table_name=table_name)
