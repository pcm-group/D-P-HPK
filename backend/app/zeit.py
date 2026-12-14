"""Zeitberechnung (Pflichtenheft 7): alle Werte werden aus den Rohdaten berechnet, nie gespeichert.
Fahrt: 75 % zählen als Arbeitszeit zum Arbeitspunkt, 25 % sind Vorbereitung (zählt nur mit Einstellung). Nur freigegebene Tage zählen als Ist."""
import uuid
from datetime import date, timedelta
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from .auth import current, require
from .db import tenant_session
from .models import Absence, CalendarException, DaySheet, Entry, Location, Setting, TherapistParam, Trip, User, Vehicle

router = APIRouter()
DEFAULTS = {"fahrzeit_anteil_arbeit": 0.75, "fahrzeit_rest_zaehlt_als_arbeit": False, "rundung_min": 1, "km_satz_pkw": 0.5, "km_satz_motorrad": 0.24, "km_satz_fahrrad": 0.38, "saldo_plus_max_h": 0, "saldo_minus_max_h": 0, "cockpit_abweichung_pct": 10, "patientenausfall_minusstunden": False}  # Sätze sind Startwerte, in Verwaltung → Regeln prüfen/anpassen
VIEWERS = {"teamleitung", "leitung", "admin", "lohnverrechnung"}


def mins(t): return t.hour * 60 + t.minute


def rnd(x: float, step: int) -> int:
    step = max(1, int(step))
    return int(x / step + 0.5) * step  # kaufmännisch, nicht Bankers-Rundung


def calc(entries, cfg) -> dict:
    """entries: [(typ, von, bis)] → Minuten. Rest der Fahrzeit = Fahrzeit minus gerundeter Arbeitsanteil (Beispiel 40 min → 30 + 10)."""
    d = {"weg": 0, "arbeit": 0, "heim": 0}
    for typ, von, bis in entries:
        if von and bis and bis > von:
            d[typ] += mins(bis) - mins(von)
    fa = min(d["weg"], rnd(d["weg"] * cfg["fahrzeit_anteil_arbeit"], cfg["rundung_min"]))
    rest = d["weg"] - fa
    gesamt = d["arbeit"] + d["heim"] + fa + (rest if cfg["fahrzeit_rest_zaehlt_als_arbeit"] else 0)
    return {"arbeit_min": d["arbeit"], "heim_min": d["heim"], "fahrzeit_min": d["weg"], "fahrt_arbeit_min": fa,
            "fahrt_rest_min": rest, "gesamt_min": gesamt}


def load_cfg(s) -> list:
    return list(s.scalars(select(Setting).order_by(Setting.gueltig_ab)))


def cfg_of(rows, datum: date) -> dict:
    out = dict(DEFAULTS)
    for r in rows:
        if r.gueltig_ab <= datum and r.key in DEFAULTS:
            out[r.key] = r.value["v"]
    return out


def cfg_at(s, datum: date) -> dict:
    return cfg_of(load_cfg(s), datum)


def soll_min(param: TherapistParam | None, datum: date):
    if not param:
        return None  # nicht konfiguriert → kein Soll
    tage = [int(x) for x in param.tage.split(",") if x]
    return round(param.soll_h_woche * 60 / len(tage)) if tage and datum.isoweekday() in tage else 0


def load_params(s, uid) -> list:
    return list(s.scalars(select(TherapistParam).where(TherapistParam.user_id == uid).order_by(TherapistParam.gueltig_ab)))


def param_of(rows, datum):
    cur = None
    for p in rows:
        if p.gueltig_ab <= datum:
            cur = p
    return cur


def param_at(s, user_id, datum):
    return param_of(load_params(s, user_id), datum)


def geld(km, vehicle, cfg) -> float:
    """Kilometergeld: Satz nach Fahrzeugart am Stichtag; Firmenfahrzeug = 0; ohne Fahrzeug gilt PKW privat."""
    if vehicle is not None and not vehicle.privat:
        return 0.0
    return km * cfg["km_satz_" + (vehicle.typ if vehicle else "pkw")]


