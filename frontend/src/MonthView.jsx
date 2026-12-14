import { useEffect, useState } from "react";
import { api } from "./api.js";
import { queue } from "./offline.js";
import Review from "./Review.jsx";

const MON = ["Jänner", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"];
const fd = s => new Date(s + "T12:00").toLocaleDateString("de-AT", { weekday: "short", day: "numeric", month: "numeric" });

// Zustand eines Tages für Farbe und Vorlesetext
function look(t) {
  if (t.status === "abgelehnt") return ["bad", "abgelehnt, bitte überarbeiten"];
  if (t.problem) return ["miss", t.problem];
  if (t.status === "freigegeben") return ["ok", "freigegeben"];
  if (t.status === "eingereicht") return ["wait", "eingereicht, wartet auf Freigabe"];
  if (t.kind === "abwesenheit" || t.kind === "feiertag") return ["abs", t.label];
  if (t.eintraege) return ["open", "in Arbeit"];
  return ["none", t.soll_min ? "noch nichts erfasst" : "kein Arbeitstag"];
}

// Monatskalender: zeigt je Tag, ob alles erfasst/unterschrieben/freigegeben ist, und reicht den Monat ein
export default function MonthView({ onPick, userId, userName, initial, onBack }) {
  const now = new Date();
  const [ym, setYm] = useState(initial || { j: now.getFullYear(), m: now.getMonth() + 1 });
  const [rev, setRev] = useState(null);  // Leitung: Tag zur Prüfung geöffnet
  const [d, setD] = useState(null); const [err, setErr] = useState(""); const [busy, setBusy] = useState(false); const [alle, setAlle] = useState(false);
  const load = () => api(`/time/month?jahr=${ym.j}&monat=${ym.m}${userId ? "&user=" + userId : ""}`).then(setD).catch(e => setErr(e.message));
  useEffect(() => { setD(null); setErr(""); load(); }, [ym]);
  const shift = n => { const x = new Date(ym.j, ym.m - 1 + n, 1); setYm({ j: x.getFullYear(), m: x.getMonth() + 1 }); };
  const wartend = !userId && queue().length > 0;
  async function freigeben() {
    if (!confirm(`Alle ${d.zaehler.eingereicht} eingereichten Tage von ${userName} freigeben?`)) return;
    try { await api("/approvals/month", { method: "POST", body: { user_id: userId, jahr: ym.j, monat: ym.m } }); await load(); } catch (e) { setErr(e.message); }
  }
  if (rev) return <Review item={rev} canDecide={rev.status === "eingereicht"} onBack={() => { setRev(null); load(); }} />;
  async function submit() {
    if (!confirm("Monat einreichen? Die Tage sind danach gesperrt, bis die Leitung sie freigibt oder zur Überarbeitung zurückgibt.")) return;
    setBusy(true); setErr("");
    try { await api("/time/month/submit", { method: "POST", body: { jahr: ym.j, monat: ym.m } }); await load(); } catch (e) { setErr(e.message); }
    setBusy(false);
  }
  const lead = d ? (new Date(d.tage[0].datum + "T12:00").getDay() + 6) % 7 : 0;
  const nachsende = d && (d.zaehler.abgelehnt > 0 || d.zaehler.eingereicht > 0 || d.zaehler.freigegeben > 0);
  return (
    <>
      {onBack && <button className="link" onClick={onBack}>‹ Alle Therapeut:innen</button>}
      {userName && <h2>{userName}</h2>}
      <div className="daybar">
        <button aria-label="Vormonat" onClick={() => shift(-1)}>‹</button>
        <span className="month">{MON[ym.m - 1]} {ym.j}</span>
        <button aria-label="Folgemonat" onClick={() => shift(1)}>›</button>
      </div>
      {err && <p className="err" role="alert">{err}</p>}
      {!d ? <p className="muted">Lade …</p> : (
        <>
          <div className="cal" role="grid" aria-label={`Kalender ${MON[ym.m - 1]} ${ym.j}`}>
            {["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"].map(w => <b key={w} className="wd">{w}</b>)}
            {Array.from({ length: lead }, (_, i) => <i key={"l" + i} />)}
            {d.tage.map(t => { const [k, txt] = look(t); return (
              <button key={t.datum} className={"cell " + k} aria-label={`${fd(t.datum)}: ${txt}`} onClick={() => (userId ? (t.sheet_id && setRev({ id: t.sheet_id, user: userName, datum: t.datum, status: t.status })) : onPick(t.datum))}>
                <span>{+t.datum.slice(8)}</span><small>{k === "ok" ? "✓" : k === "wait" ? "…" : k === "bad" ? "!" : k === "miss" ? "?" : k === "abs" ? (t.kind === "feiertag" ? "F" : "A") : ""}</small>
              </button>); })}
          </div>
          <p className="legend"><i className="dot ok" />freigegeben <i className="dot wait" />eingereicht <i className="dot bad" />abgelehnt <i className="dot miss" />fehlt <i className="dot open" />in Arbeit <i className="dot abs" />Abwesenheit/Feiertag</p>
          <p className="muted">Freigegeben {d.zaehler.freigegeben} · Eingereicht {d.zaehler.eingereicht} · Abgelehnt {d.zaehler.abgelehnt} · In Arbeit {d.zaehler.offen}</p>
          {d.tage.filter(t => t.status === "abgelehnt").map(t => (
            <div key={t.datum} className="err">Zur Überarbeitung: <button className="link" onClick={() => !userId && onPick(t.datum)}>{fd(t.datum)}</button>{t.ablehnung ? ` – ${t.ablehnung}` : ""}</div>))}
          {d.luecken.length > 0 && (
            <div className="note"><b>Das fehlt noch:</b>
              <ul className="miss">{(alle ? d.luecken : d.luecken.slice(0, 6)).map(l => <li key={l.datum}><button className="link" onClick={() => !userId && onPick(l.datum)} disabled={!!userId}>{fd(l.datum)}</button> {l.problem}</li>)}</ul>
              {d.luecken.length > 6 && <button className="link" onClick={() => setAlle(!alle)}>{alle ? "weniger anzeigen" : `… und ${d.luecken.length - 6} weitere`}</button>}</div>)}
          {wartend && <p className="note">Es warten noch nicht übertragene Einträge. Bitte erst mit Netz übertragen, dann einreichen.</p>}
          {userId ? (
            <div className="actions"><button className="primary" disabled={d.zaehler.eingereicht === 0} onClick={freigeben}>{d.zaehler.eingereicht ? `Alle ${d.zaehler.eingereicht} eingereichten Tage freigeben` : "Nichts zur Freigabe"}</button></div>
          ) : (
            <>
              <div className="actions">
                <button className="primary" disabled={!d.einreichbar || busy || wartend} onClick={submit}>{nachsende ? "Überarbeitete Tage erneut einreichen" : "Monat einreichen"}</button>
              </div>
              {!d.einreichbar && d.grund && <p className="muted">{d.grund}</p>}
            </>)}
        </>
      )}
    </>
  );
}

// Leitung: alle Therapeut:innen eines Monats als Farbstreifen, Tipp öffnet den Monatskalender der Person
export function TeamMonths() {
  const now = new Date();
  const [ym, setYm] = useState({ j: now.getFullYear(), m: now.getMonth() + 1 }); const [list, setList] = useState(null); const [open, setOpen] = useState(null); const [err, setErr] = useState("");
  const load = () => api(`/cockpit/months?jahr=${ym.j}&monat=${ym.m}`).then(setList).catch(e => setErr(e.message));
  useEffect(() => { setList(null); setErr(""); load(); }, [ym]);
  const shift = n => { const x = new Date(ym.j, ym.m - 1 + n, 1); setYm({ j: x.getFullYear(), m: x.getMonth() + 1 }); };
  if (open) return <MonthView userId={open.user_id} userName={open.name} initial={ym} onBack={() => { setOpen(null); load(); }} />;
  return (
    <>
      <div className="daybar"><button aria-label="Vormonat" onClick={() => shift(-1)}>‹</button><span className="month">{MON[ym.m - 1]} {ym.j}</span><button aria-label="Folgemonat" onClick={() => shift(1)}>›</button></div>
      {err && <p className="err" role="alert">{err}</p>}
      {list === null ? <p className="muted">Lade …</p> : list.length === 0 ? <p className="muted empty">Keine Therapeut:innen mit hinterlegtem Soll.</p> : (
        <ul className="entries">{list.map(u => (
          <li key={u.user_id} className="entry"><button onClick={() => setOpen(u)}><div><b>{u.name}</b>
            <span className="strip" aria-hidden="true">{u.tage.map(t => <i key={t.datum} className={"c " + look(t)[0]} />)}</span>
            <small>{u.zaehler.eingereicht > 0 && <i className="warn">{u.zaehler.eingereicht} zur Freigabe</i>}{u.zaehler.abgelehnt > 0 && <i className="warn">{u.zaehler.abgelehnt} abgelehnt</i>}{u.luecken > 0 && <i className="warn">{u.luecken} fehlen</i>}{u.luecken === 0 && u.zaehler.eingereicht === 0 && u.zaehler.abgelehnt === 0 && <i className="ok">nichts offen</i>}</small></div></button></li>))}</ul>)}
      <p className="legend"><i className="dot ok" />freigegeben <i className="dot wait" />eingereicht <i className="dot bad" />abgelehnt <i className="dot miss" />fehlt <i className="dot open" />in Arbeit</p>
    </>
  );
}
