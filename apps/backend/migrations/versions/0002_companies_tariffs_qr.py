"""Add companies, tariff versioning, and station QR codes.

Revision ID: 0002
Revises: 0001
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    company_status = postgresql.ENUM("PENDING", "ACTIVE", "SUSPENDED", name="company_status", create_type=False)
    station_status = postgresql.ENUM("AVAILABLE", "RESERVED", "BUSY", "OFFLINE", "DISABLED", name="station_status", create_type=False)
    tariff_status = postgresql.ENUM("DRAFT", "PUBLISHED", "ARCHIVED", name="tariff_version_status", create_type=False)
    company_status.create(op.get_bind(), checkfirst=True)
    station_status.create(op.get_bind(), checkfirst=True)
    tariff_status.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "companies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(180), nullable=False),
        sa.Column("legal_name", sa.String(255), nullable=True),
        sa.Column("tax_id", sa.String(32), nullable=True, unique=True),
        sa.Column("status", company_status, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "company_users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("company_id", "user_id", name="uq_company_user"),
    )
    op.create_index("ix_company_users_company_id", "company_users", ["company_id"])
    op.create_index("ix_company_users_user_id", "company_users", ["user_id"])
    op.add_column("car_washes", sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key("fk_car_washes_company", "car_washes", "companies", ["company_id"], ["id"], ondelete="CASCADE")
    op.create_index("ix_car_washes_company_id", "car_washes", ["company_id"])

    op.create_table(
        "wash_programs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("car_wash_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(48), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("controller_program_id", sa.String(120), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["car_wash_id"], ["car_washes.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("car_wash_id", "code", name="uq_program_code_per_wash"),
    )
    op.create_index("ix_wash_programs_car_wash_id", "wash_programs", ["car_wash_id"])
    op.create_table(
        "tariff_plans",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("car_wash_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.ForeignKeyConstraint(["car_wash_id"], ["car_washes.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_tariff_plans_car_wash_id", "tariff_plans", ["car_wash_id"])
    op.create_table(
        "tariff_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tariff_plan_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", tariff_status, nullable=False),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tariff_plan_id"], ["tariff_plans.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("tariff_plan_id", "version", name="uq_tariff_plan_version"),
    )
    op.create_index("ix_tariff_versions_tariff_plan_id", "tariff_versions", ["tariff_plan_id"])
    op.create_table(
        "tariff_rates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tariff_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("program_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("price_minor_per_minute", sa.Integer(), nullable=False),
        sa.Column("billing_interval_ms", sa.Integer(), nullable=False),
        sa.Column("minimum_charge_minor", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["tariff_version_id"], ["tariff_versions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["program_id"], ["wash_programs.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("tariff_version_id", "program_id", name="uq_tariff_rate_program"),
    )
    op.create_index("ix_tariff_rates_tariff_version_id", "tariff_rates", ["tariff_version_id"])
    op.create_index("ix_tariff_rates_program_id", "tariff_rates", ["program_id"])

    op.alter_column("wash_stations", "status", type_=station_status, postgresql_using="status::station_status")
    op.add_column("wash_stations", sa.Column("name", sa.String(120), nullable=True))
    op.add_column("wash_stations", sa.Column("active_tariff_version_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key("fk_station_tariff_version", "wash_stations", "tariff_versions", ["active_tariff_version_id"], ["id"], ondelete="SET NULL")
    op.create_unique_constraint("uq_station_number_per_wash", "wash_stations", ["car_wash_id", "number"])

    op.create_table(
        "station_qr_codes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("station_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("public_token", sa.String(96), nullable=False, unique=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["station_id"], ["wash_stations.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_station_qr_codes_station_id", "station_qr_codes", ["station_id"])
    op.create_index("ix_station_qr_codes_public_token", "station_qr_codes", ["public_token"])


def downgrade() -> None:
    op.drop_table("station_qr_codes")
    op.drop_constraint("uq_station_number_per_wash", "wash_stations", type_="unique")
    op.drop_constraint("fk_station_tariff_version", "wash_stations", type_="foreignkey")
    op.drop_column("wash_stations", "active_tariff_version_id")
    op.drop_column("wash_stations", "name")
    op.alter_column("wash_stations", "status", type_=sa.String(32), postgresql_using="status::text")
    op.drop_table("tariff_rates")
    op.drop_table("tariff_versions")
    op.drop_table("tariff_plans")
    op.drop_table("wash_programs")
    op.drop_index("ix_car_washes_company_id", table_name="car_washes")
    op.drop_constraint("fk_car_washes_company", "car_washes", type_="foreignkey")
    op.drop_column("car_washes", "company_id")
    op.drop_table("company_users")
    op.drop_table("companies")
    postgresql.ENUM(name="tariff_version_status").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="station_status").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="company_status").drop(op.get_bind(), checkfirst=True)
