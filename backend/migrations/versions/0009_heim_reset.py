"""Heimadresse am Therapeuten, Passwort-Reset-Tokens (idempotent)"""
import os
from alembic import op
from app.models import Base

revision, down_revision = "0009", "0008"


def upgrade():
    op.execute("ALTER TABLE therapist_params ADD COLUMN IF NOT EXISTS heim_adresse varchar(300)")
    Base.metadata.create_all(op.get_bind(), tables=[Base.metadata.tables["password_resets"]], checkfirst=True)
    t = "password_resets"
    op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {t}")
    op.execute(f"CREATE POLICY tenant_isolation ON {t} USING (tenant_id = current_setting('app.tenant_id')::uuid) "
               f"WITH CHECK (tenant_id = current_setting('app.tenant_id')::uuid)")
    if os.environ.get("APP_DB_ROLE"):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO {os.environ['APP_DB_ROLE']}")


def downgrade():
    pass
