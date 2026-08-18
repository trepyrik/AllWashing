"""Add immutable neutral provider transaction identifier.

Revision ID: 0005
Revises: 0004
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "payment_transactions",
        sa.Column("provider_transaction_id", sa.String(length=160), nullable=True),
    )
    op.create_index(
        "ix_payment_transactions_provider_transaction_id",
        "payment_transactions",
        ["provider_transaction_id"],
        unique=True,
    )
    op.execute(
        """
        CREATE FUNCTION prevent_payment_provider_transaction_rebinding()
        RETURNS trigger AS $$
        BEGIN
            IF OLD.provider_transaction_id IS NOT NULL
               AND OLD.provider_transaction_id IS DISTINCT FROM NEW.provider_transaction_id THEN
                RAISE EXCEPTION 'payment provider transaction binding is immutable';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER payment_provider_transaction_binding_immutable
        BEFORE UPDATE OF provider_transaction_id ON payment_transactions
        FOR EACH ROW EXECUTE FUNCTION prevent_payment_provider_transaction_rebinding()
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS payment_provider_transaction_binding_immutable "
        "ON payment_transactions"
    )
    op.execute("DROP FUNCTION IF EXISTS prevent_payment_provider_transaction_rebinding()")
    op.drop_index(
        "ix_payment_transactions_provider_transaction_id",
        table_name="payment_transactions",
    )
    op.drop_column("payment_transactions", "provider_transaction_id")
