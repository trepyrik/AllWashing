"""Add Sprint 3 reservation and payment execution foundation.

Revision ID: 0003
Revises: 0002
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    reservation_status = postgresql.ENUM(
        "ACTIVE", "CONSUMED", "EXPIRED", "CANCELLED",
        name="reservation_status", create_type=False,
    )
    reservation_status.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "station_reservations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("station_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tariff_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", reservation_status, nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["station_id"], ["wash_stations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tariff_version_id"], ["tariff_versions.id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_station_reservations_station_id", "station_reservations", ["station_id"])
    op.create_index("ix_station_reservations_user_id", "station_reservations", ["user_id"])
    op.create_index("ix_station_reservations_expires_at", "station_reservations", ["expires_at"])
    op.create_index("ix_station_reservations_station_status", "station_reservations", ["station_id", "status"])
    op.create_index("ix_station_reservations_user_status", "station_reservations", ["user_id", "status"])
    op.create_index(
        "uq_station_one_active_reservation", "station_reservations", ["station_id"],
        unique=True, postgresql_where=sa.text("status = 'ACTIVE'"),
    )
    op.create_table(
        "audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("event_type", sa.String(80), nullable=False),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("entity_type", sa.String(80), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("data", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_audit_logs_event_type", "audit_logs", ["event_type"])
    op.create_index("ix_audit_logs_entity_id", "audit_logs", ["entity_id"])
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])


def downgrade() -> None:
    op.drop_table("audit_logs")
    op.drop_table("station_reservations")
    postgresql.ENUM(name="reservation_status").drop(op.get_bind(), checkfirst=True)
