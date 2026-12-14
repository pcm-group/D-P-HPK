import os
from contextlib import contextmanager
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

# App connects as non-owner role (hpk_app) so Postgres RLS applies. Migrations use DATABASE_URL_OWNER.
engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
Session = sessionmaker(engine, expire_on_commit=False)


@contextmanager
def tenant_session(tenant_id):
    """One transaction, scoped to one tenant. RLS enforces the filter in the DB itself."""
    with Session.begin() as s:
        s.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
        yield s
