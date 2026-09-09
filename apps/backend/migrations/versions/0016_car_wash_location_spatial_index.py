"""Add an indexed PostGIS point for viewport queries.

Revision ID: 0016
Revises: 0015
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE car_washes
        ADD COLUMN location geometry(Point, 4326)
        GENERATED ALWAYS AS (
            ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)
        ) STORED
        """
    )
    op.create_index(
        "ix_car_washes_location_gist",
        "car_washes",
        ["location"],
        postgresql_using="gist",
    )


def downgrade() -> None:
    op.drop_index("ix_car_washes_location_gist", table_name="car_washes")
    op.drop_column("car_washes", "location")
