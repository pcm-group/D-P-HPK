import { useEffect, useState } from "react";
import { api } from "./api.js";

export const VT = { pkw: "PKW", motorrad: "Motorrad", fahrrad: "Fahrrad" };
export const vname = v => `${VT[v.typ]}${v.kennzeichen ? " " + v.kennzeichen : ""}${v.privat ? "" : " (Firma)"}`;

// Fahrzeuge eines Therapeuten pflegen. Fahrzeuge werden nur deaktiviert, damit alte Fahrten ihren Satz behalten.
export default function Vehicles({ userId }) {
  const [list, setList] = useState([]); const [f, setF] = useState({ typ: "pkw", kennzeichen: "", privat: true }); const [err, setErr] = useState("");
  const load = () => api(`/users/${userId}/vehicles`).then(setList).catch(e => setErr(e.message));
  useEffect(() => { load(); }, [userId]);
  const run = fn => async () => { setErr(""); try { await fn(); await load(); } catch (e) { setErr(e.message); } };
  return (
    <fieldset className="vehicles"><legend>Fahrzeuge</legend>
      {list.length === 0 && <p className="muted">Noch kein Fahrzeug hinterlegt.</p>}
      {list.map(v => (
        <div key={v.id} className={"vrow " + (v.aktiv ? "" : "off")}>
          <span>{vname(v)}{v.aktiv ? "" : " · deaktiviert"}</span>
          <button type="button" className="link" onClick={run(() => api(`/vehicles/${v.id}`, { method: "PATCH", body: { typ: v.typ, kennzeichen: v.kennzeichen, privat: v.privat, aktiv: !v.aktiv } }))}>{v.aktiv ? "Deaktivieren" : "Aktivieren"}</button>
        </div>
      ))}
      <div className="row">
        <label>Art<select value={f.typ} onChange={e => setF({ ...f, typ: e.target.value })}>{Object.entries(VT).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        <label>Kennzeichen<input value={f.kennzeichen} onChange={e => setF({ ...f, kennzeichen: e.target.value })} autoCapitalize="characters" /></label>
      </div>
      <label className="check"><input type="checkbox" checked={f.privat} onChange={e => setF({ ...f, privat: e.target.checked })} />Privatfahrzeug (Kilometergeld)</label>
      {err && <p className="err" role="alert">{err}</p>}
      <button type="button" className="secondary" onClick={run(async () => { await api(`/users/${userId}/vehicles`, { method: "POST", body: { typ: f.typ, kennzeichen: f.kennzeichen || null, privat: f.privat } }); setF({ ...f, kennzeichen: "" }); })}>Fahrzeug hinzufügen</button>
    </fieldset>
  );
}
