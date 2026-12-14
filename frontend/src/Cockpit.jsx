import { useEffect, useState } from "react";
import { api } from "./api.js";
import { dur } from "./Zeit.jsx";
import { Sheet } from "./Sheet.jsx";
import { ExportBtn } from "./Monat.jsx";
import Monat from "./Monat.jsx";
import Vertretung from "./Vertretung.jsx";
import { TeamMonths } from "./MonthView.jsx";

const AMPEL = { rot: "Handlungsbedarf", gelb: "Beobachten", gruen: "In Ordnung" };
const pad = n => String(n).padStart(2, "0");
const lastD = (y, m) => new Date(y, m, 0).getDate();

// Zeitraum-Presets innerhalb eines Kalenderjahres
function range(kind, y, i) {
  if (kind === "monat") return [`${y}-${pad(i)}-01`, `${y}-${pad(i)}-${pad(lastD(y, i))}`];
  if (kind === "quartal") { const m = (i - 1) * 3 + 1; return [`${y}-${pad(m)}-01`, `${y}-${pad(m + 2)}-${pad(lastD(y, m + 2))}`]; }
  return [`${y}-01-01`, `${y}-12-31`];
}

export default function Cockpit({ me }) {
  const manager = me.roles.some(r => ["leitung", "admin"].includes(r));
  const [sec, setSec] = useState("ueber");
  return (
    <>
      <div className="seg three" role="tablist" aria-label="Cockpit">
        <button role="tab" aria-selected={sec === "ueber"} onClick={() => setSec("ueber")}>Übersicht</button>
        <button role="tab" aria-selected={sec === "kalender"} onClick={() => setSec("kalender")}>Kalender</button>
        <button role="tab" aria-selected={sec === "vertretung"} onClick={() => setSec("vertretung")}>Vertretung</button>
        <button role="tab" aria-selected={sec === "bericht"} onClick={() => setSec("bericht")}>Berichte</button>
        {manager && <button role="tab" aria-selected={sec === "monat"} onClick={() => setSec("monat")}>Monat</button>}
      </div>
      {sec === "monat" ? <Monat me={me} /> : sec === "kalender" ? <TeamMonths /> : sec === "vertretung" ? <Vertretung /> : <Filtered sec={sec} manager={manager} />}
    </>
  );
}

