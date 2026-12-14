"""Exporte: Stundenliste (PDF), Kilometerbuch (PDF/CSV), Lohnverrechnung (CSV/Excel). Nur freigegebene Tage; Lohnexport nur für abgeschlossene Monate."""
import base64, csv, io, uuid
from datetime import date, timedelta
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import select

from .abschluss import is_locked
from .auth import current, require
from .db import tenant_session
from .models import AuditLog, Client, ClientDecision, DaySheet, Entry, Location, Signature, Trip, User
from .zeit import compute_range, may_see, mileage, target

router = APIRouter()
PAYROLL = Depends(require("leitung", "admin", "lohnverrechnung"))
MONATE = ["Jänner", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"]


def span(jahr, monat):
    if monat:
        von = date(jahr, monat, 1)
        return von, (von + timedelta(32)).replace(day=1) - timedelta(1)
    return date(jahr, 1, 1), date(jahr, 12, 31)


def hh(m): return f"{'-' if m < 0 else ''}{abs(m) // 60}:{abs(m) % 60:02d}"
def dec(x, n=2): return f"{x:.{n}f}".replace(".", ",")  # österreichisches Zahlenformat für CSV
def d_at(d): return d.strftime("%d.%m.%Y")


def send(data: bytes, mime: str, name: str):
    return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


# ---------------- Kilometerbuch
@router.get("/exports/mileage.csv")
def mileage_csv(jahr: int, monat: int | None = None, user: str | None = None, c=Depends(current)):
    von, bis = span(jahr, monat)
    data = mileage(von, bis, user, c)
    with tenant_session(c["tid"]) as s:
        locs = {l.id: l.name for l in s.scalars(select(Location))}
        name = s.get(User, target(c, user)).name
    out = io.StringIO()
    w = csv.writer(out, delimiter=";")
    w.writerow(["Datum", "Von", "Bis", "Start", "Ziel", "Zweck", "Fahrzeug", "km-Stand", "km", "Kilometergeld EUR"])
    for t in data["trips"]:
        w.writerow([d_at(t["datum"]), t["von"] and t["von"].strftime("%H:%M"), t["bis"] and t["bis"].strftime("%H:%M"), locs.get(t["start_location_id"], ""),
                    locs.get(t["ziel_location_id"], ""), t["zweck"] or "", t["fahrzeug"] or "", t["km_stand"] or "", dec(t["km"], 1), dec(t["geld"])])
    w.writerow(["Summe", "", "", "", "", "", "", "", dec(data["km"], 1), dec(data["geld"])])
    return send(("﻿" + out.getvalue()).encode(), "text/csv; charset=utf-8", f"Kilometerbuch_{name.replace(' ', '_')}_{jahr}{f'-{monat:02d}' if monat else ''}.csv")


def pdf_doc(title, sub):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm, bottomMargin=15 * mm, title=title)
    st = getSampleStyleSheet()
    return buf, doc, st, [Paragraph(title, st["Title"]), Paragraph(sub, st["Normal"]), Spacer(1, 6 * mm)]


def table(rows, widths, header=True, align_right=()):
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.platypus import Table, TableStyle
    t = Table(rows, colWidths=[w * mm for w in widths], repeatRows=1 if header else 0)
    style = [("FONTSIZE", (0, 0), (-1, -1), 8.5), ("GRID", (0, 0), (-1, -1), .25, colors.HexColor("#c9d3d0")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
             ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e4ebe9")), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold")]
    for col in align_right:
        style.append(("ALIGN", (col, 0), (col, -1), "RIGHT"))
    t.setStyle(TableStyle(style))
    return t


@router.get("/exports/mileage.pdf")
def mileage_pdf(jahr: int, monat: int | None = None, user: str | None = None, c=Depends(current)):
    von, bis = span(jahr, monat)
    data = mileage(von, bis, user, c)
    with tenant_session(c["tid"]) as s:
        locs = {l.id: l.name for l in s.scalars(select(Location))}
        name = s.get(User, target(c, user)).name
    buf, doc, st, story = pdf_doc("Kilometerbuch", f"{name} · {MONATE[monat - 1] + ' ' if monat else ''}{jahr}")
    rows = [["Datum", "Start → Ziel", "Zweck", "Fahrzeug", "km", "EUR"]]
    for t in data["trips"]:
        rows.append([d_at(t["datum"]), f"{locs.get(t['start_location_id'], '–')} → {locs.get(t['ziel_location_id'], '–')}", t["zweck"] or "", t["fahrzeug"] or "PKW (privat)", dec(t["km"], 1), dec(t["geld"])])
    rows.append(["Summe", "", "", "", dec(data["km"], 1), dec(data["geld"])])
    story.append(table(rows, [22, 62, 32, 30, 16, 18], align_right=(4, 5)))
    doc.build(story)
    return send(buf.getvalue(), "application/pdf", f"Kilometerbuch_{name.replace(' ', '_')}_{jahr}{f'-{monat:02d}' if monat else ''}.pdf")


