"""Add secure wash-session card top-ups.

Revision ID: 0011
Revises: 0010
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    payment_purpose = postgresql.ENUM(
        "WASH_START", "SESSION_TOP_UP", name="payment_purpose", create_type=False
    )
    top_up_status = postgresql.ENUM(
        "CREATED",
        "PAYMENT_PENDING",
        "CUSTOMER_ACTION_REQUIRED",
        "AUTHORIZED",
        "CREDIT_PENDING",
        "CREDIT_APPLIED",
        "CAPTURE_PENDING",
        "SETTLED",
        "CANCEL_PENDING",
        "CANCELLED",
        "MANUAL_REVIEW",
        "FAILED",
        name="wash_session_top_up_status",
        create_type=False,
    )
    payment_purpose.create(bind, checkfirst=True)
    top_up_status.create(bind, checkfirst=True)
    op.add_column(
        "wash_stations",
        sa.Column("supports_add_credit", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.alter_column(
        "payment_transactions",
        "reservation_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )
    op.add_column(
        "payment_transactions",
        sa.Column("wash_session_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "payment_transactions",
        sa.Column("purpose", payment_purpose, server_default="WASH_START", nullable=False),
    )
    op.create_foreign_key(
        "fk_payment_transactions_wash_session_id",
        "payment_transactions",
        "wash_sessions",
        ["wash_session_id"],
        ["id"],
        ondelete="RESTRICT",
        use_alter=True,
    )
    op.create_index(
        "ix_payment_transactions_wash_session_id", "payment_transactions", ["wash_session_id"]
    )
    op.create_index("ix_payment_transactions_purpose", "payment_transactions", ["purpose"])
    op.create_table(
        "wash_session_top_ups",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("wash_session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("payment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("station_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("status", top_up_status, nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("equipment_command_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("authorized_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("credit_applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["wash_session_id"], ["wash_sessions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["payment_id"], ["payment_transactions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["station_id"], ["wash_stations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["equipment_command_id"], ["equipment_commands.id"], ondelete="RESTRICT", use_alter=True
        ),
        sa.UniqueConstraint("payment_id", name="uq_wash_session_top_up_payment"),
        sa.UniqueConstraint(
            "wash_session_id", "idempotency_key", name="uq_top_up_session_idempotency"
        ),
        sa.UniqueConstraint("equipment_command_id", name="uq_top_up_equipment_command"),
        sa.CheckConstraint("amount_minor > 0", name="ck_top_up_amount_positive"),
        sa.CheckConstraint("length(currency) = 3", name="ck_top_up_currency_length"),
    )
    for column in ("wash_session_id", "payment_id", "user_id", "station_id", "status"):
        op.create_index(f"ix_wash_session_top_ups_{column}", "wash_session_top_ups", [column])
    op.create_index(
        "uq_wash_session_one_active_top_up",
        "wash_session_top_ups",
        ["wash_session_id"],
        unique=True,
        postgresql_where=sa.text(
            "status IN ('CREATED', 'PAYMENT_PENDING', 'CUSTOMER_ACTION_REQUIRED', "
            "'AUTHORIZED', 'CREDIT_PENDING', 'CREDIT_APPLIED', 'CAPTURE_PENDING', "
            "'CANCEL_PENDING', 'MANUAL_REVIEW')"
        ),
    )


def downgrade() -> None:
    op.drop_table("wash_session_top_ups")
    op.drop_index("ix_payment_transactions_purpose", table_name="payment_transactions")
    op.drop_index("ix_payment_transactions_wash_session_id", table_name="payment_transactions")
    op.drop_constraint(
        "fk_payment_transactions_wash_session_id", "payment_transactions", type_="foreignkey"
    )
    op.drop_column("payment_transactions", "purpose")
    op.drop_column("payment_transactions", "wash_session_id")
    op.alter_column(
        "payment_transactions",
        "reservation_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )
    op.drop_column("wash_stations", "supports_add_credit")
    postgresql.ENUM(name="wash_session_top_up_status").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="payment_purpose").drop(op.get_bind(), checkfirst=True)