def sheet_calc(s, d: DaySheet) -> dict:
    es = s.execute(select(Entry.typ, Entry.von, Entry.bis).where(Entry.day_sheet_id == d.id, Entry.aktiv, Entry.ausfall.is_(None))).all()
    r = calc(es, cfg_at(s, d.datum))
    r["km"] = sum(s.scalars(select(Trip.km).join(Entry, Entry.id == Trip.entry_id).where(Entry.day_sheet_id == d.id, Entry.aktiv, Entry.ausfall.is_(None))))
    if not cfg_at(s, d.datum)["patientenausfall_minusstunden"]:
        g = sum(mins(b) - mins(v) for v, b in s.execute(select(Entry.von, Entry.bis).where(Entry.day_sheet_id == d.id, Entry.aktiv, Entry.typ == "arbeit", Entry.ausfall.is_not(None), Entry.ausfall_ersatz == "offen")) if v and b and b > v)
        r["gesamt_min"] += g; r["ausfall_gutschrift_min"] = g
    return r


def may_see(s, c, user_id):
    me = uuid.UUID(c["sub"])
    if user_id == me or set(c["roles"].split(",")) & {"leitung", "admin", "lohnverrechnung"}:
        return
    if "teamleitung" in c["roles"].split(","):
        t = s.get(User, me).team_id
        if t and s.get(User, user_id) and s.get(User, user_id).team_id == t:
            return
    raise HTTPException(403)


def target(c, user):
    return uuid.UUID(user) if user else uuid.UUID(c["sub"])


ABS_LABEL = {"krank": "Krankenstand", "urlaub": "Urlaub", "fortbildung": "Fortbildung", "zeitausgleich": "Zeitausgleich", "sonstiges": "Sonstige Abwesenheit"}


