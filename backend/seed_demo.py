"""Demo-Daten (Ennstal) über die API anlegen, idempotent.
usage: python seed_demo.py <base-url> <tenant> <admin-email> <admin-passwort>
  z.B. python seed_demo.py https://hpk.pcmdwp.at pcm admin@pcm.local '...'
Legt an: 2 Therapeut:innen (Startpasswort -> Wechsel beim ersten Login), Parameter, 8 Arbeitspunkte,
12 Klient:innen mit Bescheid und Zuteilung, Textbausteine. Nur Testdaten, Klient:innen nur als Kürzel."""
import sys
import httpx

base, tenant, email, pw = sys.argv[1:5]
c = httpx.Client(base_url=base.rstrip("/") + "/api/v1", timeout=30)
r = c.post("/auth/login", json={"tenant": tenant, "email": email, "password": pw}); r.raise_for_status()
c.headers["authorization"] = "Bearer " + r.json()["token"]


def call(method, path, body=None):
    r = c.request(method, path, json=body)
    assert r.status_code < 300, (path, r.status_code, r.text)
    return r.json() if r.content else None


users = {u["email"]: u["id"] for u in call("GET", "/users")}
for mail, name, start in [("thera@pcm.local", "Test Therapeut", "Thera-ChangeMe1"), ("thera2@pcm.local", "Vertretung Test", "Thera2-ChangeMe1")]:
    users.get(mail) or users.update({mail: call("POST", "/users", {"email": mail, "name": name, "password": start, "roles": ["therapeut"]})["id"]})
t1, t2 = users["thera@pcm.local"], users["thera2@pcm.local"]

base_p = dict(tage=[1, 2, 3, 4, 5], bundesland="S", ferien_frei="nein", max_punkte_tag=6, tag_von="08:00", tag_bis="17:00", qualifikationen="")
call("PUT", f"/users/{t1}/params", dict(base_p, soll_h_woche=20, start_lat=47.3933, start_lon=13.6889, heim_adresse="Hauptstraße 1, 8970 Schladming", gueltig_ab="2026-01-01"))
call("PUT", f"/users/{t2}/params", dict(base_p, soll_h_woche=25, start_lat=47.5667, start_lon=14.2436, heim_adresse="Hauptplatz 1, 8940 Liezen", gueltig_ab="2026-01-01"))

# (Name, Typ, Adresse, lat, lon)
ORTE = [("Praxis Schladming", "praxis", "Hauptstraße, 8970 Schladming", 47.3933, 13.6889),
        ("Kindergarten Haus im Ennstal", "kindergarten", "8967 Haus im Ennstal", 47.3567, 13.7217),
        ("Volksschule Ramsau am Dachstein", "schule", "8972 Ramsau am Dachstein", 47.4156, 13.6417),
        ("Praxis Gröbming", "praxis", "8962 Gröbming", 47.4457, 13.9004),
        ("Praxis Liezen", "praxis", "Hauptplatz, 8940 Liezen", 47.5667, 14.2436),
        ("Volksschule Irdning", "schule", "8952 Irdning", 47.4930, 14.0420),
        ("Kindergarten Stainach", "kindergarten", "8950 Stainach", 47.5372, 14.0953),
        ("Praxis Admont", "praxis", "8911 Admont", 47.5736, 14.4603)]
have = {l["name"]: l["id"] for l in call("GET", "/locations")}
loc = {n: have.get(n) or call("POST", "/locations", dict(name=n, typ=ty, adresse=ad, lat=la, lon=lo))["id"] for n, ty, ad, la, lo in ORTE}

# (Kürzel, Ort, Therapeut:in, Leistung, Durchführung, Einheiten/Woche, Dauer min, Tage, von, bis)
KLIENTEN = [("E-101", "Praxis Schladming", t1, "Logopädie", "Artikulationstraining, Spiel- und Bildmaterial", 2, 45, [1, 2, 3, 4], None, None),
            ("E-102", "Praxis Schladming", t1, "Ergotherapie", "Feinmotorik, Schreibvorbereitung", 1, 60, [2, 4], "13:00", "17:00"),
            ("E-103", "Kindergarten Haus im Ennstal", t1, "Frühförderung", "Gruppenintegriert im Kindergarten", 1, 60, [1, 3], "08:00", "12:00"),
            ("E-104", "Volksschule Ramsau am Dachstein", t1, "Logopädie", "Einzelsetting in der Schule, nach Absprache mit Lehrerin", 2, 45, [1, 2, 3, 4, 5], "08:00", "13:00"),
            ("E-105", "Praxis Gröbming", t1, "Physiotherapie", "Gleichgewicht und Haltung", 1, 45, [3, 5], None, None),
            ("E-106", "Praxis Gröbming", t1, "Ergotherapie", "Wahrnehmungsförderung", 2, 60, [1, 2, 3, 4, 5], "09:00", "16:00"),
            ("E-201", "Praxis Liezen", t2, "Logopädie", "Sprachverständnis, Wortschatz", 2, 45, [1, 2, 3, 4, 5], None, None),
            ("E-202", "Praxis Liezen", t2, "Ergotherapie", "Alltagstraining", 1, 60, [1, 3, 5], "08:00", "14:00"),
            ("E-203", "Volksschule Irdning", t2, "Logopädie", "Einzelsetting in der Schule", 2, 45, [2, 3, 4], "08:00", "12:30"),
            ("E-204", "Kindergarten Stainach", t2, "Frühförderung", "Gruppenintegriert", 1, 60, [2, 4], "08:00", "12:00"),
            ("E-205", "Praxis Admont", t2, "Physiotherapie", "Bewegungsaufbau nach OP", 2, 45, [1, 2, 3, 4, 5], None, None),
            ("E-206", "Praxis Admont", t2, "Ergotherapie", "Handtherapie", 1, 60, [4, 5], "10:00", "17:00")]
have = {k["kuerzel"] for k in call("GET", "/clients")}
for ku, o, t, le, wie, e, d, tg, v, b in KLIENTEN:
    if ku in have:
        continue
    k = call("POST", "/clients", dict(kuerzel=ku, location_id=loc[o], zeitfenster_tage=tg, zeit_von=v, zeit_bis=b, bezug_user_id=t))
    call("PUT", f"/clients/{k['id']}/therapists", dict(user_ids=[t]))
    call("POST", f"/clients/{k['id']}/decisions", dict(bescheid_nr=f"BH-2026-{ku[2:]}", kostentraeger="Land Steiermark", leistung=le, durchfuehrung=wie,
                                                      einheiten_woche=e, dauer_min=d, gueltig_von="2026-01-01", gueltig_bis="2027-12-31"))

BAUSTEINE = [("Gute Mitarbeit", "Gute Mitarbeit, Ziele der Einheit erreicht."), ("Hausaufgabe", "Hausaufgabe für die nächste Woche besprochen und mitgegeben."),
             ("Elterngespräch", "Kurzes Gespräch mit den Eltern zum Verlauf geführt."), ("Übung wiederholt", "Übung aus der Vorwoche wiederholt und gefestigt.")]
have = {b["titel"] for b in call("GET", "/textblocks")}
for i, (t, x) in enumerate(BAUSTEINE):
    t in have or call("POST", "/textblocks", dict(titel=t, text=x, reihenfolge=i))
print("ok:", len(call("GET", "/locations")), "Arbeitspunkte,", len(call("GET", "/clients")), "Klient:innen,", len(call("GET", "/textblocks")), "Textbausteine")
