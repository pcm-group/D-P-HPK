import { useEffect, useState } from "react";
import { api, download, upload } from "./api.js";
import { Sheet } from "./Sheet.jsx";
import { ExportBtn } from "./Monat.jsx";

export const dur = m => { const a = Math.abs(Math.round(m)); return `${m < 0 ? "−" : ""}${Math.floor(a / 60)}:${String(a % 60).padStart(2, "0")} h`; };
const eur = n => n.toLocaleString("de-AT", { style: "currency", currency: "EUR" });
export const ABS = { krank: "Krankenstand", urlaub: "Urlaub", fortbildung: "Fortbildung", zeitausgleich: "Zeitausgleich", sonstiges: "Sonstige Abwesenheit" };
const ym = d => d.toLocaleDateString("sv-SE").slice(0, 7);
const lastDay = m => { const [y, mo] = m.split("-").map(Number); return `${m}-${String(new Date(y, mo, 0).getDate()).padStart(2, "0")}`; };

export default function Zeit({ me }) {
  const manager = me.roles.some(r => ["leitung", "admin"].includes(r));
  const [month, setMonth] = useState(ym(new Date()));
  const [view, setView] = useState("zeit");
  const [users, setUsers] = useState([]); const [user, setUser] = useState("");
  const [form, setForm] = useState(false); const [reload, setReload] = useState(0);
  const [data, setData] = useState(null); const [locs, setLocs] = useState([]); const [err, setErr] = useState("");
  useEffect(() => { if (manager) api("/users").then(setUsers); api("/locations").then(setLocs); }, [manager]);
  useEffect(() => {
    setData(null); setErr("");
    const q = `frm=${month}-01&to=${lastDay(month)}${user ? "&user=" + user : ""}`;
    api(view === "zeit" ? `/time/range?${q}` : view === "jahr" ? `/time/year?jahr=${month.slice(0, 4)}${user ? "&user=" + user : ""}` : `/time/mileage?${q}`).then(setData).catch(e => setErr(e.message));
  }, [month, view, user, reload]);
  const shift = n => { const [y, m] = month.split("-").map(Number); setMonth(ym(new Date(y, m - 1 + (view === "jahr" ? 12 * n : n), 15))); };
  const loc = id => locs.find(l => l.id === id)?.name || "–";
  const title = view === "jahr" ? month.slice(0, 4) : new Date(month + "-15").toLocaleDateString("de-AT", { month: "long", year: "numeric" });
  const [exErr, setExErr] = useState(""); const [co, setCo] = useState(false); const uid = user || me.id;
  const [yy, mm] = month.split("-");
  const s = data?.summary;
  const [abs, setAbs] = useState([]);
  useEffect(() => { api(`/absences?frm=${month}-01&to=${lastDay(month)}${user ? "&user=" + user : ""}`).then(setAbs).catch(() => {}); }, [month, user, reload]);
  const refresh = () => { setForm(false); setReload(r => r + 1); };
  return (
    <>
      {manager && <label>Person<select value={user} onChange={e => setUser(e.target.value)}><option value="">Ich selbst</option>{users.map(u => <option key={u.id} value={u.id}>{u.name}</option>)}</select></label>}
      <div className="daybar"><button aria-label="Vormonat" onClick={() => shift(-1)}>‹</button><strong className="month">{title}</strong><button aria-label="Folgemonat" onClick={() => shift(1)}>›</button></div>
      <div className="seg three" role="tablist" aria-label="Ansicht">
        <button role="tab" aria-selected={view === "zeit"} onClick={() => setView("zeit")}>Monat</button>
        <button role="tab" aria-selected={view === "jahr"} onClick={() => setView("jahr")}>Jahr</button>
        <button role="tab" aria-selected={view === "km"} onClick={() => setView("km")}>Kilometer</button>
      </div>
      {err && <p className="err" role="alert">{err}</p>}
      {!data && !err && <p className="muted">Lade …</p>}
      {exErr && <p className="err" role="alert">{exErr}</p>}
      {view === "zeit" && data?.summary && (
        <>
          <div className="stats">
            <div><span>Ist (freigegeben)</span><b>{dur(s.ist_min)}</b></div>
            <div><span>Soll</span><b>{s.soll_konfiguriert ? dur(s.soll_min) : "–"}</b></div>
            <div className={s.saldo_min < 0 ? "neg" : "pos"}><span>Saldo</span><b>{s.soll_konfiguriert ? dur(s.saldo_min) : "–"}</b></div>
            <div><span>Kilometer</span><b>{s.km} km</b><small>{eur(s.km_geld)}</small></div>
          </div>
          {!s.soll_konfiguriert && <p className="note">Für diese Person ist noch kein Soll hinterlegt (Verwaltung → Benutzer).</p>}
          {s.tage_fehlen > 0 && <p className="note">{s.tage_fehlen} Arbeitstag(e) ohne Tagesblatt, Abwesenheit oder Feiertag. Sie zählen als Fehlstunden, bis sie erfasst sind.</p>}
          {s.tage_offen > 0 && <p className="muted">{s.tage_offen} Tag(e) noch nicht freigegeben, vorläufig {dur(s.vorlaeufig_min)}. Sie zählen erst nach der Freigabe.</p>}
          <ul className="entries">{data.days.map(d => (
            <li key={d.datum} className={"entry " + (d.kind === "fehlt" ? "gap" : "")}><div className="static">
              <time>{new Date(d.datum + "T12:00").toLocaleDateString("de-AT", { weekday: "short", day: "2-digit", month: "2-digit" })}</time>
              {d.kind === "blatt" ? (
                <div><b>{dur(d.gesamt_min)} {d.status !== "freigegeben" && <em className="chip">{d.status}</em>}</b>
                  <span>Arbeit {dur(d.arbeit_min)} · Fahrt {dur(d.fahrt_arbeit_min)}{d.fahrt_rest_min ? ` (+${d.fahrt_rest_min} min Rest)` : ""}{d.heim_min ? ` · Heim ${dur(d.heim_min)}` : ""}</span>
                  {d.diff_min != null && <small><i className={d.diff_min < 0 ? "warn" : "ok"}>{dur(d.diff_min)} zu Soll</i></small>}</div>
              ) : d.kind === "fehlt" ? (
                <div><b>Kein Tagesblatt</b><span>Soll {dur(d.soll_min)} · fehlt noch</span></div>
              ) : (
                <div><b>{d.label}</b><span>{d.label === "Zeitausgleich" ? "Soll wird vom Saldo abgezogen" : `${dur(d.gesamt_min)} gutgeschrieben (Tagessoll)`}</span></div>
              )}
            </div></li>))}
            {data.days.length === 0 && <li className="muted empty">Keine Tagesblätter in diesem Monat.</li>}
          </ul>
          <h2>Abwesenheiten</h2>
          <ul className="entries">{abs.map(a => (
            <li key={a.id} className="entry"><div className="static"><time>{new Date(a.von + "T12:00").toLocaleDateString("de-AT", { day: "2-digit", month: "2-digit" })}{a.bis !== a.von && "–" + new Date(a.bis + "T12:00").toLocaleDateString("de-AT", { day: "2-digit", month: "2-digit" })}</time>
              <div><b>{ABS[a.typ]} <em className={"chip " + a.status}>{a.status}</em></b>{a.kommentar && <span>{a.kommentar}</span>}
                {a.dokumente?.map(d => <button key={d.id} className="link" onClick={() => download(`/absence-documents/${d.id}`).catch(e => alert(e.message))}>📎 {d.name}</button>)}
                {a.typ === "krank" && !a.dokumente?.length && <label className="link">Krankmeldung hochladen<input type="file" accept="application/pdf,image/png,image/jpeg" hidden onChange={async e => { const f = e.target.files[0]; if (!f) return; try { await upload(`/absences/${a.id}/documents`, f); refresh(); } catch (x) { alert(x.message); } }} /></label>}</div>
              {(a.status === "beantragt" || manager) && <button className="link" onClick={async () => { await api(`/absences/${a.id}`, { method: "DELETE" }).catch(e => alert(e.message)); refresh(); }}>{a.status === "beantragt" ? "Zurückziehen" : "Stornieren"}</button>}</div></li>))}
            {abs.length === 0 && <li className="muted empty">Keine Abwesenheiten in diesem Monat.</li>}
          </ul>
          <div className="actions"><button className="secondary" onClick={() => setForm(true)}>+ Abwesenheit {user ? "eintragen" : "melden"}</button></div>
          <h2>Export</h2>
          <div className="actions"><ExportBtn path={`/exports/timesheet.pdf?jahr=${yy}&monat=${+mm}${user ? "&user=" + user : ""}`} onError={setExErr}>Stundenliste (PDF)</ExportBtn></div>
        </>
      )}
      {form && <AbsenceForm user={user} month={month} onClose={() => setForm(false)} onDone={refresh} />}
      {view === "jahr" && data && data.months && (
        <>
          <div className="stats">
            <div><span>Übertrag Vorjahr</span><b>{dur(data.uebertrag_min)}</b></div>
            <div className={data.stand_min < 0 ? "neg" : "pos"}><span>Stand heute</span><b>{data.soll_konfiguriert ? dur(data.stand_min) : "–"}</b></div>
            <div className={data.prognose_min < 0 ? "neg" : "pos"}><span>Prognose 31.12.</span><b>{data.soll_konfiguriert ? dur(data.prognose_min) : "–"}</b></div>
            <div><span>Auszahlung</span><b>{dur(data.auszahlung_min)}</b></div>
          </div>
          {data.warnung && <p className="note" role="status">{data.warnung}.</p>}
          {!data.soll_konfiguriert && <p className="note">Soll ist nicht für das ganze Jahr hinterlegt (Verwaltung → Benutzer).</p>}
          <p className="muted">Die Prognose nimmt an, dass künftige Arbeitstage zum Soll gearbeitet werden. Genehmigter Zeitausgleich, Urlaub und Feiertage sind eingerechnet.</p>
          <ul className="entries">{data.months.map(m => { const max = Math.max(1, ...data.months.map(x => Math.abs(x.saldo_min))); return (
            <li key={m.monat} className="entry"><button onClick={() => { setMonth(`${month.slice(0, 4)}-${String(m.monat).padStart(2, "0")}`); setView("zeit"); }}>
              <time>{new Date(2000, m.monat - 1, 1).toLocaleDateString("de-AT", { month: "short" })}</time>
              <div><b>{m.soll_min ? dur(m.saldo_min) : "–"} {m.locked && <em className="chip freigegeben">abgeschlossen</em>}</b>
                <span>Ist {dur(m.ist_min)} · Soll {dur(m.soll_min)}</span>
                <span className="bar" aria-hidden="true"><i className={m.saldo_min < 0 ? "neg" : "pos"} style={{ width: Math.round(Math.abs(m.saldo_min) / max * 100) + "%" }} /></span></div></button></li>); })}</ul>
          {manager && <div className="actions"><button className="secondary" onClick={() => setCo(true)}>Übertrag & Auszahlung</button></div>}
          <div className="actions"><ExportBtn path={`/exports/mileage.csv?jahr=${month.slice(0, 4)}${user ? "&user=" + user : ""}`} onError={setExErr}>Kilometerbuch {month.slice(0, 4)} (CSV)</ExportBtn></div>
          {co && <CarryForm uid={uid} jahr={+month.slice(0, 4)} data={data} onClose={() => setCo(false)} onDone={() => { setCo(false); setReload(r => r + 1); }} />}
        </>
      )}
      {view === "km" && data?.trips && (
        <>
          <div className="stats two"><div><span>Kilometer</span><b>{data.km} km</b></div><div><span>Kilometergeld</span><b>{eur(data.geld)}</b></div></div>
          <ul className="entries">{data.trips.map((t, i) => (
            <li key={i} className="entry weg"><div className="static"><time>{new Date(t.datum + "T12:00").toLocaleDateString("de-AT", { day: "2-digit", month: "2-digit" })}</time>
              <div><b>{loc(t.start_location_id)} → {loc(t.ziel_location_id)}</b><span>{t.km} km{t.fahrzeug ? " · " + t.fahrzeug : ""}{t.zweck ? " · " + t.zweck : ""}{t.km_stand ? ` · Stand ${t.km_stand}` : ""}</span></div></div></li>))}
            {data.trips.length === 0 && <li className="muted empty">Keine freigegebenen Fahrten.</li>}
          </ul>
          <div className="actions"><ExportBtn path={`/exports/mileage.pdf?jahr=${yy}&monat=${+mm}${user ? "&user=" + user : ""}`} onError={setExErr}>PDF</ExportBtn><ExportBtn path={`/exports/mileage.csv?jahr=${yy}&monat=${+mm}${user ? "&user=" + user : ""}`} onError={setExErr}>CSV</ExportBtn></div>
          <p className="muted">Das Kilometerbuch enthält nur Fahrten freigegebener Tage und ist danach nicht mehr änderbar.</p>
        </>
      )}
    </>
  );
}

