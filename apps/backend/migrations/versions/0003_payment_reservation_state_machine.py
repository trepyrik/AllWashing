"""Add Sprint 3 reservation and payment execution foundation.

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    reservation_status = postgresql.ENUM(
        "ACTIVE",
        "CONSUMED",
        "EXPIRED",
        "CANCELLED",
        name="reservation_status",
        create_type=False,
    )
    reservation_status.create(op.get_bind(), checkfirst=True)
    payment_status = postgresql.ENUM(
        "CREATED",
        "CHECKOUT_PENDING",
        "CUSTOMER_ACTION_REQUIRED",
        "AUTHORIZATION_PENDING",
        "AUTHORIZED",
        "EQUIPMENT_START_PENDING",
        "EQUIPMENT_STARTED",
        "CAPTURE_PENDING",
        "PAID",
        "CANCEL_PENDING",
        "CANCELLED",
        "REFUND_PENDING",
        "PARTIALLY_REFUNDED",
        "REFUNDED",
        "FAILED",
        "MANUAL_REVIEW",
        name="payment_status",
        create_type=False,
    )
    refund_status = postgresql.ENUM(
        "PENDING", "SUCCEEDED", "FAILED", name="refund_status", create_type=False
    )
    payment_status.create(op.get_bind(), checkfirst=True)
    refund_status.create(op.get_bind(), checkfirst=True)
    event_status = postgresql.ENUM(
        "RECEIVED",
        "PROCESSED",
        "REJECTED",
        name="payment_event_processing_status",
        create_type=False,
    )
    event_status.create(op.get_bind(), checkfirst=True)
    session_status = postgresql.ENUM(
        "CREATED",
        "START_PENDING",
        "STARTED",
        "ACTIVE",
        "PAUSED",
        "STOPPING",
        "COMPLETED",
        "START_FAILED",
        "CANCELLED",
        "RECONCILIATION_REQUIRED",
        name="wash_session_status",
        create_type=False,
    )
    command_status = postgresql.ENUM(
        "PENDING",
        "DISPATCHED",
        "ACKNOWLEDGED",
        "EXECUTED",
        "FAILED",
        "EXPIRED",
        "CANCELLED",
        name="equipment_command_status",
        create_type=False,
    )
    command_type = postgresql.ENUM(
        "START_SESSION",
        "ADD_CREDIT",
        "STOP_SESSION",
        name="equipment_command_type",
        create_type=False,
    )
    session_status.create(op.get_bind(), checkfirst=True)
    command_status.create(op.get_bind(), checkfirst=True)
    command_type.create(op.get_bind(), checkfirst=True)
    op.add_column(
        "users", sa.Column("bonus_balance_minor", sa.Integer(), nullable=False, server_default="0")
    )
    op.create_check_constraint("ck_users_bonus_nonnegative", "users", "bonus_balance_minor >= 0")
    op.create_table(
        "station_reservations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("station_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tariff_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", reservation_status, nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["station_id"], ["wash_stations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tariff_version_id"], ["tariff_versions.id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_station_reservations_station_id", "station_reservations", ["station_id"])
    op.create_index("ix_station_reservations_user_id", "station_reservations", ["user_id"])
    op.create_index("ix_station_reservations_expires_at", "station_reservations", ["expires_at"])
    op.create_index(
        "ix_station_reservations_station_status", "station_reservations", ["station_id", "status"]
    )
    op.create_index(
        "ix_station_reservations_user_status", "station_reservations", ["user_id", "status"]
    )
    op.create_index(
        "uq_station_one_active_reservation",
        "station_reservations",
        ["station_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )
    op.create_table(
        "audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("event_type", sa.String(80), nullable=False),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("entity_type", sa.String(80), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("data", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_audit_logs_event_type", "audit_logs", ["event_type"])
    op.create_index("ix_audit_logs_entity_id", "audit_logs", ["entity_id"])
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])
    op.create_table(
        "payment_transactions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("car_wash_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("station_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reservation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tariff_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("provider_account_id", sa.String(120), nullable=True),
        sa.Column("provider_payment_id", sa.String(160), nullable=True),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.Column("bonus_amount_minor", sa.Integer(), nullable=False),
        sa.Column("card_amount_minor", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("status", payment_status, nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("payment_method", sa.String(40), nullable=False),
        sa.Column("save_card", sa.Boolean(), nullable=False),
        sa.Column("checkout_url", sa.String(500), nullable=True),
        sa.Column("checkout_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failure_code", sa.String(80), nullable=True),
        sa.Column("failure_message", sa.String(255), nullable=True),
        sa.Column("authorized_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["car_wash_id"], ["car_washes.id"]),
        sa.ForeignKeyConstraint(["station_id"], ["wash_stations.id"]),
        sa.ForeignKeyConstraint(["reservation_id"], ["station_reservations.id"]),
        sa.ForeignKeyConstraint(["tariff_version_id"], ["tariff_versions.id"]),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_payment_user_idempotency"),
        sa.UniqueConstraint("reservation_id", name="uq_payment_reservation"),
        sa.CheckConstraint("amount_minor >= 0", name="ck_payment_amount_nonnegative"),
        sa.CheckConstraint("bonus_amount_minor >= 0", name="ck_payment_bonus_nonnegative"),
        sa.CheckConstraint("card_amount_minor >= 0", name="ck_payment_card_nonnegative"),
        sa.CheckConstraint(
            "amount_minor = bonus_amount_minor + card_amount_minor",
            name="ck_payment_amount_components",
        ),
    )
    for column in ("user_id", "company_id", "car_wash_id", "station_id", "status"):
        op.create_index(f"ix_payment_transactions_{column}", "payment_transactions", [column])
    op.create_index(
        "ix_payment_transactions_provider_payment_id",
        "payment_transactions",
        ["provider_payment_id"],
        unique=True,
    )
    op.create_table(
        "refunds",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("payment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(255), nullable=False),
        sa.Column("status", refund_status, nullable=False),
        sa.Column("provider_refund_id", sa.String(160), nullable=True),
        sa.Column("idempotency_key", sa.String(128), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["payment_id"], ["payment_transactions.id"]),
        sa.CheckConstraint("amount_minor > 0", name="ck_refund_amount_positive"),
    )
    op.create_index("ix_refunds_payment_id", "refunds", ["payment_id"])
    op.create_table(
        "payment_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("payment_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("provider_event_id", sa.String(160), nullable=False),
        sa.Column("provider_payment_id", sa.String(160), nullable=False),
        sa.Column("event_type", sa.String(80), nullable=False),
        sa.Column("signature_valid", sa.Boolean(), nullable=False),
        sa.Column("raw_payload", postgresql.JSONB(), nullable=False),
        sa.Column("processing_status", event_status, nullable=False),
        sa.Column("processing_error", sa.String(500), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["payment_id"], ["payment_transactions.id"]),
        sa.UniqueConstraint(
            "provider", "provider_event_id", name="uq_payment_event_provider_event"
        ),
    )
    op.create_index("ix_payment_events_payment_id", "payment_events", ["payment_id"])
    op.create_index(
        "ix_payment_events_provider_payment_id", "payment_events", ["provider_payment_id"]
    )
    op.create_index("ix_payment_events_processing_status", "payment_events", ["processing_status"])
    op.create_table(
        "wash_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("payment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("station_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tariff_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", session_status, nullable=False),
        sa.Column("initial_credit_minor", sa.Integer(), nullable=False),
        sa.Column("top_up_credit_minor", sa.Integer(), nullable=False),
        sa.Column("consumed_amount_minor", sa.Integer(), nullable=False),
        sa.Column("remaining_credit_minor", sa.Integer(), nullable=False),
        sa.Column("active_program_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["payment_id"], ["payment_transactions.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["station_id"], ["wash_stations.id"]),
        sa.ForeignKeyConstraint(["tariff_version_id"], ["tariff_versions.id"]),
        sa.ForeignKeyConstraint(["active_program_id"], ["wash_programs.id"]),
        sa.UniqueConstraint("payment_id", name="uq_wash_session_payment"),
        sa.CheckConstraint("initial_credit_minor >= 0", name="ck_session_initial_nonnegative"),
        sa.CheckConstraint("top_up_credit_minor >= 0", name="ck_session_topup_nonnegative"),
        sa.CheckConstraint("consumed_amount_minor >= 0", name="ck_session_consumed_nonnegative"),
        sa.CheckConstraint("remaining_credit_minor >= 0", name="ck_session_remaining_nonnegative"),
        sa.CheckConstraint(
            "initial_credit_minor + top_up_credit_minor - consumed_amount_minor "
            "= remaining_credit_minor",
            name="ck_session_credit_invariant",
        ),
    )
    op.create_index("ix_wash_sessions_user_id", "wash_sessions", ["user_id"])
    op.create_index("ix_wash_sessions_station_id", "wash_sessions", ["station_id"])
    op.create_index("ix_wash_sessions_status", "wash_sessions", ["status"])
    op.create_index("ix_wash_sessions_station_status", "wash_sessions", ["station_id", "status"])
    op.create_table(
        "equipment_commands",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("wash_session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("station_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("gateway_id", sa.String(120), nullable=True),
        sa.Column("command_type", command_type, nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("idempotency_key", sa.String(160), nullable=False, unique=True),
        sa.Column("status", command_status, nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.String(500), nullable=True),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["wash_session_id"], ["wash_sessions.id"]),
        sa.ForeignKeyConstraint(["station_id"], ["wash_stations.id"]),
    )
    op.create_index(
        "ix_equipment_commands_wash_session_id", "equipment_commands", ["wash_session_id"]
    )
    op.create_index("ix_equipment_commands_station_id", "equipment_commands", ["station_id"])
    op.create_index(
        "ix_equipment_commands_idempotency_key",
        "equipment_commands",
        ["idempotency_key"],
        unique=True,
    )
    op.create_index("ix_equipment_commands_status", "equipment_commands", ["status"])
    op.create_index("ix_equipment_commands_available_at", "equipment_commands", ["available_at"])
    op.create_index("ix_equipment_pending", "equipment_commands", ["status", "available_at"])


def downgrade() -> None:
    op.drop_table("equipment_commands")
    op.drop_table("wash_sessions")
    op.drop_table("payment_events")
    op.drop_table("refunds")
    op.drop_table("payment_transactions")
    op.drop_table("audit_logs")
    op.drop_table("station_reservations")
    op.drop_constraint("ck_users_bonus_nonnegative", "users", type_="check")
    op.drop_column("users", "bonus_balance_minor")
    postgresql.ENUM(name="refund_status").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="payment_event_processing_status").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="equipment_command_type").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="equipment_command_status").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="wash_session_status").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="payment_status").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="reservation_status").drop(op.get_bind(), checkfirst=True)
