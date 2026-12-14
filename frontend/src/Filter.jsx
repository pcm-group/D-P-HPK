// Suchfeld + Auswahlfilter für Listen (Filtern passiert im Browser, die Listen sind klein)
export const has = (text, q) => String(text ?? "").toLowerCase().includes(q.trim().toLowerCase());

export function FilterBar({ q, setQ, children, shown, total }) {
  return (
    <div className="filter">
      <input type="search" value={q} onChange={e => setQ(e.target.value)} placeholder="Suchen …" aria-label="Suchen" autoComplete="off" />
      {children && <div className="row">{children}</div>}
      {shown != null && shown !== total && <p className="muted">{shown} von {total}</p>}
    </div>
  );
}
