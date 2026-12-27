"""Expand: replace stored auth tokens with their SHA-256 digests. No schema change.

The API now looks tokens up by digest (app.core.security.hash_token), so without this step every
user would be signed out and the clear-text tokens would stay readable in the database.

Run it just before deploying the new API. Until then the old API cannot find the digests: a user
whose access token expires in between has to sign in again. Tokens that the old API still writes
in that time are clear text and stop working after the deploy; running UPGRADE again is safe.
"""

from alembic import op

from scripts.migration_policy import require_phase


revision = '20261227_07'
down_revision = '20261227_06'
branch_labels = depends_on = None
migration_phase = 'expand'

COLUMNS = (
    ('auth_sessions', 'refresh_token'),
    ('password_reset_tokens', 'token'),
    ('email_verification_tokens', 'token'),
)


def upgrade():
    require_phase(migration_phase)
    for table, column in COLUMNS:
        # Same text as Python's hexdigest(): style 2 omits the "0x" prefix. Clear-text tokens are
        # never 64 characters long (links use 43, JWTs far more), so digests are not hashed twice.
        op.execute(
            f"UPDATE dbo.{table} SET {column} = "
            f"LOWER(CONVERT(varchar(64), HASHBYTES('SHA2_256', {column}), 2)) WHERE LEN({column}) <> 64"
        )


def downgrade():
    # A digest cannot be turned back into its token. The older API simply does not find these
    # rows, so users sign in again and request new links; nothing else is lost.
    require_phase('contract')
