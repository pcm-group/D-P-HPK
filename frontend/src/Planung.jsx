import { useEffect, useState } from "react";
import { api } from "./api.js";
import { Sheet } from "./Sheet.jsx";
import { FilterBar, has } from "./Filter.jsx";

const TAG = ["", "Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"];
const dur = m => `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")} h`;
// Google-Maps-Route eines Tages: Start (Heimat, falls bekannt) → Arbeitspunkte → zurück; ohne API-Key per Link
const mapsUrl = (as, coords, adr) => {
  const home = adr ? encodeURIComponent(adr) : coords; // Adresse, falls hinterlegt
  let pts = as.filter(a => a.lat != null).map(a => `${a.lat},${a.lon}`);
  if (home) pts = [home, ...pts, home];
  pts = pts.filter((x, i, l) => x !== l[i - 1]);
  if (pts.length < 2) return null; // ohne Fahrt keine Route
  return `https://www.google.com/maps/dir/?api=1&travelmode=driving&origin=${pts[0]}&destination=${pts.at(-1)}` + (pts.length > 2 ? `&waypoints=${pts.slice(1, -1).join("|")}` : "");
};
const monday = () => { const d = new Date(); d.setDate(d.getDate() + ((8 - d.getDay()) % 7 || 7)); return d.toISOString().slice(0, 10); };

export default function Planung({ me }) {
  const manager = me.roles.some(r => ["leitung", "admin"].includes(r));
  const [list, setList] = useState(null); const [sel, setSel] = useState(null); const [ab, setAb] = useState(monday()); const [err, setErr] = useState("");
  const load = () => api("/plans").then(setList).catch(e => setErr(e.message));
  useEffect(() => { load(); }, []);
  // läuft ein Plan noch, alle 3 s nachladen
  useEffect(() => { if (!list?.some(p => p.status === "laeuft")) return; const t = setTimeout(load, 3000); return () => clearTimeout(t); }, [list]);
  async function start(basis) {
    setErr("");
    try { await api("/plans", { method: "POST", body: { gueltig_ab: ab, basis_plan_id: basis || null } }); load(); } catch (e) { setErr(e.message); }
  }
  if (sel) return <Detail id={sel} manager={manager} onBack={() => { setSel(null); load(); }} onRe={id => { setSel(null); start(id); }} />;
  return (
    <>
      <h2>Planung</h2>
      <form className="card" onSubmit={e => { e.preventDefault(); start(); }}>
        <label>Standardwoche gültig ab<input type="date" value={ab} onChange={e => setAb(e.target.value)} required /></label>
        <div className="actions"><button className="primary">Plan berechnen</button></div>
        <p className="muted">Rechnet bis zu ca. 20 Sekunden. Entfernungen sind Luftlinie × 1,3.</p>
      </form>
      {err && <p className="err" role="alert">{err}</p>}
      {list === null ? <p className="muted">Lädt …</p> : list.length === 0 ? <p className="empty muted">Noch kein Plan.</p> :
        list.map(p => (
          <button key={p.id} className="entry" style={{ textAlign: "left", width: "100%" }} onClick={() => setSel(p.id)}>
            <div><b>ab {p.gueltig_ab}</b> <span className={"chip " + (p.status === "freigegeben" ? "freigegeben" : p.status === "fehler" ? "abgelehnt" : "eingereicht")}>{p.status}</span></div>
            {p.kennzahlen?.termine_gesamt != null && <div className="muted">{p.kennzahlen.termine_geplant} von {p.kennzahlen.termine_gesamt} Terminen platziert</div>}
          </button>
        ))}
    </>
  );
}

