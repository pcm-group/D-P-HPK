"""Klienten (nur Kürzel) je Arbeitspunkt, mit Bescheid und Auftrag. Therapeuten sehen nur die ihnen zugeteilten Klienten;
Teamleitung/Leitung/Admin sehen alle. Pflege (anlegen, Bescheide, Zuteilung): Leitung/Admin."""
import uuid
from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .auth import current, require
from .db import tenant_session
from .models import DaySheet, Entry, Client, ClientDecision, ClientDocument, ClientTherapist, TextBlock, User
from .sheets import roles, uid

router = APIRouter()
MGR = Depends(require("leitung", "admin"))
SEES_ALL = {"teamleitung", "leitung", "admin"}


def tid(c): return uuid.UUID(c["tid"])


def assigned_ids(s, user_id):
    """Zugeteilte Klienten plus Klienten, für die man in den letzten/nächsten 14 Tagen als Vertretung bestätigt ist."""
    from datetime import timedelta
    from .models import Substitution
    t = date.today()
    ids = set(s.scalars(select(ClientTherapist.client_id).where(ClientTherapist.user_id == user_id)))
    return ids | set(s.scalars(select(Substitution.client_id).where(Substitution.vertretung_user_id == user_id, Substitution.status == "bestaetigt",
                                                                    Substitution.datum.between(t - timedelta(14), t + timedelta(14)))))


def may_see_client(s, c, client_id):
    if roles(c) & SEES_ALL or client_id in assigned_ids(s, uid(c)):
        return
    raise HTTPException(404)  # nicht zugeteilt = existiert für den Therapeuten nicht


def d_out(d): return {"id": d.id, "bescheid_nr": d.bescheid_nr, "kostentraeger": d.kostentraeger, "leistung": d.leistung, "durchfuehrung": d.durchfuehrung,
                      "einheiten_woche": d.einheiten_woche, "dauer_min": d.dauer_min, "gueltig_von": d.gueltig_von, "gueltig_bis": d.gueltig_bis}


def current_decisions(ds, on: date):
    return [d for d in ds if (not d.gueltig_von or d.gueltig_von <= on) and (not d.gueltig_bis or d.gueltig_bis >= on)]


def c_out(s, cl, with_decisions=True):
    out = {"id": cl.id, "kuerzel": cl.kuerzel, "location_id": cl.location_id, "aktiv": cl.aktiv, "notiz": cl.notiz,
           "zeitfenster_tage": [int(x) for x in cl.zeitfenster_tage.split(",") if x], "zeit_von": cl.zeit_von and cl.zeit_von.strftime("%H:%M"),
           "zeit_bis": cl.zeit_bis and cl.zeit_bis.strftime("%H:%M"), "bezug_user_id": cl.bezug_user_id, "quali": cl.quali, "ferien_modus": cl.ferien_modus}
    if with_decisions:
        ds = list(s.scalars(select(ClientDecision).where(ClientDecision.client_id == cl.id).order_by(ClientDecision.gueltig_von.desc().nullslast())))
        out["decisions"] = [d_out(d) for d in ds]
        out["documents"] = [{"id": x.id, "name": x.name, "mime": x.mime, "size": x.size, "decision_id": x.decision_id}
                            for x in s.scalars(select(ClientDocument).where(ClientDocument.client_id == cl.id).order_by(ClientDocument.created_at))]
        out["aktuell"] = [d_out(d) for d in current_decisions(ds, date.today())]
    return out


