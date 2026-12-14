# HPK: Zeiterfassung, Dienstplan & Kilometerbuch

Mandantenfähige Web-App (PWA) für mobile Therapeut:innen: Tagesblatt mit Unterschrift der Klient:innen, Monatseinreichung und Freigabe, Zeitkonto, Abwesenheiten, Kilometergeld, Wochenplanung und Cockpit für die Leitung.

Live: https://hpk.pcmdwp.at (Organisation `pcm`)

## Stack

| Teil | Technik |
|---|---|
| Frontend | React 19 + Vite, PWA mit Offline-Warteschlange (`frontend/`) |
| Backend | FastAPI, SQLAlchemy 2, Alembic (`backend/`) |
| Datenbank | PostgreSQL, ein Schema für alle Mandanten, `tenant_id` an jeder Tabelle, Row-Level-Security (FORCE) |
| Planung | OR-Tools (Wochenplan mit Fahrzeit, Qualifikationen, Tagesfenster) |
| Betrieb | Hetzner Webhosting ohne Docker: uvicorn hinter Apache-Proxy, Cron-Watchdog (`deploy/`) |

## Funktionen

- **Tagesblatt:** Weg, Arbeitspunkt (mit Klient:in, Bescheid und letzten Einheiten), Pause, Büro. Unterschrift am Bildschirm, Doku mit Textbausteinen, Ausfall/Klient nicht da. Änderungen nach der Unterschrift erzeugen eine neue Version mit Pflichtgrund und neuer Unterschrift. Die Doku ist bis zum Monatsabschluss ohne neue Version änderbar.
- **Offline:** Einträge, Änderungen, Doku und Unterschriften werden lokal gequeued und bei Netz übertragen (idempotent über Client-UUIDs).
- **Monat:** Monatskalender mit Status je Tag, Einreichung am Monatsende, Freigabe durch die Leitung (einzeln oder alle Tage), Ablehnung mit Pflicht-Kommentar und Überarbeitung einzelner Tage. Monatsabschluss sperrt Änderungen.
- **Zeitberechnung:** Soll/Ist/Saldo, 75/25-Fahrzeitregel, Feiertage und Abwesenheiten als Soll-Gutschrift, Parameter mit „gültig ab“, Jahreskonto mit Prognose.
- **Abwesenheiten:** Krankenstand gilt sofort. Urlaub, Zeitausgleich und Fortbildung werden beantragt und von der Leitung genehmigt oder abgelehnt (mit Grund). Zahl offener Anträge am Tab „Freigaben“, Mail bei Antrag und Entscheidung.
- **Kilometerbuch:** Fahrzeuge, einstellbares Kilometergeld, Exporte (PDF, CSV, Lohn-Export).
- **Planung und Cockpit:** Wochenplan mit Google-Maps-Route, manuelle Zuweisung, Vertretungsbedarf bei Abwesenheit, Team-Kalender, Berichte (Soll/Ist, Salden, Ausfälle, Fahrleistung).
- **Klient:innen:** Bescheid-Upload (PDF/PNG/JPEG, max. 10 MB), Doku-Historie, Export der Behandlungseinheiten mit Unterschrift.
- **Konto und Sicherheit:** JWT mit Rollen, Passwort-Reset per Mail, Passwortwechsel beim ersten Login bei vergebenem Startpasswort, Rate-Limit gegen Fehlversuche, Audit-Log.
- **Mails:** Passwort-Reset, Anträge, Wochenerinnerung (Montag 07:00) an Therapeut:innen mit fehlenden Tagen.

Rollen: `therapeut`, `teamleitung`, `leitung`, `lohnverrechnung`, `admin`.

## Demo-Zugänge (Organisation `pcm`)

Nur Testdaten. Vor echtem Einsatz Passwörter ändern.

| Rolle | E-Mail | Passwort |
|---|---|---|
| Admin + Leitung | admin@pcm.local | `AdminPw-ChangeMe1` |
| Therapeut:in West | thera@pcm.local | `Thera-ChangeMe1` |
| Therapeut:in Ost | thera2@pcm.local | `Thera2-ChangeMe1` |

Demo-Daten auf dem Live-System: 9 Arbeitspunkte (Praxis Eben und 8 im Ennstal mit ungefähren Koordinaten), 13 Klient:innen mit erfundenen Bescheiden (K-017, E-101 bis E-106 für West, E-201 bis E-206 für Ost), vier Textbausteine, zwei Wochenpläne (ab 04.01.2027 ausgerollt, ab 01.02.2027 Entwurf), Beispieleinträge im Dezember 2026 und März 2027.

Neu aufbauen (idempotent, über die API, nach `create_tenant.py`): `python backend/seed_demo.py <url> <organisation> <admin-email> <admin-passwort>`. Es legt die zwei Therapeut:innen (Startpasswörter wie oben, beim ersten Login ist ein Wechsel Pflicht), Parameter, Arbeitspunkte, Klient:innen mit Bescheid und Zuteilung sowie Textbausteine an. Pläne und Beispieleinträge gehören nicht dazu, die erzeugst du in der App unter „Planung“ und „Heute“.

## Lokal starten

```bash
# Backend (Python 3.11+, PostgreSQL erreichbar)
cd backend && python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
export DATABASE_URL=postgresql+psycopg://USER:PW@HOST/DB JWT_SECRET=<zufall>
alembic upgrade head
uvicorn app.main:app --port 8000

# Frontend
cd frontend && npm install && npm run dev   # proxyt /api/v1 auf 127.0.0.1:8000

# Tests
cd backend && pytest test_ratelimit.py test_zeit.py test_plan.py   # test_tenancy.py braucht eine echte DB
```

Umgebungsvariablen: `DATABASE_URL` (App-User mit RLS), `DATABASE_URL_OWNER` (nur Migrationen und Skripte), `JWT_SECRET`, optional `MAIL_FROM`, `BASE_URL`. Zugangsdaten gehören in eine `.env` auf dem Server, nie ins Repo.

Neuen Mandanten anlegen: `python create_tenant.py <slug> "<Name>" <admin-email> <passwort>` (mit `DATABASE_URL_OWNER`). Weitere Benutzer legt die Verwaltung in der App an.

## Deploy

`SSHPASS=... deploy/deploy.sh` baut das Frontend, synchronisiert per rsync, installiert Abhängigkeiten, richtet die Cron-Jobs (Watchdog jede Minute, Wochenmail Montag 07:00) ein und startet neu. Nach dem Deploy braucht `/health` etwa 15 bis 20 Sekunden.

## Noch offen

- Zwei-Faktor-Anmeldung.
- Test auf echten iOS-/Android-Geräten (bisher nur Browser im Handyformat).