export function AbsenceForm({ user, month, datum, onClose, onDone }) {
  const d0 = datum || month + "-01";
  const [f, setF] = useState({ typ: "urlaub", von: d0, bis: d0, kommentar: "" }); const [file, setFile] = useState(null); const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  const set = k => e => setF({ ...f, [k]: e.target.value, ...(k === "von" && e.target.value > f.bis ? { bis: e.target.value } : {}) });
  return (
    <Sheet title="Abwesenheit" onClose={onClose}>
      <form onSubmit={async e => { e.preventDefault(); setBusy(true); setErr(""); try {
        const a = await api("/absences", { method: "POST", body: { ...f, user_id: user || null, kommentar: f.kommentar || null } });
        if (file) { try { await upload(`/absences/${a.id}/documents`, file); } catch (x) { alert("Abwesenheit gespeichert, aber die Datei nicht: " + x.message); } }
        onDone(); } catch (x) { setErr(x.message); setBusy(false); } }}>
        <label>Art<select value={f.typ} onChange={set("typ")}>{Object.entries(ABS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        <div className="row"><label>Von<input type="date" value={f.von} onChange={set("von")} required /></label><label>Bis<input type="date" value={f.bis} min={f.von} onChange={set("bis")} required /></label></div>
        <label>Anmerkung (keine Diagnose angeben)<textarea rows="2" value={f.kommentar} onChange={set("kommentar")} /></label>
        {f.typ === "krank" && <label>Krankmeldung (PDF, Foto oder Scan, optional)<input type="file" accept="application/pdf,image/png,image/jpeg" onChange={e => setFile(e.target.files[0] || null)} /></label>}
        <p className="muted">{f.typ === "krank" ? "Krankenstand gilt sofort. Die Krankmeldung kann auch später hochgeladen werden. Die Tage zählen mit dem Tagessoll." : "Wird von der Leitung genehmigt. Genehmigte Tage zählen mit dem Tagessoll."}</p>
        {err && <p className="err" role="alert">{err}</p>}
        <div className="actions"><button className="primary" disabled={busy}>{f.typ === "krank" ? "Speichern" : "Beantragen"}</button></div>
      </form>
    </Sheet>
  );
}

function CarryForm({ uid, jahr, data, onClose, onDone }) {
  const h = m => String(m / 60).replace(".", ",");
  const [f, setF] = useState({ u: h(data.uebertrag_min), a: h(data.auszahlung_min) }); const [err, setErr] = useState("");
  const min = v => Math.round(parseFloat(String(v).replace(",", ".")) * 60) || 0;
  return (
    <Sheet title={`Jahreskonto ${jahr}`} onClose={onClose}>
      <form onSubmit={async e => { e.preventDefault(); try { await api(`/users/${uid}/carryover`, { method: "PUT", body: { jahr, uebertrag_min: min(f.u), auszahlung_min: min(f.a) } }); onDone(); } catch (x) { setErr(x.message); } }}>
        <label>Übertrag aus dem Vorjahr (Stunden, auch negativ)<input inputMode="decimal" value={f.u} onChange={e => setF({ ...f, u: e.target.value })} /></label>
        <label>Auszahlung zum Jahresende (Stunden)<input inputMode="decimal" value={f.a} onChange={e => setF({ ...f, a: e.target.value })} /></label>
        {err && <p className="err" role="alert">{err}</p>}
        <div className="actions"><button className="primary">Speichern</button></div>
      </form>
    </Sheet>
  );
}
