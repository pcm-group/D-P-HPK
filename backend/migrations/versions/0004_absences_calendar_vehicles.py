"""Fahrzeuge, Abwesenheiten, Kalender (Feiertage/Schliesstage), Schulferien (idempotent gegenüber 0001-Neuaufbau)"""
import os
from alembic import op
from app.models import Base

revision, down_revision = "0004", "0003"
T = ["vehicles", "absences", "calendar_exceptions", "school_holidays"]


def upgrade():
    Base.metadata.create_all(op.get_bind(), tables=[Base.metadata.tables[t] for t in T], checkfirst=True)
    op.execute("ALTER TABLE trips ADD COLUMN IF NOT EXISTS vehicle_id uuid REFERENCES vehicles(id)")
    op.execute("ALTER TABLE therapist_params ADD COLUMN IF NOT EXISTS bundesland varchar(2) NOT NULL DEFAULT 'S'")
    op.execute("ALTER TABLE therapist_params ADD COLUMN IF NOT EXISTS ferien_frei varchar(10) NOT NULL DEFAULT 'nein'")
    role = os.environ.get("APP_DB_ROLE")
    for t in T:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {t}")
        op.execute(f"CREATE POLICY tenant_isolation ON {t} USING (tenant_id = current_setting('app.tenant_id')::uuid) "
                   f"WITH CHECK (tenant_id = current_setting('app.tenant_id')::uuid)")
        if role:
            op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO {role}")


def downgrade():
    op.execute("ALTER TABLE trips DROP COLUMN IF EXISTS vehicle_id")
    for t in T[::-1]:
        op.execute(f"DROP TABLE IF EXISTS {t}")
