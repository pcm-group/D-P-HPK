import { useEffect, useState } from "react";
import { api } from "./api.js";
import { Sheet } from "./Sheet.jsx";

export const GRUND = { patient_krank: "Klient krank", abgesagt: "Klient hat abgesagt", nicht_angetroffen: "Klient nicht angetroffen", verschoben: "Termin verschoben" };
const hm = t => (t ? t.slice(0, 5) : "");

// Ausfall melden: Grund nur aus der Liste, Zeitpunkt, Ersatz, entfallende Fahrt
export function CancelForm({ entry, sheet, locs, onClose, onDone }) {
  // die Fahrt, die direkt vor dem Termin endet, ist der Kandidat für „entfällt auch“
  const weg = [...sheet.entries].filter(e => e.typ === "weg" && e.aktiv && !e.ausfall && e.bis && entry.von && e.bis <= entry.von).sort((a, b) => (a.bis < b.bis ? 1 : -1))[0];
  const [f, setF] = useState({ grund: "patient_krank", kurzfristig: false, ersatz: "offen", ersatz_datum: "", weg: !!weg, kommentar: "" });
  const [near, setNear] = useState([]); const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  useEffect(() => { api(`/entries/${entry.id}/nearby`).then(setNear).catch(() => {}); }, [entry.id]);
  const set = k => e => setF({ ...f, [k]: e.target.value });
  const na = f.grund === "nicht_angetroffen", verschoben = f.grund === "verschoben";
  async function save(e) {
    e.preventDefault(); setBusy(true); setErr("");
    try {
      await api(`/entries/${entry.id}/cancel`, { method: "POST", body: { grund: f.grund, kurzfristig: f.kurzfristig, ersatz: f.ersatz, ersatz_datum: verschoben ? f.ersatz_datum : null, weg_entry_id: weg && f.weg && !na ? weg.id : null, kommentar: f.kommentar || null } });
      onDone();
    } catch (x) { setErr(x.message); setBusy(false); }
  }
  return (
    <Sheet title="Ausfall melden" onClose={onClose}>
      <p className="muted">{hm(entry.von)}–{hm(entry.bis)} · {entry.name}</p>
      <form onSubmit={save}>
        <label>Grund<select value={f.grund} onChange={set("grund")}>{Object.entries(GRUND).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        <div className="seg two" role="radiogroup" aria-label="Zeitpunkt">
          <button type="button" role="radio" aria-checked={!f.kurzfristig} onClick={() => setF({ ...f, kurzfristig: false })}>Rechtzeitig</button>
          <button type="button" role="radio" aria-checked={f.kurzfristig} onClick={() => setF({ ...f, kurzfristig: true })}>Kurzfristig</button>
        </div>
        {verschoben ? (
          <label>Ersatztermin am<input type="date" value={f.ersatz_datum} onChange={set("ersatz_datum")} required /></label>
        ) : (
          <label>Ersatz für die freie Zeit<select value={f.ersatz} onChange={set("ersatz")}><option value="offen">Noch offen (Leitung klärt)</option><option value="einsatz">Ersatzeinsatz</option><option value="heimarbeit">Heimarbeit</option></select></label>
        )}
        {f.ersatz === "einsatz" && !verschoben && (
          <div className="ersatz"><b>Vorschläge in der Nähe</b>
            {near.length === 0 ? <p className="muted">Keine weiteren Klienten an anderen Arbeitspunkten zugeteilt. Lege den Ersatzeinsatz nach dem Speichern als neuen Eintrag an.</p>
              : <ul>{near.slice(0, 4).map(n => <li key={n.client_id}>{n.kuerzel} · {n.location}{n.km != null && ` · ${String(n.km).replace(".", ",")} km`}</li>)}</ul>}
            <p className="muted">Den Ersatzeinsatz legst du danach als neuen Eintrag an.</p></div>
        )}
        {weg && !na && <label className="check"><input type="checkbox" checked={f.weg} onChange={e => setF({ ...f, weg: e.target.checked })} />Fahrt davor ({hm(weg.von)}–{hm(weg.bis)}, {weg.trip?.km ?? 0} km) entfällt auch</label>}
        {na && <p className="muted">Bei „nicht angetroffen“ bleibt die Fahrt als Arbeitszeit erhalten.</p>}
        <label>Anmerkung (keine Gesundheitsdaten)<input value={f.kommentar} onChange={set("kommentar")} autoComplete="off" /></label>
        {err && <p className="err" role="alert">{err}</p>}
        <div className="actions"><button className="primary" disabled={busy}>Ausfall speichern</button></div>
      </form>
    </Sheet>
  );
}
