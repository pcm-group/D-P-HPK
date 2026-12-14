import { useEffect, useState } from "react";
import { api, download, upload } from "./api.js";
import { ExportBtn } from "./Monat.jsx";
import { Sheet } from "./Sheet.jsx";
import { FilterBar, has } from "./Filter.jsx";

const fd = s => s && new Date(s + "T12:00").toLocaleDateString("de-AT");

// Hochgeladene Bescheide: lesen darf jede:r mit Zugriff auf den Klienten; hochladen/löschen nur die Leitung (edit)
export function Docs({ client, edit, onChange }) {
  const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  const docs = client.documents || [];
  const kb = n => n > 1048576 ? (n / 1048576).toFixed(1).replace(".", ",") + " MB" : Math.ceil(n / 1024) + " KB";
  if (!edit && docs.length === 0) return null;
  return (
    <div className="docs">
      <h4>Bescheid-Dokumente</h4>
      {docs.map(d => (
        <p key={d.id} className="doc"><button className="link" onClick={() => download(`/documents/${d.id}`).catch(e => setErr(e.message))}>{d.name}</button> <span className="muted">{kb(d.size)}</span>
          {edit && <button className="link" onClick={async () => { if (confirm(`${d.name} löschen?`)) { await api(`/documents/${d.id}`, { method: "DELETE" }); onChange(); } }}>Löschen</button>}</p>))}
      {edit && (
        <label className="file">{busy ? "Lädt hoch …" : "+ Bescheid hochladen (PDF, PNG, JPG, max. 10 MB)"}
          <input type="file" accept="application/pdf,image/png,image/jpeg" disabled={busy} onChange={async e => {
            const f = e.target.files[0]; e.target.value = ""; if (!f) return; setBusy(true); setErr("");
            try { await upload(`/clients/${client.id}/documents`, f); onChange(); } catch (x) { setErr(x.message); } setBusy(false);
          }} /></label>)}
      {edit && <p className="muted">Alle mit Zugriff auf den Klienten können das Dokument lesen. Bitte nur Bescheide hochladen, die dafür gedacht sind.</p>}
      {err && <p className="err" role="alert">{err}</p>}
    </div>
  );
}

// Bescheid + Auftrag so zeigen, wie ein Therapeut ihn beim Erfassen braucht: was genau, wie genau, bis wann gültig
export function AuftragCard({ client, datum }) {
  return <><Auftrag client={client} datum={datum} /><History id={client.id} /></>;
}

// Letzte Einheiten mit Dokumentation (Übergabe an Kolleg:innen, Vertretung)
function History({ id }) {
  const [h, setH] = useState([]); const [n, setN] = useState(3);
  useEffect(() => { api(`/clients/${id}/history?limit=${n}`).then(setH).catch(() => {}); }, [id, n]);
  if (h.length === 0) return null;
  return (
    <div className="docs"><h4>Letzte Einheiten</h4>
      {h.map((x, i) => <p key={i} className="hist"><b>{fd(x.datum)}</b> <span className="muted">{x.von?.slice(0, 5)} · {x.therapeut}</span><br />{x.doku || <span className="muted">keine Dokumentation</span>}</p>)}
      {h.length >= n && n < 20 && <button type="button" className="link" onClick={() => setN(20)}>Mehr anzeigen (bis 20)</button>}
    </div>
  );
}

function Auftrag({ client, datum }) {
  const on = datum || new Date().toLocaleDateString("sv-SE");
  const ds = client.decisions || [];
  const cur = ds.filter(d => (!d.gueltig_von || d.gueltig_von <= on) && (!d.gueltig_bis || d.gueltig_bis >= on));
  if (ds.length === 0) return <p className="note">Für {client.kuerzel} ist noch kein Bescheid hinterlegt.</p>;
  if (cur.length === 0) return <p className="note" role="status">Kein gültiger Bescheid am {fd(on)}. Bitte bei der Leitung klären.</p>;
  return <>{cur.map(d => (
    <div key={d.id} className="auftrag">
      <p className="meta">{[d.bescheid_nr && "Bescheid " + d.bescheid_nr, d.kostentraeger, d.gueltig_bis && "gültig bis " + fd(d.gueltig_bis)].filter(Boolean).join(" · ")}</p>
      <h4>Was</h4><p>{d.leistung}</p>
      {d.durchfuehrung && <><h4>Wie</h4><p>{d.durchfuehrung}</p></>}
      {(d.einheiten_woche || d.dauer_min) && <p className="meta">{[d.einheiten_woche && `${String(d.einheiten_woche).replace(".", ",")} Einheiten pro Woche`, d.dauer_min && `${d.dauer_min} min`].filter(Boolean).join(" · ")}</p>}
    </div>
  ))}<Docs client={client} /></>;
}

