import { useEffect } from "react";

export function Sheet({ title, onClose, children }) {
  useEffect(() => { const k = e => e.key === "Escape" && onClose(); addEventListener("keydown", k); return () => removeEventListener("keydown", k); }, [onClose]);
  return (
    <div className="scrim" onClick={e => e.target === e.currentTarget && onClose()}>
      <div className="sheet" role="dialog" aria-modal="true" aria-label={title}>
        <div className="sheet-head"><h3>{title}</h3><button className="link" onClick={onClose}>Schließen</button></div>
        {children}
      </div>
    </div>
  );
}
