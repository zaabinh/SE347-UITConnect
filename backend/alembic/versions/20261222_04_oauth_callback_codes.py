"""Expand: persist one-time OAuth callback codes."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mssql import UNIQUEIDENTIFIER

from scripts.migration_policy import require_phase


revision = '20261226_05'
down_revision = '20261221_03'
branch_labels = depends_on = None
migration_phase = 'expand'


def upgrade():
    require_phase(migration_phase)
    op.create_table(
        'auth_callback_codes',
        sa.Column('code_hash', sa.String(length=64), nullable=False),
        sa.Column('session_id', UNIQUEIDENTIFIER(as_uuid=False), nullable=False),
        sa.Column('user_id', UNIQUEIDENTIFIER(as_uuid=False), nullable=False),
        sa.Column('next_path', sa.String(length=100), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.Column('used_at', sa.DateTime(), nullable=True),
        sa.Column(
            'created_at',
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(['session_id'], ['auth_sessions.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('code_hash'),
    )
    op.create_index(
        'ix_auth_callback_codes_session_id',
        'auth_callback_codes',
        ['session_id'],
    )
    op.create_index(
        'ix_auth_callback_codes_user_id',
        'auth_callback_codes',
        ['user_id'],
    )


def downgrade():
    require_phase('contract')
    op.drop_index('ix_auth_callback_codes_user_id', table_name='auth_callback_codes')
    op.drop_index('ix_auth_callback_codes_session_id', table_name='auth_callback_codes')
    op.drop_table('auth_callback_codes')