function Filtered({ sec, manager }) {
  const now = new Date();
  const [kind, setKind] = useState("monat"); const [y, setY] = useState(now.getFullYear()); const [i, setI] = useState(now.getMonth() + 1);
  const [team, setTeam] = useState(""); const [teams, setTeams] = useState([]);
  const [data, setData] = useState(null); const [err, setErr] = useState(""); const [open, setOpen] = useState(null);
  const [frm, to] = range(kind, y, kind === "jahr" ? 1 : i);
  useEffect(() => { if (manager) api("/teams").then(setTeams); }, [manager]);
  useEffect(() => { setData(null); setErr(""); api(`/cockpit/overview?frm=${frm}&to=${to}${team ? "&team=" + team : ""}`).then(setData).catch(e => setErr(e.message)); }, [frm, to, team]);
  const max = kind === "monat" ? 12 : kind === "quartal" ? 4 : 1;
  const step = n => { let k = i + n, yy = y; if (kind === "jahr") { setY(y + n); return; } if (k < 1) { yy--; k = max; } if (k > max) { yy++; k = 1; } setY(yy); setI(k); };
  const pick = k => { setKind(k); setI(k === "quartal" ? Math.ceil((i > 4 && kind === "monat" ? i : now.getMonth() + 1) / 3) : k === "monat" ? now.getMonth() + 1 : 1); };
  const title = kind === "jahr" ? y : kind === "quartal" ? `${i}. Quartal ${y}` : new Date(y, i - 1, 15).toLocaleDateString("de-AT", { month: "long", year: "numeric" });
  const t = data?.total;
  return (
    <>
      <div className="seg three" role="radiogroup" aria-label="Zeitraum">
        {[["monat", "Monat"], ["quartal", "Quartal"], ["jahr", "Jahr"]].map(([k, v]) => <button key={k} role="radio" aria-checked={kind === k} onClick={() => pick(k)}>{v}</button>)}
      </div>
      <div className="daybar"><button aria-label="Zurück" onClick={() => step(-1)}>‹</button><strong className="month">{title}</strong><button aria-label="Weiter" onClick={() => step(1)}>›</button></div>
      {manager && <label>Team<select value={team} onChange={e => setTeam(e.target.value)}><option value="">Alle Teams</option>{teams.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>}
      {err && <p className="err" role="alert">{err}</p>}
      {!data && !err && <p className="muted">Lade …</p>}
      {data && sec === "ueber" && (
        <>
          <div className="stats">
            <div><span>Soll</span><b>{dur(t.soll_min)}</b></div>
            <div><span>Ist (freigegeben)</span><b>{dur(t.ist_min)}</b></div>
            <div className={t.abw_min < 0 ? "neg" : "pos"}><span>Abweichung</span><b>{dur(t.abw_min)}</b></div>
            <div><span>Wartet auf Freigabe</span><b>{t.wartet}</b><small>{t.fehlen} Tage ohne Blatt</small></div>
          </div>
          <p className="ampelsum"><i className="dot rot" />{t.ampel.rot} <i className="dot gelb" />{t.ampel.gelb} <i className="dot gruen" />{t.ampel.gruen}<span className="muted"> · rot ab {data.schwelle_pct} % Abweichung oder fehlenden Tagen</span></p>
          <ul className="entries">{[...data.rows].sort((a, b) => ["rot", "gelb", "gruen"].indexOf(a.ampel) - ["rot", "gelb", "gruen"].indexOf(b.ampel)).map(r => (
            <li key={r.user_id} className="entry"><button onClick={() => setOpen(r)}>
              <i className={"dot " + r.ampel} role="img" aria-label={AMPEL[r.ampel]} />
              <div><b>{r.name}</b>
                <span>Ist {dur(r.ist_min)} von {dur(r.soll_min)}{r.abw_pct != null && <> · <b className={r.abw_min < 0 ? "negt" : ""}>{r.abw_pct > 0 ? "+" : ""}{String(r.abw_pct).replace(".", ",")} %</b></>}</span>
                <small>{r.plan && <i>Plan/Woche: {dur(r.plan.arbeit_min)}{r.plan.soll_min ? ` von ${dur(r.plan.soll_min)}` : ""}</i>}{r.fehlen > 0 && <i className="warn">{r.fehlen} Tag(e) ohne Blatt</i>}{r.wartet > 0 && <i className="warn">{r.wartet} wartet auf Freigabe</i>}{r.abgelehnt > 0 && <i className="warn">{r.abgelehnt} abgelehnt</i>}{r.warnungen.map(w => <i key={w} className="warn">{w}</i>)}</small></div>
            </button></li>))}
            {data.rows.length === 0 && <li className="muted empty">Keine Therapeuten im gewählten Team.</li>}
          </ul>
        </>
      )}
      {data && sec === "bericht" && (
        <>
          <p className="muted">Excel-Berichte für {title}{team ? " und das gewählte Team" : ""}.</p>
          <div className="reports">{[["soll-ist", "Soll/Ist-Bericht"], ["salden", "Saldenliste mit Prognosen"], ["abwesenheiten", "Krankenstand & Abwesenheiten"], ["ausfaelle", "Ausfälle und Quote"], ["fahrleistung", "Fahrleistung"]].map(([k, v]) => (
            <ExportBtn key={k} path={`/cockpit/report.xlsx?typ=${k}&frm=${frm}&to=${to}${team ? "&team=" + team : ""}`} onError={setErr}>{v}</ExportBtn>))}</div>
        </>
      )}
      {open && <Detail r={open} onClose={() => setOpen(null)} />}
    </>
  );
}

function Detail({ r, onClose }) {
  const max = Math.max(1, ...r.weeks.map(w => Math.max(w.soll_min, w.ist_min)));
  return (
    <Sheet title={r.name} onClose={onClose}>
      <p><i className={"dot " + r.ampel} /> {AMPEL[r.ampel]}</p>
      <div className="stats">
        <div><span>Stand heute</span><b>{dur(r.stand_min)}</b></div>
        <div><span>Prognose 31.12.</span><b>{dur(r.prognose_ende_min)}</b></div>
        <div><span>Prognose Ferienbeginn</span><b>{r.prognose_ferien_min != null ? dur(r.prognose_ferien_min) : "–"}</b><small>{r.ferienbeginn ? new Date(r.ferienbeginn + "T12:00").toLocaleDateString("de-AT") : "keine Ferien hinterlegt"}</small></div>
        <div><span>Kilometer</span><b>{r.km} km</b><small>{r.km_geld.toLocaleString("de-AT", { style: "currency", currency: "EUR" })}</small></div>
        <div><span>Ausfälle</span><b>{r.ausfaelle} von {r.termine}</b><small>{r.ausfall_pct != null ? String(r.ausfall_pct).replace(".", ",") + " % Quote" : "keine Termine"}</small></div>
        {r.plan ? <div><span>Plan (Standardwoche)</span><b>{dur(r.plan.arbeit_min)}</b><small>{r.plan.termine} Termine · Fahrt {dur(r.plan.fahrt_min)} · {r.plan.km} km{r.plan.soll_min ? ` · Soll ${dur(r.plan.soll_min)}` : ""}</small></div>
          : <div><span>Plan (Standardwoche)</span><b>–</b><small>kein freigegebener Plan</small></div>}
      </div>
      <h3>Soll und Ist pro Woche</h3>
      <div className="weeks" role="img" aria-label="Soll und Ist je Kalenderwoche">{r.weeks.map(w => (
        <div key={w.kw} className="wk"><div className="bars"><i className="s" style={{ height: w.soll_min / max * 100 + "%" }} title={`Soll ${dur(w.soll_min)}`} /><i className="a" style={{ height: w.ist_min / max * 100 + "%" }} title={`Ist ${dur(w.ist_min)}`} /></div><span>KW{w.kw}</span></div>))}
        {r.weeks.length === 0 && <p className="muted">Keine Daten im Zeitraum.</p>}
      </div>
      <p className="muted"><i className="lg s" /> Soll <i className="lg a" /> Ist</p>
      <p>Krank {r.tage.krank} · Urlaub {r.tage.urlaub} · Fortbildung {r.tage.fortbildung} · Zeitausgleich {r.tage.zeitausgleich} · Feiertage {r.tage.feiertag} Tage</p>
    </Sheet>
  );
}
