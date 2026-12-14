import uuid
from datetime import date, datetime, time
from sqlalchemy import ForeignKey, LargeBinary, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def pk():
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


class Tenant(Base):  # no RLS: needed to resolve a slug before the tenant is known
    __tablename__ = "tenants"
    id: Mapped[uuid.UUID] = pk()
    slug: Mapped[str] = mapped_column(String(63), unique=True)
    name: Mapped[str] = mapped_column(String(200))


class TenantRow:
    """Every table below carries tenant_id; the migration turns on RLS for all of them."""
    id: Mapped[uuid.UUID] = pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class User(TenantRow, Base):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(255))
    roles: Mapped[str] = mapped_column(String(100), default="therapeut")  # csv: therapeut,teamleitung,leitung,lohnverrechnung,admin
    aktiv: Mapped[bool] = mapped_column(default=True)
    pw_aendern: Mapped[bool] = mapped_column(default=False, server_default="false")  # Initialpasswort: Wechsel beim nächsten Login erzwingen
    team_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("teams.id", use_alter=True))


class Team(TenantRow, Base):
    __tablename__ = "teams"
    name: Mapped[str] = mapped_column(String(200))
    region: Mapped[str | None] = mapped_column(String(200))
    leitung_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class Location(TenantRow, Base):
    __tablename__ = "locations"
    name: Mapped[str] = mapped_column(String(200))
    typ: Mapped[str] = mapped_column(String(30))  # praxis|schule|kindergarten|hausbesuch|zuhause
    adresse: Mapped[str | None] = mapped_column(Text)
    lat: Mapped[float | None]
    lon: Mapped[float | None]  # PostGIS later, when the optimizer needs it
    team_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("teams.id"))
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))  # persönlicher Ort (Zuhause): nur für diese Person und die Leitung sichtbar


class DaySheet(TenantRow, Base):
    __tablename__ = "day_sheets"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    datum: Mapped[date]
    status: Mapped[str] = mapped_column(String(20), default="offen")  # offen|eingereicht|freigegeben|abgelehnt


class Entry(TenantRow, Base):
    __tablename__ = "entries"
    day_sheet_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("day_sheets.id"))
    typ: Mapped[str] = mapped_column(String(10))  # weg|arbeit|heim
    reihenfolge: Mapped[int]
    von: Mapped[time | None]
    bis: Mapped[time | None]
    location_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("locations.id"))
    name: Mapped[str | None] = mapped_column(String(200))  # Klient-Kennung (kein Klarname, DSGVO Art. 9)
    version: Mapped[int] = mapped_column(default=1)
    aktiv: Mapped[bool] = mapped_column(default=True)  # False = durch neuere Version ersetzt, bleibt sichtbar
    nachtraeglich: Mapped[bool] = mapped_column(default=False)
    vorgaenger_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("entries.id"))
    client_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clients.id"))
    ausfall: Mapped[str | None] = mapped_column(String(20))  # patient_krank|abgesagt|nicht_angetroffen|verschoben; gesetzt = Termin ist ausgefallen
    ausfall_kurzfristig: Mapped[bool] = mapped_column(default=False)
    ausfall_ersatz: Mapped[str | None] = mapped_column(String(12))  # einsatz|heimarbeit|termin|offen
    ausfall_ersatz_datum: Mapped[date | None]
    vertretung_fuer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))  # Einsatz als Vertretung für diese Person
    doku: Mapped[str | None] = mapped_column(Text)  # Dokumentation der Einheit (Freitext, kein Klarname)


class Trip(TenantRow, Base):
    __tablename__ = "trips"
    entry_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("entries.id"), unique=True)
    start_location_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("locations.id"))
    ziel_location_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("locations.id"))
    km: Mapped[float]
    km_stand: Mapped[int | None]
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("vehicles.id"))
    zweck: Mapped[str | None] = mapped_column(String(200))


class Signature(TenantRow, Base):
    __tablename__ = "signatures"
    entry_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("entries.id"), unique=True)
    image: Mapped[str] = mapped_column(Text)  # PNG data-URL; at-rest encryption: see Pflichtenheft 14.2 (open)
    signer_name: Mapped[str] = mapped_column(String(200))
    data_hash: Mapped[str] = mapped_column(String(64))
    signed_at: Mapped[datetime] = mapped_column(server_default=func.now())
    device: Mapped[str | None] = mapped_column(String(300))


class AuditLog(TenantRow, Base):  # append-only: trigger in migration blocks UPDATE/DELETE
    __tablename__ = "audit_log"
    objekt_typ: Mapped[str] = mapped_column(String(30))
    objekt_id: Mapped[uuid.UUID]
    aktion: Mapped[str] = mapped_column(String(30))
    alt: Mapped[dict | None] = mapped_column(JSONB)
    neu: Mapped[dict | None] = mapped_column(JSONB)
    kommentar: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[uuid.UUID | None]