// Verwaltung → Klienten (Leitung/Admin)
export default function Klienten() {
  const [list, setList] = useState(null); const [locs, setLocs] = useState([]); const [users, setUsers] = useState([]); const [edit, setEdit] = useState(null); const [err, setErr] = useState("");
  const [q, setQ] = useState(""); const [loc, setLoc] = useState(""); const [th, setTh] = useState(""); const [st, setSt] = useState("");
  const load = () => api("/clients").then(setList).catch(e => setErr(e.message));
  useEffect(() => { load(); api("/locations").then(setLocs); api("/users").then(setUsers); }, []);
  const ln = id => locs.find(l => l.id === id)?.name || "–";
  const shown = list?.filter(k => (!q || has(k.kuerzel, q) || has(ln(k.location_id), q) || has(k.notiz, q) || k.decisions?.some(d => has(d.bescheid_nr, q) || has(d.leistung, q)))
    && (!loc || k.location_id === loc) && (!th || k.therapeuten?.includes(th))
    && (!st || (st === "aktiv" ? k.aktiv : st === "inaktiv" ? !k.aktiv : k.aktiv && k.aktuell.length === 0)));
  return (
    <>
      <div className="actions"><button className="secondary" onClick={() => setEdit({})}>+ Klient</button></div>
      {err && <p className="err">{err}</p>}
      {list?.length === 0 && <p className="muted empty">Noch keine Klienten. Lege zuerst Arbeitspunkte an, dann die Klienten dazu.</p>}
      {list?.length > 0 && (
        <FilterBar q={q} setQ={setQ} shown={shown?.length} total={list.length}>
          <select value={loc} onChange={e => setLoc(e.target.value)} aria-label="Arbeitspunkt"><option value="">Alle Arbeitspunkte</option>{locs.map(l => <option key={l.id} value={l.id}>{l.name}</option>)}</select>
          <select value={th} onChange={e => setTh(e.target.value)} aria-label="Therapeut"><option value="">Alle Therapeut:innen</option>{users.filter(u => u.roles.includes("therapeut")).map(u => <option key={u.id} value={u.id}>{u.name}</option>)}</select>
          <select value={st} onChange={e => setSt(e.target.value)} aria-label="Status"><option value="">Alle Status</option><option value="aktiv">Aktiv</option><option value="inaktiv">Inaktiv</option><option value="ohne">Ohne gültigen Bescheid</option></select>
        </FilterBar>)}
      {shown?.length === 0 && list.length > 0 && <p className="muted empty">Keine Treffer.</p>}
      <ul className="entries">{shown?.map(k => (
        <li key={k.id} className={"entry " + (k.aktiv ? "" : "off")}><button onClick={() => api(`/clients/${k.id}`).then(setEdit)}>
          <div><b>{k.kuerzel}{k.aktiv ? "" : " (inaktiv)"}</b><span>{ln(k.location_id)}</span>
            <small>{k.aktuell.length ? <i className="ok">Bescheid gültig</i> : <i className="warn">kein gültiger Bescheid</i>}</small></div></button></li>))}</ul>
      {edit && <Sheet title={edit.id ? "Klient bearbeiten" : "Klient anlegen"} onClose={() => setEdit(null)}><ClientForm k={edit} locs={locs} users={users.filter(u => u.aktiv && u.roles.includes("therapeut"))} onDone={() => { setEdit(null); load(); }} /></Sheet>}
    </>
  );
}

