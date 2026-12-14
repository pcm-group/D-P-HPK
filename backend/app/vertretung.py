"""Vertretung: Fällt ein Therapeut aus (genehmigte Abwesenheit), braucht jeder seiner Klienten-Termine an diesen Arbeitstagen Ersatz.
Das System schlägt Vertretungen vor (eigenes Team zuerst, nicht selbst abwesend, kennt den Arbeitspunkt, geringste Tageslast); die Leitung bestätigt oder lässt den Termin entfallen.
# ponytail: ohne Standardwoche/Termine gibt es einen Bedarf je Klient und Tag, nicht je Uhrzeit; Qualifikation und Distanz kommen mit dem Planer."""
import uuid
from datetime import date, timedelta
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from .abschluss import assert_open
from .auth import current
from .db import tenant_session
from .klienten import SEES_ALL
from .models import Absence, Client, ClientTherapist, DaySheet, Entry, Location, Signature, Substitution, TherapistParam, User
from .sheets import APPROVER, audit, check_times, roles, uid
from .zeit import mins, param_of, load_params, soll_min

router = APIRouter()


def tid(c): return uuid.UUID(c["tid"])


def scope_users(s, c):
    """Teamleitung: nur Team, Leitung/Admin: alle."""
    if not roles(c) & APPROVER:
        raise HTTPException(403)
    if roles(c) & {"leitung", "admin"}:
        return None
    t = s.get(User, uid(c)).team_id
    if not t:
        raise HTTPException(403, "Kein Team zugeordnet")
    return {u for u in s.scalars(select(User.id).where(User.team_id == t))}


def day_load(s, user_id, d) -> int:
    es = s.execute(select(Entry.von, Entry.bis).join(DaySheet, DaySheet.id == Entry.day_sheet_id)
                   .where(DaySheet.user_id == user_id, DaySheet.datum == d, Entry.aktiv, Entry.ausfall.is_(None), Entry.typ == "arbeit")).all()
    return sum(mins(b) - mins(v) for v, b in es if v and b)


def candidates(s, orig: User, client: Client, d: date, absent_on_day: set, exclude=()):
    out = []
    for u in s.scalars(select(User).where(User.aktiv, User.id != orig.id)):
        if "therapeut" not in u.roles.split(",") or u.id in absent_on_day or u.id in exclude:
            continue
        p = param_of(load_params(s, u.id), d)
        if p and soll_min(p, d) == 0:  # arbeitet an dem Tag nicht
            continue
        knows = s.scalar(select(ClientTherapist.id).join(Client, Client.id == ClientTherapist.client_id)
                         .where(ClientTherapist.user_id == u.id, Client.location_id == client.location_id)) is not None
        same_team = bool(orig.team_id and u.team_id == orig.team_id)
        load = day_load(s, u.id, d)
        out.append({"user_id": u.id, "name": u.name, "gleiches_team": same_team, "kennt_arbeitspunkt": knows, "tageslast_min": load,
                    "_k": (not same_team, not knows, load)})
    out.sort(key=lambda x: x["_k"])
    for x in out:
        x.pop("_k")
    return out[:3]


@router.get("/substitutions/needed")
def needed(frm: date, to: date, c=Depends(current)):
    if (to - frm).days > 62:
        raise HTTPException(422, "Zeitraum zu groß")
    with tenant_session(c["tid"]) as s:
        allowed = scope_users(s, c)
        q = select(Absence).where(Absence.status == "genehmigt", Absence.von <= to, Absence.bis >= frm)
        absn = [a for a in s.scalars(q) if allowed is None or a.user_id in allowed]
        have = {(x.datum, x.client_id) for x in s.scalars(select(Substitution).where(Substitution.datum.between(frm, to)))}
        absent_by_day = {}
        for a in s.scalars(select(Absence).where(Absence.status == "genehmigt", Absence.von <= to, Absence.bis >= frm)):
            d = max(a.von, frm)
            while d <= min(a.bis, to):
                absent_by_day.setdefault(d, set()).add(a.user_id); d += timedelta(1)
        out = []
        for a in absn:
            orig = s.get(User, a.user_id); params = load_params(s, a.user_id)
            cl = list(s.scalars(select(Client).join(ClientTherapist, ClientTherapist.client_id == Client.id)
                                .where(ClientTherapist.user_id == a.user_id, Client.aktiv).order_by(Client.kuerzel)))
            d = max(a.von, frm)
            while d <= min(a.bis, to):
                if soll_min(param_of(params, d), d) != 0 and d.isoweekday() < 6:  # nur Arbeitstage
                    for k in cl:
                        if (d, k.id) not in have:
                            out.append({"datum": d, "client_id": k.id, "kuerzel": k.kuerzel, "location": s.get(Location, k.location_id).name,
                                        "original_user_id": orig.id, "original": orig.name, "grund": a.typ,
                                        "vorschlaege": candidates(s, orig, k, d, absent_by_day.get(d, set()))})
                d += timedelta(1)
        return sorted(out, key=lambda x: (x["datum"], x["original"], x["kuerzel"]))


