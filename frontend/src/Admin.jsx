import { useEffect, useState } from "react";
import { api } from "./api.js";
import { Sheet } from "./Sheet.jsx";
import Vehicles from "./Vehicles.jsx";
import Klienten from "./Klienten.jsx";
import Kalender, { LAENDER } from "./Kalender.jsx";
import { FilterBar, has } from "./Filter.jsx";

const ROLES = { therapeut: "Therapeut", teamleitung: "Teamleitung", leitung: "Leitung", lohnverrechnung: "Lohnverrechnung", admin: "Admin" };
const LOC = { praxis: "Praxis", schule: "Schule", kindergarten: "Kindergarten", hausbesuch: "Hausbesuch", zuhause: "Zuhause" };

export default function Admin({ me }) {
  const [sec, setSec] = useState("users");
  return (
    <>
      <div className="seg three" role="tablist" aria-label="Verwaltung">
        {[["users", "Benutzer"], ["teams", "Teams"], ["locs", "Standorte"], ["klienten", "Klienten"], ["bausteine", "Bausteine"], ["cal", "Kalender"], ["rules", "Regeln"]].map(([k, v]) => (
          <button key={k} role="tab" aria-selected={sec === k} aria-checked={sec === k} onClick={() => setSec(k)}>{v}</button>
        ))}
      </div>
      {sec === "users" && <Users me={me} />}
      {sec === "teams" && <Teams />}
      {sec === "locs" && <Locations />}
      {sec === "klienten" && <Klienten />}
      {sec === "bausteine" && <Bausteine />}
      {sec === "cal" && <Kalender />}
      {sec === "rules" && <Rules />}
    </>
  );
}

function useList(path) {
  const [list, setList] = useState(null); const [err, setErr] = useState("");
  const load = () => api(path).then(setList).catch(e => setErr(e.message));
  useEffect(() => { load(); }, [path]);
  return [list, load, err];
}

// Gemeinsames Muster: Liste + Sheet zum Anlegen/Bearbeiten. save() wirft bei Fehler, Fehler erscheint im Sheet.
function Crud({ title, add, items, row, form, bar, pred }) {
  const [edit, setEdit] = useState(null); // null | {} (neu) | item
  const shown = pred ? items?.filter(pred) : items;
  return (
    <>
      <div className="actions"><button className="secondary" onClick={() => setEdit({})}>+ {add}</button></div>
      {items === null && <p className="muted">Lade …</p>}
      {items?.length === 0 && <p className="muted empty">Noch nichts angelegt.</p>}
      {bar && items?.length > 0 && bar(shown.length, items.length)}
      {shown?.length === 0 && items.length > 0 && <p className="muted empty">Keine Treffer.</p>}
      <ul className="entries">{shown?.map(i => <li key={i.id} className={"entry " + (i.aktiv === false ? "off" : "")}><button onClick={() => setEdit(i)}>{row(i)}</button></li>)}</ul>
      {edit && <Sheet title={edit.id ? title + " bearbeiten" : title + " anlegen"} onClose={() => setEdit(null)}>{form(edit, () => setEdit(null))}</Sheet>}
    </>
  );
}

function Form({ onSubmit, children, submit = "Speichern", extra }) {
  const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  return (
    <form onSubmit={async e => { e.preventDefault(); setBusy(true); setErr(""); try { await onSubmit(); } catch (x) { setErr(x.message); setBusy(false); } }}>
      {children}
      {err && <p className="err" role="alert">{err}</p>}
      <div className="actions"><button className="primary" disabled={busy}>{submit}</button>{extra}</div>
    </form>
  );
}

