"""Join the independent auth callback and embedding migration branches."""

from scripts.migration_policy import require_phase


revision = "20261226_06"
down_revision = ("20261222_04", "20261226_05")
branch_labels = depends_on = None
migration_phase = "expand"


def upgrade():
    require_phase(migration_phase)


def downgrade():
    require_phase("contract")
