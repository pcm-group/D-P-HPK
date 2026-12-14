"""Planungskern ohne Datenbank: Zuweisung per OR-Tools CP-SAT, danach Tagesreihenfolge und Uhrzeiten.
Modell: y[Klient, Therapeut, Wochentag] = 1 → der Klient hat an dem Tag bei dem Therapeuten einen Termin (max. einer je Klient und Tag).
Harte Regeln: Qualifikation, Arbeitstage, Zeitfenster, Tageskapazität, max. Punkte/Tag, Soll-Wochenstunden. Ziele: möglichst viele Termine, wenig Fahrzeit,
Bezugsperson und eigenes Team bevorzugt. Fahrstrecken: Luftlinie × Umwegfaktor (Routing-Dienst später austauschbar über dist()).
# ponytail: Fahrzeit in der Kapazität ist eine Näherung (halbe Hin-und-Rück-Strecke vom Start); exakt wird erst nach der Reihenfolge geprüft."""
import math
from dataclasses import dataclass, field
from itertools import permutations

UMWEG, KMH, PUFFER = 1.3, 45.0, 5  # Umwegfaktor, Durchschnittsgeschwindigkeit, Minuten Puffer je Termin


@dataclass
class T:
    id: str; name: str; tage: set; von: int; bis: int; soll_min: int; max_punkte: int = 6; max_km: float | None = None
    start: tuple | None = None; quali: set = field(default_factory=set); team: str | None = None


@dataclass
class C:
    id: str; kuerzel: str; loc: tuple | None; loc_team: str | None; tage: set; von: int | None; bis: int | None
    n: int; dauer: int; bezug: str | None = None; betreut: set = field(default_factory=set); quali: str | None = None


def dist(a, b):
    """(km, minuten); unbekannte Koordinaten zählen 0 und werden in den Kennzahlen gemeldet."""
    if not a or not b:
        return 0.0, 0
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2
    km = 12742 * math.asin(math.sqrt(h)) * UMWEG
    return km, round(km / KMH * 60)


def eligible(c: C, t: T, d: int) -> bool:
    if c.quali and c.quali not in t.quali:
        return False
    if d not in t.tage or d not in c.tage:
        return False
    lo, hi = max(t.von, c.von or 0), min(t.bis, c.bis or 24 * 60)
    return hi - lo >= c.dauer


def sequence(t: T, stops: list[C], start_min=None):
    """Beste Reihenfolge (≤7 Stopps exakt, sonst Nächster-Nachbar) mit Uhrzeiten; None wenn kein Ablauf in das Tagesfenster passt."""
    def run(order):
        now, pos, km_sum, out = t.von, t.start, 0.0, []
        for c in order:
            km, mi = dist(pos, c.loc)
            arrive = now + mi
            st = max(arrive, c.von or 0, t.von)
            end = st + c.dauer
            if end > (c.bis or 24 * 60):
                return None
            out.append({"client": c, "von": st, "bis": end, "fahrt_min": mi, "fahrt_km": km})
            now, pos, km_sum = end, c.loc, km_sum + km
        km, mi = dist(pos, t.start)
        if now + mi > t.bis or (t.max_km is not None and km_sum + km > t.max_km + 1e-9):
            return None
        return out, km_sum + km, mi, km
    best = None
    if len(stops) <= 7:
        orders = permutations(stops)
    else:  # Nächster-Nachbar
        rest, pos, order = list(stops), t.start, []
        while rest:
            n = min(rest, key=lambda c: dist(pos, c.loc)[0]); rest.remove(n); order.append(n); pos = n.loc
        orders = [order]
    for o in orders:
        r = run(list(o))
        if r and (best is None or r[1] < best[1]):
            best = r
    return best


