"""python create_tenant.py <slug> "<Name>" <admin-email> <password>  (run with DATABASE_URL_OWNER)"""
import os, sys, uuid
os.environ.setdefault("DATABASE_URL", os.environ["DATABASE_URL_OWNER"])
os.environ.setdefault("JWT_SECRET", "x")
from app.auth import hash_pw
from app.db import Session, tenant_session
from app.models import Tenant, User

slug, name, email, pw = sys.argv[1:5]
with Session.begin() as s:
    t = Tenant(slug=slug, name=name); s.add(t); s.flush(); tid = t.id
with tenant_session(tid) as s:  # RLS is FORCEd, so even the owner needs tenant context
    s.add(User(tenant_id=tid, email=email, name="Admin", password_hash=hash_pw(pw), roles="admin,leitung"))
print("tenant", slug, "created")
