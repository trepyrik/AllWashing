"""Add durable provider-neutral payment operations.

Revision ID: 0006
Revises: 0005
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


operation_type = postgresql.ENUM(
    "CAPTURE",
    "VOID",
    name="payment_provider_operation_type",
    create_type=False,
)
operation_status = postgresql.ENUM(
    "PENDING",
    "PROCESSING",
    "SUCCEEDED",
    "FAILED",
    "UNKNOWN",
    name="payment_provider_operation_status",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    operation_type.create(bind, checkfirst=True)
    operation_status.create(bind, checkfirst=True)
    op.create_table(
        "payment_provider_operations",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("payment_id", sa.UUID(), nullable=False),
        sa.Column("provider_account_id", sa.UUID(), nullable=False),
        sa.Column("operation_type", operation_type, nullable=False),
        sa.Column("request_id", sa.String(length=36), nullable=False),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("status", operation_status, nullable=False),
        sa.Column("provider_operation_id", sa.String(length=160), nullable=True),
        sa.Column("provider_status", sa.String(length=40), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("last_error_code", sa.String(length=80), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "amount_minor > 0",
            name="ck_payment_provider_operation_amount_positive",
        ),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payment_transactions.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["provider_account_id"],
            ["payment_provider_accounts.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "payment_id",
            "operation_type",
            name="uq_payment_provider_operation_payment_type",
        ),
        sa.UniqueConstraint(
            "request_id",
            name="uq_payment_provider_operation_request_id",
        ),
        sa.UniqueConstraint("provider_operation_id"),
    )
    op.create_index(
        "ix_payment_provider_operations_payment_id",
        "payment_provider_operations",
        ["payment_id"],
    )
    op.create_index(
        "ix_payment_provider_operations_provider_account_id",
        "payment_provider_operations",
        ["provider_account_id"],
    )
    op.create_index(
        "ix_payment_provider_operations_status",
        "payment_provider_operations",
        ["status"],
    )
    op.create_index(
        "uq_payment_provider_operation_financial_direction",
        "payment_provider_operations",
        ["payment_id"],
        unique=True,
        postgresql_where=sa.text("operation_type IN ('CAPTURE', 'VOID')"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_payment_provider_operation_financial_direction",
        table_name="payment_provider_operations",
    )
    op.drop_index(
        "ix_payment_provider_operations_status",
        table_name="payment_provider_operations",
    )
    op.drop_index(
        "ix_payment_provider_operations_provider_account_id",
        table_name="payment_provider_operations",
    )
    op.drop_index(
        "ix_payment_provider_operations_payment_id",
        table_name="payment_provider_operations",
    )
    op.drop_table("payment_provider_operations")
    bind = op.get_bind()
    operation_status.drop(bind, checkfirst=True)
    operation_type.drop(bind, checkfirst=True)
