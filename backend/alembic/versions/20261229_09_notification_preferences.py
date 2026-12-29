"""Expand: store each user's notification choices.

A missing row means the default in notifications/domain.py, so no backfill is needed.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mssql import UNIQUEIDENTIFIER

from scripts.migration_policy import require_phase

revision = "20261229_09"
down_revision = "20261227_08"
branch_labels = depends_on = None
migration_phase = "expand"


def upgrade():
    require_phase(migration_phase)
    op.create_table(
        "notification_preferences",
        sa.Column("user_id", UNIQUEIDENTIFIER(as_uuid=False), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("notification_type", sa.String(50), primary_key=True),
        sa.Column("channel", sa.String(20), primary_key=True),
        sa.Column("enabled", sa.Boolean, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )


def downgrade():
    # Destructive: every saved choice is lost and all types go back to their defaults.
    require_phase("contract")
    op.drop_table("notification_preferences")