def solve(therapists: list[T], clients: list[C], fixed: list[dict] | None = None, seconds: float = 15):
    """fixed: [{user, client, day}] bleibt unverändert (und verbraucht Kapazität). Ergebnis: (assignments, unplaced, kennzahlen)."""
    from ortools.sat.python import cp_model
    fixed = fixed or []
    tid = {t.id: t for t in therapists}; cid = {c.id: c for c in clients}
    f_cnt, f_day, f_user_day = {}, set(), {}
    for f in fixed:
        if f["user"] in tid and f["client"] in cid:
            f_cnt[f["client"]] = f_cnt.get(f["client"], 0) + 1; f_day.add((f["client"], f["day"]))
            f_user_day.setdefault((f["user"], f["day"]), []).append(cid[f["client"]])
    m = cp_model.CpModel(); y, trav = {}, {}
    for c in clients:
        for t in therapists:
            km, mi = dist(t.start, c.loc); trav[c.id, t.id] = (km, mi)
            for d in range(1, 8):
                if (c.id, d) not in f_day and eligible(c, t, d):
                    y[c.id, t.id, d] = m.NewBoolVar(f"y_{c.id}_{t.id}_{d}")
    for c in clients:
        mine = [v for (ci, _, _), v in y.items() if ci == c.id]
        m.Add(sum(mine) <= max(0, c.n - f_cnt.get(c.id, 0)))
        for d in range(1, 8):
            day = [v for (ci, _, di), v in y.items() if ci == c.id and di == d]
            if day:
                m.AddAtMostOne(day)
    for t in therapists:
        week = []
        fixed_week = sum(c.dauer for (u, _), cs in f_user_day.items() if u == t.id for c in cs)
        for d in range(1, 8):
            vs = [(y[c.id, t.id, d], c) for c in clients if (c.id, t.id, d) in y]
            fx = f_user_day.get((t.id, d), [])
            cap = (t.bis - t.von) - sum(c.dauer + PUFFER for c in fx)
            if vs:
                m.Add(sum(v * (c.dauer + PUFFER + trav[c.id, t.id][1] // 2) for v, c in vs) <= cap)
                m.Add(sum(v for v, _ in vs) + len(fx) <= t.max_punkte)
            week += [(v, c) for v, c in vs]
        if week:
            m.Add(sum(v * (c.dauer + int(0.75 * trav[c.id, t.id][1] // 2)) for v, c in week) + fixed_week <= t.soll_min)
    obj = []
    for (ci, ti, d), v in y.items():
        c, t = cid[ci], tid[ti]
        w = 100000 - int(trav[ci, ti][0] * 20) - c.dauer // 2
        if c.bezug == ti: w += 3000
        elif ti in c.betreut: w += 1500
        if c.loc_team and c.loc_team == t.team: w += 800
        obj.append(v * w)
    m.Maximize(sum(obj))
    sv = cp_model.CpSolver(); sv.parameters.max_time_in_seconds = seconds; sv.parameters.num_workers = 4
    status = sv.Solve(m)
    chosen = {}  # (user, day) -> [C]
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        for (ci, ti, d), v in y.items():
            if sv.Value(v):
                chosen.setdefault((ti, d), []).append(cid[ci])
    for k, cs in f_user_day.items():
        chosen.setdefault(k, [])
    out, placed = [], {c.id: f_cnt.get(c.id, 0) for c in clients}
    dropped = []
    for (ti, d), cs in sorted(chosen.items()):
        t = tid[ti]; fx = {x.id for x in f_user_day.get((ti, d), [])}
        stops = list(cs) + [x for x in f_user_day.get((ti, d), [])]
        res = sequence(t, stops)
        while res is None and stops:  # Tag passt nicht: den Termin mit der größten Fahrt-Umwegigkeit herausnehmen (fixierte nie)
            cand = [c for c in stops if c.id not in fx]
            if not cand:
                break
            worst = max(cand, key=lambda c: trav[c.id, ti][0]); stops.remove(worst); dropped.append((worst, "passt nicht in den Tag (Fahrzeit, Zeitfenster, Tageslänge)"))
            res = sequence(t, stops)
        if not res:
            continue
        legs, km_tot, rueck_min, rueck_km = res
        for i, leg in enumerate(legs):
            c = leg["client"]
            out.append({"user": ti, "client": c.id, "day": d, "von": leg["von"], "bis": leg["bis"], "fahrt_min": leg["fahrt_min"], "fahrt_km": round(leg["fahrt_km"], 1),
                        "order": i, "fixiert": c.id in fx and any(f["user"] == ti and f["client"] == c.id and f["day"] == d for f in fixed), "rueck_min": rueck_min if i == len(legs) - 1 else 0,
                        "rueck_km": round(rueck_km, 1) if i == len(legs) - 1 else 0})
            placed[c.id] = placed.get(c.id, 0)
    # tatsächlich platzierte Termine je Klient (ohne fixierte Doppelzählung)
    count = {}
    for a in out:
        count[a["client"]] = count.get(a["client"], 0) + 1
    unplaced = []
    drop_reason = {}
    for c, why in dropped:
        drop_reason[c.id] = why
    for c in clients:
        missing = c.n - count.get(c.id, 0)
        if missing > 0:
            any_ok = any(eligible(c, t, d) for t in therapists for d in range(1, 8))
            why = drop_reason.get(c.id) or ("kein Therapeut mit passender Qualifikation, Arbeitstagen und Zeitfenster" if not any_ok else "Kapazität (Soll-Stunden, Tageslänge oder Punkte pro Tag) reicht nicht")
            unplaced.append({"client": c.id, "kuerzel": c.kuerzel, "fehlend": missing, "grund": why})
    per_user = {}
    for a in out:
        u = per_user.setdefault(a["user"], {"arbeit_min": 0, "fahrt_min": 0, "km": 0.0, "termine": 0})
        u["arbeit_min"] += a["bis"] - a["von"]; u["fahrt_min"] += a["fahrt_min"] + a["rueck_min"]; u["km"] += a["fahrt_km"] + a["rueck_km"]; u["termine"] += 1
    ohne = sum(1 for c in clients if c.loc is None) + sum(1 for t in therapists if t.start is None)
    kz = {"termine_gesamt": sum(c.n for c in clients), "termine_geplant": len(out), "status": {cp_model.OPTIMAL: "optimal", cp_model.FEASIBLE: "gute Lösung (Zeitlimit)"}.get(status, "keine Lösung"),
          "ohne_koordinaten": ohne, "je_therapeut": {k: {**v, "km": round(v["km"], 1), "soll_min": tid[k].soll_min} for k, v in per_user.items()}}
    return out, unplaced, kz
