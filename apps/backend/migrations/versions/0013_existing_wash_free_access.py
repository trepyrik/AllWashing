"""Preserve existing wash access when subscription enforcement is introduced.

Revision ID: 0013
Revises: 0012
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO subscription_plan_car_washes (id, plan_id, car_wash_id)
        SELECT gen_random_uuid(), '00000000-0000-0000-0000-00000000f001', id
        FROM car_washes
        ON CONFLICT (plan_id, car_wash_id) DO NOTHING
        """
    )


def downgrade() -> None:
    # Existing access assignments are business data and are intentionally retained.
    pass
