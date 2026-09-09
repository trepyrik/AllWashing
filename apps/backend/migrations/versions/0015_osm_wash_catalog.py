"""Add external OSM wash catalog identity and synchronization metadata.

Revision ID: 0015
Revises: 0014
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "car_washes",
        sa.Column("is_integrated", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column("car_washes", sa.Column("external_source", sa.String(length=32)))
    op.add_column("car_washes", sa.Column("external_type", sa.String(length=16)))
    op.add_column("car_washes", sa.Column("external_id", sa.String(length=64)))
    op.add_column("car_washes", sa.Column("source_name", sa.String(length=160)))
    op.add_column("car_washes", sa.Column("opening_hours", sa.String(length=255)))
    op.add_column("car_washes", sa.Column("phone", sa.String(length=64)))
    op.add_column("car_washes", sa.Column("website", sa.String(length=500)))
    op.add_column("car_washes", sa.Column("operator", sa.String(length=160)))
    op.add_column("car_washes", sa.Column("brand", sa.String(length=160)))
    op.add_column("car_washes", sa.Column("self_service", sa.String(length=32)))
    op.add_column("car_washes", sa.Column("source_metadata", postgresql.JSONB()))
    op.alter_column("car_washes", "minimum_price_minor", nullable=True)
    op.create_unique_constraint(
        "uq_car_wash_external_identity",
        "car_washes",
        ["external_source", "external_type", "external_id"],
    )
    op.create_index("ix_car_washes_external_source", "car_washes", ["external_source"])

    op.create_table(
        "catalog_sync_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("received_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("valid_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("unchanged_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("invalid_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("possible_duplicates", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("integrated_linked", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("catalog_only_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.String(length=500)),
    )


def downgrade() -> None:
    op.drop_table("catalog_sync_runs")
    op.drop_index("ix_car_washes_external_source", table_name="car_washes")
    op.drop_constraint("uq_car_wash_external_identity", "car_washes", type_="unique")
    op.alter_column("car_washes", "minimum_price_minor", nullable=False)
    for column in (
        "source_metadata",
        "self_service",
        "brand",
        "operator",
        "website",
        "phone",
        "opening_hours",
        "source_name",
        "external_id",
        "external_type",
        "external_source",
        "is_integrated",
    ):
        op.drop_column("car_washes", column)
