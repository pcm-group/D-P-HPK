"""Jahreskonto mit Prognose, Übertrag/Auszahlung, Monatsabschluss."""
import uuid
from datetime import date, timedelta
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import exists, or_, select

from .auth import current, require
from .db import tenant_session
from .models import AuditLog, DaySheet, Entry, MonthLock, TimeCarryover, User
from .sheets import audit, uid as me_id
from .zeit import cfg_at, compute_range, may_see, target

router = APIRouter()
MGR = Depends(require("leitung", "admin"))


def blocking(d: "DaySheet"):
    """Nicht freigegeben und echt in Arbeit: leere offene Blätter (nur angeschaut) blockieren den Abschluss nicht."""
    return (DaySheet.status != "freigegeben") & or_(DaySheet.status != "offen", exists().where(Entry.day_sheet_id == DaySheet.id, Entry.aktiv))


def is_locked(s, y, m) -> bool:
    return s.scalar(select(MonthLock.id).where(MonthLock.jahr == y, MonthLock.monat == m)) is not None


def assert_open(s, *dates):
    for d in {(x.year, x.month) for x in dates}:
        if is_locked(s, *d):
            raise HTTPException(409, f"Der Monat {d[1]:02d}/{d[0]} ist abgeschlossen. Die Leitung kann ihn mit Begründung wieder öffnen.")


def assert_open_range(s, von: date, bis: date):
    d, ds = von.replace(day=1), []
    while d <= bis:
        ds.append(d); d = (d + timedelta(32)).replace(day=1)
    assert_open(s, *ds)


@router.get("/time/year")
def year(jahr: int, user: str | None = None, c=Depends(current)):
    """Stand = Übertrag + Saldo bis heute. Prognose 31.12. = Übertrag + Saldo des Gesamtjahres − Auszahlung, unter der Annahme,
    dass künftige Arbeitstage zum Soll gearbeitet werden; genehmigter Zeitausgleich/Urlaub/Feiertage sind eingerechnet."""
    with tenant_session(c["tid"]) as s:
        uid = target(c, user); may_see(s, c, uid)
        full = compute_range(s, uid, date(jahr, 1, 1), date(jahr, 12, 31))
        today = date.today()
        co = s.scalar(select(TimeCarryover).where(TimeCarryover.user_id == uid, TimeCarryover.jahr == jahr))
        ue, au = (co.uebertrag_min, co.auszahlung_min) if co else (0, 0)
        months = []
        for m in range(1, 13):
            rows = [r for r in full["days"] if r["datum"].month == m and r["counted"]]
            ist = sum(r["ist"] or 0 for r in rows); soll = sum(r["soll_min"] or 0 for r in rows)
            months.append({"monat": m, "ist_min": ist, "soll_min": soll, "saldo_min": ist - soll, "locked": is_locked(s, jahr, m)})
        past = [r for r in full["days"] if r["counted"] and r["datum"] <= today]
        stand = ue + sum((r["ist"] or 0) - (r["soll_min"] or 0) for r in past)
        prog = ue + full["summary"]["saldo_min"] - au
        cfg = cfg_at(s, today)
        warn = None
        if cfg["saldo_plus_max_h"] and prog > cfg["saldo_plus_max_h"] * 60:
            warn = f"Prognose liegt über der Obergrenze von {cfg['saldo_plus_max_h']} h"
        if cfg["saldo_minus_max_h"] and prog < -cfg["saldo_minus_max_h"] * 60:
            warn = f"Prognose liegt unter der Untergrenze von −{cfg['saldo_minus_max_h']} h"
        s_ = full["summary"]
        return {"jahr": jahr, "uebertrag_min": ue, "auszahlung_min": au, "ist_min": s_["ist_min"], "soll_min": s_["soll_min"],
                "stand_min": stand, "prognose_min": prog, "warnung": warn, "km": s_["km"], "km_geld": s_["km_geld"],
                "tage_fehlen": s_["tage_fehlen"], "soll_konfiguriert": s_["soll_konfiguriert"], "months": months}


