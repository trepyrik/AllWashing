"""Add configurable subscription entitlements and purchase linkage.

Revision ID: 0012
Revises: 0011
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    plan_code = postgresql.ENUM(
        "FREE", "PLUS", "MAX", name="subscription_plan_code", create_type=False
    )
    subscription_status = postgresql.ENUM(
        "ACTIVE", "EXPIRED", "SUPERSEDED", name="user_subscription_status", create_type=False
    )
    order_status = postgresql.ENUM(
        "PAYMENT_PENDING",
        "ACTIVE",
        "FAILED",
        "MANUAL_REVIEW",
        name="subscription_order_status",
        create_type=False,
    )
    plan_code.create(bind, checkfirst=True)
    subscription_status.create(bind, checkfirst=True)
    order_status.create(bind, checkfirst=True)
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE payment_purpose ADD VALUE IF NOT EXISTS 'SUBSCRIPTION_PURCHASE'")

    op.create_table(
        "subscription_plans",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("code", plan_code, nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("description", sa.String(255), nullable=False, server_default=""),
        sa.Column("price_minor", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(3), nullable=False, server_default="BYN"),
        sa.Column("duration_days", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("includes_all_washes", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("provider_account_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["provider_account_id"], ["payment_provider_accounts.id"], ondelete="RESTRICT"
        ),
        sa.UniqueConstraint("code", name="uq_subscription_plans_code"),
        sa.CheckConstraint("price_minor >= 0", name="ck_subscription_plan_price_nonnegative"),
        sa.CheckConstraint("duration_days > 0", name="ck_subscription_plan_duration_positive"),
        sa.CheckConstraint("length(currency) = 3", name="ck_subscription_plan_currency_length"),
    )
    op.create_index("ix_subscription_plans_code", "subscription_plans", ["code"])
    op.create_index("ix_subscription_plans_is_active", "subscription_plans", ["is_active"])
    op.create_table(
        "subscription_plan_car_washes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("car_wash_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.ForeignKeyConstraint(["plan_id"], ["subscription_plans.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["car_wash_id"], ["car_washes.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("plan_id", "car_wash_id", name="uq_subscription_plan_car_wash"),
    )
    op.create_index(
        "ix_subscription_plan_car_washes_plan_id", "subscription_plan_car_washes", ["plan_id"]
    )
    op.create_index(
        "ix_subscription_plan_car_washes_car_wash_id",
        "subscription_plan_car_washes",
        ["car_wash_id"],
    )
    op.create_table(
        "subscription_orders",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", order_status, nullable=False),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("duration_days", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["plan_id"], ["subscription_plans.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_subscription_order_idempotency"),
        sa.CheckConstraint("amount_minor > 0", name="ck_subscription_order_amount_positive"),
        sa.CheckConstraint("duration_days > 0", name="ck_subscription_order_duration_positive"),
    )
    for column in ("user_id", "plan_id", "status"):
        op.create_index(f"ix_subscription_orders_{column}", "subscription_orders", [column])

    op.alter_column(
        "payment_transactions",
        "car_wash_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )
    op.alter_column(
        "payment_transactions",
        "station_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )
    op.alter_column(
        "payment_transactions",
        "tariff_version_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )
    op.add_column(
        "payment_transactions",
        sa.Column("subscription_order_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_payment_transactions_subscription_order_id",
        "payment_transactions",
        "subscription_orders",
        ["subscription_order_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_payment_transactions_subscription_order_id",
        "payment_transactions",
        ["subscription_order_id"],
        unique=True,
    )
    op.create_table(
        "user_subscriptions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("payment_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", subscription_status, nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["plan_id"], ["subscription_plans.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["payment_id"], ["payment_transactions.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("payment_id", name="uq_user_subscription_payment"),
    )
    for column in ("user_id", "plan_id", "status", "expires_at"):
        op.create_index(f"ix_user_subscriptions_{column}", "user_subscriptions", [column])

    op.execute(
        """
        INSERT INTO subscription_plans
          (id, code, name, description, price_minor, currency, duration_days,
           is_active, includes_all_washes, sort_order, created_at, updated_at)
        VALUES
          ('00000000-0000-0000-0000-00000000f001', 'FREE', 'Free',
           'Entry access to configured locations', 0, 'BYN', 30, true, false, 10, now(), now()),
          ('00000000-0000-0000-0000-00000000f002', 'PLUS', 'Plus',
           'Free locations plus configured Plus network', 0, 'BYN', 30,
           true, false, 20, now(), now()),
          ('00000000-0000-0000-0000-00000000f003', 'MAX', 'Max',
           'All active public AllWashing locations', 0, 'BYN', 30, true, true, 30, now(), now())
        ON CONFLICT (code) DO NOTHING
        """
    )


def downgrade() -> None:
    op.drop_table("user_subscriptions")
    op.drop_index(
        "ix_payment_transactions_subscription_order_id", table_name="payment_transactions"
    )
    op.drop_constraint(
        "fk_payment_transactions_subscription_order_id", "payment_transactions", type_="foreignkey"
    )
    op.drop_column("payment_transactions", "subscription_order_id")
    op.alter_column(
        "payment_transactions",
        "tariff_version_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )
    op.alter_column(
        "payment_transactions",
        "station_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )
    op.alter_column(
        "payment_transactions",
        "car_wash_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )
    op.drop_table("subscription_orders")
    op.drop_table("subscription_plan_car_washes")
    op.drop_table("subscription_plans")
    postgresql.ENUM(name="subscription_order_status").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="user_subscription_status").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="subscription_plan_code").drop(op.get_bind(), checkfirst=True)
