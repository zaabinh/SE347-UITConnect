"""Expand: persist account notification preferences."""

from alembic import op
import sqlalchemy as sa

from scripts.migration_policy import require_phase


revision = '20261221_03'
down_revision = '20261119_02'
branch_labels = depends_on = None
migration_phase = 'expand'


def upgrade():
    require_phase(migration_phase)
    op.add_column(
        'users',
        sa.Column(
            'preferences',
            sa.UnicodeText(),
            nullable=False,
            server_default='{}',
        ),
    )


def downgrade():
    require_phase('contract')
    op.drop_column('users', 'preferences')
