"""Add durable settlement scheduling and equipment outcomes.

Revision ID: 0007
Revises: 0006
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


equipment_outcome = postgresql.ENUM(
    "EXECUTED",
    "DEFINITIVELY_NOT_EXECUTED",
    "RETRYABLE_NOT_EXECUTED",
    "UNKNOWN_EXECUTION_STATE",
    "ALREADY_EXECUTED",
    name="equipment_execution_outcome",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    equipment_outcome.create(bind, checkfirst=True)
    op.add_column(
        "equipment_commands",
        sa.Column("execution_outcome", equipment_outcome, nullable=True),
    )
    op.add_column(
        "payment_provider_operations",
        sa.Column("parent_provider_transaction_id", sa.String(length=160), nullable=True),
    )
    op.add_column(
        "payment_provider_operations",
        sa.Column("provider_tracking_id", sa.String(length=160), nullable=True),
    )
    op.add_column(
        "payment_provider_operations",
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "payment_provider_operations",
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "payment_provider_operations",
        sa.Column("processing_started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "payment_provider_operations",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "payment_provider_operations",
        sa.Column("unknown_since", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "payment_provider_operations",
        sa.Column("claim_token", sa.String(length=36), nullable=True),
    )
    op.execute(
        """
        UPDATE payment_provider_operations AS operation
        SET parent_provider_transaction_id = payment.provider_transaction_id,
            provider_tracking_id = operation.id::text,
            available_at = CASE
                WHEN operation.status IN ('PENDING', 'PROCESSING', 'UNKNOWN')
                    THEN operation.created_at
                ELSE NULL
            END,
            unknown_since = CASE
                WHEN operation.status = 'UNKNOWN' THEN operation.updated_at
                ELSE NULL
            END,
            lease_expires_at = CASE
                WHEN operation.status = 'PROCESSING' THEN operation.created_at
                ELSE NULL
            END
        FROM payment_transactions AS payment
        WHERE payment.id = operation.payment_id
        """
    )
    op.alter_column(
        "payment_provider_operations",
        "provider_tracking_id",
        existing_type=sa.String(length=160),
        nullable=False,
    )
    op.create_index(
        "uq_payment_provider_operations_provider_tracking_id",
        "payment_provider_operations",
        ["provider_tracking_id"],
        unique=True,
    )
    op.create_index(
        "ix_payment_provider_operations_available_at",
        "payment_provider_operations",
        ["available_at"],
    )
    op.create_index(
        "ix_payment_provider_operations_lease_expires_at",
        "payment_provider_operations",
        ["lease_expires_at"],
    )
    op.create_index(
        "ix_payment_provider_operation_schedule",
        "payment_provider_operations",
        ["status", "available_at", "lease_expires_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_payment_provider_operation_schedule",
        table_name="payment_provider_operations",
    )
    op.drop_index(
        "ix_payment_provider_operations_lease_expires_at",
        table_name="payment_provider_operations",
    )
    op.drop_index(
        "ix_payment_provider_operations_available_at",
        table_name="payment_provider_operations",
    )
    op.drop_index(
        "uq_payment_provider_operations_provider_tracking_id",
        table_name="payment_provider_operations",
    )
    for column in (
        "claim_token",
        "unknown_since",
        "lease_expires_at",
        "processing_started_at",
        "last_attempt_at",
        "available_at",
        "provider_tracking_id",
        "parent_provider_transaction_id",
    ):
        op.drop_column("payment_provider_operations", column)
    op.drop_column("equipment_commands", "execution_outcome")
    equipment_outcome.drop(op.get_bind(), checkfirst=True)
