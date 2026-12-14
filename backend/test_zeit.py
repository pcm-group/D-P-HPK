"""pytest -q test_zeit.py  (reine Logik, keine DB)"""
from datetime import time as t
from app.zeit import DEFAULTS, calc, rnd

def test_75_25_beispiel_aus_pflichtenheft():  # Fahrt 40 min → 30 min Arbeit, 10 min Fahrzeit-Rest
    r = calc([("weg", t(7, 30), t(8, 10))], DEFAULTS)
    assert (r["fahrt_arbeit_min"], r["fahrt_rest_min"], r["fahrzeit_min"], r["gesamt_min"]) == (30, 10, 40, 30)

def test_rest_zaehlt_wenn_aktiv():
    assert calc([("weg", t(7, 30), t(8, 10))], DEFAULTS | {"fahrzeit_rest_zaehlt_als_arbeit": True})["gesamt_min"] == 40

def test_tag_summe_und_heimarbeit():
    r = calc([("weg", t(7, 0), t(7, 40)), ("arbeit", t(8, 0), t(9, 0)), ("heim", t(15, 0), t(16, 0))], DEFAULTS)
    assert r["gesamt_min"] == 30 + 60 + 60

def test_rundung_kaufmaennisch():
    assert rnd(30.5, 1) == 31 and rnd(22, 5) == 20 and rnd(23, 5) == 25
    assert calc([("weg", t(7, 0), t(7, 41))], DEFAULTS)["fahrt_arbeit_min"] == 31  # 30,75 → 31

def test_ungueltige_zeiten_zaehlen_nicht():
    assert calc([("arbeit", t(9, 0), t(8, 0)), ("arbeit", None, None)], DEFAULTS)["gesamt_min"] == 0


def test_feiertage_oesterreich_2026():
    from datetime import date
    from app.kalender import easter, feiertage_at
    assert easter(2026) == date(2026, 4, 5) and easter(2025) == date(2025, 4, 20)
    f = dict(feiertage_at(2026))
    assert f[date(2026, 4, 6)] == "Ostermontag" and f[date(2026, 5, 14)] == "Christi Himmelfahrt"
    assert f[date(2026, 5, 25)] == "Pfingstmontag" and f[date(2026, 6, 4)] == "Fronleichnam" and len(f) == 13


def test_kilometergeld_nach_fahrzeug():
    from types import SimpleNamespace as V
    from app.zeit import geld
    cfg = DEFAULTS | {"km_satz_pkw": 0.5, "km_satz_fahrrad": 0.4}
    assert geld(10, None, cfg) == 5 and geld(10, V(typ="fahrrad", privat=True), cfg) == 4 and geld(10, V(typ="pkw", privat=False), cfg) == 0


def test_format_helfer():
    from app.exports import dec, hh
    assert hh(95) == "1:35" and hh(-145) == "-2:25" and dec(14.25) == "14,25" and dec(28.5, 1) == "28,5"