# ---------------- Stundenliste
@router.get("/exports/timesheet.pdf")
def timesheet_pdf(jahr: int, monat: int, user: str | None = None, c=Depends(current)):
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, KeepTogether, Paragraph, Spacer
    von, bis = span(jahr, monat)
    with tenant_session(c["tid"]) as s:
        uid = target(c, user); may_see(s, c, uid)
        u = s.get(User, uid)
        rng = compute_range(s, uid, von, bis)
        locs = {l.id: l.name for l in s.scalars(select(Location))}
        buf, doc, st, story = pdf_doc("Stundenliste", f"{u.name} · {MONATE[monat - 1]} {jahr}")
        sm = rng["summary"]
        story.append(table([["Ist (freigegeben)", "Soll", "Saldo", "Kilometer", "Kilometergeld"],
                            [hh(sm["ist_min"]), hh(sm["soll_min"]) if sm["soll_konfiguriert"] else "–", hh(sm["saldo_min"]) if sm["soll_konfiguriert"] else "–", f"{dec(sm['km'], 1)} km", f"{dec(sm['km_geld'])} EUR"]], [36, 30, 30, 36, 36]))
        story.append(Spacer(1, 5 * mm))
        for r in rng["days"]:
            head = f"{d_at(r['datum'])} · {['Mo','Di','Mi','Do','Fr','Sa','So'][r['datum'].weekday()]}"
            if r["kind"] in ("abwesenheit", "feiertag"):
                story.append(Paragraph(f"<b>{head}</b> · {r['label']} ({hh(r['gesamt_min'])} Tagessoll)", st["Normal"])); story.append(Spacer(1, 2 * mm)); continue
            if r["kind"] == "fehlt" or r["status"] != "freigegeben":
                story.append(Paragraph(f"<b>{head}</b> · <i>{'kein Tagesblatt' if r['kind'] == 'fehlt' else 'nicht freigegeben (' + r['status'] + ')'}</i>", st["Normal"])); story.append(Spacer(1, 2 * mm)); continue
            sh = s.scalar(select(DaySheet).where(DaySheet.user_id == uid, DaySheet.datum == r["datum"]))
            rows, sigs = [["Von–Bis", "Art", "Ort / Klient", "km", "Unterschrift"]], []
            for e in s.scalars(select(Entry).where(Entry.day_sheet_id == sh.id, Entry.aktiv).order_by(Entry.von, Entry.reihenfolge)):
                tr = s.scalar(select(Trip).where(Trip.entry_id == e.id)); sg = s.scalar(select(Signature).where(Signature.entry_id == e.id))
                img = ""
                if sg:
                    try:
                        img = Image(io.BytesIO(base64.b64decode(sg.image.split(",", 1)[1])), width=28 * mm, height=10 * mm, kind="proportional")
                    except Exception:
                        img = "(Bild nicht lesbar)"
                    img = [img, Paragraph(f"<font size=6>{sg.signer_name} · {sg.signed_at:%d.%m.%Y %H:%M}<br/>Hash {sg.data_hash[:12]}</font>", st["Normal"])]
                rows.append([f"{e.von:%H:%M}–{e.bis:%H:%M}" if e.von and e.bis else "–", {"weg": "Weg", "arbeit": "Arbeit", "heim": "Heimarbeit"}[e.typ] + (" (Ausfall)" if e.ausfall else ""),
                             " · ".join(x for x in [locs.get(e.location_id), e.name] if x) if e.typ != "weg" else f"{locs.get(tr.start_location_id, '–')} → {locs.get(tr.ziel_location_id, '–')}" if tr else "",
                             dec(tr.km, 1) if tr else "", img])
            ap = s.scalar(select(AuditLog).where(AuditLog.objekt_id == sh.id, AuditLog.aktion == "freigegeben").order_by(AuditLog.created_at.desc()).limit(1))
            vermerk = ""
            if ap:
                who = s.get(User, ap.user_id)
                vermerk = f" · freigegeben von {who.name if who else '?'} am {ap.created_at:%d.%m.%Y %H:%M}"
            story.append(KeepTogether([Paragraph(f"<b>{head}</b> · Gesamt {hh(r['gesamt_min'])} (Fahrt {hh(r['fahrzeit_min'])}, davon {hh(r['fahrt_arbeit_min'])} Arbeit){vermerk}", st["Normal"]),
                                       Spacer(1, 1 * mm), table(rows, [24, 20, 64, 14, 54]), Spacer(1, 4 * mm)]))
        doc.build(story)
        return send(buf.getvalue(), "application/pdf", f"Stundenliste_{u.name.replace(' ', '_')}_{jahr}-{monat:02d}.pdf")