class Setting(TenantRow, Base):  # versioniert: es gilt der jüngste Wert mit gueltig_ab <= Stichtag, alte Monate bleiben unverändert
    __tablename__ = "settings"
    __table_args__ = (UniqueConstraint("tenant_id", "key", "gueltig_ab"),)
    key: Mapped[str] = mapped_column(String(60))
    value: Mapped[dict] = mapped_column(JSONB)  # {"v": ...}
    gueltig_ab: Mapped[date]


class TherapistParam(TenantRow, Base):
    __tablename__ = "therapist_params"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", "gueltig_ab"),)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    soll_h_woche: Mapped[float]
    tage: Mapped[str] = mapped_column(String(20), default="1,2,3,4,5")  # ISO-Wochentage
    bundesland: Mapped[str] = mapped_column(String(2), default="S")  # Feiertage/Schulferien
    ferien_frei: Mapped[str] = mapped_column(String(10), default="nein")  # ganz|teilweise|nein
    start_lat: Mapped[float | None]  # Startpunkt (Wohnadresse/Stammstandort) für Fahrstrecken
    start_lon: Mapped[float | None]
    max_km_tag: Mapped[float | None]
    max_punkte_tag: Mapped[int] = mapped_column(default=6)
    tag_von: Mapped[time] = mapped_column(default=time(8, 0))
    tag_bis: Mapped[time] = mapped_column(default=time(17, 0))
    qualifikationen: Mapped[str] = mapped_column(String(200), default="")  # kommagetrennte Tags
    heim_adresse: Mapped[str | None] = mapped_column(String(300))
    gueltig_ab: Mapped[date]


class Vehicle(TenantRow, Base):
    __tablename__ = "vehicles"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    typ: Mapped[str] = mapped_column(String(20))  # pkw|motorrad|fahrrad — bestimmt den Kilometergeld-Satz
    kennzeichen: Mapped[str | None] = mapped_column(String(20))
    privat: Mapped[bool] = mapped_column(default=True)  # Firmenfahrzeug = kein Kilometergeld
    aktiv: Mapped[bool] = mapped_column(default=True)


class Absence(TenantRow, Base):
    __tablename__ = "absences"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    typ: Mapped[str] = mapped_column(String(20))  # krank|urlaub|fortbildung|zeitausgleich|sonstiges
    von: Mapped[date]
    bis: Mapped[date]
    status: Mapped[str] = mapped_column(String(20), default="beantragt")  # beantragt|genehmigt|abgelehnt
    kommentar: Mapped[str | None] = mapped_column(Text)
    erfasst_von: Mapped[uuid.UUID | None]


class CalendarException(TenantRow, Base):
    __tablename__ = "calendar_exceptions"
    typ: Mapped[str] = mapped_column(String(20))  # feiertag|schliesstag
    datum: Mapped[date]
    bundesland: Mapped[str | None] = mapped_column(String(2))  # NULL = alle
    bezeichnung: Mapped[str] = mapped_column(String(100))


class SchoolHoliday(TenantRow, Base):
    __tablename__ = "school_holidays"
    bundesland: Mapped[str] = mapped_column(String(2))
    bezeichnung: Mapped[str] = mapped_column(String(100))
    von: Mapped[date]
    bis: Mapped[date]


class MonthLock(TenantRow, Base):  # Monat abgeschlossen (z. B. nach Lohnexport); nur Leitung öffnet mit Begründung wieder
    __tablename__ = "month_locks"
    __table_args__ = (UniqueConstraint("tenant_id", "jahr", "monat"),)
    jahr: Mapped[int]
    monat: Mapped[int]
    closed_by: Mapped[uuid.UUID | None]


class TimeCarryover(TenantRow, Base):  # Jahreskonto: Übertrag aus dem Vorjahr, Auszahlung am Jahresende (Minuten)
    __tablename__ = "time_carryover"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", "jahr"),)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    jahr: Mapped[int]
    uebertrag_min: Mapped[int] = mapped_column(default=0)
    auszahlung_min: Mapped[int] = mapped_column(default=0)


class Client(TenantRow, Base):  # Klient:in nur als Kürzel (DSGVO Art. 9), fest einem Arbeitspunkt zugeordnet
    __tablename__ = "clients"
    __table_args__ = (UniqueConstraint("tenant_id", "kuerzel"),)
    kuerzel: Mapped[str] = mapped_column(String(40))
    location_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("locations.id"))
    aktiv: Mapped[bool] = mapped_column(default=True)
    notiz: Mapped[str | None] = mapped_column(Text)
    zeitfenster_tage: Mapped[str] = mapped_column(String(20), default="1,2,3,4,5")  # ISO-Wochentage, an denen Termine möglich sind
    zeit_von: Mapped[time | None]
    zeit_bis: Mapped[time | None]
    bezug_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))  # Bezugsperson bleibt nach Möglichkeit
    quali: Mapped[str | None] = mapped_column(String(80))  # benötigte Qualifikation (Tag)
    ferien_modus: Mapped[str] = mapped_column(String(10), default="durch")  # pausiert|durch (Schulferien)


