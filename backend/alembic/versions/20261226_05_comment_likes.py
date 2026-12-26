"""Add idempotent comment likes."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mssql import UNIQUEIDENTIFIER

revision = "20261226_05"
down_revision = "20261222_04"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "comment_likes",
        sa.Column("user_id", UNIQUEIDENTIFIER(as_uuid=False), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("comment_id", sa.Integer, sa.ForeignKey("comments.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )


def downgrade():
    op.drop_table("comment_likes")
