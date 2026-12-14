"""Ausfälle (Entry-Spalten) + Vertretungen (idempotent gegenüber 0001-Neuaufbau)"""
import os
from alembic import op
from app.models import Base

revision, down_revision = "0007", "0006"


def upgrade():
    for ddl in ("ausfall varchar(20)", "ausfall_kurzfristig boolean NOT NULL DEFAULT false", "ausfall_ersatz varchar(12)", "ausfall_ersatz_datum date",
                "vertretung_fuer_id uuid REFERENCES users(id)"):
        op.execute(f"ALTER TABLE entries ADD COLUMN IF NOT EXISTS {ddl}")
    Base.metadata.create_all(op.get_bind(), tables=[Base.metadata.tables["substitutions"]], checkfirst=True)
    t, role = "substitutions", os.environ.get("APP_DB_ROLE")
    op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {t}")
    op.execute(f"CREATE POLICY tenant_isolation ON {t} USING (tenant_id = current_setting('app.tenant_id')::uuid) "
               f"WITH CHECK (tenant_id = current_setting('app.tenant_id')::uuid)")
    if role:
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO {role}")


def downgrade():
    op.execute("DROP TABLE IF EXISTS substitutions")
    for c in ("ausfall", "ausfall_kurzfristig", "ausfall_ersatz", "ausfall_ersatz_datum", "vertretung_fuer_id"):
        op.execute(f"ALTER TABLE entries DROP COLUMN IF EXISTS {c}")
