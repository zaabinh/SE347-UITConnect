"""Store notification text and audit notes as Unicode so Vietnamese accents survive.

Widening varchar to nvarchar keeps existing values and stays compatible with the previous
application version. Accents already replaced by '?' in old rows cannot be recovered.
"""
import sqlalchemy as sa
from alembic import op

from scripts.migration_policy import require_phase

revision = "20261227_06"
down_revision = "20261227_05"
branch_labels = depends_on = None
migration_phase = "expand"


def upgrade():
    require_phase(migration_phase)
    op.alter_column("notifications", "title", existing_type=sa.String(255), type_=sa.Unicode(255), existing_nullable=False)
    op.alter_column("notifications", "message", existing_type=sa.Text(), type_=sa.UnicodeText(), existing_nullable=True)
    op.alter_column("admin_audit_logs", "notes", existing_type=sa.Text(), type_=sa.UnicodeText(), existing_nullable=True)


def downgrade():
    # Destructive: narrowing drops every character outside the database code page.
    require_phase("contract")
    op.alter_column("admin_audit_logs", "notes", existing_type=sa.UnicodeText(), type_=sa.Text(), existing_nullable=True)
    op.alter_column("notifications", "message", existing_type=sa.UnicodeText(), type_=sa.Text(), existing_nullable=True)
    op.alter_column("notifications", "title", existing_type=sa.Unicode(255), type_=sa.String(255), existing_nullable=False)
