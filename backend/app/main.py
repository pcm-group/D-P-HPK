import uuid
from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select

from .auth import check_pw, current, hash_pw, make_token, require
from .db import Session, tenant_session
from . import ratelimit, abschluss, admin, cockpit, exports, klienten, planer, reset, vertretung, kalender, monat, sheets, zeit
from .models import Tenant, User

app = FastAPI(title="HPK Zeiterfassung")  # Caddy strips /api/v1


@app.get("/health")
def health():
    return {"ok": True}


class Login(BaseModel):
    tenant: str
    email: str
    password: str


@app.post("/auth/login")
def login(b: Login, req: Request):
    ip, acct = req.client.host if req.client else "?", f"login:{b.tenant}:{b.email.lower()}"
    # Fehlversuche je Konto (10/15 min) und je IP (50/15 min) begrenzen; Erfolg setzt das Konto zurück
    if ratelimit.count(acct) >= 10 or ratelimit.count("login-ip:" + ip) >= 50:
        raise HTTPException(429, "Zu viele Anmeldeversuche. Bitte in einigen Minuten erneut versuchen.")
    with Session() as s:
        t = s.scalar(select(Tenant).where(Tenant.slug == b.tenant))
    if t:
        with tenant_session(t.id) as s:
            u = s.scalar(select(User).where(User.email == b.email, User.aktiv))
        if u and check_pw(b.password, u.password_hash):
            ratelimit.reset(acct)
            return {"token": make_token(u.id, t.id, u.roles)}
    ratelimit.hit(acct, 10); ratelimit.hit("login-ip:" + ip, 50)
    raise HTTPException(401, "bad credentials")  # same answer for unknown tenant/user/password


@app.get("/me")
def me(c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        u = s.get(User, uuid.UUID(c["sub"]))
        return {"id": u.id, "name": u.name, "roles": u.roles.split(","), "team_id": u.team_id, "pw_aendern": u.pw_aendern}


app.include_router(sheets.router)
app.include_router(admin.router)
app.include_router(zeit.router)
app.include_router(kalender.router)
app.include_router(abschluss.router)
app.include_router(exports.router)
app.include_router(cockpit.router)
app.include_router(klienten.router)
app.include_router(vertretung.router)
app.include_router(planer.router)
app.include_router(monat.router)
app.include_router(reset.router)
