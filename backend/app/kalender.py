"""Fahrzeuge, Abwesenheiten, Feiertage/Schließtage, Schulferien. Pflege durch Leitung/Admin; Therapeuten pflegen eigene Fahrzeuge und beantragen eigene Abwesenheiten."""
import logging, uuid
from datetime import date, timedelta
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select

from .auth import current, require
from .db import tenant_session
from .mail import BASE_URL, send_mail
from .models import Absence, AbsenceDocument, CalendarException, SchoolHoliday, User, Vehicle
from .klienten import MAGIC, MAX_DOC
from .sheets import APPROVER, audit, roles, uid

log = logging.getLogger(__name__)
router = APIRouter()
MGR = Depends(require("leitung", "admin"))
LAENDER = ["B", "K", "N", "O", "S", "St", "T", "V", "W"]
VEHICLE_TYPES = {"pkw", "motorrad", "fahrrad"}
ABSENCE_TYPES = {"krank", "urlaub", "fortbildung", "zeitausgleich", "sonstiges"}


def tid(c): return uuid.UUID(c["tid"])


def locked(s, von, bis):
    from .abschluss import assert_open_range
    assert_open_range(s, von, bis)


def can_manage(s, c, user_id):
    """Leitung/Admin: alle; Teamleitung: eigenes Team; sonst nur man selbst."""
    r = roles(c)
    if user_id == uid(c) or r & {"leitung", "admin"}:
        return
    if "teamleitung" in r:
        t = s.get(User, uid(c)).team_id
        u = s.get(User, user_id)
        if t and u and u.team_id == t:
            return
    raise HTTPException(403)


# ---------------- Fahrzeuge
class VehicleIn(BaseModel):
    typ: str
    kennzeichen: str | None = None
    privat: bool = True
    aktiv: bool = True


def v_out(v): return {"id": v.id, "typ": v.typ, "kennzeichen": v.kennzeichen, "privat": v.privat, "aktiv": v.aktiv, "user_id": v.user_id}


def v_check(b: VehicleIn):
    if b.typ not in VEHICLE_TYPES:
        raise HTTPException(422, "ungültige Fahrzeugart")


