"""Allow moderation history while keeping one pending request per wash."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "uq_wash_moderation_request_state",
        "wash_moderation_requests",
        type_="unique",
    )
    op.create_index(
        "uq_wash_moderation_request_pending",
        "wash_moderation_requests",
        ["car_wash_id", "request_type"],
        unique=True,
        postgresql_where=sa.text("status = 'PENDING'"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_wash_moderation_request_pending",
        table_name="wash_moderation_requests",
    )
    op.create_unique_constraint(
        "uq_wash_moderation_request_state",
        "wash_moderation_requests",
        ["car_wash_id", "request_type", "status"],
    )