class CarryIn(BaseModel):
    jahr: int
    uebertrag_min: int = 0
    auszahlung_min: int = 0


@router.put("/users/{user_id}/carryover")
def put_carryover(user_id: uuid.UUID, b: CarryIn, c=MGR):
    if b.auszahlung_min < 0:
        raise HTTPException(422, "Auszahlung kann nicht negativ sein")
    with tenant_session(c["tid"]) as s:
        if not s.get(User, user_id):
            raise HTTPException(404)
        co = s.scalar(select(TimeCarryover).where(TimeCarryover.user_id == user_id, TimeCarryover.jahr == b.jahr))
        alt = co and {"uebertrag_min": co.uebertrag_min, "auszahlung_min": co.auszahlung_min}
        if not co:
            co = TimeCarryover(tenant_id=uuid.UUID(c["tid"]), user_id=user_id, jahr=b.jahr); s.add(co)
        co.uebertrag_min, co.auszahlung_min = b.uebertrag_min, b.auszahlung_min
        s.flush()
        audit(s, c, "time_carryover", co.id, "set", alt=alt, neu={"uebertrag_min": b.uebertrag_min, "auszahlung_min": b.auszahlung_min})
        return {"ok": True}


# ---- Monatsabschluss
@router.get("/months/{jahr}/{monat}")
def month_status(jahr: int, monat: int, c=Depends(require("leitung", "admin", "lohnverrechnung"))):
    with tenant_session(c["tid"]) as s:
        von = date(jahr, monat, 1); bis = (von + timedelta(32)).replace(day=1) - timedelta(1)
        rows = s.execute(select(DaySheet.status, User.name).join(User, User.id == DaySheet.user_id).where(DaySheet.datum.between(von, bis))).all()
        offen = [n for st, n in s.execute(select(DaySheet.status, User.name).join(User, User.id == DaySheet.user_id).where(DaySheet.datum.between(von, bis), blocking(DaySheet)))]
        lock = s.scalar(select(MonthLock).where(MonthLock.jahr == jahr, MonthLock.monat == monat))
        return {"jahr": jahr, "monat": monat, "geschlossen": lock is not None, "blaetter": len(rows),
                "nicht_freigegeben": len(offen), "betroffen": sorted(set(offen))}


@router.post("/months/{jahr}/{monat}/close")
def close_month(jahr: int, monat: int, c=MGR):
    with tenant_session(c["tid"]) as s:
        if is_locked(s, jahr, monat):
            raise HTTPException(409, "Monat ist bereits abgeschlossen")
        von = date(jahr, monat, 1); bis = (von + timedelta(32)).replace(day=1) - timedelta(1)
        n = len(s.scalars(select(DaySheet.id).where(DaySheet.datum.between(von, bis), blocking(DaySheet))).all())
        if n:
            raise HTTPException(409, f"{n} Tagesblatt/-blätter sind noch nicht freigegeben")
        lk = MonthLock(tenant_id=uuid.UUID(c["tid"]), jahr=jahr, monat=monat, closed_by=me_id(c)); s.add(lk); s.flush()
        audit(s, c, "month", lk.id, "close", neu={"jahr": jahr, "monat": monat})
        return {"geschlossen": True}


class Reopen(BaseModel):
    grund: str


@router.post("/months/{jahr}/{monat}/open")
def reopen_month(jahr: int, monat: int, b: Reopen, c=MGR):
    if not b.grund.strip():
        raise HTTPException(422, "Wiedereröffnen braucht eine Begründung")
    with tenant_session(c["tid"]) as s:
        lk = s.scalar(select(MonthLock).where(MonthLock.jahr == jahr, MonthLock.monat == monat))
        if not lk:
            raise HTTPException(409, "Monat ist nicht abgeschlossen")
        audit(s, c, "month", lk.id, "reopen", alt={"jahr": jahr, "monat": monat}, kommentar=b.grund)
        s.delete(lk)
        return {"geschlossen": False}
