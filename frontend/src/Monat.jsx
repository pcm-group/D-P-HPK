import { useEffect, useState } from "react";
import { api, download } from "./api.js";

const ym = d => d.toLocaleDateString("sv-SE").slice(0, 7);

export function ExportBtn({ path, children, onError }) {
  const [busy, setBusy] = useState(false);
  return <button className="secondary" disabled={busy} onClick={async () => { setBusy(true); try { await download(path); onError?.(""); } catch (e) { onError?.(e.message); } setBusy(false); }}>{busy ? "Erstelle …" : children}</button>;
}

// Monatsabschluss und Lohn-Export (Leitung, Admin, Lohnverrechnung)
export default function Monat({ me }) {
  const canClose = me.roles.some(r => ["leitung", "admin"].includes(r));
  const [month, setMonth] = useState(ym(new Date(Date.now() - 15 * 864e5))); // Vormonat ist der übliche Abschlussmonat
  const [st, setSt] = useState(null); const [err, setErr] = useState(""); const [grund, setGrund] = useState(null);
  const [y, m] = month.split("-").map(Number);
  const load = () => api(`/months/${y}/${m}`).then(setSt).catch(e => setErr(e.message));
  useEffect(() => { setSt(null); setErr(""); load(); }, [month]);
  const shift = n => setMonth(ym(new Date(y, m - 1 + n, 15)));
  const act = fn => async () => { setErr(""); try { await fn(); await load(); } catch (e) { setErr(e.message); } };
  const title = new Date(month + "-15").toLocaleDateString("de-AT", { month: "long", year: "numeric" });
  return (
    <>
      <div className="daybar"><button aria-label="Vormonat" onClick={() => shift(-1)}>‹</button><strong className="month">{title}</strong><button aria-label="Folgemonat" onClick={() => shift(1)}>›</button></div>
      {err && <p className="err" role="alert">{err}</p>}
      {!st ? <p className="muted">Lade …</p> : (
        <>
          <h2>Status <span className={"chip " + (st.geschlossen ? "freigegeben" : "eingereicht")}>{st.geschlossen ? "Abgeschlossen" : "Offen"}</span></h2>
          <p>{st.blaetter} Tagesblätter, davon {st.nicht_freigegeben} nicht freigegeben{st.betroffen.length > 0 && <> (<b>{st.betroffen.join(", ")}</b>)</>}.</p>
          {!st.geschlossen && canClose && (
            <>
              <p className="muted">Beim Abschluss wird der Monat gesperrt: keine Änderungen an Tagesblättern und Abwesenheiten mehr. Danach ist der Lohn-Export möglich.</p>
              <div className="actions"><button className="primary" disabled={st.nicht_freigegeben > 0} onClick={act(() => api(`/months/${y}/${m}/close`, { method: "POST" }))}>Monat abschließen</button></div>
            </>
          )}
          {st.geschlossen && (
            <>
              <h2>Lohnverrechnung</h2>
              <div className="actions"><ExportBtn path={`/exports/payroll.xlsx?jahr=${y}&monat=${m}`} onError={setErr}>Excel</ExportBtn><ExportBtn path={`/exports/payroll.csv?jahr=${y}&monat=${m}`} onError={setErr}>CSV</ExportBtn></div>
              {canClose && (grund === null
                ? <div className="actions"><button className="link" onClick={() => setGrund("")}>Monat wieder öffnen …</button></div>
                : <><label>Begründung (wird protokolliert)<textarea rows="2" value={grund} onChange={e => setGrund(e.target.value)} /></label>
                    <div className="actions"><button className="danger" disabled={!grund.trim()} onClick={act(async () => { await api(`/months/${y}/${m}/open`, { method: "POST", body: { grund } }); setGrund(null); })}>Wieder öffnen</button><button className="secondary" onClick={() => setGrund(null)}>Abbrechen</button></div></>)}
            </>
          )}
        </>
      )}
    </>
  );
}