class ClientDecision(TenantRow, Base):  # Bescheid + Auftrag: was genau und wie genau gemacht wird
    __tablename__ = "client_decisions"
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"))
    bescheid_nr: Mapped[str | None] = mapped_column(String(80))
    kostentraeger: Mapped[str | None] = mapped_column(String(120))
    leistung: Mapped[str] = mapped_column(Text)  # was genau
    durchfuehrung: Mapped[str | None] = mapped_column(Text)  # wie genau
    einheiten_woche: Mapped[float | None]
    dauer_min: Mapped[int | None]
    gueltig_von: Mapped[date | None]
    gueltig_bis: Mapped[date | None]


class ClientTherapist(TenantRow, Base):  # wer den Klienten betreut (und deshalb Bescheid/Auftrag sehen darf)
    __tablename__ = "client_therapists"
    __table_args__ = (UniqueConstraint("tenant_id", "client_id", "user_id"),)
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))


class Substitution(TenantRow, Base):  # Vertretung eines Klienten-Termins bei Abwesenheit des Therapeuten
    __tablename__ = "substitutions"
    __table_args__ = (UniqueConstraint("tenant_id", "datum", "client_id"),)
    datum: Mapped[date]
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"))
    original_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    vertretung_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))  # NULL = Termin fällt aus
    status: Mapped[str] = mapped_column(String(12))  # bestaetigt|entfaellt
    entry_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("entries.id"))
    von: Mapped[time | None]
    bis: Mapped[time | None]


class PlanRun(TenantRow, Base):
    __tablename__ = "plan_runs"
    gueltig_ab: Mapped[date]
    team_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("teams.id"))
    status: Mapped[str] = mapped_column(String(14), default="laeuft")  # laeuft|entwurf|freigegeben|ersetzt|fehler
    kennzahlen: Mapped[dict | None] = mapped_column(JSONB)
    meldung: Mapped[str | None] = mapped_column(Text)
    basis_plan_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("plan_runs.id"))
    erstellt_von: Mapped[uuid.UUID | None]
    freigegeben_von: Mapped[uuid.UUID | None]


class WeekPlan(TenantRow, Base):  # Standardwoche eines Therapeuten
    __tablename__ = "week_plans"
    plan_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plan_runs.id"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))


class Assignment(TenantRow, Base):
    __tablename__ = "assignments"
    week_plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("week_plans.id"))
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"))
    wochentag: Mapped[int]  # ISO 1..7
    von: Mapped[time]
    bis: Mapped[time]
    fahrt_min: Mapped[int] = mapped_column(default=0)  # Fahrt davor
    fahrt_km: Mapped[float] = mapped_column(default=0)
    fixiert: Mapped[bool] = mapped_column(default=False)  # bleibt bei Neuplanung unverändert
    reihenfolge: Mapped[int] = mapped_column(default=0)


class PasswordReset(TenantRow, Base):
    __tablename__ = "password_resets"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]
    used: Mapped[bool] = mapped_column(default=False)


class ClientDocument(TenantRow, Base):  # hochgeladener Bescheid (PDF/Bild), liegt in der DB: mandantengetrennt per RLS, im Backup enthalten
    __tablename__ = "client_documents"
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"))
    decision_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("client_decisions.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(String(200))
    mime: Mapped[str] = mapped_column(String(40))
    size: Mapped[int]
    data: Mapped[bytes] = mapped_column(LargeBinary)
    uploaded_by: Mapped[uuid.UUID | None]


class AbsenceDocument(TenantRow, Base):  # z.B. Krankmeldung, sichtbar für Person und Vorgesetzte
    __tablename__ = "absence_documents"
    absence_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("absences.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    mime: Mapped[str] = mapped_column(String(40))
    size: Mapped[int]
    data: Mapped[bytes] = mapped_column(LargeBinary)
    uploaded_by: Mapped[uuid.UUID | None]


class TextBlock(TenantRow, Base):  # Textbaustein für die Dokumentation, von der Leitung gepflegt
    __tablename__ = "text_blocks"
    titel: Mapped[str] = mapped_column(String(60))
    text: Mapped[str] = mapped_column(String(1000))
    reihenfolge: Mapped[int] = mapped_column(default=0)
