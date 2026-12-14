import { useEffect, useState } from "react";
import { api } from "./api.js";
import { TYP, hm, fmtDay } from "./fmt.js";

export default function Review({ item, onBack, canDecide = true }) {
  const [d, setD] = useState(null); const [log, setLog] = useState([]); const [err, setErr] = useState(""); const [reject, setReject] = useState(false); const [kom, setKom] = useState("");
  useEffect(() => { api(`/day-sheets/${item.id}?alle=true`).then(setD); api(`/day-sheets/${item.id}/audit`).then(setLog); }, [item.id]);
  const decide = async (what, body) => { try { await api(`/day-sheets/${item.id}/${what}`, { method: "POST", body }); onBack(); } catch (e) { setErr(e.message); } };
  return (
    <>
      <button className="link" onClick={onBack}>‹ Zurück</button>
      <h2>{item.user}<br /><small>{fmtDay(item.datum)}</small></h2>
      <ul className="entries">{d?.entries.map(e => (
        <li key={e.id} className={`entry ${e.typ} ${e.aktiv ? "" : "old"}`}><div className="static"><time>{hm(e.von)}–{hm(e.bis)}</time><div><b>{TYP[e.typ]}</b><span>{e.typ === "weg" ? `${e.trip?.km ?? 0} km` : e.name || "–"}</span>
          <small>{e.signed && <i className="ok">✓ {e.signer_name}</i>}{e.nachtraeglich && <i className="warn">nachträglich geändert (v{e.version})</i>}{!e.aktiv && <i>ersetzt</i>}</small></div></div></li>
      ))}</ul>
      {log.filter(l => l.kommentar).map((l, i) => <p key={i} className="note"><b>{l.aktion}:</b> {l.kommentar}</p>)}
      {err && <p className="err" role="alert">{err}</p>}
      {!canDecide ? null : reject ? (
        <><label>Grund der Ablehnung<textarea rows="2" value={kom} onChange={e => setKom(e.target.value)} /></label>
          <div className="actions"><button className="danger" disabled={!kom.trim()} onClick={() => decide("reject", { kommentar: kom })}>Ablehnen</button><button className="secondary" onClick={() => setReject(false)}>Abbrechen</button></div></>
      ) : (
        <div className="actions"><button className="primary" onClick={() => decide("approve", {})}>Freigeben</button><button className="secondary" onClick={() => setReject(true)}>Ablehnen …</button></div>
      )}
    </>
  );
}
