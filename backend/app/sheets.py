"""Tagesblatt-Logik: Einträge, Unterschrift, Einreichen, Freigabe, Änderung nach Unterschrift (neue Version + Pflichtkommentar)."""
import hashlib, uuid
from datetime import date, time
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select

from .auth import current
from .db import tenant_session
from .models import AuditLog, Client, ClientTherapist, DaySheet, Entry, Location, Substitution, Signature, Trip, User, Vehicle

router = APIRouter()


def assert_open(s, *dates):  # Monatsabschluss: spät importiert, vermeidet Zirkelimport
    from .abschluss import assert_open as a
    a(s, *dates)
APPROVER = {"teamleitung", "leitung", "admin"}
EDITABLE = ("offen", "abgelehnt")


def roles(c): return set(c["roles"].split(","))
def uid(c): return uuid.UUID(c["sub"])


def audit(s, c, typ, oid, aktion, alt=None, neu=None, kommentar=None):
    s.add(AuditLog(tenant_id=uuid.UUID(c["tid"]), objekt_typ=typ, objekt_id=oid, aktion=aktion,
                   alt=alt, neu=neu, kommentar=kommentar, user_id=uid(c)))


def load_sheet(s, c, sid, approver=False) -> DaySheet:
    d = s.get(DaySheet, sid)
    if not d:
        raise HTTPException(404)
    if approver:
        if not roles(c) & APPROVER:
            raise HTTPException(403)
        if "teamleitung" in roles(c) and not roles(c) & {"leitung", "admin"}:  # Teamleitung: nur eigenes Team
            me, owner = s.get(User, uid(c)), s.get(User, d.user_id)
            if not me.team_id or me.team_id != owner.team_id:
                raise HTTPException(403)
    elif d.user_id != uid(c) and not roles(c) & APPROVER:
        raise HTTPException(404)  # Therapeuten sehen nur eigene Blätter
    return d


def snap(e: Entry, t: Trip | None):
    return {"typ": e.typ, "von": str(e.von), "bis": str(e.bis), "location_id": str(e.location_id or ""), "name": e.name,
            "km": t.km if t else None}


def check_vehicle(s, vid, owner_id):
    if vid:
        v = s.get(Vehicle, vid)
        if not v or v.user_id != owner_id or not v.aktiv:
            raise HTTPException(422, "Fahrzeug gehört nicht zu diesem Therapeuten oder ist deaktiviert")


def apply_client(s, owner_id, loc_id, data: dict, datum=None):
    """Klient gewählt: muss dem Therapeuten zugeteilt sein und zum Arbeitspunkt passen; Kürzel wird übernommen."""
    cid = data.get("client_id")
    if not cid:
        return
    cl = s.get(Client, cid)
    ok = cl and cl.aktiv and (s.scalar(select(ClientTherapist.id).where(ClientTherapist.client_id == cid, ClientTherapist.user_id == owner_id))
                              or (datum and s.scalar(select(Substitution.id).where(Substitution.client_id == cid, Substitution.vertretung_user_id == owner_id, Substitution.datum == datum, Substitution.status == "bestaetigt"))))
    if not ok:
        raise HTTPException(422, "Klient ist diesem Therapeuten nicht zugeteilt")
    if loc_id and cl.location_id != loc_id:
        raise HTTPException(422, "Klient gehört zu einem anderen Arbeitspunkt")
    data["name"] = cl.kuerzel
    data["location_id"] = cl.location_id


def check_times(s, sheet_id, von, bis, ignore=None):
    if von and bis:
        if bis <= von:
            raise HTTPException(422, "bis muss nach von liegen")
        for o in s.scalars(select(Entry).where(Entry.day_sheet_id == sheet_id, Entry.aktiv, Entry.ausfall.is_(None), Entry.id != ignore)):
            if o.von and o.bis and von < o.bis and o.von < bis:
                raise HTTPException(422, f"Überschneidung mit {o.typ} {o.von:%H:%M}–{o.bis:%H:%M}")


