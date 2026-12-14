"""python create_user.py <tenant-slug> <email> "<Name>" <password> <roles-csv> (env: DATABASE_URL_OWNER)"""
import os, sys
os.environ.setdefault("DATABASE_URL", os.environ["DATABASE_URL_OWNER"]); os.environ.setdefault("JWT_SECRET", "x")
from sqlalchemy import select
from app.auth import hash_pw
from app.db import Session, tenant_session
from app.models import Tenant, User

slug, email, name, pw, roles = sys.argv[1:6]
with Session() as s:
    tid = s.scalar(select(Tenant.id).where(Tenant.slug == slug))
with tenant_session(tid) as s:
    s.add(User(tenant_id=tid, email=email, name=name, password_hash=hash_pw(pw), roles=roles))
print("user", email, "created")