# ---------------- Behandlungseinheiten je Klient (Leistungsnachweis mit Unterschrift)
def client_units(s, c, client_id, frm, to):
    from .klienten import may_see_client
    cl = s.get(Client, client_id)
    if not cl:
        raise HTTPException(404)
    may_see_client(s, c, cl.id)
    rows = []
    q = (select(Entry, DaySheet, User).join(DaySheet, DaySheet.id == Entry.day_sheet_id).join(User, User.id == DaySheet.user_id)
         .where(Entry.client_id == cl.id, Entry.aktiv, DaySheet.datum.between(frm, to)).order_by(DaySheet.datum, Entry.von))
    for e, d, u in s.execute(q):
        rows.append((e, d, u, s.scalar(select(Signature).where(Signature.entry_id == e.id))))
    return cl, rows


def unit_min(e): return int((e.bis.hour * 60 + e.bis.minute) - (e.von.hour * 60 + e.von.minute)) if e.von and e.bis else 0


@router.get("/exports/client.csv")
def client_csv(client: uuid.UUID, frm: date, to: date, c=Depends(current)):
    with tenant_session(c["tid"]) as s:
        cl, rows = client_units(s, c, client, frm, to)
        out = io.StringIO(); w = csv.writer(out, delimiter=";")
        w.writerow(["Datum", "Von", "Bis", "Minuten", "Therapeut", "Status Tagesblatt", "Ausfall", "Unterschrieben von", "Unterschrieben am", "Dokumentation"])
        for e, d, u, sg in rows:
            w.writerow([d_at(d.datum), e.von and e.von.strftime("%H:%M"), e.bis and e.bis.strftime("%H:%M"), unit_min(e), u.name, d.status, e.ausfall or "", sg.signer_name if sg else "", sg.signed_at.strftime("%d.%m.%Y %H:%M") if sg else "", e.doku or ""])
        return send(("\ufeff" + out.getvalue()).encode(), "text/csv; charset=utf-8", f"Einheiten_{cl.kuerzel}_{frm}_{to}.csv")