def detail(s, d: DaySheet, alle=False):
    q = select(Entry).where(Entry.day_sheet_id == d.id).order_by(Entry.von, Entry.reihenfolge, Entry.version)
    out = []
    for e in s.scalars(q):
        if not (e.aktiv or alle):
            continue
        t = s.scalar(select(Trip).where(Trip.entry_id == e.id))
        sg = s.scalar(select(Signature).where(Signature.entry_id == e.id))
        out.append({"id": e.id, "typ": e.typ, "von": e.von, "bis": e.bis, "location_id": e.location_id, "name": e.name, "client_id": e.client_id, "doku": e.doku, "ausfall": e.ausfall, "ausfall_kurzfristig": e.ausfall_kurzfristig,
                    "ausfall_ersatz": e.ausfall_ersatz, "ausfall_ersatz_datum": e.ausfall_ersatz_datum, "vertretung_fuer": e.vertretung_fuer_id and s.get(User, e.vertretung_fuer_id).name,
                    "version": e.version, "aktiv": e.aktiv, "nachtraeglich": e.nachtraeglich,
                    "trip": t and {"start_location_id": t.start_location_id, "ziel_location_id": t.ziel_location_id,
                                   "km": t.km, "km_stand": t.km_stand, "zweck": t.zweck, "vehicle_id": t.vehicle_id},
                    "signed": bool(sg), "signer_name": sg and sg.signer_name, "signed_at": sg and sg.signed_at})
    from .zeit import sheet_calc
    ab = d.status == "abgelehnt" and s.scalar(select(AuditLog).where(AuditLog.objekt_id == d.id, AuditLog.aktion == "abgelehnt").order_by(AuditLog.created_at.desc()).limit(1))
    return {"id": d.id, "datum": d.datum, "status": d.status, "user_id": d.user_id, "ablehnung": ab.kommentar if ab else None, "entries": out, "calc": sheet_calc(s, d)}


