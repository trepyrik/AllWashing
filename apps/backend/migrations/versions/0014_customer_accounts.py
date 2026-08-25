"""Add customer identity and protected saved-payment-method schema.

Revision ID: 0014
Revises: 0013
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("phone_verified_at", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("email", sa.String(length=320)))
    op.add_column("users", sa.Column("email_normalized", sa.String(length=320)))
    op.add_column("users", sa.Column("email_verified_at", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("username", sa.String(length=32)))
    op.add_column("users", sa.Column("username_normalized", sa.String(length=32)))
    op.add_column("users", sa.Column("password_hash", sa.String(length=255)))
    op.add_column("users", sa.Column("first_name", sa.String(length=80)))
    op.add_column("users", sa.Column("last_name", sa.String(length=80)))
    op.add_column(
        "users", sa.Column("session_version", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column(
        "users",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.execute("UPDATE users SET phone_verified_at = created_at, updated_at = created_at")
    op.create_index("ix_users_email_normalized", "users", ["email_normalized"], unique=True)
    op.create_index("ix_users_username_normalized", "users", ["username_normalized"], unique=True)

    method_status = postgresql.ENUM(
        "ACTIVE", "REVOKED", name="saved_payment_method_status", create_type=False
    )
    method_status.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "saved_payment_methods",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("provider_account_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider_token_ciphertext", sa.Text(), nullable=False),
        sa.Column("brand", sa.String(length=32), nullable=False),
        sa.Column("last4", sa.String(length=4), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", method_status, nullable=False, server_default="ACTIVE"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["provider_account_id"], ["payment_provider_accounts.id"], ondelete="RESTRICT"
        ),
        sa.CheckConstraint("length(last4) = 4", name="ck_saved_payment_method_last4"),
    )
    op.create_index("ix_saved_payment_methods_user_id", "saved_payment_methods", ["user_id"])
    op.create_index(
        "ix_saved_payment_methods_provider_account_id",
        "saved_payment_methods",
        ["provider_account_id"],
    )
    op.create_index("ix_saved_payment_methods_status", "saved_payment_methods", ["status"])
    op.create_index(
        "uq_saved_payment_method_active_default_per_user",
        "saved_payment_methods",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("is_default AND status = 'ACTIVE'"),
    )


def downgrade() -> None:
    op.drop_table("saved_payment_methods")
    postgresql.ENUM(name="saved_payment_method_status").drop(op.get_bind(), checkfirst=True)
    op.drop_index("ix_users_username_normalized", table_name="users")
    op.drop_index("ix_users_email_normalized", table_name="users")
    for column in (
        "updated_at",
        "session_version",
        "last_name",
        "first_name",
        "password_hash",
        "username_normalized",
        "username",
        "email_verified_at",
        "email_normalized",
        "email",
        "phone_verified_at",
    ):
        op.drop_column("users", column)