function ClientForm({ k, locs, users, onDone }) {
  const [f, setF] = useState({ kuerzel: k.kuerzel || "", location_id: k.location_id || "", aktiv: k.aktiv ?? true, notiz: k.notiz || "", zeitfenster_tage: k.zeitfenster_tage || [1, 2, 3, 4, 5], zeit_von: k.zeit_von || "", zeit_bis: k.zeit_bis || "", bezug_user_id: k.bezug_user_id || "", quali: k.quali || "", ferien_modus: k.ferien_modus || "durch" });
  const [team, setTeam] = useState(k.therapeuten || []); const [err, setErr] = useState(""); const [saved, setSaved] = useState(k);
  const set = key => e => setF({ ...f, [key]: e.target.value });
  async function save(e) {
    e.preventDefault(); setErr("");
    try {
      const body = { ...f, notiz: f.notiz || null, zeit_von: f.zeit_von || null, zeit_bis: f.zeit_bis || null, bezug_user_id: f.bezug_user_id || null, quali: f.quali || null };
      const r = saved.id ? await api(`/clients/${saved.id}`, { method: "PATCH", body }) : await api("/clients", { method: "POST", body });
      await api(`/clients/${r.id}/therapists`, { method: "PUT", body: { user_ids: team } });
      if (saved.id) onDone(); else setSaved({ ...r, therapeuten: team });
    } catch (x) { setErr(x.message); }
  }
  return (
    <>
      <form onSubmit={save}>
        <label>Kürzel (kein Klarname)<input value={f.kuerzel} onChange={set("kuerzel")} required autoComplete="off" /></label>
        <label>Arbeitspunkt<select value={f.location_id} onChange={set("location_id")} required><option value="">Bitte wählen</option>{locs.map(l => <option key={l.id} value={l.id}>{l.name}</option>)}</select></label>
        <fieldset><legend>Betreut von (sieht Bescheid und Auftrag)</legend>
          {users.map(u => <label key={u.id} className="check"><input type="checkbox" checked={team.includes(u.id)} onChange={() => setTeam(team.includes(u.id) ? team.filter(x => x !== u.id) : [...team, u.id])} />{u.name}</label>)}
          {users.length === 0 && <p className="muted">Keine Therapeuten angelegt.</p>}</fieldset>
        <fieldset><legend>Planung</legend>
          <div className="days">{["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"].map((n, i) => (
            <button type="button" key={n} aria-pressed={f.zeitfenster_tage.includes(i + 1)} onClick={() => setF({ ...f, zeitfenster_tage: f.zeitfenster_tage.includes(i + 1) ? f.zeitfenster_tage.filter(x => x !== i + 1) : [...f.zeitfenster_tage, i + 1] })}>{n}</button>))}</div>
          <div className="row"><label>Frühestens<input type="time" value={f.zeit_von} onChange={set("zeit_von")} /></label><label>Spätestens bis<input type="time" value={f.zeit_bis} onChange={set("zeit_bis")} /></label></div>
          <label>Bezugsperson<select value={f.bezug_user_id} onChange={set("bezug_user_id")}><option value="">–</option>{users.map(u => <option key={u.id} value={u.id}>{u.name}</option>)}</select></label>
          <label>Benötigte Qualifikation<input value={f.quali} onChange={set("quali")} /></label>
          <label>In den Ferien<select value={f.ferien_modus} onChange={set("ferien_modus")}><option value="durch">Läuft durch</option><option value="pausiert">Pausiert</option></select></label></fieldset>
        <label>Interne Notiz<textarea rows="2" value={f.notiz} onChange={set("notiz")} /></label>
        <label className="check"><input type="checkbox" checked={f.aktiv} onChange={e => setF({ ...f, aktiv: e.target.checked })} />Aktiv</label>
        {err && <p className="err" role="alert">{err}</p>}
        <div className="actions"><button className="primary">{saved.id ? "Speichern" : "Anlegen, dann Bescheid erfassen"}</button></div>
      </form>
      {saved.id && !k.id && <p className="note">Klient angelegt. Unten kannst du den Bescheid hinterlegen, oder schließe das Fenster.</p>}
      {saved.id && <Docs client={saved} edit onChange={() => api(`/clients/${saved.id}`).then(r => setSaved(s => ({ ...s, ...r })))} />}
      {saved.id && <UnitsExport id={saved.id} />}
      {saved.id && <Decisions clientId={saved.id} initial={saved.decisions || []} />}
    </>
  );
}

function Decisions({ clientId, initial }) {
  const [list, setList] = useState(initial); const [edit, setEdit] = useState(null);
  const load = () => api(`/clients/${clientId}`).then(c => setList(c.decisions));
  return (
    <>
      <h3>Bescheide und Aufträge</h3>
      {list.map(d => (
        <div key={d.id} className="auftrag">
          <p className="meta">{[d.bescheid_nr && "Bescheid " + d.bescheid_nr, d.kostentraeger, d.gueltig_von && "ab " + fd(d.gueltig_von), d.gueltig_bis && "bis " + fd(d.gueltig_bis)].filter(Boolean).join(" · ") || "Ohne Nummer"}</p>
          <p>{d.leistung}</p>
          <button type="button" className="link" onClick={() => setEdit(d)}>Bearbeiten</button>
        </div>))}
      {list.length === 0 && <p className="muted">Noch kein Bescheid.</p>}
      {edit ? <DecisionForm d={edit} clientId={clientId} onClose={() => setEdit(null)} onDone={() => { setEdit(null); load(); }} />
        : <button type="button" className="secondary wide" onClick={() => setEdit({})}>+ Bescheid / Auftrag</button>}
    </>
  );
}