def compute_range(s, uid, frm: date, to: date) -> dict:
    """Pro Tag: freigegebenes Blatt → Ist aus Rohdaten; sonst genehmigte Abwesenheit oder Feiertag → Ist = Tagessoll
    (Zeitausgleich: Ist 0, verbraucht Saldo); sonst vorläufig/fehlt. Soll läuft nur für Tage vor heute oder mit Gutschrift."""
    cfgs, params = load_cfg(s), load_params(s, uid)
    sheets = {d.datum: d for d in s.scalars(select(DaySheet).where(DaySheet.user_id == uid, DaySheet.datum.between(frm, to)))}
    ids = [d.id for d in sheets.values()]
    ents, kms = {}, {}
    if ids:  # zwei Abfragen für alle Blätter statt zwei pro Blatt
        for sid, typ, von, bis in s.execute(select(Entry.day_sheet_id, Entry.typ, Entry.von, Entry.bis).where(Entry.day_sheet_id.in_(ids), Entry.aktiv, Entry.ausfall.is_(None))):
            ents.setdefault(sid, []).append((typ, von, bis))
        for sid, km in s.execute(select(Entry.day_sheet_id, Trip.km).join(Trip, Trip.entry_id == Entry.id).where(Entry.day_sheet_id.in_(ids), Entry.aktiv, Entry.ausfall.is_(None))):
            kms[sid] = kms.get(sid, 0) + km
    gut, cnt = {}, {}  # Ausfälle: Gutschrift (Minuten) bei offenem Ersatz und Zähler für die Ausfallquote
    if ids:
        for sid, typ, von, bis, ers, aus in s.execute(select(Entry.day_sheet_id, Entry.typ, Entry.von, Entry.bis, Entry.ausfall_ersatz, Entry.ausfall).where(Entry.day_sheet_id.in_(ids), Entry.aktiv, Entry.typ == "arbeit")):
            c_ = cnt.setdefault(sid, [0, 0]); c_[0] += 1
            if aus:
                c_[1] += 1
                if ers == "offen" and von and bis and bis > von:
                    gut[sid] = gut.get(sid, 0) + mins(bis) - mins(von)
    absn = list(s.scalars(select(Absence).where(Absence.user_id == uid, Absence.status == "genehmigt", Absence.von <= to, Absence.bis >= frm)))
    cal = list(s.scalars(select(CalendarException).where(CalendarException.typ == "feiertag", CalendarException.datum.between(frm, to))))
    vehicles = {v.id: v for v in s.scalars(select(Vehicle).where(Vehicle.user_id == uid))}
    trips = {}
    for dt, km, vid in s.execute(select(DaySheet.datum, Trip.km, Trip.vehicle_id).join(Entry, Entry.day_sheet_id == DaySheet.id).join(Trip, Trip.entry_id == Entry.id)
                                 .where(DaySheet.user_id == uid, DaySheet.status == "freigegeben", Entry.aktiv, Entry.ausfall.is_(None), DaySheet.datum.between(frm, to))):
        trips.setdefault(dt, []).append((km, vehicles.get(vid)))
    today = date.today()
    days = []
    tot = {"ist_min": 0, "soll_min": 0, "vorlaeufig_min": 0, "km": 0.0, "km_geld": 0.0, "tage_offen": 0, "tage_fehlen": 0, "soll_konfiguriert": True,
           "arbeit_min": 0, "fahrt_arbeit_min": 0, "fahrzeit_min": 0, "heim_min": 0, "abw_tage": {"krank": 0, "urlaub": 0, "fortbildung": 0, "zeitausgleich": 0, "sonstiges": 0}, "feiertage": 0}

    def sheet_row(sh):
        cf = cfg_of(cfgs, sh.datum)
        r = calc(ents.get(sh.id, []), cf); r["km"] = kms.get(sh.id, 0)
        g = 0 if cf["patientenausfall_minusstunden"] else gut.get(sh.id, 0)  # Standard: Patientenausfall ohne Ersatz erzeugt keine Minusstunden
        r["ausfall_gutschrift_min"] = g; r["gesamt_min"] += g
        r["arbeit_n"], r["ausfall_n"] = cnt.get(sh.id, [0, 0])
        return r
    d = frm
    while d <= to:
        p = param_of(params, d); sm = soll_min(p, d); sh = sheets.get(d); cfg = cfg_of(cfgs, d)
        ab = next((a for a in absn if a.von <= d <= a.bis), None)
        ft = next((x for x in cal if x.datum == d and (x.bundesland in (None, p.bundesland if p else None))), None)
        row = None
        if sh and sh.status == "freigegeben":
            r = sheet_row(sh)
            row = r | {"kind": "blatt", "ist": r["gesamt_min"]}
            for k in ("arbeit_min", "fahrt_arbeit_min", "fahrzeit_min", "heim_min"):
                tot[k] += r[k]
            row["km_geld"] = 0.0
            for km, v in trips.get(d, []):
                g = geld(km, v, cfg); tot["km"] += km; tot["km_geld"] += g; row["km_geld"] += g
        elif ab and sm != 0:
            row = {"kind": "abwesenheit", "label": ABS_LABEL[ab.typ], "ist": 0 if ab.typ == "zeitausgleich" else (sm or 0), "gesamt_min": 0 if ab.typ == "zeitausgleich" else (sm or 0), "abw_typ": ab.typ}
            tot["abw_tage"][ab.typ] += 1
        elif ft and sm != 0:
            row = {"kind": "feiertag", "label": ft.bezeichnung, "ist": sm or 0, "gesamt_min": sm or 0}
            tot["feiertage"] += 1
        elif sh:
            r = sheet_row(sh)
            row = r | {"kind": "blatt", "ist": None}
            tot["tage_offen"] += 1; tot["vorlaeufig_min"] += r["gesamt_min"]
        elif sm and d < today:
            row = {"kind": "fehlt", "ist": 0, "gesamt_min": 0}
            tot["tage_fehlen"] += 1
        if row:
            counted = row["kind"] in ("abwesenheit", "feiertag") or (row["kind"] == "blatt" and row["ist"] is not None) or d < today
            if counted:
                tot["ist_min"] += row["ist"] or 0
                if sm is None:
                    tot["soll_konfiguriert"] = False
                else:
                    tot["soll_min"] += sm
            row |= {"datum": d, "status": sh.status if sh else None, "soll_min": sm, "counted": counted,
                    "diff_min": (row["ist"] - sm) if row["ist"] is not None and sm is not None else None}
            if sm is not None or sh:  # ohne Soll nur Blätter zeigen, keine leeren Wochenenden
                days.append(row)
        d += timedelta(1)
    tot["saldo_min"] = tot["ist_min"] - tot["soll_min"]; tot["km_geld"] = round(tot["km_geld"], 2); tot["km"] = round(tot["km"], 1)
    return {"days": days, "summary": tot}


@router.get("/time/range")
def time_range(frm: date, to: date, user: str | None = None, c=Depends(current)):
    if (to - frm).days > 400:
        raise HTTPException(422, "Zeitraum zu groß")
    with tenant_session(c["tid"]) as s:
        uid = target(c, user); may_see(s, c, uid)
        return compute_range(s, uid, frm, to)