class SubIn(BaseModel):
    datum: date
    client_id: uuid.UUID
    original_user_id: uuid.UUID
    vertretung_user_id: uuid.UUID | None = None  # None = Termin entfällt
    von: str | None = None
    bis: str | None = None


def parse_t(x):
    from datetime import time
    try:
        h, m = x.split(":")[:2]
        return time(int(h), int(m))
    except Exception:
        raise HTTPException(422, "Uhrzeit im Format HH:MM")


@router.post("/substitutions", status_code=201)
def create_sub(b: SubIn, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        allowed = scope_users(s, c)
        if allowed is not None and b.original_user_id not in allowed:
            raise HTTPException(403)
        assert_open(s, b.datum)
        cl = s.get(Client, b.client_id)
        if not cl or not s.scalar(select(ClientTherapist.id).where(ClientTherapist.client_id == cl.id, ClientTherapist.user_id == b.original_user_id)):
            raise HTTPException(422, "Klient gehört nicht zu diesem Therapeuten")
        if s.scalar(select(Substitution.id).where(Substitution.datum == b.datum, Substitution.client_id == b.client_id)):
            raise HTTPException(409, "Für diesen Termin gibt es schon eine Entscheidung")
        sub = Substitution(tenant_id=tid(c), datum=b.datum, client_id=b.client_id, original_user_id=b.original_user_id,
                           vertretung_user_id=b.vertretung_user_id, status="bestaetigt" if b.vertretung_user_id else "entfaellt")
        if b.vertretung_user_id:
            v = s.get(User, b.vertretung_user_id)
            if not v or not v.aktiv:
                raise HTTPException(422, "Vertretung unbekannt")
            if s.scalar(select(Absence.id).where(Absence.user_id == v.id, Absence.status == "genehmigt", Absence.von <= b.datum, Absence.bis >= b.datum)):
                raise HTTPException(409, f"{v.name} ist an diesem Tag selbst abwesend")
            if b.von and b.bis:  # Termin direkt ins Tagesblatt der Vertretung legen
                von, bis = parse_t(b.von), parse_t(b.bis)
                sh = s.scalar(select(DaySheet).where(DaySheet.user_id == v.id, DaySheet.datum == b.datum))
                if not sh:
                    sh = DaySheet(tenant_id=tid(c), user_id=v.id, datum=b.datum); s.add(sh); s.flush()
                if sh.status not in ("offen", "abgelehnt"):
                    raise HTTPException(409, f"Tagesblatt von {v.name} ist {sh.status}")
                check_times(s, sh.id, von, bis)
                n = len(s.scalars(select(Entry.id).where(Entry.day_sheet_id == sh.id)).all())
                e = Entry(tenant_id=tid(c), day_sheet_id=sh.id, typ="arbeit", reihenfolge=n, von=von, bis=bis, location_id=cl.location_id,
                          client_id=cl.id, name=cl.kuerzel, vertretung_fuer_id=b.original_user_id)
                s.add(e); s.flush()
                sub.entry_id, sub.von, sub.bis = e.id, von, bis
        s.add(sub); s.flush()
        audit(s, c, "substitution", sub.id, sub.status, neu={"datum": str(b.datum), "client": cl.kuerzel, "vertretung": str(b.vertretung_user_id or "")})
        return {"id": sub.id, "status": sub.status}


@router.get("/substitutions")
def list_subs(frm: date, to: date, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        q = select(Substitution).where(Substitution.datum.between(frm, to)).order_by(Substitution.datum)
        if not roles(c) & APPROVER:
            q = q.where(Substitution.vertretung_user_id == uid(c))
        names = {u.id: u.name for u in s.scalars(select(User))}
        ks = {k.id: k.kuerzel for k in s.scalars(select(Client))}
        return [{"id": x.id, "datum": x.datum, "status": x.status, "client": ks.get(x.client_id), "original": names.get(x.original_user_id),
                 "vertretung": names.get(x.vertretung_user_id), "von": x.von, "bis": x.bis} for x in s.scalars(q)]


@router.delete("/substitutions/{sid}", status_code=204)
def del_sub(sid: uuid.UUID, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        scope_users(s, c)
        x = s.get(Substitution, sid)
        if not x:
            raise HTTPException(404)
        assert_open(s, x.datum)
        if x.entry_id:
            e = s.get(Entry, x.entry_id)
            if e:
                if s.scalar(select(Signature.id).where(Signature.entry_id == e.id)):
                    raise HTTPException(409, "Termin ist schon unterschrieben")
                sh = s.get(DaySheet, e.day_sheet_id)
                if sh.status not in ("offen", "abgelehnt"):
                    raise HTTPException(409, f"Tagesblatt ist {sh.status}")
        audit(s, c, "substitution", x.id, "delete")
        ent = x.entry_id; s.delete(x); s.flush()
        if ent and (e := s.get(Entry, ent)):
            s.delete(e)
