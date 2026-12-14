"""Planer: Standardwoche je Therapeut automatisch vorschlagen (Planungslauf im Hintergrund), prüfen, anpassen, freigeben und in Tagesblätter ausrollen."""
import uuid
from datetime import date, time, timedelta
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from . import plancore as pc
from .abschluss import is_locked
from .auth import current
from .db import tenant_session
from .klienten import current_decisions
from .models import (Absence, Assignment, CalendarException, Client, ClientDecision, ClientTherapist, DaySheet, Entry, Location, PlanRun,
                     SchoolHoliday, TherapistParam, Trip, User, WeekPlan)
from .sheets import APPROVER, audit, roles, uid
from .zeit import param_of, load_params

router = APIRouter()


def tid(c): return uuid.UUID(c["tid"])
def mn(t: time) -> int: return t.hour * 60 + t.minute
def tm(m: int) -> time: return time(m // 60, m % 60)


def scope(s, c, team_id):
    if not roles(c) & APPROVER:
        raise HTTPException(403)
    if roles(c) & {"leitung", "admin"}:
        return team_id
    t = s.get(User, uid(c)).team_id
    if not t or (team_id and team_id != t):
        raise HTTPException(403)
    return t


def load_inputs(s, team_id, ab: date):
    """Therapeuten (mit Parametern am Stichtag) und planbare Klienten (aktiv, gültiger Bescheid mit Einheiten/Woche)."""
    ts, skipped = [], []
    for u in s.scalars(select(User).where(User.aktiv).order_by(User.name)):
        if "therapeut" not in u.roles.split(",") or (team_id and u.team_id != team_id):
            continue
        p = param_of(load_params(s, u.id), ab)
        if not p:
            skipped.append({"name": u.name, "grund": "kein Soll/Parameter hinterlegt"}); continue
        tage = {int(x) for x in p.tage.split(",") if x}
        ts.append(pc.T(id=str(u.id), name=u.name, tage=tage, von=mn(p.tag_von), bis=mn(p.tag_bis), soll_min=round(p.soll_h_woche * 60), max_punkte=p.max_punkte_tag,
                       max_km=p.max_km_tag, start=(p.start_lat, p.start_lon) if p.start_lat is not None and p.start_lon is not None else None,
                       quali={x for x in p.qualifikationen.split(",") if x}, team=str(u.team_id) if u.team_id else None))
    ids = {t.id for t in ts}
    cs, nope = [], []
    for cl in s.scalars(select(Client).where(Client.aktiv).order_by(Client.kuerzel)):
        loc = s.get(Location, cl.location_id)
        betreut = {str(x) for x in s.scalars(select(ClientTherapist.user_id).where(ClientTherapist.client_id == cl.id))}
        if team_id and not (betreut & ids) and str(loc.team_id) != str(team_id):
            continue
        ds = current_decisions(list(s.scalars(select(ClientDecision).where(ClientDecision.client_id == cl.id))), ab)
        d = next((x for x in ds if x.einheiten_woche), None)
        if not d:
            nope.append({"kuerzel": cl.kuerzel, "grund": "kein gültiger Bescheid mit Einheiten pro Woche"}); continue
        cs.append(pc.C(id=str(cl.id), kuerzel=cl.kuerzel, loc=(loc.lat, loc.lon) if loc.lat is not None and loc.lon is not None else None,
                       loc_team=str(loc.team_id) if loc.team_id else None, tage={int(x) for x in cl.zeitfenster_tage.split(",") if x},
                       von=mn(cl.zeit_von) if cl.zeit_von else None, bis=mn(cl.zeit_bis) if cl.zeit_bis else None,
                       n=max(1, round(d.einheiten_woche)), dauer=d.dauer_min or 60, bezug=str(cl.bezug_user_id) if cl.bezug_user_id else None,
                       betreut=betreut, quali=cl.quali))
    return ts, cs, skipped, nope


def run_plan(tenant, plan_id):
    """Hintergrundjob: eigene Transaktion, Ergebnis oder Fehlermeldung wird am Plan gespeichert."""
    try:
        with tenant_session(tenant) as s:
            pr = s.get(PlanRun, plan_id)
            ts, cs, skipped, nope = load_inputs(s, pr.team_id, pr.gueltig_ab)
            fixed = []
            if pr.basis_plan_id:
                for a, wp in s.execute(select(Assignment, WeekPlan).join(WeekPlan, WeekPlan.id == Assignment.week_plan_id).where(WeekPlan.plan_run_id == pr.basis_plan_id, Assignment.fixiert)):
                    fixed.append({"user": str(wp.user_id), "client": str(a.client_id), "day": a.wochentag, "von": a.von, "bis": a.bis})
            out, unplaced, kz = pc.solve(ts, cs, [{k: v for k, v in f.items()} for f in fixed], seconds=20)
            # fixierte Termine behalten ihre alte Uhrzeit nicht zwingend; sie werden mit neu berechnet, bleiben aber Tag und Therapeut treu
            by_user = {}
            for a in out:
                wp = by_user.get(a["user"])
                if not wp:
                    wp = WeekPlan(tenant_id=pr.tenant_id, plan_run_id=pr.id, user_id=uuid.UUID(a["user"])); s.add(wp); s.flush(); by_user[a["user"]] = wp
                s.add(Assignment(tenant_id=pr.tenant_id, week_plan_id=wp.id, client_id=uuid.UUID(a["client"]), wochentag=a["day"], von=tm(a["von"]), bis=tm(a["bis"]),
                                 fahrt_min=a["fahrt_min"], fahrt_km=a["fahrt_km"], fixiert=a["fixiert"], reihenfolge=a["order"]))
            for t in ts:  # Therapeuten ohne Termine bekommen trotzdem eine leere Woche (sichtbar im Plan)
                if t.id not in by_user:
                    s.add(WeekPlan(tenant_id=pr.tenant_id, plan_run_id=pr.id, user_id=uuid.UUID(t.id)))
            kz["nicht_planbar"] = unplaced; kz["uebersprungen_therapeuten"] = skipped; kz["uebersprungen_klienten"] = nope
            kz["therapeuten"] = {t.id: {"name": t.name, "soll_min": t.soll_min} for t in ts}
            pr.kennzahlen, pr.status = kz, "entwurf"
    except Exception as e:  # Fehler sichtbar machen, nicht verschlucken
        with tenant_session(tenant) as s:
            pr = s.get(PlanRun, plan_id); pr.status, pr.meldung = "fehler", str(e)[:500]


class PlanIn(BaseModel):
    gueltig_ab: date
    team_id: uuid.UUID | None = None
    basis_plan_id: uuid.UUID | None = None


@router.post("/plans", status_code=202)
def start(b: PlanIn, bg: BackgroundTasks, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        team = scope(s, c, b.team_id)
        pr = PlanRun(tenant_id=tid(c), gueltig_ab=b.gueltig_ab, team_id=team, basis_plan_id=b.basis_plan_id, erstellt_von=uid(c), status="laeuft")
        s.add(pr); s.flush()
        audit(s, c, "plan", pr.id, "start", neu={"gueltig_ab": str(b.gueltig_ab), "team": str(team or "")})
        pid = pr.id
    bg.add_task(run_plan, c["tid"], pid)
    return {"id": pid, "status": "laeuft"}


def p_out(pr): return {"id": pr.id, "gueltig_ab": pr.gueltig_ab, "team_id": pr.team_id, "status": pr.status, "meldung": pr.meldung, "created_at": pr.created_at}


@router.get("/plans")
def plans(c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        scope(s, c, None)
        q = select(PlanRun).order_by(PlanRun.created_at.desc()).limit(30)
        return [p_out(p) for p in s.scalars(q)]


def a_out(a, loc, cl):
    return {"id": a.id, "client_id": a.client_id, "kuerzel": cl.kuerzel, "location": loc.name, "lat": loc.lat, "lon": loc.lon, "wochentag": a.wochentag, "von": a.von.strftime("%H:%M"), "bis": a.bis.strftime("%H:%M"),
            "fahrt_min": a.fahrt_min, "fahrt_km": a.fahrt_km, "fixiert": a.fixiert, "order": a.reihenfolge}


@router.get("/plans/{pid}")
def plan(pid: uuid.UUID, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        scope(s, c, None)
        pr = s.get(PlanRun, pid)
        if not pr:
            raise HTTPException(404)
        weeks = []
        for wp in s.scalars(select(WeekPlan).where(WeekPlan.plan_run_id == pid)):
            u = s.get(User, wp.user_id)
            asg = [a_out(a, s.get(Location, cl.location_id), cl) for a, cl in s.execute(select(Assignment, Client).join(Client, Client.id == Assignment.client_id)
                   .where(Assignment.week_plan_id == wp.id).order_by(Assignment.wochentag, Assignment.von))]
            work = sum(mn(time.fromisoformat(a["bis"])) - mn(time.fromisoformat(a["von"])) for a in asg)
            p = param_of(load_params(s, u.id), pr.gueltig_ab)
            weeks.append({"id": wp.id, "user_id": u.id, "name": u.name, "start": p and p.start_lat is not None and f"{p.start_lat},{p.start_lon}" or None, "start_adresse": p and p.heim_adresse or None, "soll_min": round(p.soll_h_woche * 60) if p else None, "arbeit_min": work,
                          "fahrt_min": sum(a["fahrt_min"] for a in asg), "km": round(sum(a["fahrt_km"] for a in asg), 1), "assignments": asg})
        return p_out(pr) | {"kennzahlen": pr.kennzahlen, "weeks": sorted(weeks, key=lambda w: w["name"])}


def editable(pr):
    if pr.status not in ("entwurf",):
        raise HTTPException(409, f"Plan ist {pr.status}; nur Entwürfe sind änderbar")


def plan_of_assignment(s, a):
    wp = s.get(WeekPlan, a.week_plan_id)
    return wp, s.get(PlanRun, wp.plan_run_id)


class AsgPatch(BaseModel):
    wochentag: int | None = None
    von: str | None = None
    bis: str | None = None
    user_id: uuid.UUID | None = None
    fixiert: bool | None = None


def check_slot(s, pr, user_id, client, day, von, bis, ignore=None):
    """Harte Regeln beim manuellen Verschieben: Qualifikation, Arbeitstag, Zeitfenster, keine Überschneidung."""
    u = s.get(User, user_id); p = param_of(load_params(s, user_id), pr.gueltig_ab)
    if not p:
        raise HTTPException(422, f"{u.name}: keine Parameter hinterlegt")
    if client.quali and client.quali not in {x for x in p.qualifikationen.split(",") if x}:
        raise HTTPException(422, f"{u.name} hat die Qualifikation „{client.quali}“ nicht")
    if day not in {int(x) for x in p.tage.split(",") if x}:
        raise HTTPException(422, f"{u.name} arbeitet an diesem Wochentag nicht")
    if von >= bis:
        raise HTTPException(422, "bis muss nach von liegen")
    if day not in {int(x) for x in client.zeitfenster_tage.split(",") if x}:
        raise HTTPException(422, f"{client.kuerzel} hat an diesem Wochentag kein Zeitfenster")
    if (client.zeit_von and von < client.zeit_von) or (client.zeit_bis and bis > client.zeit_bis):
        raise HTTPException(422, f"außerhalb des Zeitfensters von {client.kuerzel}")
    wp = s.scalar(select(WeekPlan).where(WeekPlan.plan_run_id == pr.id, WeekPlan.user_id == user_id))
    if wp:
        for o in s.scalars(select(Assignment).where(Assignment.week_plan_id == wp.id, Assignment.wochentag == day, Assignment.id != ignore)):
            if von < o.bis and o.von < bis:
                raise HTTPException(422, f"Überschneidung mit {o.von:%H:%M}–{o.bis:%H:%M}")
    return wp


def parse(x):
    try:
        h, m = x.split(":")[:2]; return time(int(h), int(m))
    except Exception:
        raise HTTPException(422, "Uhrzeit im Format HH:MM")


@router.patch("/assignments/{aid}")
def patch_assignment(aid: uuid.UUID, b: AsgPatch, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        a = s.get(Assignment, aid)
        if not a:
            raise HTTPException(404)
        wp, pr = plan_of_assignment(s, a); scope(s, c, pr.team_id); editable(pr)
        day = b.wochentag or a.wochentag; von = parse(b.von) if b.von else a.von; bis = parse(b.bis) if b.bis else a.bis
        user = b.user_id or wp.user_id
        cl = s.get(Client, a.client_id)
        if (day, von, bis, user) != (a.wochentag, a.von, a.bis, wp.user_id):
            target = check_slot(s, pr, user, cl, day, von, bis, ignore=a.id)
            if not target:
                target = WeekPlan(tenant_id=pr.tenant_id, plan_run_id=pr.id, user_id=user); s.add(target); s.flush()
            a.week_plan_id, a.wochentag, a.von, a.bis = target.id, day, von, bis
            if user != wp.user_id:
                a.fahrt_min, a.fahrt_km = 0, 0  # Fahrstrecke gilt nur für den ursprünglichen Ablauf; wird beim Ausrollen neu berechnet
            if user != wp.user_id or day != a.wochentag:
                a.fixiert = True  # manuell gesetzt = bleibt bei Neuplanung
        if b.fixiert is not None:
            a.fixiert = b.fixiert
        return {"ok": True}


@router.delete("/assignments/{aid}", status_code=204)
def del_assignment(aid: uuid.UUID, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        a = s.get(Assignment, aid)
        if not a:
            raise HTTPException(404)
        wp, pr = plan_of_assignment(s, a); scope(s, c, pr.team_id); editable(pr)
        s.delete(a)


class AsgNew(BaseModel):
    user_id: uuid.UUID
    client_id: uuid.UUID
    wochentag: int
    von: str
    bis: str


@router.post("/plans/{pid}/assignments", status_code=201)
def add_assignment(pid: uuid.UUID, b: AsgNew, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        pr = s.get(PlanRun, pid)
        if not pr:
            raise HTTPException(404)
        scope(s, c, pr.team_id); editable(pr)
        cl = s.get(Client, b.client_id)
        if not cl:
            raise HTTPException(404)
        von, bis = parse(b.von), parse(b.bis)
        wp = check_slot(s, pr, b.user_id, cl, b.wochentag, von, bis)
        if not wp:
            wp = WeekPlan(tenant_id=pr.tenant_id, plan_run_id=pr.id, user_id=b.user_id); s.add(wp); s.flush()
        a = Assignment(tenant_id=pr.tenant_id, week_plan_id=wp.id, client_id=b.client_id, wochentag=b.wochentag, von=von, bis=bis, fixiert=True)
        s.add(a); s.flush()
        return {"id": a.id}


@router.post("/plans/{pid}/approve")
def approve(pid: uuid.UUID, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        pr = s.get(PlanRun, pid)
        if not pr:
            raise HTTPException(404)
        team = scope(s, c, pr.team_id)
        if not roles(c) & {"leitung", "admin"}:
            raise HTTPException(403, "Freigabe nur durch Leitung")
        editable(pr)
        for o in s.scalars(select(PlanRun).where(PlanRun.status == "freigegeben", PlanRun.team_id.is_(pr.team_id) if pr.team_id is None else PlanRun.team_id == pr.team_id)):
            o.status = "ersetzt"
        pr.status, pr.freigegeben_von = "freigegeben", uid(c)
        audit(s, c, "plan", pr.id, "freigegeben")
        return {"status": pr.status}


@router.delete("/plans/{pid}", status_code=204)
def delete_plan(pid: uuid.UUID, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        pr = s.get(PlanRun, pid)
        if not pr:
            raise HTTPException(404)
        scope(s, c, pr.team_id)
        if pr.status not in ("entwurf", "fehler", "laeuft"):
            raise HTTPException(409, "nur Entwürfe löschbar")
        for wp in s.scalars(select(WeekPlan).where(WeekPlan.plan_run_id == pid)):
            for a in s.scalars(select(Assignment).where(Assignment.week_plan_id == wp.id)):
                s.delete(a)
            s.flush(); s.delete(wp)
        s.flush(); s.delete(pr)


class Rollout(BaseModel):
    frm: date
    to: date


@router.post("/plans/{pid}/rollout")
def rollout(pid: uuid.UUID, b: Rollout, c=Depends(current)):
    """Standardwoche → Tagesblätter: Weg, Arbeitspunkt (mit Klient), Weg … Heimweg. Übersprungen werden Feiertage, Abwesenheiten,
    abgeschlossene Monate, Schulferien (Klient „pausiert“) und Tage, an denen schon Einträge stehen."""
    if b.to < b.frm or (b.to - b.frm).days > 370:
        raise HTTPException(422, "Zeitraum ungültig (max. ein Jahr)")
    with tenant_session(c["tid"]) as s:
        pr = s.get(PlanRun, pid)
        if not pr:
            raise HTTPException(404)
        scope(s, c, pr.team_id)
        if not roles(c) & {"leitung", "admin"}:
            raise HTTPException(403)
        if pr.status != "freigegeben":
            raise HTTPException(409, "Nur freigegebene Pläne werden ausgerollt")
        feiertage = [(x.datum, x.bundesland) for x in s.scalars(select(CalendarException).where(CalendarException.datum.between(b.frm, b.to)))]
        ferien = list(s.scalars(select(SchoolHoliday).where(SchoolHoliday.von <= b.to, SchoolHoliday.bis >= b.frm)))
        made = {"tage": 0, "eintraege": 0, "uebersprungen": {"feiertag": 0, "abwesend": 0, "monat_gesperrt": 0, "vorhandene_eintraege": 0, "blatt_nicht_offen": 0, "ferien": 0}}
        for wp in s.scalars(select(WeekPlan).where(WeekPlan.plan_run_id == pid)):
            p = param_of(load_params(s, wp.user_id), pr.gueltig_ab)
            asg = list(s.execute(select(Assignment, Client).join(Client, Client.id == Assignment.client_id).where(Assignment.week_plan_id == wp.id).order_by(Assignment.wochentag, Assignment.von)))
            start = (p.start_lat, p.start_lon) if p and p.start_lat is not None else None
            d = b.frm
            while d <= b.to:
                day = [(a, cl) for a, cl in asg if a.wochentag == d.isoweekday()]
                if day:
                    bl = p.bundesland if p else None
                    if any(x == d and (bund in (None, bl)) for x, bund in feiertage):
                        made["uebersprungen"]["feiertag"] += 1
                    elif s.scalar(select(Absence.id).where(Absence.user_id == wp.user_id, Absence.status == "genehmigt", Absence.von <= d, Absence.bis >= d)):
                        made["uebersprungen"]["abwesend"] += 1
                    elif is_locked(s, d.year, d.month):
                        made["uebersprungen"]["monat_gesperrt"] += 1
                    else:
                        pause = {x.bundesland for x in ferien if x.von <= d <= x.bis}
                        keep = [(a, cl) for a, cl in day if not (cl.ferien_modus == "pausiert" and bl in pause)]
                        made["uebersprungen"]["ferien"] += len(day) - len(keep)
                        sh = s.scalar(select(DaySheet).where(DaySheet.user_id == wp.user_id, DaySheet.datum == d))
                        if keep and sh and sh.status not in ("offen", "abgelehnt"):
                            made["uebersprungen"]["blatt_nicht_offen"] += 1
                        elif keep and sh and s.scalar(select(Entry.id).where(Entry.day_sheet_id == sh.id, Entry.aktiv)):
                            made["uebersprungen"]["vorhandene_eintraege"] += 1
                        elif keep:
                            if not sh:
                                sh = DaySheet(tenant_id=pr.tenant_id, user_id=wp.user_id, datum=d); s.add(sh); s.flush()
                            n, prev_loc, last = 0, None, None
                            for a, cl in keep:
                                if a.fahrt_min or a.fahrt_km:
                                    e = Entry(tenant_id=pr.tenant_id, day_sheet_id=sh.id, typ="weg", reihenfolge=n, von=tm(max(0, mn(a.von) - a.fahrt_min)), bis=a.von); n += 1
                                    s.add(e); s.flush()
                                    s.add(Trip(tenant_id=pr.tenant_id, entry_id=e.id, start_location_id=prev_loc, ziel_location_id=cl.location_id, km=a.fahrt_km, zweck="Fahrt zum Klienten"))
                                s.add(Entry(tenant_id=pr.tenant_id, day_sheet_id=sh.id, typ="arbeit", reihenfolge=n, von=a.von, bis=a.bis, location_id=cl.location_id, client_id=cl.id, name=cl.kuerzel)); n += 1
                                prev_loc, last = cl.location_id, (a, cl)
                            if last and start:
                                loc = s.get(Location, last[1].location_id)
                                km, mi = pc.dist((loc.lat, loc.lon) if loc.lat is not None else None, start)
                                if km:
                                    e = Entry(tenant_id=pr.tenant_id, day_sheet_id=sh.id, typ="weg", reihenfolge=n, von=last[0].bis, bis=tm(min(23 * 60 + 59, mn(last[0].bis) + mi))); s.add(e); s.flush()
                                    s.add(Trip(tenant_id=pr.tenant_id, entry_id=e.id, start_location_id=prev_loc, km=round(km, 1), zweck="Heimfahrt"))
                            made["tage"] += 1; made["eintraege"] += len(keep)
                d += timedelta(1)
        audit(s, c, "plan", pr.id, "rollout", neu={"frm": str(b.frm), "to": str(b.to), **{k: v for k, v in made.items() if k != "uebersprungen"}})
        return made
