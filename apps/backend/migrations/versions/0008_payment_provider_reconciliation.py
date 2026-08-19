"""Add durable provider settlement reconciliation.

Revision ID: 0008
Revises: 0007
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


reconciliation_status = postgresql.ENUM(
    "NOT_REQUIRED",
    "PENDING",
    "PROCESSING",
    "RESOLVED",
    "EXHAUSTED",
    name="payment_reconciliation_status",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    reconciliation_status.create(bind, checkfirst=True)
    op.add_column(
        "payment_provider_operations",
        sa.Column(
            "reconciliation_status",
            reconciliation_status,
            server_default="NOT_REQUIRED",
            nullable=False,
        ),
    )
    op.add_column(
        "payment_provider_operations",
        sa.Column("reconciliation_attempt_count", sa.Integer(), server_default="0", nullable=False),
    )
    for column in (
        "next_reconciliation_at",
        "reconciliation_started_at",
        "reconciliation_lease_expires_at",
        "last_reconciled_at",
    ):
        op.add_column(
            "payment_provider_operations",
            sa.Column(column, sa.DateTime(timezone=True), nullable=True),
        )
    op.add_column(
        "payment_provider_operations",
        sa.Column("reconciliation_error_code", sa.String(length=80), nullable=True),
    )
    op.add_column(
        "payment_provider_operations",
        sa.Column("reconciliation_claim_token", sa.String(length=36), nullable=True),
    )
    op.execute(
        """
        UPDATE payment_provider_operations
        SET reconciliation_status = CASE
                WHEN status = 'UNKNOWN' THEN 'PENDING'::payment_reconciliation_status
                ELSE 'RESOLVED'::payment_reconciliation_status
            END,
            next_reconciliation_at = CASE
                WHEN status = 'UNKNOWN' THEN COALESCE(unknown_since, updated_at, created_at)
                ELSE NULL
            END
        """
    )
    op.create_index(
        "ix_payment_provider_operations_reconciliation_status",
        "payment_provider_operations",
        ["reconciliation_status"],
    )
    op.create_index(
        "ix_payment_provider_operations_next_reconciliation_at",
        "payment_provider_operations",
        ["next_reconciliation_at"],
    )
    op.create_index(
        "ix_payment_provider_operations_reconciliation_lease_expires_at",
        "payment_provider_operations",
        ["reconciliation_lease_expires_at"],
    )
    op.create_index(
        "ix_payment_provider_operation_reconciliation_schedule",
        "payment_provider_operations",
        [
            "reconciliation_status",
            "next_reconciliation_at",
            "reconciliation_lease_expires_at",
        ],
    )


def downgrade() -> None:
    for index in (
        "ix_payment_provider_operation_reconciliation_schedule",
        "ix_payment_provider_operations_reconciliation_lease_expires_at",
        "ix_payment_provider_operations_next_reconciliation_at",
        "ix_payment_provider_operations_reconciliation_status",
    ):
        op.drop_index(index, table_name="payment_provider_operations")
    for column in (
        "reconciliation_claim_token",
        "reconciliation_error_code",
        "last_reconciled_at",
        "reconciliation_lease_expires_at",
        "reconciliation_started_at",
        "next_reconciliation_at",
        "reconciliation_attempt_count",
        "reconciliation_status",
    ):
        op.drop_column("payment_provider_operations", column)
    reconciliation_status.drop(op.get_bind(), checkfirst=True)
