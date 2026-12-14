import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, hasToken, login, logout, OfflineError } from "./api.js";
import { enqueue, flush, overlay, queue, setQueue } from "./offline.js";
import Admin, { Account } from "./Admin.jsx";
import Zeit, { dur, ABS, AbsenceForm } from "./Zeit.jsx";
import Monat from "./Monat.jsx";
import Cockpit from "./Cockpit.jsx";
import Planung from "./Planung.jsx";
import MonthView from "./MonthView.jsx";
import Review from "./Review.jsx";
import { TYP, hm, fmtDay } from "./fmt.js";
import { AuftragCard } from "./Klienten.jsx";
import { CancelForm, GRUND } from "./Ausfall.jsx";
import { vname } from "./Vehicles.jsx";
import { Sheet } from "./Sheet.jsx";

const OPNAME = { create: "neuer Eintrag", patch: "Änderung", delete: "Löschen", doku: "Dokumentation", sign: "Unterschrift" };
const STATUS = { offen: "Offen", eingereicht: "Eingereicht", freigegeben: "Freigegeben", abgelehnt: "Abgelehnt" };
const iso = d => d.toLocaleDateString("sv-SE"); // yyyy-mm-dd, lokale Zeit

export default function App() {
  const [me, setMe] = useState(null);
  const [ready, setReady] = useState(!hasToken());
  useEffect(() => { if (hasToken()) api("/me").then(setMe).catch(() => {}).finally(() => setReady(true)); }, []);
  if (!ready) return null;
  if (!me) return <Login onDone={() => api("/me").then(setMe)} />;
  if (me.pw_aendern) return <MustChange onDone={() => api("/me").then(setMe)} onLogout={() => { logout(); setMe(null); }} />;
  return <Shell me={me} onLogout={() => { if (queue().length && !confirm("Es warten noch nicht übertragene Einträge. Beim Abmelden gehen sie verloren. Trotzdem abmelden?")) return; localStorage.removeItem("hpk_q"); logout(); setMe(null); }} />;
}

function MustChange({ onDone, onLogout }) {
  const [f, setF] = useState({ old: "", new: "" }); const [err, setErr] = useState("");
  return (
    <main className="login"><form onSubmit={async e => { e.preventDefault(); setErr(""); try { await api("/me/password", { method: "POST", body: f }); onDone(); } catch (x) { setErr(x.message); } }}>
      <h1>Neues Passwort festlegen</h1><p className="muted">Dein Passwort wurde von der Verwaltung vergeben. Bitte lege jetzt ein eigenes fest.</p>
      <label>Bisheriges Passwort<input type="password" autoComplete="current-password" value={f.old} onChange={e => setF({ ...f, old: e.target.value })} required /></label>
      <label>Neues Passwort (mind. 10 Zeichen)<input type="password" autoComplete="new-password" minLength={10} value={f.new} onChange={e => setF({ ...f, new: e.target.value })} required /></label>
      {err && <p className="err" role="alert">{err}</p>}<button className="primary">Speichern</button>
      <button type="button" className="link" onClick={onLogout}>Abmelden</button></form></main>
  );
}

function Reset({ tenant, token, onBack }) {
  const [pw, setPw] = useState(""); const [msg, setMsg] = useState(""); const [err, setErr] = useState("");
  async function go(e) {
    e.preventDefault(); setErr("");
    try { await api("/auth/reset", { method: "POST", body: { tenant, token, password: pw } }); setMsg("Passwort geändert. Du kannst dich jetzt anmelden."); } catch (x) { setErr(x.message); }
  }
  return (
    <main className="login"><form onSubmit={go}><h1>Neues Passwort</h1>
      {msg ? <p className="note">{msg}</p> : <><label>Neues Passwort (mind. 10 Zeichen)<input type="password" value={pw} onChange={e => setPw(e.target.value)} minLength={10} autoComplete="new-password" required /></label>
        {err && <p className="err" role="alert">{err}</p>}<button className="primary">Speichern</button></>}
      <button type="button" className="link" onClick={onBack}>Zur Anmeldung</button></form></main>
  );
}