@router.get("/exports/client.pdf")
def client_pdf(client: uuid.UUID, frm: date, to: date, c=Depends(current)):
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, Paragraph, Spacer, TableStyle
    with tenant_session(c["tid"]) as s:
        cl, rows = client_units(s, c, client, frm, to)
        loc = s.get(Location, cl.location_id)
        buf, doc, st, story = pdf_doc("Leistungsnachweis Behandlungseinheiten", f"Klient {cl.kuerzel} · {loc.name} · {d_at(frm)} bis {d_at(to)}")
        for b in s.scalars(select(ClientDecision).where(ClientDecision.client_id == cl.id, (ClientDecision.gueltig_bis == None) | (ClientDecision.gueltig_bis >= frm)).order_by(ClientDecision.gueltig_von)):  # noqa: E711
            story.append(Paragraph(f"<b>Bescheid {b.bescheid_nr or '–'}</b> ({b.kostentraeger or '–'}): {b.leistung}" + (f" – {b.durchfuehrung}" if b.durchfuehrung else "") +
                                   (f" · {b.einheiten_woche:g} Einheit(en)/Woche" if b.einheiten_woche else ""), st["Normal"]))
        story.append(Spacer(1, 4 * mm))
        data = [["Datum", "Zeit", "Min", "Therapeut", "Status", "Unterschrift"]]
        n = mins = 0; spans = []
        for e, d, u, sg in rows:
            img = ""
            if sg:
                try:
                    img = Image(io.BytesIO(base64.b64decode(sg.image.split(",", 1)[1])), width=28 * mm, height=10 * mm, kind="proportional")
                except Exception:
                    img = "(Bild nicht lesbar)"
                img = [img, Paragraph(f"<font size=6>{sg.signer_name} · {sg.signed_at:%d.%m.%Y %H:%M}</font>", st["Normal"])]
            if not e.ausfall:
                n += 1; mins += unit_min(e)
            data.append([d_at(d.datum), f"{e.von:%H:%M}–{e.bis:%H:%M}" if e.von and e.bis else "–", unit_min(e), u.name, "Ausfall" if e.ausfall else d.status, img])
            if e.doku:
                data.append([Paragraph("<i>Doku:</i> " + e.doku.replace("&", "&amp;").replace("<", "&lt;").replace("\n", "<br/>"), st["Normal"]), "", "", "", "", ""])
                spans.append(len(data) - 1)
        t = table(data, [22, 26, 12, 42, 26, 52], align_right=(2,))
        t.setStyle(TableStyle([("SPAN", (0, i), (-1, i)) for i in spans]))
        story.append(t)
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(f"<b>Summe: {n} Einheiten, {hh(mins)} h</b> (Ausfälle nicht mitgezählt)", st["Normal"]))
        doc.build(story)
        return send(buf.getvalue(), "application/pdf", f"Einheiten_{cl.kuerzel}_{frm}_{to}.pdf")


# ---------------- Lohnverrechnung
COLS = ["Name", "E-Mail", "Soll (h)", "Gesamtarbeitszeit (h)", "Arbeitszeit (h)", "Fahrzeit als Arbeit (h)", "Fahrzeit gesamt (h)", "Heimarbeit (h)",
        "Urlaub (Tage)", "Krank (Tage)", "Fortbildung (Tage)", "Zeitausgleich (Tage)", "Sonstige Abwesenheit (Tage)", "Feiertage (Tage)", "Saldo Monat (h)", "Kilometer", "Kilometergeld (EUR)"]


def payroll_rows(c, jahr, monat):
    von, bis = span(jahr, monat)
    with tenant_session(c["tid"]) as s:
        if not is_locked(s, jahr, monat):
            raise HTTPException(409, "Der Monat ist noch nicht abgeschlossen. Die Leitung schließt ihn im Tab „Monat“.")
        out = []
        for u in s.scalars(select(User).where(User.aktiv).order_by(User.name)):
            if "therapeut" not in u.roles.split(","):
                continue
            t = compute_range(s, u.id, von, bis)["summary"]; a = t["abw_tage"]; h = lambda m: m / 60
            out.append([u.name, u.email, h(t["soll_min"]), h(t["ist_min"]), h(t["arbeit_min"]), h(t["fahrt_arbeit_min"]), h(t["fahrzeit_min"]), h(t["heim_min"]),
                        a["urlaub"], a["krank"], a["fortbildung"], a["zeitausgleich"], a["sonstiges"], t["feiertage"], h(t["saldo_min"]), t["km"], t["km_geld"]])
        return out


@router.get("/exports/payroll.csv")
def payroll_csv(jahr: int, monat: int, c=PAYROLL):
    out = io.StringIO(); w = csv.writer(out, delimiter=";"); w.writerow(COLS)
    for r in payroll_rows(c, jahr, monat):
        w.writerow([x if isinstance(x, str) else (str(x) if isinstance(x, int) else dec(x)) for x in r])
    return send(("﻿" + out.getvalue()).encode(), "text/csv; charset=utf-8", f"Lohnverrechnung_{jahr}-{monat:02d}.csv")


@router.get("/exports/payroll.xlsx")
def payroll_xlsx(jahr: int, monat: int, c=PAYROLL):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook(); ws = wb.active; ws.title = f"{monat:02d}-{jahr}"
    ws.append(COLS)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for r in payroll_rows(c, jahr, monat):
        ws.append([round(x, 2) if isinstance(x, float) else x for x in r])
    for col, w_ in zip("ABCDEFGHIJKLMNOP", [22, 28] + [16] * 14):
        ws.column_dimensions[col].width = w_
    ws.freeze_panes = "C2"
    buf = io.BytesIO(); wb.save(buf)
    return send(buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", f"Lohnverrechnung_{jahr}-{monat:02d}.xlsx")
