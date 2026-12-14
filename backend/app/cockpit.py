"""Leitungs-Cockpit: Soll/Ist je Therapeut und Woche, Ampeln, Prognosen, Auswertungen als Excel.
Rechnet pro Therapeut einmal das Gesamtjahr (compute_range) und leitet alles daraus ab.
# ponytail: kein Cache, ~1 s je 10 Therapeuten; time_accounts-Cache wenn es spürbar langsam wird. Plan-Spalte folgt mit dem Planer."""
import io
from datetime import date
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import func, select

from .auth import require
from .db import tenant_session
from .models import Assignment, DaySheet, PlanRun, WeekPlan, SchoolHoliday, TherapistParam, TimeCarryover, User
from .sheets import uid as me_id
from .zeit import cfg_at, compute_range, param_at

router = APIRouter()
VIEW = Depends(require("teamleitung", "leitung", "admin"))
ABS = ("krank", "urlaub", "fortbildung", "zeitausgleich", "sonstiges")


def users_in_scope(s, c, team):
    q = select(User).where(User.aktiv).order_by(User.name)
    if not set(c["roles"].split(",")) & {"leitung", "admin"}:  # Teamleitung sieht nur ihr Team
        t = s.get(User, me_id(c)).team_id
        if not t:
            raise HTTPException(403, "Kein Team zugeordnet")
        team = t
    if team:
        q = q.where(User.team_id == team)
    return [u for u in s.scalars(q) if "therapeut" in u.roles.split(",")]


def plan_week(s, user_id, on, p):
    """Standardwoche aus dem zuletzt freigegebenen Plan, der am Stichtag gilt (None = kein Plan)."""
    wp = s.scalars(select(WeekPlan).join(PlanRun, PlanRun.id == WeekPlan.plan_run_id).where(
        WeekPlan.user_id == user_id, PlanRun.status == "freigegeben", PlanRun.gueltig_ab <= on).order_by(PlanRun.gueltig_ab.desc()).limit(1)).first()
    if not wp:
        return None
    asg = list(s.scalars(select(Assignment).where(Assignment.week_plan_id == wp.id)))
    mn = lambda t: t.hour * 60 + t.minute
    return {"arbeit_min": sum(mn(a.bis) - mn(a.von) for a in asg), "fahrt_min": sum(a.fahrt_min or 0 for a in asg), "km": round(sum(a.fahrt_km or 0 for a in asg), 1),
            "termine": len(asg), "soll_min": round(p.soll_h_woche * 60) if p else None}


def build(s, c, frm: date, to: date, team):
    if frm.year != to.year or to < frm:
        raise HTTPException(422, "Zeitraum muss in einem Kalenderjahr liegen")
    jahr, today = frm.year, date.today()
    cfg = cfg_at(s, today); thr = cfg["cockpit_abweichung_pct"]
    rows = []
    for u in users_in_scope(s, c, team):
        full = compute_range(s, u.id, date(jahr, 1, 1), date(jahr, 12, 31))["days"]
        co = s.scalar(select(TimeCarryover).where(TimeCarryover.user_id == u.id, TimeCarryover.jahr == jahr))
        ue, au = (co.uebertrag_min, co.auszahlung_min) if co else (0, 0)
        saldo = lambda upto=None: ue + sum((r["ist"] or 0) - (r["soll_min"] or 0) for r in full if r["counted"] and (upto is None or r["datum"] < upto))
        win = [r for r in full if frm <= r["datum"] <= to]
        cnt = [r for r in win if r["counted"]]
        soll, ist = sum(r["soll_min"] or 0 for r in cnt), sum(r["ist"] or 0 for r in cnt)
        p = param_at(s, u.id, today)
        weeks = {}
        for r in cnt:
            w = weeks.setdefault(r["datum"].isocalendar()[1], {"kw": r["datum"].isocalendar()[1], "soll_min": 0, "ist_min": 0})
            w["soll_min"] += r["soll_min"] or 0; w["ist_min"] += r["ist"] or 0
        fer = None
        if p:
            fer = s.scalar(select(func.min(SchoolHoliday.von)).where(SchoolHoliday.bundesland == p.bundesland, SchoolHoliday.von > today, SchoolHoliday.von <= date(jahr, 12, 31)))
        prog_end = saldo() - au
        row = {
            "user_id": u.id, "name": u.name, "team_id": u.team_id, "soll_konfiguriert": p is not None and all(r["soll_min"] is not None for r in cnt),
            "soll_min": soll, "ist_min": ist, "abw_min": ist - soll, "abw_pct": round((ist - soll) / soll * 100, 1) if soll else None,
            "vorlaeufig_min": sum(r["gesamt_min"] for r in win if r["kind"] == "blatt" and r["ist"] is None),
            "wartet": sum(1 for r in win if r["status"] == "eingereicht"), "abgelehnt": sum(1 for r in win if r["status"] == "abgelehnt"),
            "fehlen": sum(1 for r in win if r["kind"] == "fehlt"),
            "tage": {a: sum(1 for r in win if r["kind"] == "abwesenheit" and r["abw_typ"] == a) for a in ABS} | {"feiertag": sum(1 for r in win if r["kind"] == "feiertag")},
            "km": round(sum(r.get("km", 0) for r in win if r["kind"] == "blatt" and r["ist"] is not None), 1),
            "km_geld": round(sum(r.get("km_geld", 0) for r in win), 2),
            "fahrzeit_min": sum(r.get("fahrzeit_min", 0) for r in win if r["kind"] == "blatt" and r["ist"] is not None),
            "termine": sum(r.get("arbeit_n", 0) for r in win if r["kind"] == "blatt"), "ausfaelle": sum(r.get("ausfall_n", 0) for r in win if r["kind"] == "blatt"),
            "uebertrag_min": ue, "stand_min": saldo(today) if today.year == jahr else saldo(), "prognose_ende_min": prog_end,
            "ferienbeginn": fer, "prognose_ferien_min": saldo(fer) if fer else None,
            "weeks": sorted(weeks.values(), key=lambda w: w["kw"]), "plan": plan_week(s, u.id, to, p),
        }
        row["ausfall_pct"] = round(row["ausfaelle"] / row["termine"] * 100, 1) if row["termine"] else None
        warn = []
        lim_p, lim_m = cfg["saldo_plus_max_h"] * 60, cfg["saldo_minus_max_h"] * 60
        if lim_p and prog_end > lim_p: warn.append("Prognose über Obergrenze")
        if lim_m and prog_end < -lim_m: warn.append("Prognose unter Untergrenze")
        rot = row["fehlen"] > 0 or (row["abw_pct"] is not None and abs(row["abw_pct"]) > thr)
        gelb = row["wartet"] > 0 or row["abgelehnt"] > 0 or bool(warn)
        row["warnungen"] = warn
        row["ampel"] = "rot" if rot else "gelb" if gelb else "gruen"
        rows.append(row)
    tot = {k: sum(r[k] for r in rows) for k in ("soll_min", "ist_min", "abw_min", "wartet", "fehlen", "km")}
    tot["ampel"] = {a: sum(1 for r in rows if r["ampel"] == a) for a in ("rot", "gelb", "gruen")}
    return {"rows": rows, "total": tot, "schwelle_pct": thr}