function Users({ me }) {
  const [users, load] = useList("/users"); const [teams] = useList("/teams");
  const tn = id => teams?.find(t => t.id === id)?.name;
  const [q, setQ] = useState(""); const [tm, setTm] = useState(""); const [ro, setRo] = useState("");
  return (
    <Crud title="Benutzer" add="Benutzer" items={users}
      pred={u => (!q || has(u.name, q) || has(u.email, q)) && (!tm || u.team_id === tm) && (!ro || u.roles.includes(ro))}
      bar={(n, t) => <FilterBar q={q} setQ={setQ} shown={n} total={t}>
        <select value={tm} onChange={e => setTm(e.target.value)} aria-label="Team"><option value="">Alle Teams</option>{teams?.map(t => <option key={t.id} value={t.id}>{t.name}</option>)}</select>
        <select value={ro} onChange={e => setRo(e.target.value)} aria-label="Rolle"><option value="">Alle Rollen</option>{Object.entries(ROLES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></FilterBar>}
      row={u => <div><b>{u.name}{u.aktiv ? "" : " (gesperrt)"}</b><span>{u.email}</span><small>{u.roles.map(r => <i key={r}>{ROLES[r]}</i>)}{tn(u.team_id) && <i>{tn(u.team_id)}</i>}</small></div>}
      form={(u, close) => <UserForm u={u} me={me} teams={teams || []} onDone={() => { close(); load(); }} />} />
  );
}

function UserForm({ u, me, teams, onDone }) {
  const isNew = !u.id;
  const [f, setF] = useState({ name: u.name || "", email: u.email || "", password: "", roles: u.roles || ["therapeut"], team_id: u.team_id || "", aktiv: u.aktiv ?? true });
  const set = k => e => setF({ ...f, [k]: e.target.value });
  const toggle = r => setF({ ...f, roles: f.roles.includes(r) ? f.roles.filter(x => x !== r) : [...f.roles, r] });
  const [p, setP] = useState({ soll: "", tage: [1, 2, 3, 4, 5], bundesland: "S", ferien_frei: "nein", start_lat: "", start_lon: "", max_km_tag: "", max_punkte_tag: 6, tag_von: "08:00", tag_bis: "17:00", qualifikationen: "", heim_adresse: "" });
  useEffect(() => { if (u.id) api(`/users/${u.id}/params`).then(r => r && setP({ soll: String(r.soll_h_woche), tage: r.tage, bundesland: r.bundesland, ferien_frei: r.ferien_frei, start_lat: r.start_lat ?? "", start_lon: r.start_lon ?? "", max_km_tag: r.max_km_tag ?? "", max_punkte_tag: r.max_punkte_tag, tag_von: r.tag_von, tag_bis: r.tag_bis, qualifikationen: r.qualifikationen || "", heim_adresse: r.heim_adresse || "" })); }, [u.id]);
  const self = u.id === me.id;
  const save = async () => { const r = await save0(); if (p.soll !== "" && r?.id) await api(`/users/${r.id}/params`, { method: "PUT", body: { soll_h_woche: parseFloat(p.soll.replace(",", ".")), tage: p.tage, bundesland: p.bundesland, ferien_frei: p.ferien_frei, start_lat: num(p.start_lat), start_lon: num(p.start_lon), max_km_tag: num(p.max_km_tag), max_punkte_tag: +p.max_punkte_tag || 6, tag_von: p.tag_von, tag_bis: p.tag_bis, qualifikationen: p.qualifikationen, heim_adresse: p.heim_adresse || null } }); };
  const save0 = () => isNew
    ? api("/users", { method: "POST", body: { email: f.email, name: f.name, password: f.password, roles: f.roles, team_id: f.team_id || null } })
    : api(`/users/${u.id}`, { method: "PATCH", body: { name: f.name, roles: f.roles, team_id: f.team_id || null, clear_team: !f.team_id, aktiv: f.aktiv, ...(f.password && { password: f.password }) } });
  return (
    <Form onSubmit={async () => { await save(); onDone(); }}>
      <label>Name<input value={f.name} onChange={set("name")} required /></label>
      <label>E-Mail<input type="email" value={f.email} onChange={set("email")} disabled={!isNew} required /></label>
      <label>{isNew ? "Startpasswort (mind. 10 Zeichen)" : "Neues Passwort (leer = unverändert)"}<input type="text" autoComplete="off" value={f.password} onChange={set("password")} required={isNew} minLength={f.password || isNew ? 10 : undefined} /></label>
      <fieldset><legend>Rollen</legend>
        {Object.entries(ROLES).filter(([r]) => r !== "admin" || me.roles.includes("admin")).map(([r, v]) => (
          <label key={r} className="check"><input type="checkbox" checked={f.roles.includes(r)} onChange={() => toggle(r)} disabled={self && r === "admin"} />{v}</label>
        ))}
      </fieldset>
      <label>Team<select value={f.team_id} onChange={set("team_id")}><option value="">–</option>{teams.map(t => <option key={t.id} value={t.id}>{t.name}</option>)}</select></label>
      <label>Soll-Stunden pro Woche<input inputMode="decimal" value={p.soll} onChange={e => setP({ ...p, soll: e.target.value })} placeholder="z. B. 20" /></label>
      <fieldset><legend>Arbeitstage</legend><div className="days">{["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"].map((n, i) => (
        <button type="button" key={n} aria-pressed={p.tage.includes(i + 1)} onClick={() => setP({ ...p, tage: p.tage.includes(i + 1) ? p.tage.filter(x => x !== i + 1) : [...p.tage, i + 1] })}>{n}</button>))}</div></fieldset>
      <div className="row">
        <label>Bundesland<select value={p.bundesland} onChange={e => setP({ ...p, bundesland: e.target.value })}>{Object.entries(LAENDER).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        <label>Ferienwunsch<select value={p.ferien_frei} onChange={e => setP({ ...p, ferien_frei: e.target.value })}><option value="nein">Keine Ferien frei</option><option value="teilweise">Teilweise frei</option><option value="ganz">Ganz frei</option></select></label>
      </div>
      <fieldset><legend>Planung</legend>
        <label>Heimadresse (Start und Ende der Fahrten)<input value={p.heim_adresse} onChange={e => setP({ ...p, heim_adresse: e.target.value })} autoComplete="off" placeholder="Straße Nr, PLZ Ort" /></label>
        <button type="button" className="secondary" disabled={!p.heim_adresse} onClick={async () => { try { const g = await api(`/geocode?q=${encodeURIComponent(p.heim_adresse)}`); setP(x => ({ ...x, start_lat: String(g.lat), start_lon: String(g.lon) })); } catch (e) { alert(e.message); } }}>Koordinaten aus Adresse ermitteln</button>
        <p className="muted">Die Adresse wird dafür einmalig an OpenStreetMap (Nominatim) gesendet. Das Ergebnis siehst du unten und kannst es korrigieren.</p>
        <div className="row"><label>Start Breite<input inputMode="decimal" value={p.start_lat} onChange={e => setP({ ...p, start_lat: e.target.value })} placeholder="47.07" /></label>
          <label>Start Länge<input inputMode="decimal" value={p.start_lon} onChange={e => setP({ ...p, start_lon: e.target.value })} placeholder="15.44" /></label></div>
        <div className="row"><label>Tag von<input type="time" value={p.tag_von} onChange={e => setP({ ...p, tag_von: e.target.value })} /></label>
          <label>Tag bis<input type="time" value={p.tag_bis} onChange={e => setP({ ...p, tag_bis: e.target.value })} /></label></div>
        <div className="row"><label>Max. km/Tag<input inputMode="decimal" value={p.max_km_tag} onChange={e => setP({ ...p, max_km_tag: e.target.value })} placeholder="unbegrenzt" /></label>
          <label>Max. Punkte/Tag<input inputMode="numeric" value={p.max_punkte_tag} onChange={e => setP({ ...p, max_punkte_tag: e.target.value })} /></label></div>
        <label>Qualifikationen (Komma-getrennt)<input value={p.qualifikationen} onChange={e => setP({ ...p, qualifikationen: e.target.value })} /></label></fieldset>
      {!isNew && <Vehicles userId={u.id} />}
      {!isNew && <label className="check"><input type="checkbox" checked={f.aktiv} onChange={e => setF({ ...f, aktiv: e.target.checked })} disabled={self} />Konto aktiv</label>}
    </Form>
  );
}

const num = v => v === "" || v == null ? null : parseFloat(String(v).replace(",", "."));

// Textbausteine: kurze Standardsätze, die Therapeut:innen in der Dokumentation per Tipp einfügen
function Bausteine() {
  const [list, load] = useList("/textblocks");
  return (
    <>
      <p className="muted">Standardsätze für die Dokumentation. Sie erscheinen als Tasten im Feld "Dokumentation" und werden an den Text angehängt.</p>
      <Crud title="Textbaustein" add="Textbaustein" items={list}
        row={b => <div><b>{b.titel}</b><span>{b.text}</span></div>}
        form={(b, close) => <BausteinForm b={b} onDone={() => { close(); load(); }} />} />
    </>
  );
}

function BausteinForm({ b, onDone }) {
  const [f, setF] = useState({ titel: b.titel || "", text: b.text || "", reihenfolge: b.reihenfolge ?? 0 });
  const body = { ...f, reihenfolge: parseInt(f.reihenfolge) || 0 };
  const del = async () => { if (confirm("Textbaustein löschen?")) { await api(`/textblocks/${b.id}`, { method: "DELETE" }); onDone(); } };
  return (
    <Form onSubmit={async () => { await (b.id ? api(`/textblocks/${b.id}`, { method: "PATCH", body }) : api("/textblocks", { method: "POST", body })); onDone(); }} extra={b.id && <DeleteBtn onDelete={del} />}>
      <label>Kurztitel (steht auf der Taste)<input value={f.titel} onChange={e => setF({ ...f, titel: e.target.value })} maxLength={60} required /></label>
      <label>Text<textarea rows="4" value={f.text} onChange={e => setF({ ...f, text: e.target.value })} maxLength={1000} required /></label>
      <label>Reihenfolge (kleinste zuerst)<input inputMode="numeric" value={f.reihenfolge} onChange={e => setF({ ...f, reihenfolge: e.target.value })} /></label>
      <p className="muted">Bitte keine Klarnamen in Textbausteinen.</p>
    </Form>
  );
}

function Teams() {
  const [teams, load] = useList("/teams"); const [users] = useList("/users");
  return (
    <Crud title="Team" add="Team" items={teams}
      row={t => <div><b>{t.name}</b><span>{[t.region, users?.find(u => u.id === t.leitung_id)?.name && "Leitung: " + users.find(u => u.id === t.leitung_id).name].filter(Boolean).join(" · ") || "–"}</span></div>}
      form={(t, close) => <TeamForm t={t} users={users || []} onDone={() => { close(); load(); }} />} />
  );
}

function TeamForm({ t, users, onDone }) {
  const [f, setF] = useState({ name: t.name || "", region: t.region || "", leitung_id: t.leitung_id || "" });
  const set = k => e => setF({ ...f, [k]: e.target.value });
  const body = { name: f.name, region: f.region || null, leitung_id: f.leitung_id || null };
  return (
    <Form onSubmit={async () => { await (t.id ? api(`/teams/${t.id}`, { method: "PATCH", body }) : api("/teams", { method: "POST", body })); onDone(); }}>
      <label>Name<input value={f.name} onChange={set("name")} required /></label>
      <label>Region<input value={f.region} onChange={set("region")} /></label>
      <label>Teamleitung<select value={f.leitung_id} onChange={set("leitung_id")}><option value="">–</option>{users.filter(u => u.aktiv).map(u => <option key={u.id} value={u.id}>{u.name}</option>)}</select></label>
    </Form>
  );
}

function Locations() {
  const [locs, load] = useList("/locations"); const [teams] = useList("/teams");
  const [q, setQ] = useState(""); const [ty, setTy] = useState("");
  return (
    <Crud title="Standort" add="Standort" items={locs}
      pred={l => (!q || has(l.name, q) || has(l.adresse, q)) && (!ty || l.typ === ty)}
      bar={(n, t) => <FilterBar q={q} setQ={setQ} shown={n} total={t}><select value={ty} onChange={e => setTy(e.target.value)} aria-label="Typ"><option value="">Alle Typen</option>{Object.entries(LOC).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></FilterBar>}
      row={l => <div><b>{l.name}</b><span>{[LOC[l.typ], l.adresse].filter(Boolean).join(" · ")}</span></div>}
      form={(l, close) => <LocForm l={l} teams={teams || []} onDone={() => { close(); load(); }} />} />
  );
}

function LocForm({ l, teams, onDone }) {
  const [f, setF] = useState({ name: l.name || "", typ: l.typ || "praxis", adresse: l.adresse || "", team_id: l.team_id || "", lat: l.lat ?? "", lon: l.lon ?? "" });
  const set = k => e => setF({ ...f, [k]: e.target.value });
  const num = v => (v === "" ? null : parseFloat(String(v).replace(",", ".")));
  const body = { name: f.name, typ: f.typ, adresse: f.adresse || null, team_id: f.team_id || null, lat: num(f.lat), lon: num(f.lon) };
  const del = async () => { if (confirm("Standort wirklich löschen?")) { await api(`/locations/${l.id}`, { method: "DELETE" }); onDone(); } };
  return (
    <Form onSubmit={async () => { await (l.id ? api(`/locations/${l.id}`, { method: "PATCH", body }) : api("/locations", { method: "POST", body })); onDone(); }}
      extra={l.id && <DeleteBtn onDelete={del} />}>
      <label>Name<input value={f.name} onChange={set("name")} required /></label>
      <label>Typ<select value={f.typ} onChange={set("typ")}>{Object.entries(LOC).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
      <label>Adresse<input value={f.adresse} onChange={set("adresse")} autoComplete="off" /></label>
      <div className="row"><label>Breitengrad (optional)<input inputMode="decimal" value={f.lat} onChange={set("lat")} placeholder="47.4" /></label><label>Längengrad (optional)<input inputMode="decimal" value={f.lon} onChange={set("lon")} placeholder="13.2" /></label></div>
      <p className="muted">Mit Koordinaten schlägt die App bei Ausfällen Ersatz in der Nähe nach Entfernung vor.</p>
      <label>Team<select value={f.team_id} onChange={set("team_id")}><option value="">–</option>{teams.map(t => <option key={t.id} value={t.id}>{t.name}</option>)}</select></label>
    </Form>
  );
}

function DeleteBtn({ onDelete }) {
  return <button type="button" className="danger" onClick={() => onDelete().catch(e => alert(e.message))}>Löschen</button>;
}

export function Account({ me, onClose }) {
  const [f, setF] = useState({ old: "", new: "" }); const [done, setDone] = useState(false);
  return (
    <Sheet title="Mein Konto" onClose={onClose}>
      <p className="muted">{me.name}</p>
      <Vehicles userId={me.id} />
      <h3>Passwort ändern</h3>
      {done ? <p>Passwort geändert.</p> : (
        <Form submit="Passwort ändern" onSubmit={async () => { await api("/me/password", { method: "POST", body: f }); setDone(true); }}>
          <label>Altes Passwort<input type="password" autoComplete="current-password" value={f.old} onChange={e => setF({ ...f, old: e.target.value })} required /></label>
          <label>Neues Passwort (mind. 10 Zeichen)<input type="password" autoComplete="new-password" minLength={10} value={f.new} onChange={e => setF({ ...f, new: e.target.value })} required /></label>
        </Form>
      )}
    </Sheet>
  );
}

function Rules() {
  const [cfg, setCfg] = useState(null); const [msg, setMsg] = useState("");
  useEffect(() => { api("/settings").then(setCfg); }, []);
  if (!cfg) return <p className="muted">Lade …</p>;
  const put = async (key, value) => { try { setCfg(await api("/settings", { method: "PUT", body: { key, value } })); setMsg("Gespeichert, gilt ab heute. Frühere Monate bleiben unverändert."); } catch (e) { setMsg(e.message); } };
  const num = (key, label, hint) => <label>{label}<input inputMode="decimal" defaultValue={cfg[key]} onBlur={e => { const v = parseFloat(e.target.value.replace(",", ".")); if (!Number.isNaN(v) && v !== cfg[key]) put(key, v); }} /><small className="muted">{hint}</small></label>;
  return (
    <div>
      {num("fahrzeit_anteil_arbeit", "Fahrzeit-Anteil als Arbeitszeit", "0,75 = 75 %; der Rest ist Vorbereitungszeit")}
      <label className="check"><input type="checkbox" checked={!!cfg.patientenausfall_minusstunden} onChange={e => put("patientenausfall_minusstunden", e.target.checked)} />Patientenausfall ohne Ersatz erzeugt Minusstunden</label>
      <p className="muted">Aus (Standard): Die ausgefallene Zeit wird gutgeschrieben, solange der Ersatz noch „offen“ ist. Mit Ersatzeinsatz oder Heimarbeit zählen die tatsächlich geleisteten Stunden.</p>
      <label className="check"><input type="checkbox" checked={!!cfg.fahrzeit_rest_zaehlt_als_arbeit} onChange={e => put("fahrzeit_rest_zaehlt_als_arbeit", e.target.checked)} />Restliche Fahrzeit zählt als Arbeitszeit</label>
      {num("rundung_min", "Rundung (Minuten)", "1 = volle Minuten")}
      <h3>Saldo-Grenzen (Stunden, 0 = aus)</h3>
      {num("saldo_plus_max_h", "Obergrenze Plusstunden", "Warnung in der Jahres-Prognose")}
      {num("saldo_minus_max_h", "Obergrenze Minusstunden", "")}
      {num("cockpit_abweichung_pct", "Cockpit: rote Ampel ab Abweichung (%)", "Soll/Ist-Abweichung im gewählten Zeitraum")}
      <h3>Kilometergeld (€ pro km)</h3>
      {num("km_satz_pkw", "PKW", "Firmenfahrzeuge bekommen kein Kilometergeld")}
      {num("km_satz_motorrad", "Motorrad", "")}
      {num("km_satz_fahrrad", "Fahrrad", "")}
      {msg && <p className="note" role="status">{msg}</p>}
    </div>
  );
}
