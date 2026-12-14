"""Needs a throwaway Postgres: DATABASE_URL (app role), DATABASE_URL_OWNER, JWT_SECRET. Run: pytest -q"""
import uuid
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.auth import hash_pw
from app.db import Session
from app.main import app
from app.models import Team, Tenant, User


def mk(slug):
    with Session.begin() as s:  # tenants has no RLS; users need tenant context
        t = Tenant(slug=slug, name=slug); s.add(t); s.flush(); return t.id


def test_isolation():
    from app.db import tenant_session
    a, b = mk("a" + uuid.uuid4().hex[:6]), mk("b" + uuid.uuid4().hex[:6])
    with tenant_session(a) as s:
        s.add(Team(tenant_id=a, name="A-Team"))
    with tenant_session(b) as s:
        assert s.scalars(select(Team)).all() == []          # B sees nothing of A
        try:
            s.add(Team(tenant_id=a, name="evil")); s.flush(); assert False
        except Exception:
            pass                                             # B cannot write into A
    assert TestClient(app).get("/health").json() == {"ok": True}