@router.get("/time/mileage")
def mileage(frm: date, to: date, user: str | None = None, c=Depends(current)):
    """Kilometerbuch: Wege freigegebener Tage, chronologisch, mit Fahrzeug und Satz."""
    with tenant_session(c["tid"]) as s:
        uid = target(c, user); may_see(s, c, uid)
        cfgs = load_cfg(s)
        vehicles = {v.id: v for v in s.scalars(select(Vehicle).where(Vehicle.user_id == uid))}
        q = (select(DaySheet.datum, Entry.von, Entry.bis, Trip).join(Entry, Entry.day_sheet_id == DaySheet.id)
             .join(Trip, Trip.entry_id == Entry.id)
             .where(DaySheet.user_id == uid, DaySheet.status == "freigegeben", Entry.aktiv, Entry.ausfall.is_(None), DaySheet.datum.between(frm, to))
             .order_by(DaySheet.datum, Entry.von))
        rows = []
        for d, v, b, t in s.execute(q):
            veh = vehicles.get(t.vehicle_id)
            rows.append({"datum": d, "von": v, "bis": b, "start_location_id": t.start_location_id, "ziel_location_id": t.ziel_location_id,
                         "km": t.km, "km_stand": t.km_stand, "zweck": t.zweck,
                         "fahrzeug": veh and f"{veh.typ} {veh.kennzeichen or ''}".strip() + ("" if veh.privat else " (Firma)"),
                         "geld": round(geld(t.km, veh, cfg_of(cfgs, d)), 2)})
        return {"trips": rows, "km": round(sum(r["km"] for r in rows), 1), "geld": round(sum(r["geld"] for r in rows), 2)}


# ---- Einstellungen und Therapeuten-Parameter (versioniert mit gültig ab)
class SettingIn(BaseModel):
    key: str
    value: float | bool | int
    gueltig_ab: date | None = None


