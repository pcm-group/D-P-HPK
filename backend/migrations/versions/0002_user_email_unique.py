"""E-Mail pro Mandant eindeutig (IF NOT EXISTS, damit 0001-Neuaufbau und Bestand gleich enden)"""
from alembic import op

revision, down_revision = "0002", "0001"


def upgrade():
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_tenant_email_uq ON users (tenant_id, lower(email))")


def downgrade():
    op.execute("DROP INDEX IF EXISTS users_tenant_email_uq")