function Login({ onDone }) {
  const q = new URLSearchParams(location.search);
  const [reset, setReset] = useState(q.get("reset") && { tenant: q.get("t"), token: q.get("reset") });
  const [sent, setSent] = useState(false);
  const [f, setF] = useState({ tenant: localStorage.getItem("hpk_tenant") || "", email: "", password: "" });
  const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  const set = k => e => setF({ ...f, [k]: e.target.value });
  if (reset) return <Reset {...reset} onBack={() => { history.replaceState(null, "", "/"); setReset(null); }} />;
  async function submit(e) {
    e.preventDefault(); setBusy(true); setErr("");
    try { await login(f.tenant.trim().toLowerCase(), f.email.trim(), f.password); await onDone(); }
    catch (x) { setErr(/Zu viele/.test(x.message) ? x.message : "Anmeldung fehlgeschlagen. Bitte Angaben prüfen."); setBusy(false); }
  }
  return (
    <main className="login">
      <form onSubmit={submit}>
        <h1>Zeiterfassung</h1>
        <label>Organisation<input value={f.tenant} onChange={set("tenant")} autoCapitalize="none" autoCorrect="off" required /></label>
        <label>E-Mail<input type="email" value={f.email} onChange={set("email")} autoComplete="username" required /></label>
        <label>Passwort<input type="password" value={f.password} onChange={set("password")} autoComplete="current-password" required /></label>
        {err && <p className="err" role="alert">{err}</p>}
        <button className="primary" disabled={busy}>{busy ? "Anmelden …" : "Anmelden"}</button>
        {sent ? <p className="note">Wenn es das Konto gibt, ist eine Mail mit dem Link unterwegs.</p>
          : <button type="button" className="link" onClick={async () => { if (!f.tenant || !f.email) return setErr("Bitte Organisation und E-Mail eintragen."); setErr(""); await api("/auth/reset-request", { method: "POST", body: { tenant: f.tenant.trim().toLowerCase(), email: f.email.trim() } }).then(() => setSent(true), x => setErr(x.message)); }}>Passwort vergessen?</button>}
      </form>
    </main>
  );
}

function Shell({ me, onLogout }) {
  const approver = me.roles.some(r => ["teamleitung", "leitung", "admin"].includes(r));
  const manager = me.roles.some(r => ["leitung", "admin"].includes(r));
  const [tab, setTab] = useState("heute"); const [account, setAccount] = useState(false);
  const [offen, setOffen] = useState(0);  // offene Abwesenheitsanträge als Zahl am Freigaben-Tab
  useEffect(() => { if (!approver) return; const l = () => api("/absences/pending").then(a => setOffen(a.length)).catch(() => {}); l(); const t = setInterval(l, 60000); return () => clearInterval(t); }, [approver, tab]);
  return (
    <div className="app">
      <header><strong>HPK</strong><button className="link who" onClick={() => setAccount(true)}>{me.name}</button><button className="link" onClick={onLogout}>Abmelden</button></header>
      <div className="content">{tab === "heute" ? <Heute me={me} /> : tab === "zeit" ? <Zeit me={me} /> : tab === "freigaben" ? <Approvals /> : tab === "monat" ? <Monat me={me} /> : tab === "cockpit" ? <Cockpit me={me} /> : tab === "planung" ? <Planung me={me} /> : <Admin me={me} />}</div>
      {account && <Account me={me} onClose={() => setAccount(false)} />}
      {(
        <nav>
          <button aria-current={tab === "heute"} onClick={() => setTab("heute")}>Heute</button>
          <button aria-current={tab === "zeit"} onClick={() => setTab("zeit")}>Zeit</button>
          {approver && <button aria-current={tab === "freigaben"} onClick={() => setTab("freigaben")}>Freigaben{offen > 0 && <b className="badge">{offen}</b>}</button>}
          {approver && <button aria-current={tab === "planung"} onClick={() => setTab("planung")}>Planung</button>}
          {approver && <button aria-current={tab === "cockpit"} onClick={() => setTab("cockpit")}>Cockpit</button>}
          {!approver && me.roles.includes("lohnverrechnung") && <button aria-current={tab === "monat"} onClick={() => setTab("monat")}>Monat</button>}
          {manager && <button aria-current={tab === "verwaltung"} onClick={() => setTab("verwaltung")}>Verwaltung</button>}
        </nav>
      )}
    </div>
  );
}

