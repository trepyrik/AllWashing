"""Add secure multi-tenant payment-provider account routing.

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    account_mode = postgresql.ENUM(
        "SANDBOX",
        "PRODUCTION",
        name="payment_provider_account_mode",
        create_type=False,
    )
    account_mode.create(op.get_bind(), checkfirst=True)
    account_status = postgresql.ENUM(
        "PENDING",
        "ACTIVE",
        "SUSPENDED",
        "DISABLED",
        name="payment_provider_account_status",
        create_type=False,
    )
    account_status.create(op.get_bind(), checkfirst=True)

    op.create_unique_constraint("uq_car_wash_company_id", "car_washes", ["company_id", "id"])
    op.create_table(
        "payment_provider_accounts",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("car_wash_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("provider_mode", account_mode, nullable=False),
        sa.Column("external_merchant_id", sa.String(length=160), nullable=False),
        sa.Column("credential_reference", sa.String(length=255), nullable=False),
        sa.Column("status", account_status, nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "NOT is_default OR car_wash_id IS NULL",
            name="ck_payment_account_default_company_scope",
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name="fk_payment_provider_accounts_company_id_companies",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "car_wash_id"],
            ["car_washes.company_id", "car_washes.id"],
            name="fk_payment_account_car_wash_company",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_payment_provider_accounts"),
        sa.UniqueConstraint(
            "provider",
            "provider_mode",
            "external_merchant_id",
            name="uq_payment_account_external_merchant",
        ),
    )
    op.create_index(
        "ix_payment_provider_accounts_company_id",
        "payment_provider_accounts",
        ["company_id"],
    )
    op.create_index(
        "ix_payment_provider_accounts_status",
        "payment_provider_accounts",
        ["status"],
    )
    op.create_index(
        "ix_payment_account_routing",
        "payment_provider_accounts",
        ["company_id", "provider", "provider_mode", "status", "car_wash_id"],
    )
    op.create_index(
        "uq_payment_account_active_wash_route",
        "payment_provider_accounts",
        ["car_wash_id", "provider", "provider_mode"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE' AND car_wash_id IS NOT NULL"),
    )
    op.create_index(
        "uq_payment_account_active_company_default",
        "payment_provider_accounts",
        ["company_id", "provider", "provider_mode"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE' AND is_default AND car_wash_id IS NULL"),
    )

    # Sprint 3 used this name for the provider-visible merchant/account string.
    # Preserve those values under an explicit compatibility name before adding
    # the UUID binding to the new configuration record.
    op.alter_column(
        "payment_transactions",
        "provider_account_id",
        new_column_name="provider_merchant_id",
        existing_type=sa.String(length=120),
        existing_nullable=True,
    )
    op.add_column(
        "payment_transactions",
        sa.Column("provider_account_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_payment_transactions_provider_account_id",
        "payment_transactions",
        "payment_provider_accounts",
        ["provider_account_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_payment_transactions_provider_account_id",
        "payment_transactions",
        ["provider_account_id"],
    )
    op.execute(
        """
        CREATE FUNCTION prevent_payment_provider_account_rebinding()
        RETURNS trigger AS $$
        BEGIN
            IF OLD.provider_account_id IS DISTINCT FROM NEW.provider_account_id THEN
                RAISE EXCEPTION 'payment provider account binding is immutable';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER payment_provider_account_binding_immutable
        BEFORE UPDATE OF provider_account_id ON payment_transactions
        FOR EACH ROW EXECUTE FUNCTION prevent_payment_provider_account_rebinding()
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS payment_provider_account_binding_immutable ON payment_transactions"
    )
    op.execute("DROP FUNCTION IF EXISTS prevent_payment_provider_account_rebinding()")
    op.drop_index("ix_payment_transactions_provider_account_id", table_name="payment_transactions")
    op.drop_constraint(
        "fk_payment_transactions_provider_account_id",
        "payment_transactions",
        type_="foreignkey",
    )
    op.drop_column("payment_transactions", "provider_account_id")
    op.alter_column(
        "payment_transactions",
        "provider_merchant_id",
        new_column_name="provider_account_id",
        existing_type=sa.String(length=120),
        existing_nullable=True,
    )

    op.drop_index(
        "uq_payment_account_active_company_default",
        table_name="payment_provider_accounts",
    )
    op.drop_index("uq_payment_account_active_wash_route", table_name="payment_provider_accounts")
    op.drop_index("ix_payment_account_routing", table_name="payment_provider_accounts")
    op.drop_index("ix_payment_provider_accounts_status", table_name="payment_provider_accounts")
    op.drop_index("ix_payment_provider_accounts_company_id", table_name="payment_provider_accounts")
    op.drop_table("payment_provider_accounts")
    op.drop_constraint("uq_car_wash_company_id", "car_washes", type_="unique")

    postgresql.ENUM(name="payment_provider_account_status").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="payment_provider_account_mode").drop(op.get_bind(), checkfirst=True)
