"""Add owner portal lifecycle, moderation, and equipment configuration."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "car_washes",
        sa.Column(
            "lifecycle_status", sa.String(length=24), nullable=False, server_default="ACTIVE"
        ),
    )
    op.create_index("ix_car_washes_lifecycle_status", "car_washes", ["lifecycle_status"])
    op.add_column(
        "wash_stations",
        sa.Column(
            "equipment_status", sa.String(length=24), nullable=False, server_default="UNKNOWN"
        ),
    )
    op.add_column(
        "wash_stations",
        sa.Column(
            "equipment_config",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column(
        "wash_stations", sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_index("ix_wash_stations_equipment_status", "wash_stations", ["equipment_status"])
    op.create_table(
        "wash_moderation_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("car_wash_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("submitted_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("request_type", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="PENDING"),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column("reviewed_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("review_note", sa.String(length=1000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["car_wash_id"], ["car_washes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["submitted_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["reviewed_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.UniqueConstraint(
            "car_wash_id", "request_type", "status", name="uq_wash_moderation_request_state"
        ),
    )
    op.create_index(
        "ix_wash_moderation_requests_car_wash_id", "wash_moderation_requests", ["car_wash_id"]
    )
    op.create_index(
        "ix_wash_moderation_requests_company_id", "wash_moderation_requests", ["company_id"]
    )
    op.create_index(
        "ix_wash_moderation_requests_request_type",
        "wash_moderation_requests",
        ["request_type"],
    )
    op.create_index("ix_wash_moderation_requests_status", "wash_moderation_requests", ["status"])
    op.create_index(
        "ix_wash_moderation_requests_created_at", "wash_moderation_requests", ["created_at"]
    )


def downgrade() -> None:
    op.drop_table("wash_moderation_requests")
    op.drop_index("ix_wash_stations_equipment_status", table_name="wash_stations")
    op.drop_column("wash_stations", "last_seen_at")
    op.drop_column("wash_stations", "equipment_config")
    op.drop_column("wash_stations", "equipment_status")
    op.drop_index("ix_car_washes_lifecycle_status", table_name="car_washes")
    op.drop_column("car_washes", "lifecycle_status")