@router.get("/clients")
def clients(location_id: uuid.UUID | None = None, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        q = select(Client).order_by(Client.kuerzel)
        if location_id:
            q = q.where(Client.location_id == location_id)
        if not roles(c) & SEES_ALL:
            q = q.where(Client.id.in_(assigned_ids(s, uid(c))))
        tm = {}
        for cid, t in s.execute(select(ClientTherapist.client_id, ClientTherapist.user_id)):
            tm.setdefault(cid, []).append(t)
        return [c_out(s, x) | {"therapeuten": tm.get(x.id, [])} for x in s.scalars(q)]


@router.get("/clients/{cid}")
def client(cid: uuid.UUID, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        may_see_client(s, c, cid)
        cl = s.get(Client, cid)
        if not cl:
            raise HTTPException(404)
        out = c_out(s, cl)
        out["therapeuten"] = list(s.scalars(select(ClientTherapist.user_id).where(ClientTherapist.client_id == cid)))
        return out


class ClientIn(BaseModel):
    kuerzel: str
    location_id: uuid.UUID
    aktiv: bool = True
    notiz: str | None = None
    zeitfenster_tage: list[int] = [1, 2, 3, 4, 5]
    zeit_von: str | None = None
    zeit_bis: str | None = None
    bezug_user_id: uuid.UUID | None = None
    quali: str | None = None
    ferien_modus: str = "durch"


def plan_fields(b: ClientIn) -> dict:
    from datetime import time as _t
    def t(x):
        if not x:
            return None
        try:
            return _t(*map(int, x.split(":")[:2]))
        except Exception:
            raise HTTPException(422, "Uhrzeit im Format HH:MM")
    tage = sorted(set(b.zeitfenster_tage))
    if not tage or set(tage) - set(range(1, 8)) or b.ferien_modus not in ("durch", "pausiert"):
        raise HTTPException(422, "ungültige Planungsangaben")
    von, bis = t(b.zeit_von), t(b.zeit_bis)
    if von and bis and bis <= von:
        raise HTTPException(422, "Zeitfenster: bis liegt vor von")
    return {"zeitfenster_tage": ",".join(map(str, tage)), "zeit_von": von, "zeit_bis": bis, "bezug_user_id": b.bezug_user_id,
            "quali": (b.quali or "").strip().lower() or None, "ferien_modus": b.ferien_modus}


@router.post("/clients", status_code=201)
def create_client(b: ClientIn, c=MGR):
    with tenant_session(c["tid"]) as s:
        cl = Client(tenant_id=tid(c), kuerzel=b.kuerzel.strip(), location_id=b.location_id, aktiv=b.aktiv, notiz=b.notiz, **plan_fields(b))
        s.add(cl)
        try:
            s.flush()
        except IntegrityError:
            raise HTTPException(409, "Dieses Kürzel gibt es schon")
        return c_out(s, cl)


@router.patch("/clients/{cid}")
def patch_client(cid: uuid.UUID, b: ClientIn, c=MGR):
    with tenant_session(c["tid"]) as s:
        cl = s.get(Client, cid)
        if not cl:
            raise HTTPException(404)
        cl.kuerzel, cl.location_id, cl.aktiv, cl.notiz = b.kuerzel.strip(), b.location_id, b.aktiv, b.notiz
        for k_, v in plan_fields(b).items():
            setattr(cl, k_, v)
        try:
            s.flush()
        except IntegrityError:
            raise HTTPException(409, "Dieses Kürzel gibt es schon")
        return c_out(s, cl)


class DecisionIn(BaseModel):
    bescheid_nr: str | None = None
    kostentraeger: str | None = None
    leistung: str
    durchfuehrung: str | None = None
    einheiten_woche: float | None = None
    dauer_min: int | None = None
    gueltig_von: date | None = None
    gueltig_bis: date | None = None


def dec_check(b: DecisionIn):
    if not b.leistung.strip():
        raise HTTPException(422, "Leistung (was genau) ist Pflicht")
    if b.gueltig_von and b.gueltig_bis and b.gueltig_bis < b.gueltig_von:
        raise HTTPException(422, "gültig bis liegt vor gültig von")


@router.post("/clients/{cid}/decisions", status_code=201)
def add_decision(cid: uuid.UUID, b: DecisionIn, c=MGR):
    dec_check(b)
    with tenant_session(c["tid"]) as s:
        if not s.get(Client, cid):
            raise HTTPException(404)
        d = ClientDecision(tenant_id=tid(c), client_id=cid, **b.model_dump()); s.add(d); s.flush()
        return d_out(d)


@router.patch("/decisions/{did}")
def patch_decision(did: uuid.UUID, b: DecisionIn, c=MGR):
    dec_check(b)
    with tenant_session(c["tid"]) as s:
        d = s.get(ClientDecision, did)
        if not d:
            raise HTTPException(404)
        for k, v in b.model_dump().items():
            setattr(d, k, v)
        return d_out(d)


@router.delete("/decisions/{did}", status_code=204)
def del_decision(did: uuid.UUID, c=MGR):
    with tenant_session(c["tid"]) as s:
        d = s.get(ClientDecision, did)
        if not d:
            raise HTTPException(404)
        s.delete(d)


class Assign(BaseModel):
    user_ids: list[uuid.UUID]


@router.put("/clients/{cid}/therapists")
def assign(cid: uuid.UUID, b: Assign, c=MGR):
    with tenant_session(c["tid"]) as s:
        if not s.get(Client, cid):
            raise HTTPException(404)
        have = {x.user_id: x for x in s.scalars(select(ClientTherapist).where(ClientTherapist.client_id == cid))}
        want = set(b.user_ids)
        for u in want - set(have):
            if not s.get(User, u):
                raise HTTPException(422, "unbekannter Benutzer")
            s.add(ClientTherapist(tenant_id=tid(c), client_id=cid, user_id=u))
        for u in set(have) - want:
            s.delete(have[u])
        return {"ok": True}


# ---------------- Bescheid-Upload: jede:r mit Zugriff auf den Klienten darf lesen, hochladen/löschen nur Leitung/Admin
MAX_DOC = 10 * 1024 * 1024
MAGIC = {b"%PDF-": "application/pdf", b"\x89PNG": "image/png", b"\xff\xd8\xff": "image/jpeg"}


@router.post("/clients/{cid}/documents", status_code=201)
async def upload_doc(cid: uuid.UUID, req: Request, name: str, decision_id: uuid.UUID | None = None, c=MGR):
    """Rohe Datei im Body (ohne multipart); Typ wird an den ersten Bytes erkannt, nicht am Dateinamen."""
    data = await req.body()
    if not data or len(data) > MAX_DOC:
        raise HTTPException(413 if data else 422, "Datei leer oder größer als 10 MB")
    mime = next((m for k, m in MAGIC.items() if data.startswith(k)), None)
    if not mime:
        raise HTTPException(422, "Nur PDF, PNG oder JPG")
    with tenant_session(c["tid"]) as s:
        if not s.get(Client, cid):
            raise HTTPException(404)
        d = ClientDocument(tenant_id=uuid.UUID(c["tid"]), client_id=cid, decision_id=decision_id, name=name[:200], mime=mime, size=len(data), data=data, uploaded_by=uid(c))
        s.add(d); s.flush()
        return {"id": d.id, "name": d.name, "mime": d.mime, "size": d.size, "decision_id": d.decision_id}


@router.get("/documents/{did}")
def get_doc(did: uuid.UUID, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        d = s.get(ClientDocument, did)
        if not d:
            raise HTTPException(404)
        may_see_client(s, c, d.client_id)
        fn = d.name.replace('"', "")
        return Response(d.data, media_type=d.mime, headers={"Content-Disposition": f'attachment; filename="{fn}"', "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.delete("/documents/{did}", status_code=204)
def delete_doc(did: uuid.UUID, c=MGR):
    with tenant_session(c["tid"]) as s:
        d = s.get(ClientDocument, did)
        if not d:
            raise HTTPException(404)
        s.delete(d)


@router.get("/clients/{cid}/history")
def history(cid: uuid.UUID, limit: int = 3, c=Depends(current)):
    """Letzte Einheiten des Klienten mit Dokumentation, für alle zugeteilten Therapeuten (Übergabe, Vertretung)."""
    with tenant_session(c["tid"]) as s:
        may_see_client(s, c, cid)
        q = (select(Entry, DaySheet, User).join(DaySheet, DaySheet.id == Entry.day_sheet_id).join(User, User.id == DaySheet.user_id)
             .where(Entry.client_id == cid, Entry.aktiv, Entry.ausfall.is_(None), DaySheet.datum <= date.today()).order_by(DaySheet.datum.desc(), Entry.von.desc()).limit(min(max(limit, 1), 20)))
        return [{"datum": d.datum, "von": e.von, "bis": e.bis, "therapeut": u.name, "doku": e.doku} for e, d, u in s.execute(q)]


# ---------------- Textbausteine für die Dokumentation: alle lesen, Leitung/Admin pflegen
class BlockIn(BaseModel):
    titel: str
    text: str
    reihenfolge: int = 0


def b_out(b): return {"id": b.id, "titel": b.titel, "text": b.text, "reihenfolge": b.reihenfolge}


@router.get("/textblocks")
def blocks(c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        return [b_out(b) for b in s.scalars(select(TextBlock).order_by(TextBlock.reihenfolge, TextBlock.titel))]


@router.post("/textblocks", status_code=201)
def add_block(b: BlockIn, c=MGR):
    if not b.titel.strip() or not b.text.strip() or len(b.titel) > 60 or len(b.text) > 1000:
        raise HTTPException(422, "Titel (max. 60) und Text (max. 1000 Zeichen) sind Pflicht")
    with tenant_session(c["tid"]) as s:
        x = TextBlock(tenant_id=tid(c), titel=b.titel.strip(), text=b.text.strip(), reihenfolge=b.reihenfolge); s.add(x); s.flush()
        return b_out(x)


@router.patch("/textblocks/{bid}")
def patch_block(bid: uuid.UUID, b: BlockIn, c=MGR):
    if not b.titel.strip() or not b.text.strip() or len(b.titel) > 60 or len(b.text) > 1000:
        raise HTTPException(422, "Titel (max. 60) und Text (max. 1000 Zeichen) sind Pflicht")
    with tenant_session(c["tid"]) as s:
        x = s.get(TextBlock, bid)
        if not x:
            raise HTTPException(404)
        x.titel, x.text, x.reihenfolge = b.titel.strip(), b.text.strip(), b.reihenfolge
        return b_out(x)


@router.delete("/textblocks/{bid}", status_code=204)
def del_block(bid: uuid.UUID, c=MGR):
    with tenant_session(c["tid"]) as s:
        x = s.get(TextBlock, bid)
        if not x:
            raise HTTPException(404)
        s.delete(x)
