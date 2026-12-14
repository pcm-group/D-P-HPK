"""init: schema + row level security per tenant"""
import os
from alembic import op
from app.models import Base

revision, down_revision = "0001", None

TENANT_TABLES = [t.name for t in Base.metadata.sorted_tables if "tenant_id" in t.c]


def upgrade():
    Base.metadata.create_all(op.get_bind())  # ponytail: one-shot baseline; real per-change migrations from here on
    app_role = os.environ.get("APP_DB_ROLE")  # unset = single-role setup; FORCE RLS below still binds the owner
    if app_role:
        op.execute(f"GRANT USAGE ON SCHEMA public TO {app_role}")
        op.execute(f"GRANT SELECT ON tenants TO {app_role}")
    for t in TENANT_TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_isolation ON {t} USING (tenant_id = current_setting('app.tenant_id')::uuid) "
                   f"WITH CHECK (tenant_id = current_setting('app.tenant_id')::uuid)")
        if app_role:
            op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO {app_role}")


    op.execute("CREATE FUNCTION audit_immutable() RETURNS trigger AS $$ BEGIN RAISE EXCEPTION 'audit_log is append-only'; END $$ LANGUAGE plpgsql")
    op.execute("CREATE TRIGGER audit_no_change BEFORE UPDATE OR DELETE ON audit_log FOR EACH ROW EXECUTE FUNCTION audit_immutable()")


def downgrade():
    Base.metadata.drop_all(op.get_bind())
    op.execute('DROP FUNCTION IF EXISTS audit_immutable()')
