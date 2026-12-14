import { useEffect, useState } from "react";
import { api } from "./api.js";
import { Sheet } from "./Sheet.jsx";

const ABS = { krank: "krank", urlaub: "im Urlaub", fortbildung: "in Fortbildung", zeitausgleich: "im Zeitausgleich", sonstiges: "abwesend" };
const iso = d => d.toLocaleDateString("sv-SE");
const fd = s => new Date(s + "T12:00").toLocaleDateString("de-AT", { weekday: "short", day: "2-digit", month: "2-digit" });

// Offener Vertretungsbedarf aus genehmigten Abwesenheiten; Leitung bestätigt einen Vorschlag oder lässt den Termin entfallen
export default function Vertretung() {
  const [frm, setFrm] = useState(iso(new Date())); const [to, setTo] = useState(iso(new Date(Date.now() + 28 * 864e5)));
  const [need, setNeed] = useState(null); const [done, setDone] = useState([]); const [err, setErr] = useState(""); const [pick, setPick] = useState(null);
  const load = () => { setNeed(null); api(`/substitutions/needed?frm=${frm}&to=${to}`).then(setNeed).catch(e => setErr(e.message)); api(`/substitutions?frm=${frm}&to=${to}`).then(setDone).catch(() => {}); };
  useEffect(() => { setErr(""); load(); }, [frm, to]);
  const undo = async id => { try { await api(`/substitutions/${id}`, { method: "DELETE" }); load(); } catch (e) { setErr(e.message); } };
  return (
    <>
      <div className="row"><label>Von<input type="date" value={frm} onChange={e => e.target.value && setFrm(e.target.value)} /></label><label>Bis<input type="date" value={to} min={frm} onChange={e => e.target.value && setTo(e.target.value)} /></label></div>
      {err && <p className="err" role="alert">{err}</p>}
      <h2>Vertretung nötig {need && <span className="chip eingereicht">{need.length}</span>}</h2>
      {!need && !err && <p className="muted">Lade …</p>}
      {need?.length === 0 && <p className="muted empty">Kein offener Bedarf. Alle Klienten-Termine abwesender Therapeuten sind entschieden.</p>}
      <ul className="entries">{need?.map(n => (
        <li key={n.datum + n.client_id} className="entry"><button onClick={() => setPick(n)}>
          <time>{fd(n.datum)}</time>
          <div><b>{n.kuerzel} · {n.location}</b><span>{n.original} ist {ABS[n.grund]}</span>
            <small>{n.vorschlaege[0] ? <i className="ok">Vorschlag: {n.vorschlaege[0].name}</i> : <i className="warn">Keine verfügbare Vertretung</i>}</small></div></button></li>))}</ul>
      {done.length > 0 && <h2>Entschieden</h2>}
      <ul className="entries">{done.map(x => (
        <li key={x.id} className="entry"><div className="static"><time>{fd(x.datum)}</time>
          <div><b>{x.client}</b><span>{x.status === "entfaellt" ? "Termin entfällt" : `${x.vertretung} vertritt ${x.original}${x.von ? ` · ${x.von.slice(0, 5)}–${x.bis.slice(0, 5)}` : ""}`}</span></div>
          <button className="link" onClick={() => undo(x.id)}>Rückgängig</button></div></li>))}</ul>
      {pick && <Assign n={pick} onClose={() => setPick(null)} onDone={() => { setPick(null); load(); }} />}
    </>
  );
}

function Assign({ n, onClose, onDone }) {
  const [who, setWho] = useState(n.vorschlaege[0]?.user_id || ""); const [von, setVon] = useState(""); const [bis, setBis] = useState(""); const [err, setErr] = useState("");
  const send = async user => {
    setErr("");
    try { await api("/substitutions", { method: "POST", body: { datum: n.datum, client_id: n.client_id, original_user_id: n.original_user_id, vertretung_user_id: user, von: user && von && bis ? von : null, bis: user && von && bis ? bis : null } }); onDone(); }
    catch (e) { setErr(e.message); }
  };
  return (
    <Sheet title="Vertretung" onClose={onClose}>
      <p><b>{n.kuerzel}</b> · {n.location}<br /><span className="muted">{fd(n.datum)} · {n.original} fehlt</span></p>
      {n.vorschlaege.length === 0 && <p className="note">Kein Therapeut ist an diesem Tag verfügbar. Du kannst den Termin entfallen lassen.</p>}
      <div className="cands" role="radiogroup" aria-label="Vertretung">{n.vorschlaege.map(v => (
        <button key={v.user_id} type="button" role="radio" aria-checked={who === v.user_id} onClick={() => setWho(v.user_id)}>
          <b>{v.name}</b><small>{[v.gleiches_team && "gleiches Team", v.kennt_arbeitspunkt && "kennt den Arbeitspunkt", `Tageslast ${Math.floor(v.tageslast_min / 60)}:${String(v.tageslast_min % 60).padStart(2, "0")} h`].filter(Boolean).join(" · ")}</small></button>))}</div>
      {who && <><p className="muted">Mit Uhrzeit landet der Termin direkt im Tagesblatt der Vertretung. Ohne Uhrzeit sieht sie den Klienten samt Auftrag und legt den Termin selbst an.</p>
        <div className="row"><label>Von<input type="time" value={von} onChange={e => setVon(e.target.value)} /></label><label>Bis<input type="time" value={bis} onChange={e => setBis(e.target.value)} /></label></div></>}
      {err && <p className="err" role="alert">{err}</p>}
      <div className="actions"><button className="primary" disabled={!who} onClick={() => send(who)}>Vertretung bestätigen</button><button className="secondary" onClick={() => send(null)}>Termin entfällt</button></div>
    </Sheet>
  );
}