function Heute({ me }) {
  const [view, setView] = useState("tag"); const [datum, setDatum] = useState(iso(new Date()));
  return (
    <>
      <div className="seg two" role="tablist" aria-label="Ansicht">
        <button role="tab" aria-selected={view === "tag"} onClick={() => setView("tag")}>Tag</button>
        <button role="tab" aria-selected={view === "monat"} onClick={() => setView("monat")}>Monat</button>
      </div>
      {view === "monat" ? <MonthView onPick={d => { setDatum(d); setView("tag"); }} /> : <Today me={me} datum={datum} setDatum={setDatum} />}
    </>
  );
}

function Today({ me, datum, setDatum }) {
  const [raw, setSheet] = useState(null);
  const [locs, setLocs] = useState([]);
  const [err, setErr] = useState("");
  const [modal, setModal] = useState(null); // {kind:'entry'|'sign', entry?}
  const [wartend, setWartend] = useState(queue()); const [online, setOnline] = useState(navigator.onLine); const [missing, setMissing] = useState([]); const [allMiss, setAllMiss] = useState(false);
  const sheet = useMemo(() => raw && overlay(raw, wartend), [raw, wartend]);
  const [abs, setAbs] = useState([]); const [absForm, setAbsForm] = useState(false);  // Abwesenheiten an diesem Tag
  const loadAbs = useCallback(() => api(`/absences?frm=${datum}&to=${datum}`).then(setAbs).catch(() => setAbs([])), [datum]);
  useEffect(() => { loadAbs(); }, [loadAbs]);
  const load = useCallback(() => api(`/day-sheets/open?datum=${datum}`, { method: "POST" }).then(s => api(`/day-sheets/${s.id}?alle=true`)).then(setSheet).catch(e => setErr(e.message)), [datum]);
  useEffect(() => { setSheet(null); setErr(""); load(); }, [load]);
  const sync = useCallback(async () => { if (queue().length && (await flush())) await load(); setWartend(queue()); }, [load]);
  useEffect(() => {
    const on = () => { setOnline(true); sync(); }, off = () => setOnline(false);
    addEventListener("online", on); addEventListener("offline", off); sync();
    const t = setInterval(() => queue().length && sync(), 20000);  // falls das online-Ereignis verpasst wurde
    return () => { removeEventListener("online", on); removeEventListener("offline", off); clearInterval(t); };
  }, [sync]);
  useEffect(() => { api("/time/missing").then(setMissing).catch(() => {}); }, [sheet?.status]);
  useEffect(() => { api("/locations").then(setLocs); }, []);
  const failed = wartend.filter(q => q.fehler);
  const locName = id => locs.find(l => l.id === id)?.name;
  const editable = sheet && ["offen", "abgelehnt"].includes(sheet.status);
  const run = async fn => { setErr(""); try { await fn(); await load(); setModal(null); } catch (e) { setErr(e.message); } };
  // Online direkt senden; ohne Netz (oder bei einem noch nicht übertragenen Eintrag) in die Queue und gleich versuchen zu senden
  const act = async (item, fn, pending) => {
    if (!pending) { try { return await fn(); } catch (e) { if (!(e instanceof OfflineError)) throw e; } }
    enqueue({ sheet: sheet.id, ...item }); setWartend(queue()); sync();
  };
  const shift = n => { const d = new Date(datum + "T12:00"); d.setDate(d.getDate() + n); setDatum(iso(d)); };

  return (
    <>
      <div className="daybar">
        <button aria-label="Vortag" onClick={() => shift(-1)}>‹</button>
        <label><span className="sr">Datum</span><input type="date" value={datum} onChange={e => e.target.value && setDatum(e.target.value)} /></label>
        <button aria-label="Folgetag" onClick={() => shift(1)}>›</button>
      </div>
      <h2>{fmtDay(datum)} {sheet && <span className={"chip " + sheet.status}>{STATUS[sheet.status]}</span>}</h2>
      {abs.map(a => <p key={a.id} className="note" role="status"><b>{ABS[a.typ]}</b> ({a.status}){a.dokumente?.length > 0 && " · Krankmeldung hochgeladen"}</p>)}
      {!online && <p className="note">Offline. Neue Einträge werden gespeichert und automatisch übertragen, sobald du wieder Netz hast.</p>}
      {missing.length > 0 && (
        <div className="note" role="status"><b>Das fehlt noch ({missing.length} Tage):</b>
          <ul className="miss">{(allMiss ? missing : missing.slice(0, 4)).map(m => <li key={m.datum}><button className="link" onClick={() => setDatum(m.datum)}>{new Date(m.datum + "T12:00").toLocaleDateString("de-AT", { weekday: "short", day: "numeric", month: "numeric" })}</button> {m.grund}</li>)}</ul>
          {missing.length > 4 && <button className="link" onClick={() => setAllMiss(!allMiss)}>{allMiss ? "weniger anzeigen" : `… und ${missing.length - 4} weitere`}</button>}</div>)}
      {failed.map(q => (
        <div key={q.qid} className="err" role="alert">Nicht übertragen ({OPNAME[q.op]}{q.body?.name ? " " + q.body.name : ""}): {q.fehler}
          <button className="link" onClick={() => { setQueue(queue().filter(x => x.qid !== q.qid)); setWartend(queue()); load(); }}>Verwerfen</button></div>))}
      {err && <p className="err" role="alert">{err}</p>}
      {!sheet ? <p className="muted">Lade …</p> : (
        <>
          <ul className="entries">
            {sheet.entries.length === 0 && <li className="muted empty">Noch keine Einträge. Beginne mit deinem ersten Weg.</li>}
            {sheet.entries.map(e => (
              <li key={e.id} className={`entry ${e.typ} ${e.aktiv ? "" : "old"} ${e.ausfall ? "cx" : ""}`}>
                <button disabled={!e.aktiv} onClick={() => setModal({ kind: "entry", entry: e })}>
                  <time>{hm(e.von)}–{hm(e.bis)}</time>
                  <div>
                    <b>{TYP[e.typ]}</b>
                    <span>{e.typ === "weg" ? `${e.trip?.km ?? 0} km${e.trip?.zweck ? " · " + e.trip.zweck : ""}` : [locName(e.location_id), e.name].filter(Boolean).join(" · ") || "–"}</span>
                    <small>
                      {e.pending && <i className="warn">wartet auf Übertragung</i>}
                      {e.signed && <i className="ok">✓ unterschrieben</i>}
                      {e.ausfall && <i className="warn">Ausfall: {GRUND[e.ausfall] || e.ausfall}{e.ausfall_ersatz === "heimarbeit" ? " · Ersatz Heimarbeit" : e.ausfall_ersatz === "einsatz" ? " · Ersatzeinsatz" : e.ausfall_ersatz === "termin" ? ` · neu am ${new Date(e.ausfall_ersatz_datum + "T12:00").toLocaleDateString("de-AT")}` : e.typ === "arbeit" ? " · Ersatz offen" : ""}</i>}
                      {e.vertretung_fuer && <i className="ok">Vertretung für {e.vertretung_fuer}</i>}
                      {e.typ === "arbeit" && !e.signed && e.aktiv && !e.ausfall && <i className="warn">Unterschrift fehlt</i>}
                      {e.doku && <i className="ok">Doku vorhanden</i>}
                      {e.nachtraeglich && <i className="warn">nachträglich geändert (v{e.version})</i>}
                      {!e.aktiv && <i>ersetzt durch neuere Version</i>}
                    </small>
                  </div>
                </button>
              </li>
            ))}
          </ul>
          {sheet.calc && sheet.entries.length > 0 && (
            <p className="total"><span>Gesamt <b>{dur(sheet.calc.gesamt_min)}</b></span><span>Fahrt {dur(sheet.calc.fahrzeit_min)} (davon {dur(sheet.calc.fahrt_arbeit_min)} Arbeit)</span><span>{sheet.calc.km} km</span></p>
          )}
          <div className="actions">
            {editable && <button className="secondary" onClick={() => setModal({ kind: "entry" })}>+ Eintrag</button>}
            {online && <button className="secondary" onClick={() => setAbsForm(true)}>Krank / Urlaub / Sonstiges</button>}
          </div>
          {sheet.status === "eingereicht" && <p className="muted">Wartet auf Freigabe durch die Leitung.</p>}
          {sheet.status === "abgelehnt" && <p className="err">Zur Überarbeitung zurückgegeben{sheet.ablehnung ? `: ${sheet.ablehnung}` : ""}. Bitte korrigieren und den Monat unter "Monat" erneut einreichen.</p>}
          {sheet.status === "offen" && <p className="muted">Eingereicht wird am Monatsende für den ganzen Monat (Tab "Monat"). Bis dahin kannst du alles ändern.</p>}
        </>
      )}
      {modal?.kind === "entry" && (
        <EntrySheet sheet={sheet} entry={modal.entry} locs={locs} onClose={() => setModal(null)}
          onSign={() => setModal({ kind: "sign", entry: modal.entry })}
          onCancel={() => setModal({ kind: "cancel", entry: modal.entry })}
          onDoku={text => run(() => act({ op: "doku", id: modal.entry.id, text }, () => api(`/entries/${modal.entry.id}/doku`, { method: "PUT", body: { text } }), modal.entry.pending))}
          onUncancel={() => run(() => api(`/entries/${modal.entry.id}/cancel`, { method: "DELETE" }))}
          onSave={body => run(async () => {
            const e = modal.entry;
            if (e?.signed) return api(`/entries/${e.id}`, { method: "PATCH", body });  // neue Version nach Unterschrift: nur mit Netz
            if (e) return act({ op: "patch", id: e.id, body }, () => api(`/entries/${e.id}`, { method: "PATCH", body }), e.pending);
            const id = crypto.randomUUID();  // feste ID: Wiederholung nach Netzabbruch erzeugt keinen Doppeleintrag, Folgeänderungen können darauf zeigen
            return act({ op: "create", id, body }, () => api(`/day-sheets/${sheet.id}/entries`, { method: "POST", body: { ...body, id } }));
          })}
          onDelete={() => run(() => act({ op: "delete", id: modal.entry.id }, () => api(`/entries/${modal.entry.id}`, { method: "DELETE" }), modal.entry.pending))} />
      )}
      {absForm && <AbsenceForm datum={datum} onClose={() => setAbsForm(false)} onDone={() => { setAbsForm(false); loadAbs(); load(); }} />}
      {modal?.kind === "cancel" && <CancelForm entry={modal.entry} sheet={sheet} locs={locs} onClose={() => setModal(null)} onDone={() => run(async () => {})} />}
      {modal?.kind === "sign" && (
        <SignPad entry={modal.entry} datum={datum} onClose={() => setModal(null)}
          onDone={body => run(() => act({ op: "sign", id: modal.entry.id, body: { ...body, erfasst_am: new Date().toISOString() } }, () => api(`/entries/${modal.entry.id}/signature`, { method: "POST", body }), modal.entry.pending))} />
      )}
    </>
  );
}