@router.get("/settings")
def get_settings(c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        return cfg_at(s, date.today())


@router.put("/settings")
def put_setting(b: SettingIn, c=Depends(require("leitung", "admin"))):
    if b.key not in DEFAULTS:
        raise HTTPException(422, "unbekannte Einstellung")
    if b.key == "fahrzeit_anteil_arbeit" and not 0 <= b.value <= 1:
        raise HTTPException(422, "Anteil muss zwischen 0 und 1 liegen")
    if b.key == "rundung_min" and b.value < 1:
        raise HTTPException(422, "Rundung mindestens 1 Minute")
    ab = b.gueltig_ab or date.today()
    with tenant_session(c["tid"]) as s:
        old = s.scalar(select(Setting).where(Setting.key == b.key, Setting.gueltig_ab == ab))
        if old:
            old.value = {"v": b.value}
        else:
            s.add(Setting(tenant_id=uuid.UUID(c["tid"]), key=b.key, value={"v": b.value}, gueltig_ab=ab))
        s.flush()
        return cfg_at(s, date.today())


class ParamIn(BaseModel):
    soll_h_woche: float
    tage: list[int] = [1, 2, 3, 4, 5]
    bundesland: str = "S"
    ferien_frei: str = "nein"
    start_lat: float | None = None
    start_lon: float | None = None
    max_km_tag: float | None = None
    max_punkte_tag: int = 6
    tag_von: str = "08:00"
    tag_bis: str = "17:00"
    qualifikationen: str = ""
    heim_adresse: str | None = None
    gueltig_ab: date | None = None


@router.get("/users/{uid}/params")
def get_params(uid: uuid.UUID, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        may_see(s, c, uid)
        p = param_at(s, uid, date.today())
        return p and {"soll_h_woche": p.soll_h_woche, "tage": [int(x) for x in p.tage.split(",") if x], "bundesland": p.bundesland, "ferien_frei": p.ferien_frei, "start_lat": p.start_lat, "start_lon": p.start_lon, "max_km_tag": p.max_km_tag,
                "max_punkte_tag": p.max_punkte_tag, "tag_von": p.tag_von.strftime("%H:%M"), "tag_bis": p.tag_bis.strftime("%H:%M"), "qualifikationen": p.qualifikationen, "heim_adresse": p.heim_adresse, "gueltig_ab": p.gueltig_ab}


@router.put("/users/{uid}/params")
def put_params(uid: uuid.UUID, b: ParamIn, c=Depends(require("leitung", "admin"))):
    if not b.tage or set(b.tage) - set(range(1, 8)) or not 0 <= b.soll_h_woche <= 80 or b.bundesland not in ("B", "K", "N", "O", "S", "St", "T", "V", "W") or b.ferien_frei not in ("ganz", "teilweise", "nein"):
        raise HTTPException(422, "ungültige Werte")
    ab = b.gueltig_ab or date.today()
    with tenant_session(c["tid"]) as s:
        if not s.get(User, uid):
            raise HTTPException(404)
        p = s.scalar(select(TherapistParam).where(TherapistParam.user_id == uid, TherapistParam.gueltig_ab == ab))
        if not p:
            p = TherapistParam(tenant_id=uuid.UUID(c["tid"]), user_id=uid, gueltig_ab=ab); s.add(p)
        p.soll_h_woche = b.soll_h_woche; p.tage = ",".join(map(str, sorted(set(b.tage)))); p.bundesland = b.bundesland; p.ferien_frei = b.ferien_frei
        from datetime import time as _t
        try:
            p.tag_von, p.tag_bis = _t(*map(int, b.tag_von.split(":")[:2])), _t(*map(int, b.tag_bis.split(":")[:2]))
        except Exception:
            raise HTTPException(422, "Tagesfenster im Format HH:MM")
        if p.tag_bis <= p.tag_von or not 1 <= b.max_punkte_tag <= 20:
            raise HTTPException(422, "ungültiges Tagesfenster oder Punktezahl")
        p.start_lat, p.start_lon, p.max_km_tag, p.max_punkte_tag = b.start_lat, b.start_lon, b.max_km_tag, b.max_punkte_tag
        p.heim_adresse = (b.heim_adresse or "").strip() or None
        home = s.scalar(select(Location).where(Location.owner_user_id == uid))  # eigene Adresse als wählbarer Start/Ziel bei Fahrten
        if p.heim_adresse:
            if not home:
                home = Location(tenant_id=uuid.UUID(c["tid"]), typ="zuhause", owner_user_id=uid, name="Zuhause"); s.add(home)
            home.name = f"Zuhause ({s.get(User, uid).name})"; home.adresse = p.heim_adresse; home.lat, home.lon = b.start_lat, b.start_lon
        elif home:
            home.name = f"Zuhause ({s.get(User, uid).name}), ohne Adresse"
        p.qualifikationen = ",".join(sorted({x.strip().lower() for x in b.qualifikationen.split(",") if x.strip()}))
        return {"ok": True}


def missing_days(s, uid, today=None):
    """Vergangene Tage, an denen etwas fehlt: kein Tagesblatt trotz Soll, oder Blatt noch offen/abgelehnt (nicht eingereicht). Letzte 45 Tage."""
    today = today or date.today()
    rows = compute_range(s, uid, today - timedelta(45), today - timedelta(1))["days"]
    out = []
    for r in rows:
        if r["kind"] == "fehlt":
            out.append({"datum": r["datum"], "grund": "kein Tagesblatt"})
        elif r["kind"] == "blatt" and r["status"] in ("offen", "abgelehnt") and r.get("gesamt_min"):
            out.append({"datum": r["datum"], "grund": "abgelehnt, bitte korrigieren" if r["status"] == "abgelehnt" else "noch nicht eingereicht"})
    return out


@router.get("/time/missing")
def missing(c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        return missing_days(s, uuid.UUID(c["sub"]))


@router.get("/geocode")
def geocode(q: str, c=Depends(require("leitung", "admin"))):
    """Adresse → Koordinaten über OpenStreetMap/Nominatim (nur auf Klick, die Adresse verlässt dabei den Server)."""
    import httpx
    r = httpx.get("https://nominatim.openstreetmap.org/search", params={"q": q, "format": "json", "limit": 1, "countrycodes": "at,de,it,ch"},
                  headers={"User-Agent": "hpk-zeiterfassung"}, timeout=10)
    j = r.json() if r.status_code == 200 else []
    if not j:
        raise HTTPException(404, "Adresse nicht gefunden")
    return {"lat": float(j[0]["lat"]), "lon": float(j[0]["lon"]), "name": j[0]["display_name"]}
