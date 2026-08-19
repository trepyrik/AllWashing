"""Add durable refund provider execution.

Revision ID: 0010
Revises: 0009
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


operation_type = postgresql.ENUM(
    "CAPTURE",
    "VOID",
    "REFUND",
    name="payment_provider_operation_type",
    create_type=False,
)
operation_status = postgresql.ENUM(
    "PENDING",
    "PROCESSING",
    "SUCCEEDED",
    "FAILED",
    "UNKNOWN",
    "CANCELLED",
    name="payment_provider_operation_status",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    op.drop_index(
        "uq_payment_provider_operation_financial_direction",
        table_name="payment_provider_operations",
    )
    op.execute(
        "ALTER TYPE payment_provider_operation_type "
        "RENAME TO payment_provider_operation_type_legacy"
    )
    operation_type.create(bind, checkfirst=False)
    op.execute(
        """
        ALTER TABLE payment_provider_operations
        ALTER COLUMN operation_type TYPE payment_provider_operation_type
        USING operation_type::text::payment_provider_operation_type
        """
    )
    op.execute("DROP TYPE payment_provider_operation_type_legacy")
    op.create_index(
        "uq_payment_provider_operation_financial_direction",
        "payment_provider_operations",
        ["payment_id"],
        unique=True,
        postgresql_where=sa.text("operation_type IN ('CAPTURE', 'VOID')"),
    )

    op.drop_index(
        "ix_payment_provider_operation_schedule", table_name="payment_provider_operations"
    )
    op.drop_index("ix_payment_provider_operations_status", table_name="payment_provider_operations")
    op.execute(
        "ALTER TYPE payment_provider_operation_status "
        "RENAME TO payment_provider_operation_status_legacy"
    )
    operation_status.create(bind, checkfirst=False)
    op.execute(
        """
        ALTER TABLE payment_provider_operations
        ALTER COLUMN status TYPE payment_provider_operation_status
        USING status::text::payment_provider_operation_status
        """
    )
    op.execute("DROP TYPE payment_provider_operation_status_legacy")
    op.create_index(
        "ix_payment_provider_operations_status",
        "payment_provider_operations",
        ["status"],
    )
    op.create_index(
        "ix_payment_provider_operation_schedule",
        "payment_provider_operations",
        ["status", "available_at", "lease_expires_at"],
    )

    op.add_column(
        "payment_provider_operations",
        sa.Column("refund_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_payment_provider_operations_refund_id",
        "payment_provider_operations",
        "refunds",
        ["refund_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_unique_constraint(
        "uq_payment_provider_operation_refund_id",
        "payment_provider_operations",
        ["refund_id"],
    )


def downgrade() -> None:
    op.execute("DELETE FROM payment_provider_operations WHERE operation_type = 'REFUND'")
    op.drop_constraint(
        "uq_payment_provider_operation_refund_id",
        "payment_provider_operations",
        type_="unique",
    )
    op.drop_constraint(
        "fk_payment_provider_operations_refund_id",
        "payment_provider_operations",
        type_="foreignkey",
    )
    op.drop_column("payment_provider_operations", "refund_id")

    op.drop_index(
        "ix_payment_provider_operation_schedule", table_name="payment_provider_operations"
    )
    op.drop_index("ix_payment_provider_operations_status", table_name="payment_provider_operations")
    op.execute(
        "ALTER TYPE payment_provider_operation_status "
        "RENAME TO payment_provider_operation_status_workflow"
    )
    legacy_status = postgresql.ENUM(
        "PENDING",
        "PROCESSING",
        "SUCCEEDED",
        "FAILED",
        "UNKNOWN",
        name="payment_provider_operation_status",
        create_type=False,
    )
    legacy_status.create(op.get_bind(), checkfirst=False)
    op.execute(
        """
        ALTER TABLE payment_provider_operations
        ALTER COLUMN status TYPE payment_provider_operation_status
        USING (
            CASE status::text
                WHEN 'CANCELLED' THEN 'FAILED'
                ELSE status::text
            END
        )::payment_provider_operation_status
        """
    )
    op.execute("DROP TYPE payment_provider_operation_status_workflow")
    op.create_index(
        "ix_payment_provider_operations_status",
        "payment_provider_operations",
        ["status"],
    )
    op.create_index(
        "ix_payment_provider_operation_schedule",
        "payment_provider_operations",
        ["status", "available_at", "lease_expires_at"],
    )

    op.drop_index(
        "uq_payment_provider_operation_financial_direction",
        table_name="payment_provider_operations",
    )
    op.execute(
        "ALTER TYPE payment_provider_operation_type "
        "RENAME TO payment_provider_operation_type_workflow"
    )
    legacy_type = postgresql.ENUM(
        "CAPTURE",
        "VOID",
        name="payment_provider_operation_type",
        create_type=False,
    )
    legacy_type.create(op.get_bind(), checkfirst=False)
    op.execute(
        """
        ALTER TABLE payment_provider_operations
        ALTER COLUMN operation_type TYPE payment_provider_operation_type
        USING operation_type::text::payment_provider_operation_type
        """
    )
    op.execute("DROP TYPE payment_provider_operation_type_workflow")
    op.create_index(
        "uq_payment_provider_operation_financial_direction",
        "payment_provider_operations",
        ["payment_id"],
        unique=True,
        postgresql_where=sa.text("operation_type IN ('CAPTURE', 'VOID')"),
    )