function EntrySheet({ sheet, entry, locs, onClose, onSave, onDelete, onSign, onCancel, onUncancel, onDoku }) {
  const [clients, setClients] = useState([]);
  useEffect(() => { api("/clients").then(setClients).catch(() => {}); }, []);
  const [blocks, setBlocks] = useState([]);
  useEffect(() => { api("/textblocks").then(setBlocks).catch(() => {}); }, []);
  const [vehicles, setVehicles] = useState([]);
  useEffect(() => { api(`/users/${sheet.user_id}/vehicles`).then(v => { const a = v.filter(x => x.aktiv); setVehicles(a); setF(x => (x.vehicle_id || entry || a.length !== 1 ? x : { ...x, vehicle_id: a[0].id })); }).catch(() => {}); }, [sheet.user_id]);
  const [f, setF] = useState(() => ({
    typ: entry?.typ || "weg", von: entry?.von?.slice(0, 5) || "", bis: entry?.bis?.slice(0, 5) || "",
    location_id: entry?.location_id || "", client_id: entry?.client_id || "", name: entry?.name || "",
    start_location_id: entry?.trip?.start_location_id || "", ziel_location_id: entry?.trip?.ziel_location_id || "",
    km: entry?.trip?.km ?? "", zweck: entry?.trip?.zweck || "", vehicle_id: entry?.trip?.vehicle_id || "", kommentar: "", doku: entry?.doku || "",
  }));
  const set = k => e => setF({ ...f, [k]: e.target.value });
  const signed = entry?.signed, locked = !["offen", "abgelehnt"].includes(sheet.status) && !signed;
  const atLoc = clients.filter(k => k.aktiv && k.location_id === f.location_id);
  const chosen = atLoc.find(k => k.id === f.client_id);
  const opts = <><option value="">–</option>{locs.map(l => <option key={l.id} value={l.id}>{l.name}</option>)}</>;
  function submit(e) {
    e.preventDefault();
    const body = { von: f.von || null, bis: f.bis || null };
    if (!entry) { body.typ = f.typ; if (f.typ !== "weg" && f.doku.trim()) body.doku = f.doku; }
    if (f.typ !== "weg") { body.location_id = f.location_id || null; if (f.client_id) { body.client_id = f.client_id; body.name = chosen?.kuerzel; } else body.name = f.name || null; }
    else body.trip = { start_location_id: f.start_location_id || null, ziel_location_id: f.ziel_location_id || null, km: parseFloat(String(f.km).replace(",", ".")) || 0, zweck: f.zweck || null, vehicle_id: f.vehicle_id || null };
    if (signed) body.kommentar = f.kommentar;
    onSave(body);
  }
  return (
    <Sheet title={entry ? "Eintrag bearbeiten" : "Neuer Eintrag"} onClose={onClose}>
      <form onSubmit={submit}>
        {!entry && (
          <div className="seg" role="radiogroup" aria-label="Art">
            {Object.entries(TYP).map(([k, v]) => <button type="button" key={k} role="radio" aria-checked={f.typ === k} onClick={() => setF({ ...f, typ: k })}>{v}</button>)}
          </div>
        )}
        <div className="row">
          <label>Von<input type="time" value={f.von} onChange={set("von")} required /></label>
          <label>Bis<input type="time" value={f.bis} onChange={set("bis")} required /></label>
        </div>
        {f.typ === "weg" ? (
          <>
            <label>Start<select value={f.start_location_id} onChange={set("start_location_id")}>{opts}</select></label>
            <label>Ziel<select value={f.ziel_location_id} onChange={set("ziel_location_id")}>{opts}</select></label>
            <label>Fahrzeug<select value={f.vehicle_id} onChange={set("vehicle_id")}><option value="">{vehicles.length ? "Nicht gewählt (zählt als privater PKW)" : "Kein Fahrzeug hinterlegt (Mein Konto)"}</option>{vehicles.map(v => <option key={v.id} value={v.id}>{vname(v)}</option>)}</select></label>
            <div className="row">
              <label>Kilometer<input inputMode="decimal" value={f.km} onChange={set("km")} required /></label>
              <label>Zweck<input value={f.zweck} onChange={set("zweck")} /></label>
            </div>
          </>
        ) : (
          <>
            {f.typ === "arbeit" && <label>Arbeitspunkt<select value={f.location_id} onChange={e => setF({ ...f, location_id: e.target.value, client_id: "" })}>{opts}</select></label>}
            {f.typ === "arbeit" && atLoc.length > 0 && (
              <label>Klient<select value={f.client_id} onChange={e => setF({ ...f, client_id: e.target.value })}>
                <option value="">Anderer Klient (nicht angelegt)</option>{atLoc.map(k => <option key={k.id} value={k.id}>{k.kuerzel}</option>)}</select></label>)}
            {f.typ === "arbeit" && chosen && <AuftragCard client={chosen} datum={sheet.datum} />}
            {f.typ === "arbeit" && f.location_id && atLoc.length === 0 && <p className="muted">Dir sind an diesem Arbeitspunkt keine Klienten zugeteilt.</p>}
            {!(f.typ === "arbeit" && chosen) && <label>{f.typ === "arbeit" ? "Klient (Kürzel, kein Klarname)" : "Tätigkeit"}<input value={f.name} onChange={set("name")} required={f.typ === "arbeit"} /></label>}
          </>
        )}
        {f.typ !== "weg" && (
          <label>Dokumentation<textarea rows="4" value={f.doku} onChange={set("doku")} maxLength={5000} placeholder="Was wurde gemacht, wie lief es, Besonderheiten. Bitte keine Klarnamen." /></label>)}
        {f.typ !== "weg" && blocks.length > 0 && (
          <div className="blocks" role="group" aria-label="Textbausteine">{blocks.map(b => (
            <button type="button" key={b.id} onClick={() => setF(x => ({ ...x, doku: (x.doku && !/\s$/.test(x.doku) ? x.doku + " " : x.doku) + b.text }))}>{b.titel}</button>))}</div>)}
        {entry && f.typ !== "weg" && entry.aktiv !== false && f.doku !== (entry.doku || "") && (
          <button type="button" className="secondary wide" onClick={() => onDoku(f.doku)}>Dokumentation speichern</button>)}
        {signed && <label>Grund der Änderung (Pflicht)<textarea rows="2" value={f.kommentar} onChange={set("kommentar")} required /></label>}
        {signed && <p className="muted">Der Eintrag ist unterschrieben. Eine Änderung erzeugt eine neue Version und geht zurück in die Freigabe.</p>}
        {locked ? <p className="muted">Tagesblatt ist {STATUS[sheet.status].toLowerCase()} und gesperrt.</p> : (
          <div className="actions">
            <button className="primary">{signed ? "Als neue Version speichern" : "Speichern"}</button>
            {entry && !signed && <button type="button" className="danger" onClick={onDelete}>Löschen</button>}
          </div>
        )}
        {entry?.typ === "arbeit" && !signed && !entry.ausfall && <button type="button" className="secondary wide" onClick={onSign}>Unterschrift einholen</button>}
        {entry?.typ === "arbeit" && !signed && !entry.ausfall && !locked && <button type="button" className="secondary wide" onClick={onCancel}>Klient nicht da / Ausfall melden</button>}
        {entry?.ausfall && !locked && <button type="button" className="secondary wide" onClick={onUncancel}>Ausfall zurücknehmen</button>}
      </form>
    </Sheet>
  );
}