function Detail({ id, manager, onBack, onRe }) {
  const [d, setD] = useState(null); const [err, setErr] = useState(""); const [edit, setEdit] = useState(null); const [ro, setRo] = useState(null); const [add, setAdd] = useState(null); const [q, setQ] = useState(""); const [wd, setWd] = useState("");
  const load = () => api(`/plans/${id}`).then(setD).catch(e => setErr(e.message));
  useEffect(() => { load(); }, [id]);
  useEffect(() => { if (d?.status !== "laeuft") return; const t = setTimeout(load, 3000); return () => clearTimeout(t); }, [d]);
  const run = async (fn) => { setErr(""); try { await fn(); await load(); } catch (e) { setErr(e.message); } };
  if (!d) return <p className="muted">Lädt …</p>;
  const k = d.kennzahlen || {}; const draft = d.status === "entwurf";
    return (
    <>
      <button className="link" onClick={onBack}>← Pläne</button>
      <h2>Plan ab {d.gueltig_ab} <span className="chip">{d.status}</span></h2>
      {d.status === "laeuft" && <p className="note">Wird berechnet …</p>}
      {d.status === "fehler" && <p className="err">{d.meldung}</p>}
      {k.termine_gesamt != null && <p>{k.termine_geplant} von {k.termine_gesamt} Terminen platziert · Lösung: {k.status}</p>}
      {k.ohne_koordinaten > 0 && <p className="note">{k.ohne_koordinaten} Arbeitspunkt(e) ohne Koordinaten: Fahrzeiten dort als 0 gerechnet. Koordinaten unter Verwaltung → Standorte pflegen.</p>}
      {k.uebersprungen_therapeuten?.map(t => <p key={t.name} className="muted">{t.name} nicht eingeplant: {t.grund}</p>)}
      {k.uebersprungen_klienten?.map(t => <p key={t.kuerzel} className="muted">{t.kuerzel} nicht eingeplant: {t.grund}</p>)}
      {k.nicht_planbar?.length > 0 && <><h3>Nicht planbar</h3>{k.nicht_planbar.map((n, i) => <div key={i} className="entry"><b>{n.kuerzel}</b> <span className="muted">{n.fehlend}× offen: {n.grund}</span>
        {draft && <button className="secondary" onClick={() => setAdd({ client: n.client, kuerzel: n.kuerzel })}>Manuell zuweisen</button>}</div>)}</>}
      {d.weeks.length > 0 && (
        <FilterBar q={q} setQ={setQ}>
          <select value={wd} onChange={e => setWd(e.target.value)} aria-label="Tag"><option value="">Alle Tage</option>{TAG.slice(1).map((t, i) => <option key={t} value={i + 1}>{t}</option>)}</select>
        </FilterBar>)}
      {d.weeks.filter(w => !q || has(w.name, q) || w.assignments.some(a => has(a.kuerzel, q) || has(a.location, q))).map(w0 => { const w = { ...w0, assignments: w0.assignments.filter(a => (!wd || a.wochentag === +wd) && (!q || has(w0.name, q) || has(a.kuerzel, q) || has(a.location, q))) }; return (
        <section key={w.id}>
          <h3>{w.name}</h3>
          {w.start_adresse && <p className="muted">Start: {w.start_adresse}</p>}
          <p className="muted">{dur(w.arbeit_min)} Arbeit von {dur(w.soll_min)} Soll · {dur(w.fahrt_min)} Fahrt · {w.km} km</p>
          {[1, 2, 3, 4, 5, 6, 7].map(day => { const u = mapsUrl(w.assignments.filter(a => a.wochentag === day), w.start, w.start_adresse); return u && <a key={day} className="link" href={u} target="_blank" rel="noreferrer">Route {TAG[day]} in Google Maps ↗</a>; })}
          {w.assignments.map(a => (
            <button key={a.id} className="entry" style={{ textAlign: "left", width: "100%" }} disabled={!draft} onClick={() => setEdit(a)}>
              <b>{TAG[a.wochentag]} {a.von}–{a.bis}</b> {a.kuerzel} {a.fixiert && <em className="chip">fix</em>}
              <div className="muted">{a.location}{a.fahrt_min ? ` · ${a.fahrt_min} min Fahrt, ${a.fahrt_km} km` : ""}</div>
            </button>
          ))}
        </section>
      ); })}
      {err && <p className="err" role="alert">{err}</p>}
      <div className="actions">
        {draft && manager && <button className="primary" onClick={() => run(() => api(`/plans/${id}/approve`, { method: "POST" }))}>Freigeben</button>}
        {d.status === "freigegeben" && manager && <button className="primary" onClick={() => setRo({ frm: d.gueltig_ab, to: d.gueltig_ab })}>In Tagesblätter ausrollen</button>}
        {(draft || d.status === "freigegeben") && <button className="secondary" onClick={() => onRe(id)}>Neu berechnen (fixierte bleiben)</button>}
        {draft && <button className="secondary" onClick={() => window.confirm("Plan löschen?") && run(async () => { await api(`/plans/${id}`, { method: "DELETE" }); onBack(); })}>Löschen</button>}
      </div>
      {add && <Add id={id} a={add} weeks={d.weeks} onClose={() => setAdd(null)} onDone={() => { setAdd(null); load(); }} />}
      {edit && <Edit a={edit} onClose={() => setEdit(null)} onDone={() => { setEdit(null); load(); }} />}
      {ro && (
        <Sheet title="Ausrollen" onClose={() => setRo(null)}>
          <form onSubmit={e => { e.preventDefault(); run(async () => { const r = await api(`/plans/${id}/rollout`, { method: "POST", body: ro }); setRo(null); alert(`${r.eintraege} Einträge an ${r.tage} Tagen angelegt.\nÜbersprungen: ${Object.entries(r.uebersprungen).filter(([, v]) => v).map(([k2, v]) => `${k2} ${v}`).join(", ") || "nichts"}`); }); }}>
            <div className="row"><label>Von<input type="date" value={ro.frm} onChange={e => setRo({ ...ro, frm: e.target.value })} required /></label>
              <label>Bis<input type="date" value={ro.to} onChange={e => setRo({ ...ro, to: e.target.value })} required /></label></div>
            <p className="muted">Legt Weg, Arbeitspunkt (mit Klient) und Heimweg in den Tagesblättern an. Feiertage, Abwesenheiten, gesperrte Monate und Tage mit Einträgen werden übersprungen.</p>
            <div className="actions"><button className="primary">Ausrollen</button></div>
          </form>
        </Sheet>
      )}
    </>
  );
}