@router.get("/users/{user_id}/vehicles")
def vehicles(user_id: uuid.UUID, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        can_manage(s, c, user_id)
        return [v_out(v) for v in s.scalars(select(Vehicle).where(Vehicle.user_id == user_id).order_by(Vehicle.aktiv.desc(), Vehicle.typ))]


@router.post("/users/{user_id}/vehicles", status_code=201)
def add_vehicle(user_id: uuid.UUID, b: VehicleIn, c=Depends(current)):
    v_check(b)
    with tenant_session(c["tid"]) as s:
        can_manage(s, c, user_id)
        v = Vehicle(tenant_id=tid(c), user_id=user_id, **b.model_dump()); s.add(v); s.flush()
        return v_out(v)


@router.patch("/vehicles/{vid}")
def patch_vehicle(vid: uuid.UUID, b: VehicleIn, c=Depends(current)):
    v_check(b)
    with tenant_session(c["tid"]) as s:
        v = s.get(Vehicle, vid)
        if not v:
            raise HTTPException(404)
        can_manage(s, c, v.user_id)
        for k, x in b.model_dump().items():  # Fahrzeuge werden nur deaktiviert, nie gelöscht: alte Fahrten behalten ihren Satz
            setattr(v, k, x)
        return v_out(v)


# ---------------- Abwesenheiten
class AbsenceIn(BaseModel):
    user_id: uuid.UUID | None = None
    typ: str
    von: date
    bis: date
    kommentar: str | None = None


def notify(to, subject, body):
    for t in to:  # ponytail: synchron, ein Fehler im MTA darf den Antrag nie blockieren
        try: send_mail(t, subject, body)
        except Exception: log.exception("Mail an %s fehlgeschlagen", t)


def a_out(a, name=None, docs=()): return {"id": a.id, "user_id": a.user_id, "user": name, "typ": a.typ, "von": a.von, "bis": a.bis, "status": a.status, "kommentar": a.kommentar,
                                         "dokumente": [{"id": d.id, "name": d.name} for d in docs]}


def docs_of(s, ids):
    m = {}
    for d in s.scalars(select(AbsenceDocument).where(AbsenceDocument.absence_id.in_(list(ids))).order_by(AbsenceDocument.created_at)):
        m.setdefault(d.absence_id, []).append(d)
    return m


@router.post("/absences", status_code=201)
def create_absence(b: AbsenceIn, c=Depends(current)):
    if b.typ not in ABSENCE_TYPES:
        raise HTTPException(422, "ungültige Art")
    if b.bis < b.von:
        raise HTTPException(422, "bis liegt vor von")
    with tenant_session(c["tid"]) as s:
        target = b.user_id or uid(c)
        can_manage(s, c, target)
        locked(s, b.von, b.bis)
        if s.scalar(select(Absence.id).where(Absence.user_id == target, Absence.status != "abgelehnt", Absence.von <= b.bis, Absence.bis >= b.von)):
            raise HTTPException(409, "Im Zeitraum gibt es bereits eine Abwesenheit")
        # Krankmeldung wirkt sofort; Urlaub etc. brauchen Genehmigung, außer die Leitung trägt selbst ein
        direkt = b.typ == "krank" or (target != uid(c) and roles(c) & APPROVER) or roles(c) & {"leitung", "admin"}
        a = Absence(tenant_id=tid(c), user_id=target, typ=b.typ, von=b.von, bis=b.bis, kommentar=b.kommentar,
                    status="genehmigt" if direkt else "beantragt", erfasst_von=uid(c))
        s.add(a); s.flush()
        audit(s, c, "absence", a.id, "create", neu={"typ": a.typ, "von": str(a.von), "bis": str(a.bis), "status": a.status})
        if a.status == "beantragt":  # Leitung per Mail informieren
            me = s.get(User, uid(c))
            mails = [u.email for u in s.scalars(select(User).where(User.aktiv)) if set(u.roles.split(",")) & {"leitung", "admin"}]
            notify(mails, f"Antrag: {me.name} {a.typ} {a.von:%d.%m.}–{a.bis:%d.%m.%Y}", f"{me.name} beantragt {a.typ} vom {a.von:%d.%m.%Y} bis {a.bis:%d.%m.%Y}.\n\nBitte unter Freigaben genehmigen oder ablehnen: {BASE_URL}")
        return a_out(a)


@router.get("/absences")
def absences(frm: date, to: date, user: uuid.UUID | None = None, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        target = user or uid(c)
        can_manage(s, c, target)
        q = select(Absence).where(Absence.user_id == target, Absence.von <= to, Absence.bis >= frm).order_by(Absence.von)
        al = list(s.scalars(q)); dm = docs_of(s, [a.id for a in al])
        return [a_out(a, docs=dm.get(a.id, ())) for a in al]


@router.get("/absences/pending")
def pending_absences(c=Depends(current)):
    if not roles(c) & APPROVER:
        raise HTTPException(403)
    with tenant_session(c["tid"]) as s:
        q = select(Absence, User.name).join(User, User.id == Absence.user_id).where(Absence.status == "beantragt").order_by(Absence.von)
        if not roles(c) & {"leitung", "admin"}:
            q = q.where(User.team_id == s.get(User, uid(c)).team_id)
        rows = list(s.execute(q)); dm = docs_of(s, [a.id for a, _ in rows])
        return [a_out(a, n, dm.get(a.id, ())) for a, n in rows]


class Decision(BaseModel):
    kommentar: str | None = None


def decide(aid, c, status, kommentar):
    if not roles(c) & APPROVER:
        raise HTTPException(403)
    with tenant_session(c["tid"]) as s:
        a = s.get(Absence, aid)
        if not a:
            raise HTTPException(404)
        can_manage(s, c, a.user_id)
        locked(s, a.von, a.bis)
        if a.status != "beantragt":
            raise HTTPException(409, "bereits entschieden")
        if a.user_id == uid(c) and not roles(c) & {"leitung", "admin"}:
            raise HTTPException(403, "Eigene Anträge entscheidet die Leitung")
        a.status = status
        if status == "abgelehnt":  # Grund für die Antragsteller:in sichtbar
            a.kommentar = f"{a.kommentar + ' · ' if a.kommentar else ''}Abgelehnt: {kommentar}"
        audit(s, c, "absence", a.id, status, kommentar=kommentar)
        u = s.get(User, a.user_id)
        notify([u.email], f"Dein Antrag wurde {status}", f"{a.typ} {a.von:%d.%m.%Y}–{a.bis:%d.%m.%Y}: {status}." + (f"\nGrund: {kommentar}" if kommentar else ""))
        return a_out(a)


@router.post("/absences/{aid}/approve")
def approve_absence(aid: uuid.UUID, b: Decision = Decision(), c=Depends(current)):
    return decide(aid, c, "genehmigt", b.kommentar)


@router.post("/absences/{aid}/reject")
def reject_absence(aid: uuid.UUID, b: Decision, c=Depends(current)):
    if not (b.kommentar or "").strip():
        raise HTTPException(422, "Ablehnung braucht einen Kommentar")
    return decide(aid, c, "abgelehnt", b.kommentar)


@router.delete("/absences/{aid}", status_code=204)
def delete_absence(aid: uuid.UUID, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        a = s.get(Absence, aid)
        if not a:
            raise HTTPException(404)
        can_manage(s, c, a.user_id)
        locked(s, a.von, a.bis)
        if a.user_id == uid(c) and a.status == "genehmigt" and not roles(c) & {"leitung", "admin"}:
            raise HTTPException(409, "Genehmigte Abwesenheiten kann nur die Leitung stornieren")
        audit(s, c, "absence", a.id, "delete", alt={"typ": a.typ, "von": str(a.von), "bis": str(a.bis), "status": a.status})
        s.delete(a)


# ---------------- Feiertage / Schließtage
def easter(y: int) -> date:
    a, b, cc = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    g = (b - (b + 8) // 25 + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = cc // 4, cc % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    n = h + l - 7 * m + 114
    return date(y, n // 31, n % 31 + 1)


def feiertage_at(y: int) -> list[tuple[date, str]]:
    o = easter(y)
    return sorted([(date(y, 1, 1), "Neujahr"), (date(y, 1, 6), "Heilige Drei Könige"), (o + timedelta(1), "Ostermontag"),
                   (date(y, 5, 1), "Staatsfeiertag"), (o + timedelta(39), "Christi Himmelfahrt"), (o + timedelta(50), "Pfingstmontag"),
                   (o + timedelta(60), "Fronleichnam"), (date(y, 8, 15), "Mariä Himmelfahrt"), (date(y, 10, 26), "Nationalfeiertag"),
                   (date(y, 11, 1), "Allerheiligen"), (date(y, 12, 8), "Mariä Empfängnis"), (date(y, 12, 25), "Christtag"),
                   (date(y, 12, 26), "Stefanitag")])


class CalIn(BaseModel):
    typ: str = "schliesstag"
    datum: date
    bundesland: str | None = None
    bezeichnung: str


def cal_out(x): return {"id": x.id, "typ": x.typ, "datum": x.datum, "bundesland": x.bundesland, "bezeichnung": x.bezeichnung}


@router.get("/calendar")
def calendar(jahr: int, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        q = select(CalendarException).where(CalendarException.datum.between(date(jahr, 1, 1), date(jahr, 12, 31))).order_by(CalendarException.datum)
        return [cal_out(x) for x in s.scalars(q)]


@router.post("/calendar", status_code=201)
def add_calendar(b: CalIn, c=MGR):
    if b.typ not in ("feiertag", "schliesstag") or (b.bundesland and b.bundesland not in LAENDER):
        raise HTTPException(422, "ungültige Angaben")
    with tenant_session(c["tid"]) as s:
        if s.scalar(select(CalendarException.id).where(CalendarException.datum == b.datum, CalendarException.typ == b.typ,
                                                       CalendarException.bundesland.is_(b.bundesland) if b.bundesland is None else CalendarException.bundesland == b.bundesland)):
            raise HTTPException(409, "Eintrag existiert bereits")
        x = CalendarException(tenant_id=tid(c), **b.model_dump()); s.add(x); s.flush()
        return cal_out(x)


@router.post("/calendar/generate-feiertage")
def generate(jahr: int, c=MGR):
    """Gesetzliche Feiertage Österreich (bundesweit) für ein Jahr; bereits vorhandene werden übersprungen."""
    if not 2000 <= jahr <= 2100:
        raise HTTPException(422, "Jahr")
    with tenant_session(c["tid"]) as s:
        have = {x for x in s.scalars(select(CalendarException.datum).where(CalendarException.typ == "feiertag", CalendarException.bundesland.is_(None)))}
        new = [(d, n) for d, n in feiertage_at(jahr) if d not in have]
        for d, n in new:
            s.add(CalendarException(tenant_id=tid(c), typ="feiertag", datum=d, bundesland=None, bezeichnung=n))
        return {"neu": len(new)}


@router.delete("/calendar/{cid}", status_code=204)
def del_calendar(cid: uuid.UUID, c=MGR):
    with tenant_session(c["tid"]) as s:
        x = s.get(CalendarException, cid)
        if not x:
            raise HTTPException(404)
        s.delete(x)


# ---------------- Schulferien
class FerienIn(BaseModel):
    bundesland: str
    bezeichnung: str
    von: date
    bis: date


def f_out(x): return {"id": x.id, "bundesland": x.bundesland, "bezeichnung": x.bezeichnung, "von": x.von, "bis": x.bis}


@router.get("/school-holidays")
def school_holidays(jahr: int, bundesland: str | None = None, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        q = select(SchoolHoliday).where(SchoolHoliday.von <= date(jahr, 12, 31), SchoolHoliday.bis >= date(jahr, 1, 1)).order_by(SchoolHoliday.von)
        if bundesland:
            q = q.where(SchoolHoliday.bundesland == bundesland)
        return [f_out(x) for x in s.scalars(q)]


@router.post("/school-holidays", status_code=201)
def add_ferien(b: FerienIn, c=MGR):
    if b.bundesland not in LAENDER or b.bis < b.von:
        raise HTTPException(422, "ungültige Angaben")
    with tenant_session(c["tid"]) as s:
        x = SchoolHoliday(tenant_id=tid(c), **b.model_dump()); s.add(x); s.flush()
        return f_out(x)


@router.delete("/school-holidays/{fid}", status_code=204)
def del_ferien(fid: uuid.UUID, c=MGR):
    with tenant_session(c["tid"]) as s:
        x = s.get(SchoolHoliday, fid)
        if not x:
            raise HTTPException(404)
        s.delete(x)


# ---------------- Krankmeldung & Co. (Datei zur Abwesenheit): Person selbst und Vorgesetzte
@router.post("/absences/{aid}/documents", status_code=201)
async def upload_absence_doc(aid: uuid.UUID, req: Request, name: str, c=Depends(current)):
    data = await req.body()
    if not data or len(data) > MAX_DOC:
        raise HTTPException(413 if data else 422, "Datei leer oder größer als 10 MB")
    mime = next((m for k, m in MAGIC.items() if data.startswith(k)), None)
    if not mime:
        raise HTTPException(422, "Nur PDF, PNG oder JPG")
    with tenant_session(c["tid"]) as s:
        a = s.get(Absence, aid)
        if not a:
            raise HTTPException(404)
        can_manage(s, c, a.user_id)
        locked(s, a.von, a.bis)
        d = AbsenceDocument(tenant_id=tid(c), absence_id=aid, name=name[:200], mime=mime, size=len(data), data=data, uploaded_by=uid(c))
        s.add(d); s.flush()
        audit(s, c, "absence", a.id, "dokument", neu={"name": d.name})
        return {"id": d.id, "name": d.name}


@router.get("/absence-documents/{did}")
def get_absence_doc(did: uuid.UUID, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        d = s.get(AbsenceDocument, did)
        if not d:
            raise HTTPException(404)
        can_manage(s, c, s.get(Absence, d.absence_id).user_id)
        fn = d.name.replace('"', "")
        return Response(d.data, media_type=d.mime, headers={"Content-Disposition": f'attachment; filename="{fn}"', "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.delete("/absence-documents/{did}", status_code=204)
def delete_absence_doc(did: uuid.UUID, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        d = s.get(AbsenceDocument, did)
        if not d:
            raise HTTPException(404)
        a = s.get(Absence, d.absence_id)
        can_manage(s, c, a.user_id)
        locked(s, a.von, a.bis)
        audit(s, c, "absence", a.id, "dokument_geloescht", alt={"name": d.name})
        s.delete(d)