@router.post("/day-sheets/open")
def open_sheet(datum: date, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        d = s.scalar(select(DaySheet).where(DaySheet.user_id == uid(c), DaySheet.datum == datum))
        if not d:
            d = DaySheet(tenant_id=uuid.UUID(c["tid"]), user_id=uid(c), datum=datum); s.add(d); s.flush()
        return detail(s, d)


@router.get("/day-sheets")
def list_sheets(frm: date, to: date, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        q = select(DaySheet).where(DaySheet.datum.between(frm, to)).order_by(DaySheet.datum)
        if not roles(c) & APPROVER:
            q = q.where(DaySheet.user_id == uid(c))
        return [{"id": d.id, "datum": d.datum, "status": d.status, "user_id": d.user_id} for d in s.scalars(q)]


@router.get("/day-sheets/{sid}")
def get_sheet(sid: uuid.UUID, alle: bool = False, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        return detail(s, load_sheet(s, c, sid), alle)


class TripIn(BaseModel):
    start_location_id: uuid.UUID | None = None
    ziel_location_id: uuid.UUID | None = None
    km: float
    km_stand: int | None = None
    zweck: str | None = None
    vehicle_id: uuid.UUID | None = None


class EntryIn(BaseModel):
    id: uuid.UUID | None = None  # vom Offline-Client vergeben: macht Wiederholungen idempotent
    typ: str  # weg|arbeit|heim
    von: time | None = None
    bis: time | None = None
    location_id: uuid.UUID | None = None
    name: str | None = None
    client_id: uuid.UUID | None = None
    doku: str | None = None
    trip: TripIn | None = None


@router.post("/day-sheets/{sid}/entries", status_code=201)
def add_entry(sid: uuid.UUID, b: EntryIn, c=Depends(current)):
    if b.typ not in ("weg", "arbeit", "heim"):
        raise HTTPException(422, "typ")
    if b.typ == "weg" and not b.trip:
        raise HTTPException(422, "Weg braucht Fahrt-Daten (km)")
    with tenant_session(c["tid"]) as s:
        d = load_sheet(s, c, sid)
        if b.id and (old := s.get(Entry, b.id)) and old.day_sheet_id == sid:
            return {"id": old.id}  # Wiederholung desselben Offline-Eintrags: schon angekommen
        assert_open(s, d.datum)
        if d.status not in EDITABLE:
            raise HTTPException(409, f"Tagesblatt ist {d.status}")
        check_times(s, sid, b.von, b.bis)
        if b.trip:
            check_vehicle(s, b.trip.vehicle_id, d.user_id)
        n = len(s.scalars(select(Entry.id).where(Entry.day_sheet_id == sid)).all())
        data = b.model_dump(exclude={"trip"}, exclude_none=False)
        if data["id"] is None:
            del data["id"]
        apply_client(s, d.user_id, b.location_id, data, d.datum)
        e = Entry(tenant_id=uuid.UUID(c["tid"]), day_sheet_id=sid, reihenfolge=n, **data)
        s.add(e); s.flush()
        if b.trip:
            s.add(Trip(tenant_id=e.tenant_id, entry_id=e.id, **b.trip.model_dump()))
        audit(s, c, "entry", e.id, "create", neu=snap(e, None))
        return {"id": e.id}


class EntryPatch(BaseModel):
    von: time | None = None
    bis: time | None = None
    location_id: uuid.UUID | None = None
    name: str | None = None
    client_id: uuid.UUID | None = None
    trip: TripIn | None = None
    kommentar: str | None = None  # Pflicht nach Unterschrift


def load_entry(s, c, eid):
    e = s.get(Entry, eid)
    if not e:
        raise HTTPException(404)
    return e, load_sheet(s, c, e.day_sheet_id)


@router.patch("/entries/{eid}")
def patch_entry(eid: uuid.UUID, b: EntryPatch, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        e, d = load_entry(s, c, eid)
        assert_open(s, d.datum)
        if not e.aktiv:
            raise HTTPException(409, "alte Version")
        t = s.scalar(select(Trip).where(Trip.entry_id == e.id))
        signed = s.scalar(select(Signature).where(Signature.entry_id == e.id)) is not None
        ch = b.model_dump(exclude_unset=True, exclude={"kommentar", "trip"})
        if ch.get("client_id"):
            apply_client(s, d.user_id, ch.get("location_id", e.location_id), ch, d.datum)
        von, bis = ch.get("von", e.von), ch.get("bis", e.bis)
        check_times(s, d.id, von, bis, ignore=e.id)
        if b.trip:
            check_vehicle(s, b.trip.vehicle_id, d.user_id)
        alt = snap(e, t)
        if signed:
            if not (b.kommentar or "").strip():
                raise HTTPException(422, "Änderung nach Unterschrift braucht einen Kommentar")
            e.aktiv = False  # alte Version bleibt sichtbar, neue Version ersetzt sie
            n = Entry(tenant_id=e.tenant_id, day_sheet_id=e.day_sheet_id, typ=e.typ, reihenfolge=e.reihenfolge, von=e.von,
                      bis=e.bis, location_id=e.location_id, name=e.name, client_id=e.client_id, version=e.version + 1, nachtraeglich=True, vorgaenger_id=e.id)
            for k, v in ch.items():
                setattr(n, k, v)
            s.add(n); s.flush()
            tp = b.trip or (t and TripIn(**{k: getattr(t, k) for k in ("start_location_id", "ziel_location_id", "km", "km_stand", "zweck", "vehicle_id")}))
            if tp:
                s.add(Trip(tenant_id=e.tenant_id, entry_id=n.id, **tp.model_dump()))
            if d.status not in EDITABLE:
                d.status = "eingereicht"  # eingereichte/freigegebene Tage gehen zurück in die Freigabe; offene/abgelehnte bleiben beim Einreichen des Monats
            audit(s, c, "entry", n.id, "change_after_signature", alt=alt, neu=snap(n, None), kommentar=b.kommentar)
            return {"id": n.id, "version": n.version}
        if d.status not in EDITABLE:
            raise HTTPException(409, f"Tagesblatt ist {d.status}")
        for k, v in ch.items():
            setattr(e, k, v)
        if b.trip:
            if t:
                for k, v in b.trip.model_dump().items():
                    setattr(t, k, v)
            else:
                s.add(Trip(tenant_id=e.tenant_id, entry_id=e.id, **b.trip.model_dump()))
        audit(s, c, "entry", e.id, "update", alt=alt, neu=snap(e, t), kommentar=b.kommentar)
        return {"id": e.id, "version": e.version}


class DokuIn(BaseModel):
    text: str


@router.put("/entries/{eid}/doku")
def set_doku(eid: uuid.UUID, b: DokuIn, c=Depends(current)):
    """Dokumentation ist Freitext und kein Teil der unterschriebenen Zeitdaten: auch nach Unterschrift und Freigabe änderbar (bis der Monat abgeschlossen ist), jede Änderung wird im Audit-Log festgehalten."""
    if len(b.text) > 5000:
        raise HTTPException(422, "Dokumentation max. 5000 Zeichen")
    with tenant_session(c["tid"]) as s:
        e, d = load_entry(s, c, eid)
        assert_open(s, d.datum)
        if not e.aktiv:
            raise HTTPException(409, "Eintrag wurde ersetzt")
        audit(s, c, "entry", e.id, "doku", alt={"doku": e.doku}, neu={"doku": b.text})
        e.doku = b.text.strip() or None
        return {"ok": True}


@router.delete("/entries/{eid}", status_code=204)
def delete_entry(eid: uuid.UUID, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        e, d = load_entry(s, c, eid)
        assert_open(s, d.datum)
        if d.status not in EDITABLE or s.scalar(select(Signature).where(Signature.entry_id == eid)):
            raise HTTPException(409, "unterschriebene oder eingereichte Einträge sind gesperrt")
        t = s.scalar(select(Trip).where(Trip.entry_id == eid))
        audit(s, c, "entry", eid, "delete", alt=snap(e, t))
        if t:
            s.delete(t)
        s.flush(); s.delete(e)


class SignIn(BaseModel):
    image: str
    signer_name: str
    erfasst_am: str | None = None  # Offline unterschrieben: Zeitpunkt auf dem Gerät (ISO), wird nur vermerkt, signed_at bleibt Serverzeit


@router.post("/entries/{eid}/signature", status_code=201)
def sign(eid: uuid.UUID, b: SignIn, req: Request, c=Depends(current)):
    if not b.image.startswith("data:image/png;base64,") or len(b.image) > 400_000:
        raise HTTPException(422, "Unterschrift ungültig")
    with tenant_session(c["tid"]) as s:
        e, d = load_entry(s, c, eid)
        assert_open(s, d.datum)
        if e.typ != "arbeit" or not (e.von and e.bis and e.name) or not e.aktiv or e.ausfall:
            raise HTTPException(422, "nur vollständige Arbeitspunkte (von, bis, Klient) können unterschrieben werden")
        if s.scalar(select(Signature).where(Signature.entry_id == eid)):
            raise HTTPException(409, "bereits unterschrieben")
        h = hashlib.sha256(f"{e.location_id}|{d.datum}|{e.von}|{e.bis}|{b.signer_name}".encode()).hexdigest()
        s.add(Signature(tenant_id=e.tenant_id, entry_id=eid, image=b.image, signer_name=b.signer_name, data_hash=h,
                        device=(req.headers.get("user-agent", "")[:240] + (f" | offline unterschrieben {b.erfasst_am[:30]}" if b.erfasst_am else ""))[:300]))
        audit(s, c, "entry", eid, "sign", neu={"hash": h, "signer": b.signer_name} | ({"offline_erfasst_am": b.erfasst_am[:30]} if b.erfasst_am else {}))
        return {"hash": h}


@router.get("/approvals/pending")
def pending(c=Depends(current)):
    if not roles(c) & APPROVER:
        raise HTTPException(403)
    with tenant_session(c["tid"]) as s:
        q = select(DaySheet, User.name, User.id).join(User, User.id == DaySheet.user_id).where(DaySheet.status == "eingereicht")
        if not roles(c) & {"leitung", "admin"}:
            q = q.where(User.team_id == s.get(User, uid(c)).team_id)
        return [{"id": d.id, "datum": d.datum, "user": n, "user_id": u} for d, n, u in s.execute(q.order_by(User.name, DaySheet.datum))]


class Decision(BaseModel):
    kommentar: str | None = None


def decide(sid, c, status, kommentar):
    with tenant_session(c["tid"]) as s:
        d = load_sheet(s, c, sid, approver=True)
        assert_open(s, d.datum)
        if d.status != "eingereicht":
            raise HTTPException(409, "nicht eingereicht")
        d.status = status
        audit(s, c, "day_sheet", d.id, status, kommentar=kommentar)
        return {"status": d.status}


@router.post("/day-sheets/{sid}/approve")
def approve(sid: uuid.UUID, b: Decision = Decision(), c=Depends(current)):
    return decide(sid, c, "freigegeben", b.kommentar)


@router.post("/day-sheets/{sid}/reject")
def reject(sid: uuid.UUID, b: Decision, c=Depends(current)):
    if not (b.kommentar or "").strip():
        raise HTTPException(422, "Ablehnung braucht einen Kommentar")
    return decide(sid, c, "abgelehnt", b.kommentar)


@router.get("/day-sheets/{sid}/audit")
def sheet_audit(sid: uuid.UUID, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        d = load_sheet(s, c, sid)
        ids = [d.id] + list(s.scalars(select(Entry.id).where(Entry.day_sheet_id == sid)))
        q = select(AuditLog).where(AuditLog.objekt_id.in_(ids)).order_by(AuditLog.created_at)
        return [{"aktion": a.aktion, "typ": a.objekt_typ, "alt": a.alt, "neu": a.neu, "kommentar": a.kommentar,
                 "user_id": a.user_id, "ts": a.created_at} for a in s.scalars(q)]


# ---------------- Ausfälle (Klient fehlt): Auswahlliste, Ersatz, Wegpunkt
GRUENDE = {"patient_krank": "Klient krank", "abgesagt": "Klient hat abgesagt", "nicht_angetroffen": "Klient nicht angetroffen", "verschoben": "Termin verschoben"}


class CancelIn(BaseModel):
    grund: str
    kurzfristig: bool = False
    ersatz: str = "offen"  # einsatz|heimarbeit|offen; bei verschoben automatisch termin
    ersatz_datum: date | None = None
    weg_entry_id: uuid.UUID | None = None  # Fahrt, die dadurch entfällt (nicht bei „nicht angetroffen“: dort bleibt der Weg)
    kommentar: str | None = None  # nur Auswahlgründe, keine Diagnose


@router.post("/entries/{eid}/cancel")
def cancel_entry(eid: uuid.UUID, b: CancelIn, c=Depends(current)):
    if b.grund not in GRUENDE:
        raise HTTPException(422, "Grund nur aus der Auswahlliste")
    ersatz = "termin" if b.grund == "verschoben" else b.ersatz
    if ersatz not in ("einsatz", "heimarbeit", "termin", "offen"):
        raise HTTPException(422, "ungültiger Ersatz")
    if b.grund == "verschoben" and not b.ersatz_datum:
        raise HTTPException(422, "Bei „verschoben“ ist der Ersatztermin (Datum) Pflicht")
    if b.grund == "nicht_angetroffen" and b.weg_entry_id:
        raise HTTPException(422, "Bei „nicht angetroffen“ bleibt der Wegpunkt erhalten")
    with tenant_session(c["tid"]) as s:
        e, d = load_entry(s, c, eid)
        assert_open(s, d.datum)
        if d.status not in EDITABLE:
            raise HTTPException(409, f"Tagesblatt ist {d.status}")
        if e.typ != "arbeit" or not e.aktiv or e.ausfall:
            raise HTTPException(409, "nur ein aktiver Arbeitspunkt kann ausfallen")
        if s.scalar(select(Signature.id).where(Signature.entry_id == eid)):
            raise HTTPException(409, "Unterschriebene Termine sind nicht ausgefallen. Änderung nur mit Kommentar über „Bearbeiten“.")
        e.ausfall, e.ausfall_kurzfristig, e.ausfall_ersatz, e.ausfall_ersatz_datum = b.grund, b.kurzfristig, ersatz, b.ersatz_datum if ersatz == "termin" else None
        if b.weg_entry_id:
            w = s.get(Entry, b.weg_entry_id)
            if not w or w.day_sheet_id != d.id or w.typ != "weg" or not w.aktiv or w.ausfall:
                raise HTTPException(422, "ungültiger Wegpunkt")
            w.ausfall = b.grund
        if ersatz == "heimarbeit" and e.von and e.bis:
            n = len(s.scalars(select(Entry.id).where(Entry.day_sheet_id == d.id)).all())
            s.add(Entry(tenant_id=e.tenant_id, day_sheet_id=d.id, typ="heim", reihenfolge=n, von=e.von, bis=e.bis, name=f"Ersatz-Heimarbeit {e.name or ''}".strip()))
        audit(s, c, "entry", e.id, "cancel", neu={"grund": b.grund, "kurzfristig": b.kurzfristig, "ersatz": ersatz, "weg": str(b.weg_entry_id or "")}, kommentar=b.kommentar)
        return {"ausfall": e.ausfall, "ersatz": ersatz}


@router.delete("/entries/{eid}/cancel", status_code=204)
def uncancel_entry(eid: uuid.UUID, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        e, d = load_entry(s, c, eid)
        assert_open(s, d.datum)
        if d.status not in EDITABLE or not e.ausfall:
            raise HTTPException(409, "kein Ausfall zurücknehmbar")
        grund = e.ausfall
        for w in s.scalars(select(Entry).where(Entry.day_sheet_id == d.id, Entry.typ == "weg", Entry.ausfall == grund)):
            w.ausfall = None  # Fahrten mit gleichem Ausfallgrund kommen mit zurück
        for h in s.scalars(select(Entry).where(Entry.day_sheet_id == d.id, Entry.typ == "heim", Entry.von == e.von, Entry.bis == e.bis, Entry.name.like("Ersatz-Heimarbeit%"))):
            s.delete(h)
        e.ausfall = e.ausfall_ersatz = e.ausfall_ersatz_datum = None; e.ausfall_kurzfristig = False
        audit(s, c, "entry", e.id, "uncancel", alt={"grund": grund})


@router.get("/entries/{eid}/nearby")
def nearby(eid: uuid.UUID, c=Depends(current)):
    """Ersatz-Vorschläge: eigene Klienten an anderen Arbeitspunkten, die an dem Tag noch keinen Termin haben; nach Entfernung, sofern Koordinaten gepflegt sind."""
    import math
    with tenant_session(c["tid"]) as s:
        e, d = load_entry(s, c, eid)
        here = s.get(Location, e.location_id) if e.location_id else None
        done = set(s.scalars(select(Entry.client_id).where(Entry.day_sheet_id == d.id, Entry.aktiv, Entry.ausfall.is_(None), Entry.client_id.is_not(None))))
        rows = s.execute(select(Client, Location).join(Location, Location.id == Client.location_id).join(ClientTherapist, ClientTherapist.client_id == Client.id)
                         .where(ClientTherapist.user_id == d.user_id, Client.aktiv, Client.id != (e.client_id or uuid.UUID(int=0)))).all()
        out = []
        for cl, loc in rows:
            if cl.id in done or loc.id == e.location_id:
                continue
            km = None
            if here and here.lat is not None and loc.lat is not None:
                p1, p2 = math.radians(here.lat), math.radians(loc.lat)
                a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(loc.lon - here.lon) / 2) ** 2
                km = round(12742 * math.asin(math.sqrt(a)), 1)  # Luftlinie; Straßen-km kommen mit dem Routing
            out.append({"client_id": cl.id, "kuerzel": cl.kuerzel, "location_id": loc.id, "location": loc.name, "km": km})
        return sorted(out, key=lambda x: (x["km"] is None, x["km"] or 0, x["kuerzel"]))