function Edit({ a, onClose, onDone }) {
  const [f, setF] = useState({ wochentag: a.wochentag, von: a.von, bis: a.bis }); const [err, setErr] = useState("");
  async function go(fn) { setErr(""); try { await fn(); onDone(); } catch (e) { setErr(e.message); } }
  return (
    <Sheet title={`${a.kuerzel} verschieben`} onClose={onClose}>
      <form onSubmit={e => { e.preventDefault(); go(() => api(`/assignments/${a.id}`, { method: "PATCH", body: { wochentag: +f.wochentag, von: f.von, bis: f.bis } })); }}>
        <label>Tag<select value={f.wochentag} onChange={e => setF({ ...f, wochentag: e.target.value })}>{TAG.slice(1).map((t, i) => <option key={t} value={i + 1}>{t}</option>)}</select></label>
        <div className="row"><label>Von<input type="time" value={f.von} onChange={e => setF({ ...f, von: e.target.value })} required /></label>
          <label>Bis<input type="time" value={f.bis} onChange={e => setF({ ...f, bis: e.target.value })} required /></label></div>
        <p className="muted">Manuelles Verschieben fixiert den Termin für Neuberechnungen.</p>
        {err && <p className="err" role="alert">{err}</p>}
        <div className="actions"><button className="primary">Speichern</button>
          <button type="button" className="secondary" onClick={() => go(() => api(`/assignments/${a.id}`, { method: "DELETE" }))}>Entfernen</button></div>
      </form>
    </Sheet>
  );
}

function Add({ id, a, weeks, onClose, onDone }) {
  const [f, setF] = useState({ user_id: weeks[0]?.user_id || "", wochentag: 1, von: "09:00", bis: "10:00" }); const [err, setErr] = useState("");
  async function go(e) {
    e.preventDefault(); setErr("");
    try { await api(`/plans/${id}/assignments`, { method: "POST", body: { ...f, wochentag: +f.wochentag, client_id: a.client } }); onDone(); } catch (x) { setErr(x.message); }
  }
  return (
    <Sheet title={`${a.kuerzel} zuweisen`} onClose={onClose}>
      <form onSubmit={go}>
        <label>Therapeut:in<select value={f.user_id} onChange={e => setF({ ...f, user_id: e.target.value })}>{weeks.map(w => <option key={w.user_id} value={w.user_id}>{w.name}</option>)}</select></label>
        <label>Tag<select value={f.wochentag} onChange={e => setF({ ...f, wochentag: e.target.value })}>{TAG.slice(1).map((t, i) => <option key={t} value={i + 1}>{t}</option>)}</select></label>
        <div className="row"><label>Von<input type="time" value={f.von} onChange={e => setF({ ...f, von: e.target.value })} required /></label>
          <label>Bis<input type="time" value={f.bis} onChange={e => setF({ ...f, bis: e.target.value })} required /></label></div>
        <p className="muted">Qualifikation, Arbeitstag, Zeitfenster des Klienten und Überschneidungen werden geprüft.</p>
        {err && <p className="err" role="alert">{err}</p>}
        <div className="actions"><button className="primary">Zuweisen</button></div>
      </form>
    </Sheet>
  );
}
