"""pytest -q test_plan.py (reine Logik, kein DB)"""
from app.plancore import C, T, dist, sequence, solve

SALZ, EBEN, BISCH = (47.80, 13.04), (47.45, 13.24), (47.42, 13.22)


def th(i, tage=(1, 2, 3, 4, 5), soll=20 * 60, **k):
    return T(id=i, name=i, tage=set(tage), von=8 * 60, bis=17 * 60, soll_min=soll, start=EBEN, **k)


def test_distanz():
    km, mi = dist(EBEN, BISCH)
    assert 3 < km < 8 and mi > 0 and dist(None, BISCH) == (0.0, 0)


def test_alle_termine_geplant_und_regeln_gelten():
    t = [th("a"), th("b", tage=(1, 2), quali="ergo")]  # nur a ohne Quali-Tags
    t[1].quali = {"ergo"}
    cs = [C("c1", "K1", BISCH, None, {1, 2, 3, 4, 5}, None, None, 2, 60), C("c2", "K2", EBEN, None, {1, 2, 3, 4, 5}, 9 * 60, 12 * 60, 1, 50),
          C("c3", "K3", BISCH, None, {1, 2}, None, None, 1, 60, quali="ergo")]
    out, unp, kz = solve(t, cs, seconds=5)
    assert not unp and len(out) == 4
    assert all(a["user"] == "b" for a in out if a["client"] == "c3") and all(a["day"] in (1, 2) for a in out if a["user"] == "b")
    c2 = [a for a in out if a["client"] == "c2"][0]; assert 9 * 60 <= c2["von"] and c2["bis"] <= 12 * 60       # Zeitfenster
    days = [(a["user"], a["day"]) for a in out if a["client"] == "c1"]; assert len(set(days)) == 2                  # max. ein Termin je Klient und Tag


def test_soll_stunden_deckeln_und_unplanbares_wird_gemeldet():
    t = [th("a", soll=120)]  # nur 2 h pro Woche
    cs = [C("c1", "K1", EBEN, None, {1, 2, 3}, None, None, 3, 60)]
    out, unp, _ = solve(t, cs, seconds=5)
    assert len(out) == 2 and unp[0]["fehlend"] == 1
    out, unp, _ = solve([th("a")], [C("c9", "K9", EBEN, None, {1}, None, None, 1, 60, quali="logo")], seconds=5)
    assert not out and "Qualifikation" in unp[0]["grund"]


def test_fixierte_bleiben_und_verbrauchen_kapazitaet():
    t = [th("a", soll=120)]
    cs = [C("c1", "K1", EBEN, None, {1, 2, 3}, None, None, 2, 60), C("c2", "K2", EBEN, None, {1, 2, 3}, None, None, 1, 60)]
    out, unp, _ = solve(t, cs, fixed=[{"user": "a", "client": "c2", "day": 3}], seconds=5)
    assert any(a["client"] == "c2" and a["day"] == 3 and a["fixiert"] for a in out) and len(out) == 2  # fixiert + genau ein weiterer Termin


def test_sequence_zeitfenster_unmoeglich():
    c = C("c", "K", EBEN, None, {1}, 7 * 60, 8 * 60 + 30, 1, 60)
    assert sequence(th("a"), [c]) is None
