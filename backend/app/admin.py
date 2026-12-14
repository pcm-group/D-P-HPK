"""Verwaltung: Benutzer, Teams, Standorte, eigenes Passwort. Nur Leitung/Admin (Rechte im Backend geprüft)."""
import uuid
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from .auth import check_pw, current, hash_pw, require
from .db import tenant_session
from .models import Location, Team, User

router = APIRouter()
ROLES = {"therapeut", "teamleitung", "leitung", "lohnverrechnung", "admin"}
MGR = Depends(require("leitung", "admin"))
LOC_TYPES = {"praxis", "schule", "kindergarten", "hausbesuch", "zuhause"}


def tid(c): return uuid.UUID(c["tid"])
def rs(c): return set(c["roles"].split(","))


def clean_roles(roles: list[str], c) -> str:
    r = set(roles)
    if not r or r - ROLES:
        raise HTTPException(422, "ungültige Rolle")
    if "admin" in r and "admin" not in rs(c):
        raise HTTPException(403, "Nur Admins vergeben die Admin-Rolle")
    return ",".join(sorted(r))


def user_out(u): return {"id": u.id, "email": u.email, "name": u.name, "roles": u.roles.split(","), "team_id": u.team_id, "aktiv": u.aktiv}


# ---- Benutzer
@router.get("/users")
def users(c=MGR):
    with tenant_session(c["tid"]) as s:
        return [user_out(u) for u in s.scalars(select(User).order_by(User.name))]


class UserIn(BaseModel):
    email: str
    name: str
    password: str
    roles: list[str] = ["therapeut"]
    team_id: uuid.UUID | None = None


def check_pw_policy(pw: str):
    if len(pw) < 10:
        raise HTTPException(422, "Passwort: mindestens 10 Zeichen")


@router.post("/users", status_code=201)
def create_user(b: UserIn, c=MGR):
    check_pw_policy(b.password)
    email = b.email.strip().lower()
    with tenant_session(c["tid"]) as s:
        u = User(tenant_id=tid(c), email=email, name=b.name.strip(), password_hash=hash_pw(b.password),
                 roles=clean_roles(b.roles, c), team_id=b.team_id, pw_aendern=True)
        s.add(u)
        try:
            s.flush()
        except IntegrityError:
            raise HTTPException(409, "E-Mail ist bereits vergeben")
        return user_out(u)


class UserPatch(BaseModel):
    name: str | None = None
    roles: list[str] | None = None
    team_id: uuid.UUID | None = None
    clear_team: bool = False
    aktiv: bool | None = None
    password: str | None = None  # Reset durch Verwaltung


@router.patch("/users/{uid}")
def patch_user(uid: uuid.UUID, b: UserPatch, c=MGR):
    with tenant_session(c["tid"]) as s:
        u = s.get(User, uid)
        if not u:
            raise HTTPException(404)
        if "admin" in u.roles.split(",") and "admin" not in rs(c):
            raise HTTPException(403, "Admin-Konten ändern nur Admins")
        if str(uid) == c["sub"] and (b.aktiv is False or (b.roles is not None and "admin" in rs(c) and "admin" not in b.roles)):
            raise HTTPException(409, "Du kannst dich nicht selbst sperren oder die Admin-Rolle entziehen")
        if b.name is not None: u.name = b.name.strip()
        if b.roles is not None: u.roles = clean_roles(b.roles, c)
        if b.clear_team: u.team_id = None
        elif b.team_id: u.team_id = b.team_id
        if b.aktiv is not None: u.aktiv = b.aktiv
        if b.password:
            check_pw_policy(b.password); u.password_hash = hash_pw(b.password); u.pw_aendern = True
        return user_out(u)


class PwChange(BaseModel):
    old: str
    new: str


@router.post("/me/password", status_code=204)
def change_password(b: PwChange, c=Depends(current)):
    check_pw_policy(b.new)
    with tenant_session(c["tid"]) as s:
        u = s.get(User, uuid.UUID(c["sub"]))
        if not check_pw(b.old, u.password_hash):
            raise HTTPException(403, "Altes Passwort stimmt nicht")
        if b.new == b.old:
            raise HTTPException(422, "Das neue Passwort muss sich vom alten unterscheiden")
        u.password_hash = hash_pw(b.new); u.pw_aendern = False


# ---- Teams
class TeamIn(BaseModel):
    name: str
    region: str | None = None
    leitung_id: uuid.UUID | None = None


def team_out(t): return {"id": t.id, "name": t.name, "region": t.region, "leitung_id": t.leitung_id}


@router.get("/teams")
def teams(c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        return [team_out(t) for t in s.scalars(select(Team).order_by(Team.name))]


@router.post("/teams", status_code=201)
def create_team(b: TeamIn, c=MGR):
    with tenant_session(c["tid"]) as s:
        t = Team(tenant_id=tid(c), **b.model_dump()); s.add(t); s.flush()
        return team_out(t)


@router.patch("/teams/{id}")
def patch_team(id: uuid.UUID, b: TeamIn, c=MGR):
    with tenant_session(c["tid"]) as s:
        t = s.get(Team, id)
        if not t:
            raise HTTPException(404)
        for k, v in b.model_dump().items():
            setattr(t, k, v)
        return team_out(t)


# ---- Standorte / Arbeitspunkte
class LocationIn(BaseModel):
    name: str
    typ: str = "praxis"
    adresse: str | None = None
    team_id: uuid.UUID | None = None
    lat: float | None = None
    lon: float | None = None


def loc_out(l): return {"id": l.id, "name": l.name, "typ": l.typ, "adresse": l.adresse, "team_id": l.team_id, "lat": l.lat, "lon": l.lon}


def loc_check(b: LocationIn):
    if b.typ not in LOC_TYPES:
        raise HTTPException(422, "ungültiger Typ")


@router.get("/locations")
def locations(c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        q = select(Location).order_by(Location.name)
        if not set(c["roles"].split(",")) & {"leitung", "admin"}:  # fremde Heimadressen bleiben privat
            q = q.where(or_(Location.owner_user_id.is_(None), Location.owner_user_id == uuid.UUID(c["sub"])))
        return [loc_out(l) for l in s.scalars(q)]


@router.post("/locations", status_code=201)
def create_location(b: LocationIn, c=MGR):
    loc_check(b)
    with tenant_session(c["tid"]) as s:
        l = Location(tenant_id=tid(c), **b.model_dump()); s.add(l); s.flush()
        return loc_out(l)


@router.patch("/locations/{id}")
def patch_location(id: uuid.UUID, b: LocationIn, c=MGR):
    loc_check(b)
    with tenant_session(c["tid"]) as s:
        l = s.get(Location, id)
        if not l:
            raise HTTPException(404)
        for k, v in b.model_dump().items():
            setattr(l, k, v)
        return loc_out(l)


@router.delete("/locations/{id}", status_code=204)
def delete_location(id: uuid.UUID, c=MGR):
    with tenant_session(c["tid"]) as s:
        l = s.get(Location, id)
        if not l:
            raise HTTPException(404)
        try:
            with s.begin_nested():
                s.delete(l); s.flush()
        except IntegrityError:
            raise HTTPException(409, "Standort wird in Tagesblättern verwendet und kann nicht gelöscht werden")
