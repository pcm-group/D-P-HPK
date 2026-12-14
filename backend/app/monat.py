"""Monatsablauf: Tage bleiben bis zur Einreichung frei änderbar; am Monatsende reicht die Therapeutin den ganzen Monat ein.
Die Leitung gibt den Monat frei oder lehnt einzelne Tage mit Grund ab; abgelehnte Tage sind wieder bearbeitbar und werden erneut eingereicht."""
import uuid
from datetime import date, timedelta
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from .abschluss import assert_open, is_locked
from .auth import current, require
from .cockpit import users_in_scope
from .db import tenant_session
from .models import AuditLog, DaySheet, Entry, Signature
from .sheets import audit, load_sheet, uid
from .zeit import compute_range, load_params, may_see, param_of, soll_min

router = APIRouter()
WT = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]


def bounds(jahr, monat):
    if not (1 <= monat <= 12 and 2000 <= jahr <= 2100):
        raise HTTPException(422, "ungültiger Monat")
    first = date(jahr, monat, 1)
    return first, (first + timedelta(32)).replace(day=1) - timedelta(1)


def month_state(s, user_id, jahr, monat):
    first, last = bounds(jahr, monat)
    today = date.today()
    rng = {r["datum"]: r for r in compute_range(s, user_id, first, last)["days"]}
    params = load_params(s, user_id)
    sheets = {d.datum: d for d in s.scalars(select(DaySheet).where(DaySheet.user_id == user_id, DaySheet.datum.between(first, last)))}
    days, issues, to_submit = [], [], []
    for i in range((last - first).days + 1):
        d = first + timedelta(i)
        sh, row = sheets.get(d), rng.get(d)
        soll = soll_min(param_of(params, d), d)
        ents = list(s.scalars(select(Entry).where(Entry.day_sheet_id == sh.id, Entry.aktiv))) if sh else []
        unsigned = sum(1 for e in ents if e.typ == "arbeit" and not e.ausfall and not s.scalar(select(Signature.id).where(Signature.entry_id == e.id)))
        frei = row is not None and row["kind"] in ("abwesenheit", "feiertag")  # Abwesenheit/Feiertag braucht kein Blatt
        needs = bool(soll) and not frei and (d < today or (d == last and today >= last))
        problem = None
        if sh and ents and sh.status in ("offen", "abgelehnt") and unsigned:
            problem = f"{unsigned} Unterschrift(en) fehlen"
        elif needs and not ents and not (sh and sh.status in ("eingereicht", "freigegeben")):
            problem = "kein Tagesblatt"
        ablehnung = None
        if sh and sh.status == "abgelehnt":
            a = s.scalar(select(AuditLog).where(AuditLog.objekt_id == sh.id, AuditLog.aktion == "abgelehnt").order_by(AuditLog.created_at.desc()).limit(1))
            ablehnung = a and a.kommentar
        if sh and ents and sh.status in ("offen", "abgelehnt"):
            to_submit.append(sh)
        if problem:
            issues.append({"datum": d, "problem": problem})
        days.append({"datum": d, "wt": WT[d.weekday()], "soll_min": soll, "kind": row["kind"] if row else None, "label": row.get("label") if row else None,
                     "sheet_id": sh.id if sh else None, "status": sh.status if sh else None, "eintraege": len(ents), "problem": problem, "ablehnung": ablehnung})
    locked = is_locked(s, jahr, monat)
    nur_abgelehnte = bool(to_submit) and all(x.status == "abgelehnt" for x in to_submit)
    grund = None
    if locked:
        grund = "Der Monat ist abgeschlossen."
    elif not to_submit:
        grund = "Nichts einzureichen."
    elif issues:
        grund = f"{len(issues)} Tag(e) unvollständig."
    elif today < last and not nur_abgelehnte:
        grund = f"Der Monat kann ab dem {last:%d.%m.}, dem letzten Tag, eingereicht werden. Bis dahin sind alle Tage änderbar."
    cnt = {k: sum(1 for d in days if d["status"] == k) for k in ("offen", "eingereicht", "freigegeben", "abgelehnt")}
    return {"jahr": jahr, "monat": monat, "gesperrt": locked, "einreichbar": grund is None, "grund": grund, "zaehler": cnt,
            "tage": days, "offen_zum_einreichen": len(to_submit), "luecken": issues, "_sheets": to_submit}


@router.get("/time/month")
def month(jahr: int, monat: int, user: str | None = None, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        u = uuid.UUID(user) if user else uid(c)
        may_see(s, c, u)
        return {k: v for k, v in month_state(s, u, jahr, monat).items() if k != "_sheets"}


class MonthIn(BaseModel):
    jahr: int
    monat: int


@router.post("/time/month/submit")
def submit_month(b: MonthIn, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        st = month_state(s, uid(c), b.jahr, b.monat)
        if not st["einreichbar"]:
            raise HTTPException(422, st["grund"])
        for sh in st["_sheets"]:
            sh.status = "eingereicht"
            audit(s, c, "day_sheet", sh.id, "submit", kommentar="Monatseinreichung")
        return {"eingereicht": len(st["_sheets"])}


class ApproveMonth(BaseModel):
    user_id: uuid.UUID
    jahr: int
    monat: int


@router.post("/approvals/month")
def approve_month(b: ApproveMonth, c=Depends(current)):
    """Alle eingereichten Tage des Monats freigeben (einzelne Tage lassen sich vorher ablehnen)."""
    first, last = bounds(b.jahr, b.monat)
    with tenant_session(c["tid"]) as s:
        n = 0
        for sh in s.scalars(select(DaySheet).where(DaySheet.user_id == b.user_id, DaySheet.datum.between(first, last), DaySheet.status == "eingereicht")):
            load_sheet(s, c, sh.id, approver=True)  # Rolle/Team prüfen
            assert_open(s, sh.datum)
            sh.status = "freigegeben"
            audit(s, c, "day_sheet", sh.id, "freigegeben", kommentar="Monatsfreigabe")
            n += 1
        return {"freigegeben": n}


@router.get("/cockpit/months")
def team_months(jahr: int, monat: int, team: str | None = None, c=Depends(require("teamleitung", "leitung", "admin"))):
    """Monatsstand aller Therapeut:innen im Bereich: Tage als Farbstreifen, Lücken, offene Freigaben. ponytail: pro Person ein Monatslauf (~30 Abfragen), bei sehr großen Teams cachen."""
    with tenant_session(c["tid"]) as s:
        out = []
        for u in users_in_scope(s, c, uuid.UUID(team) if team else None):
            if not load_params(s, u.id):
                continue
            st = month_state(s, u.id, jahr, monat)
            out.append({"user_id": u.id, "name": u.name, "zaehler": st["zaehler"], "luecken": len(st["luecken"]), "einreichbar": st["einreichbar"],
                        "tage": [{"datum": t["datum"], "status": t["status"], "problem": t["problem"], "kind": t["kind"], "soll_min": t["soll_min"], "eintraege": t["eintraege"], "label": t["label"]} for t in st["tage"]]})
        return out
