"""Add the secure full-refund domain workflow.

Revision ID: 0009
Revises: 0008
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


refund_status = postgresql.ENUM(
    "REQUESTED",
    "APPROVED",
    "PROVIDER_PENDING",
    "SUCCEEDED",
    "FAILED",
    "UNKNOWN",
    "CANCELLED",
    "MANUAL_REVIEW",
    name="refund_status",
    create_type=False,
)
refund_reason_code = postgresql.ENUM(
    "CUSTOMER_REQUEST",
    "SERVICE_NOT_DELIVERED",
    "SERVICE_QUALITY",
    "DUPLICATE_CHARGE",
    "OPERATOR_CORRECTION",
    "OTHER",
    name="refund_reason_code",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("ALTER TYPE refund_status RENAME TO refund_status_legacy")
    refund_status.create(bind, checkfirst=False)
    refund_reason_code.create(bind, checkfirst=True)
    op.execute(
        """
        ALTER TABLE refunds
        ALTER COLUMN status TYPE refund_status
        USING (
            CASE status::text
                WHEN 'PENDING' THEN 'MANUAL_REVIEW'
                WHEN 'SUCCEEDED' THEN 'SUCCEEDED'
                ELSE 'FAILED'
            END
        )::refund_status
        """
    )
    op.execute("DROP TYPE refund_status_legacy")

    op.alter_column("refunds", "reason", new_column_name="reason_text")
    op.alter_column(
        "refunds",
        "reason_text",
        existing_type=sa.String(length=255),
        nullable=True,
    )
    op.add_column(
        "refunds",
        sa.Column("capture_operation_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "refunds",
        sa.Column("provider_account_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "refunds",
        sa.Column("requested_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column("refunds", sa.Column("currency", sa.String(length=3), nullable=True))
    op.add_column(
        "refunds",
        sa.Column(
            "reason_code",
            refund_reason_code,
            server_default="OTHER",
            nullable=False,
        ),
    )
    op.add_column("refunds", sa.Column("request_hash", sa.String(length=64), nullable=True))
    op.add_column("refunds", sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("refunds", sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(
        """
        UPDATE refunds AS refund
        SET provider_account_id = payment.provider_account_id,
            currency = payment.currency,
            capture_operation_id = (
                SELECT operation.id
                FROM payment_provider_operations AS operation
                WHERE operation.payment_id = refund.payment_id
                  AND operation.operation_type = 'CAPTURE'
                  AND operation.status = 'SUCCEEDED'
                ORDER BY operation.created_at, operation.id
                LIMIT 1
            )
        FROM payment_transactions AS payment
        WHERE payment.id = refund.payment_id
        """
    )
    op.alter_column(
        "refunds",
        "currency",
        existing_type=sa.String(length=3),
        nullable=False,
    )
    op.alter_column("refunds", "reason_code", server_default=None)
    op.create_foreign_key(
        "fk_refunds_capture_operation_id",
        "refunds",
        "payment_provider_operations",
        ["capture_operation_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_refunds_provider_account_id",
        "refunds",
        "payment_provider_accounts",
        ["provider_account_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_refunds_requested_by_user_id",
        "refunds",
        "users",
        ["requested_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint("ck_refund_currency_length", "refunds", "length(currency) = 3")
    op.create_index("ix_refunds_capture_operation_id", "refunds", ["capture_operation_id"])
    op.create_index("ix_refunds_provider_account_id", "refunds", ["provider_account_id"])
    op.create_index("ix_refunds_requested_by_user_id", "refunds", ["requested_by_user_id"])
    op.create_index(
        "uq_refund_active_full_workflow",
        "refunds",
        ["payment_id"],
        unique=True,
        postgresql_where=sa.text(
            "status IN ('REQUESTED', 'APPROVED', 'PROVIDER_PENDING', 'UNKNOWN', 'MANUAL_REVIEW')"
        ),
    )


def downgrade() -> None:
    op.drop_index("uq_refund_active_full_workflow", table_name="refunds")
    op.drop_index("ix_refunds_requested_by_user_id", table_name="refunds")
    op.drop_index("ix_refunds_provider_account_id", table_name="refunds")
    op.drop_index("ix_refunds_capture_operation_id", table_name="refunds")
    op.drop_constraint("ck_refund_currency_length", "refunds", type_="check")
    op.drop_constraint("fk_refunds_requested_by_user_id", "refunds", type_="foreignkey")
    op.drop_constraint("fk_refunds_provider_account_id", "refunds", type_="foreignkey")
    op.drop_constraint("fk_refunds_capture_operation_id", "refunds", type_="foreignkey")

    op.execute("ALTER TYPE refund_status RENAME TO refund_status_workflow")
    legacy_status = postgresql.ENUM(
        "PENDING", "SUCCEEDED", "FAILED", name="refund_status", create_type=False
    )
    legacy_status.create(op.get_bind(), checkfirst=False)
    op.execute(
        """
        ALTER TABLE refunds
        ALTER COLUMN status TYPE refund_status
        USING (
            CASE status::text
                WHEN 'SUCCEEDED' THEN 'SUCCEEDED'
                WHEN 'FAILED' THEN 'FAILED'
                WHEN 'CANCELLED' THEN 'FAILED'
                ELSE 'PENDING'
            END
        )::refund_status
        """
    )
    op.execute("DROP TYPE refund_status_workflow")

    for column in (
        "cancelled_at",
        "approved_at",
        "request_hash",
        "reason_code",
        "currency",
        "requested_by_user_id",
        "provider_account_id",
        "capture_operation_id",
    ):
        op.drop_column("refunds", column)
    refund_reason_code.drop(op.get_bind(), checkfirst=True)
    op.execute("UPDATE refunds SET reason_text = 'Administrative refund' WHERE reason_text IS NULL")
    op.alter_column(
        "refunds",
        "reason_text",
        existing_type=sa.String(length=255),
        nullable=False,
    )
    op.alter_column("refunds", "reason_text", new_column_name="reason")