function SignPad({ entry, datum, onClose, onDone }) {
  const cv = useRef(); const [name, setName] = useState(""); const [dirty, setDirty] = useState(false);
  useEffect(() => { // Canvas in Gerätepixeln, damit die Linie scharf ist
    const c = cv.current, r = c.getBoundingClientRect(), k = devicePixelRatio || 1;
    c.width = r.width * k; c.height = r.height * k;
    const x = c.getContext("2d"); x.scale(k, k); x.lineWidth = 2.5; x.lineCap = x.lineJoin = "round"; x.strokeStyle = "#111";
  }, []);
  const pos = e => { const r = cv.current.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  const down = e => { cv.current.setPointerCapture(e.pointerId); const x = cv.current.getContext("2d"); x.beginPath(); x.moveTo(...pos(e)); cv.current.drawing = true; };
  const move = e => { if (!cv.current.drawing) return; const x = cv.current.getContext("2d"); x.lineTo(...pos(e)); x.stroke(); setDirty(true); };
  const clear = () => { const c = cv.current; c.getContext("2d").clearRect(0, 0, c.width, c.height); setDirty(false); };
  return (
    <Sheet title="Unterschrift" onClose={onClose}>
      <p>Ich bestätige die Anwesenheit am {new Date(datum + "T12:00").toLocaleDateString("de-AT")} von <b>{hm(entry.von)}</b> bis <b>{hm(entry.bis)}</b>.</p>
      <canvas ref={cv} className="pad" onPointerDown={down} onPointerMove={move} onPointerUp={e => (cv.current.drawing = false)} onPointerCancel={e => (cv.current.drawing = false)} />
      <label>Name in Druckschrift<input value={name} onChange={e => setName(e.target.value)} autoComplete="off" /></label>
      <div className="actions">
        <button className="primary" disabled={!dirty || !name.trim()} onClick={() => onDone({ image: cv.current.toDataURL("image/png"), signer_name: name.trim() })}>Bestätigen</button>
        <button className="secondary" onClick={clear}>Löschen</button>
      </div>
    </Sheet>
  );
}

function Approvals() {
  const [absn, setAbsn] = useState([]); const loadAbs = () => api("/absences/pending").then(setAbsn).catch(() => {});
  useEffect(() => { loadAbs(); }, []);
  const decide = async (a, what, kommentar) => { try { await api(`/absences/${a.id}/${what}`, { method: "POST", body: { kommentar } }); loadAbs(); } catch (e) { alert(e.message); } };
  const [list, setList] = useState(null); const [open, setOpen] = useState(null); const [err, setErr] = useState("");
  const load = () => api("/approvals/pending").then(setList).catch(e => setErr(e.message));
  useEffect(() => { load(); }, []);
  if (open) return <Review item={open} onBack={() => { setOpen(null); load(); }} />;
  const groups = Object.values((list || []).reduce((a, i) => { const k = i.user_id + i.datum.slice(0, 7); (a[k] ||= { key: k, user: i.user, ym: i.datum.slice(0, 7), items: [] }).items.push(i); return a; }, {}));
  return (
    <>
      <h2>Offene Freigaben</h2>
      {err && <p className="err">{err}</p>}
      {list?.length === 0 && absn.length === 0 && <p className="muted empty">Nichts offen. Alle Tage sind freigegeben.</p>}
      {absn.length > 0 && <h2>Abwesenheiten</h2>}
      <ul className="entries">{absn.map(a => (
        <li key={a.id} className="entry"><div className="static"><time>{new Date(a.von + "T12:00").toLocaleDateString("de-AT", { day: "2-digit", month: "2-digit" })}{a.bis !== a.von && "–" + new Date(a.bis + "T12:00").toLocaleDateString("de-AT", { day: "2-digit", month: "2-digit" })}</time>
          <div><b>{a.user}: {ABS[a.typ]}</b>{a.kommentar && <span>{a.kommentar}</span>}
            <small><button className="link" onClick={() => decide(a, "approve")}>Genehmigen</button><button className="link" onClick={() => { const k = prompt("Grund der Ablehnung"); if (k && k.trim()) decide(a, "reject", k); }}>Ablehnen</button></small></div></div></li>))}</ul>
      {list?.length > 0 && <h2>Eingereichte Monate</h2>}
      {groups.map(g => (
        <section key={g.key}>
          <h3>{g.user} · {new Date(g.ym + "-01T12:00").toLocaleDateString("de-AT", { month: "long", year: "numeric" })}</h3>
          <ul className="entries">{g.items.map(i => (
            <li key={i.id} className="entry"><button onClick={() => setOpen(i)}><time>{new Date(i.datum + "T12:00").toLocaleDateString("de-AT", { day: "2-digit", month: "2-digit" })}</time><div><b>{fmtDay(i.datum)}</b><span>Prüfen, freigeben oder zur Überarbeitung zurückgeben</span></div></button></li>))}</ul>
          <div className="actions"><button className="primary" onClick={async () => { if (!confirm(`Alle ${g.items.length} eingereichten Tage von ${g.user} freigeben?`)) return; try { await api("/approvals/month", { method: "POST", body: { user_id: g.items[0].user_id, jahr: +g.ym.slice(0, 4), monat: +g.ym.slice(5) } }); load(); } catch (e) { setErr(e.message); } }}>Alle {g.items.length} Tage freigeben</button></div>
        </section>))}
    </>
  );
}
