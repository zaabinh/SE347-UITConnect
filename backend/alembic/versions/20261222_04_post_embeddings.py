"""Expand the optional semantic search index. No backfill during migration."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mssql import VARBINARY
from scripts.migration_policy import require_phase

revision = "20261222_04"
down_revision = "20261122_03"
branch_labels = depends_on = None
migration_phase = "expand"


def upgrade():
    require_phase(migration_phase)
    op.create_table(
        "post_embeddings",
        sa.Column("post_id", sa.Integer, sa.ForeignKey("posts.id", ondelete="CASCADE"),
                  primary_key=True, autoincrement=False),
        sa.Column("model_revision", sa.String(40), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("vectors", VARBINARY(), nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )


def downgrade():
    require_phase("contract")
    op.drop_table("post_embeddings")