function DecisionForm({ d, clientId, onClose, onDone }) {
  const [f, setF] = useState({ bescheid_nr: d.bescheid_nr || "", kostentraeger: d.kostentraeger || "", leistung: d.leistung || "", durchfuehrung: d.durchfuehrung || "",
    einheiten_woche: d.einheiten_woche ?? "", dauer_min: d.dauer_min ?? "", gueltig_von: d.gueltig_von || "", gueltig_bis: d.gueltig_bis || "" });
  const [err, setErr] = useState("");
  const set = k => e => setF({ ...f, [k]: e.target.value });
  const num = v => (v === "" ? null : parseFloat(String(v).replace(",", ".")));
  async function save(e) {
    e.preventDefault(); setErr("");
    const body = { bescheid_nr: f.bescheid_nr || null, kostentraeger: f.kostentraeger || null, leistung: f.leistung, durchfuehrung: f.durchfuehrung || null,
      einheiten_woche: num(f.einheiten_woche), dauer_min: f.dauer_min === "" ? null : parseInt(f.dauer_min, 10), gueltig_von: f.gueltig_von || null, gueltig_bis: f.gueltig_bis || null };
    try { await (d.id ? api(`/decisions/${d.id}`, { method: "PATCH", body }) : api(`/clients/${clientId}/decisions`, { method: "POST", body })); onDone(); } catch (x) { setErr(x.message); }
  }
  return (
    <form className="inline" onSubmit={save}>
      <div className="row"><label>Bescheid-Nr.<input value={f.bescheid_nr} onChange={set("bescheid_nr")} /></label><label>Kostenträger<input value={f.kostentraeger} onChange={set("kostentraeger")} /></label></div>
      <label>Was genau (Leistung laut Bescheid)<textarea rows="3" value={f.leistung} onChange={set("leistung")} required /></label>
      <label>Wie genau (Durchführung, Hinweise)<textarea rows="3" value={f.durchfuehrung} onChange={set("durchfuehrung")} /></label>
      <div className="row"><label>Einheiten pro Woche<input inputMode="decimal" value={f.einheiten_woche} onChange={set("einheiten_woche")} /></label><label>Dauer (Minuten)<input inputMode="numeric" value={f.dauer_min} onChange={set("dauer_min")} /></label></div>
      <div className="row"><label>Gültig von<input type="date" value={f.gueltig_von} onChange={set("gueltig_von")} /></label><label>Gültig bis<input type="date" value={f.gueltig_bis} min={f.gueltig_von} onChange={set("gueltig_bis")} /></label></div>
      {err && <p className="err" role="alert">{err}</p>}
      <div className="actions"><button className="primary">Bescheid speichern</button><button type="button" className="secondary" onClick={onClose}>Abbrechen</button></div>
    </form>
  );
}

// Behandlungseinheiten je Klient als Leistungsnachweis (PDF mit Unterschriften) oder CSV
function UnitsExport({ id }) {
  const y = new Date().getFullYear();
  const [frm, setFrm] = useState(`${y}-01-01`); const [to, setTo] = useState(new Date().toLocaleDateString("sv-SE")); const [err, setErr] = useState("");
  return (
    <fieldset><legend>Behandlungseinheiten exportieren</legend>
      <div className="row"><label>Von<input type="date" value={frm} onChange={e => setFrm(e.target.value)} /></label><label>Bis<input type="date" value={to} onChange={e => setTo(e.target.value)} /></label></div>
      <div className="actions"><ExportBtn path={`/exports/client.pdf?client=${id}&frm=${frm}&to=${to}`} onError={setErr}>PDF mit Unterschriften</ExportBtn>
        <ExportBtn path={`/exports/client.csv?client=${id}&frm=${frm}&to=${to}`} onError={setErr}>CSV</ExportBtn></div>
      {err && <p className="err" role="alert">{err}</p>}
    </fieldset>
  );
}
