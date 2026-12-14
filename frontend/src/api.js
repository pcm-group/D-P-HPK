const B = "/api/v1";
let token = localStorage.getItem("hpk_token");
export const hasToken = () => !!token;
export function logout() { token = null; localStorage.removeItem("hpk_token"); clearCache(); }

// ---- Offline: GET-Antworten (und "Tag öffnen") werden lokal gemerkt und ohne Netz daraus beantwortet; Schreiben offline über die Queue (offline.js)
export class OfflineError extends Error { constructor() { super("Kein Netz. Das geht nur online."); } }
const CK = "hpk_c:", QK = "hpk_q";
const cacheable = (m, p) => m === "GET" || p.startsWith("/day-sheets/open");
export const clearCache = () => Object.keys(localStorage).filter(k => k.startsWith(CK)).forEach(k => localStorage.removeItem(k));

export async function api(path, { method = "GET", body } = {}) {
  let r;
  try {
    r = await fetch(B + path, {
      method, headers: { "content-type": "application/json", ...(token && { Authorization: "Bearer " + token }) },
      body: body && JSON.stringify(body),
    });
  } catch {
    const hit = cacheable(method, path) && localStorage.getItem(CK + path);
    if (hit) return JSON.parse(hit);
    throw new OfflineError();
  }
  if (r.status === 204) return null;
  const j = await r.json().catch(() => ({}));
  if (!r.ok) {
    if (r.status === 401 && path !== "/auth/login") { logout(); location.reload(); }
    const d = j.detail;
    throw new Error(typeof d === "string" ? d : Array.isArray(d) ? d.map(x => x.msg).join(", ") : "Fehler " + r.status);
  }
  if (cacheable(method, path)) try { localStorage.setItem(CK + path, JSON.stringify(j)); } catch { /* Speicher voll: egal */ }
  return j;
}

export async function login(tenant, email, password) {
  const { token: t } = await api("/auth/login", { method: "POST", body: { tenant, email, password } });
  token = t; localStorage.setItem("hpk_token", t); localStorage.setItem("hpk_tenant", tenant);
}

// Datei mit Bearer-Token holen und speichern (Exporte)
export async function download(path) {
  const r = await fetch(B + path, { headers: { Authorization: "Bearer " + token } });
  if (!r.ok) { const j = await r.json().catch(() => ({})); throw new Error(typeof j.detail === "string" ? j.detail : "Export fehlgeschlagen (" + r.status + ")"); }
  const name = /filename="(.+)"/.exec(r.headers.get("content-disposition") || "")?.[1] || "export";
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await r.blob()); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

// Datei roh hochladen (PDF/PNG/JPG), Dateiname als Query
export async function upload(path, file) {
  const r = await fetch(B + path + (path.includes("?") ? "&" : "?") + "name=" + encodeURIComponent(file.name), { method: "POST", headers: { Authorization: "Bearer " + token, "content-type": "application/octet-stream" }, body: file });
  if (!r.ok) { const j = await r.json().catch(() => ({})); throw new Error(typeof j.detail === "string" ? j.detail : "Upload fehlgeschlagen (" + r.status + ")"); }
  return r.json();
}
