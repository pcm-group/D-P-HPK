"""Planer: Planungsfelder an Therapeuten-Parametern und Klienten, plan_runs/week_plans/assignments (idempotent gegenüber 0001-Neuaufbau)"""
import os
from alembic import op
from app.models import Base

revision, down_revision = "0008", "0007"
T = ["plan_runs", "week_plans", "assignments"]
COLS = {
    "therapist_params": ["start_lat double precision", "start_lon double precision", "max_km_tag double precision", "max_punkte_tag integer NOT NULL DEFAULT 6",
                         "tag_von time NOT NULL DEFAULT '08:00'", "tag_bis time NOT NULL DEFAULT '17:00'", "qualifikationen varchar(200) NOT NULL DEFAULT ''"],
    "clients": ["zeitfenster_tage varchar(20) NOT NULL DEFAULT '1,2,3,4,5'", "zeit_von time", "zeit_bis time", "bezug_user_id uuid REFERENCES users(id)",
                "quali varchar(80)", "ferien_modus varchar(10) NOT NULL DEFAULT 'durch'"],
}


def upgrade():
    for t, cols in COLS.items():
        for c in cols:
            op.execute(f"ALTER TABLE {t} ADD COLUMN IF NOT EXISTS {c}")
    Base.metadata.create_all(op.get_bind(), tables=[Base.metadata.tables[t] for t in T], checkfirst=True)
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
    for t in T[::-1]:
        op.execute(f"DROP TABLE IF EXISTS {t}")
    for t, cols in COLS.items():
        for c in cols:
            op.execute(f"ALTER TABLE {t} DROP COLUMN IF EXISTS {c.split()[0]}")
