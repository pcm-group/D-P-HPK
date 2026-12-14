"""Passwort-Reset per Mail: Token (1 h gültig, einmalig, nur als Hash gespeichert). Die Anfrage antwortet immer gleich (keine Konto-Erkennung)."""
import hashlib, logging, secrets
from datetime import datetime, timedelta
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select

from . import ratelimit
from .auth import hash_pw
from .db import Session, tenant_session
from .mail import BASE_URL, send_mail
from .models import PasswordReset, Tenant, User

router = APIRouter()
H = lambda t: hashlib.sha256(t.encode()).hexdigest()


class Req(BaseModel):
    tenant: str
    email: str


def mail_link(to, name, url):
    try:
        send_mail(to, "Passwort zurücksetzen", f"Hallo {name},\n\nüber diesen Link kannst du ein neues Passwort setzen (1 Stunde gültig):\n{url}\n\nWenn du das nicht angefordert hast, ignoriere diese Mail.")
    except Exception:
        logging.exception("Reset-Mail fehlgeschlagen")


@router.post("/auth/reset-request")
def request_reset(b: Req, bg: BackgroundTasks, req: Request):
    # Pro IP 10 und pro Konto 3 Anfragen je 15 min. Konto-Limit antwortet gleich wie Erfolg (keine Konto-Erkennung), nur ohne Mail.
    if not ratelimit.hit("reset-ip:" + (req.client.host if req.client else "?"), 10):
        raise HTTPException(429, "Zu viele Anfragen. Bitte später erneut versuchen.")
    if not ratelimit.hit(f"reset:{b.tenant}:{b.email.lower()}", 3):
        return {"ok": True}
    with Session() as s:
        t = s.scalar(select(Tenant).where(Tenant.slug == b.tenant))
    if t:
        with tenant_session(t.id) as s:
            u = s.scalar(select(User).where(User.email == b.email.strip(), User.aktiv))
            if u:
                tok = secrets.token_urlsafe(32)
                s.add(PasswordReset(tenant_id=t.id, user_id=u.id, token_hash=H(tok), expires_at=datetime.utcnow() + timedelta(hours=1)))
                bg.add_task(mail_link, u.email, u.name, f"{BASE_URL}/?reset={tok}&t={t.slug}")
    return {"ok": True}


class Do(BaseModel):
    tenant: str
    token: str
    password: str


@router.post("/auth/reset")
def do_reset(b: Do, req: Request):
    if not ratelimit.hit("reset-do-ip:" + (req.client.host if req.client else "?"), 10):  # Token-Raten bremsen
        raise HTTPException(429, "Zu viele Versuche. Bitte später erneut versuchen.")
    if len(b.password) < 10:
        raise HTTPException(422, "Passwort mindestens 10 Zeichen")
    with Session() as s:
        t = s.scalar(select(Tenant).where(Tenant.slug == b.tenant))
    if t:
        with tenant_session(t.id) as s:
            r = s.scalar(select(PasswordReset).where(PasswordReset.token_hash == H(b.token), PasswordReset.used == False, PasswordReset.expires_at > datetime.utcnow()))  # noqa: E712
            if r:
                s.get(User, r.user_id).password_hash = hash_pw(b.password); s.get(User, r.user_id).pw_aendern = False; r.used = True
                return {"ok": True}
    raise HTTPException(400, "Link ungültig oder abgelaufen")