@router.get("/cockpit/overview")
def overview(frm: date, to: date, team: str | None = None, c=VIEW):
    import uuid
    with tenant_session(c["tid"]) as s:
        return build(s, c, frm, to, uuid.UUID(team) if team else None)


def h(m): return round(m / 60, 2)


REPORTS = {
    "soll-ist": ("Soll-Ist", ["Name", "Soll (h)", "Ist (h)", "Abweichung (h)", "Abweichung (%)", "Vorläufig (h)", "Tage ohne Blatt", "Wartet auf Freigabe"],
                 lambda r: [r["name"], h(r["soll_min"]), h(r["ist_min"]), h(r["abw_min"]), r["abw_pct"], h(r["vorlaeufig_min"]), r["fehlen"], r["wartet"]]),
    "salden": ("Salden", ["Name", "Übertrag (h)", "Stand heute (h)", "Prognose Jahresende (h)", "Nächster Ferienbeginn", "Prognose Ferienbeginn (h)", "Warnung"],
               lambda r: [r["name"], h(r["uebertrag_min"]), h(r["stand_min"]), h(r["prognose_ende_min"]), r["ferienbeginn"] and r["ferienbeginn"].strftime("%d.%m.%Y"),
                          r["prognose_ferien_min"] is not None and h(r["prognose_ferien_min"]) or None, "; ".join(r["warnungen"])]),
    "abwesenheiten": ("Abwesenheiten", ["Name", "Krankenstand (Tage)", "Urlaub (Tage)", "Fortbildung (Tage)", "Zeitausgleich (Tage)", "Feiertage (Tage)"],
                      lambda r: [r["name"], r["tage"]["krank"], r["tage"]["urlaub"], r["tage"]["fortbildung"], r["tage"]["zeitausgleich"], r["tage"]["feiertag"]]),
    "ausfaelle": ("Ausfälle", ["Name", "Termine", "Ausfälle", "Ausfallquote (%)"], lambda r: [r["name"], r["termine"], r["ausfaelle"], r["ausfall_pct"]]),
    "fahrleistung": ("Fahrleistung", ["Name", "Kilometer", "Fahrzeit (h)", "Kilometergeld (EUR)"],
                     lambda r: [r["name"], r["km"], h(r["fahrzeit_min"]), r["km_geld"]]),
}


@router.get("/cockpit/report.xlsx")
def report(typ: str, frm: date, to: date, team: str | None = None, c=VIEW):
    import uuid
    from openpyxl import Workbook
    from openpyxl.styles import Font
    if typ not in REPORTS:
        raise HTTPException(422, "unbekannter Bericht")
    with tenant_session(c["tid"]) as s:
        data = build(s, c, frm, to, uuid.UUID(team) if team else None)
    title, cols, fn = REPORTS[typ]
    wb = Workbook(); ws = wb.active; ws.title = title
    ws.append([f"{title} {frm:%d.%m.%Y} – {to:%d.%m.%Y}"]); ws["A1"].font = Font(bold=True, size=13)
    ws.append(cols)
    for cell in ws[2]:
        cell.font = Font(bold=True)
    for r in data["rows"]:
        ws.append(fn(r))
    ws.column_dimensions["A"].width = 26
    for col in "BCDEFGH":
        ws.column_dimensions[col].width = 20
    ws.freeze_panes = "B3"
    buf = io.BytesIO(); wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{title}_{frm:%Y-%m-%d}_{to:%Y-%m-%d}.xlsx"', "Cache-Control": "no-store"})
