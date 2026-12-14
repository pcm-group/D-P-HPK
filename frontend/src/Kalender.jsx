import { useEffect, useState } from "react";
import { api } from "./api.js";

export const LAENDER = { B: "Burgenland", K: "Kärnten", N: "Niederösterreich", O: "Oberösterreich", S: "Salzburg", St: "Steiermark", T: "Tirol", V: "Vorarlberg", W: "Wien" };
const fd = s => new Date(s + "T12:00").toLocaleDateString("de-AT", { weekday: "short", day: "2-digit", month: "2-digit" });
const fmt = s => new Date(s + "T12:00").toLocaleDateString("de-AT");

// Feiertage, Schließtage und Schulferien pflegen (Leitung/Admin)
export default function Kalender() {
  const [jahr, setJahr] = useState(new Date().getFullYear());
  const [cal, setCal] = useState([]); const [fer, setFer] = useState([]); const [msg, setMsg] = useState("");
  const load = () => { api(`/calendar?jahr=${jahr}`).then(setCal); api(`/school-holidays?jahr=${jahr}`).then(setFer); };
  useEffect(() => { load(); }, [jahr]);
  const run = fn => async () => { setMsg(""); try { await fn(); load(); } catch (e) { setMsg(e.message); } };
  const [c, setC] = useState({ datum: "", bezeichnung: "", bundesland: "" });
  const [f, setF] = useState({ bundesland: "S", bezeichnung: "", von: "", bis: "" });
  return (
    <>
      <div className="daybar"><button aria-label="Vorjahr" onClick={() => setJahr(jahr - 1)}>‹</button><strong className="month">{jahr}</strong><button aria-label="Folgejahr" onClick={() => setJahr(jahr + 1)}>›</button></div>
      {msg && <p className="err" role="alert">{msg}</p>}
      <h2>Feiertage & Schließtage</h2>
      <div className="actions"><button className="secondary" onClick={run(async () => { const r = await api(`/calendar/generate-feiertage?jahr=${jahr}`, { method: "POST" }); setMsg(r.neu ? `${r.neu} gesetzliche Feiertage ergänzt.` : "Alle gesetzlichen Feiertage sind schon vorhanden."); })}>Gesetzliche Feiertage {jahr} ergänzen</button></div>
      <ul className="entries">{cal.map(x => (
        <li key={x.id} className="entry"><div className="static"><time>{fd(x.datum)}</time><div><b>{x.bezeichnung}</b><span>{x.typ === "feiertag" ? "Feiertag" : "Schließtag"} · {x.bundesland ? LAENDER[x.bundesland] : "alle Bundesländer"}</span></div>
          <button className="link" aria-label={`${x.bezeichnung} löschen`} onClick={run(() => api(`/calendar/${x.id}`, { method: "DELETE" }))}>Löschen</button></div></li>))}</ul>
      <form className="inline" onSubmit={e => { e.preventDefault(); run(async () => { await api("/calendar", { method: "POST", body: { typ: "schliesstag", datum: c.datum, bezeichnung: c.bezeichnung, bundesland: c.bundesland || null } }); setC({ ...c, datum: "", bezeichnung: "" }); })(); }}>
        <div className="row"><label>Datum<input type="date" value={c.datum} onChange={e => setC({ ...c, datum: e.target.value })} required /></label><label>Bezeichnung<input value={c.bezeichnung} onChange={e => setC({ ...c, bezeichnung: e.target.value })} required /></label></div>
        <label>Gilt für<select value={c.bundesland} onChange={e => setC({ ...c, bundesland: e.target.value })}><option value="">Alle Bundesländer</option>{Object.entries(LAENDER).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        <button className="secondary wide">Schließtag hinzufügen</button>
      </form>
      <h2>Schulferien</h2>
      <ul className="entries">{fer.map(x => (
        <li key={x.id} className="entry"><div className="static"><time>{LAENDER[x.bundesland]?.slice(0, 3) || x.bundesland}</time><div><b>{x.bezeichnung}</b><span>{fmt(x.von)} – {fmt(x.bis)}</span></div>
          <button className="link" aria-label={`${x.bezeichnung} löschen`} onClick={run(() => api(`/school-holidays/${x.id}`, { method: "DELETE" }))}>Löschen</button></div></li>))}
        {fer.length === 0 && <li className="muted empty">Keine Schulferien für {jahr} hinterlegt.</li>}</ul>
      <form className="inline" onSubmit={e => { e.preventDefault(); run(async () => { await api("/school-holidays", { method: "POST", body: f }); setF({ ...f, bezeichnung: "", von: "", bis: "" }); })(); }}>
        <div className="row"><label>Bundesland<select value={f.bundesland} onChange={e => setF({ ...f, bundesland: e.target.value })}>{Object.entries(LAENDER).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label><label>Bezeichnung<input value={f.bezeichnung} onChange={e => setF({ ...f, bezeichnung: e.target.value })} placeholder="z. B. Semesterferien" required /></label></div>
        <div className="row"><label>Von<input type="date" value={f.von} onChange={e => setF({ ...f, von: e.target.value })} required /></label><label>Bis<input type="date" value={f.bis} onChange={e => setF({ ...f, bis: e.target.value })} required /></label></div>
        <button className="secondary wide">Ferien hinzufügen</button>
      </form>
    </>
  );
}
