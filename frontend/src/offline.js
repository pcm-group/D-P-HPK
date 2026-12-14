// Offline-Queue: Änderungen am Tagesblatt werden lokal vorgemerkt, im Blatt sofort angezeigt (overlay) und bei Netz der Reihe nach gesendet.
// Eintrags-IDs vergibt der Client (uuid), deshalb können Bearbeiten/Unterschrift schon auf einen noch nicht übertragenen Eintrag zeigen.
import { api, OfflineError } from "./api.js";

const QK = "hpk_q";
export const queue = () => JSON.parse(localStorage.getItem(QK) || "[]");
export const setQueue = q => localStorage.setItem(QK, JSON.stringify(q));

const OPS = {
  create: it => api(`/day-sheets/${it.sheet}/entries`, { method: "POST", body: { ...it.body, id: it.id } }),
  patch: it => api(`/entries/${it.id}`, { method: "PATCH", body: it.body }),
  delete: it => api(`/entries/${it.id}`, { method: "DELETE" }),
  doku: it => api(`/entries/${it.id}/doku`, { method: "PUT", body: { text: it.text } }),
  sign: it => api(`/entries/${it.id}/signature`, { method: "POST", body: it.body }),
};
// Fehlertext, der bedeutet "ist schon angekommen" (Antwort ging bei früherem Versuch verloren)
const SCHON = { delete: /Fehler 404/, sign: /bereits unterschrieben/ };

// item: {op, sheet, id?, body?, text?}. Änderungen an einem noch nicht gesendeten Eintrag werden in dessen "create" eingearbeitet.
export function enqueue(item) {
  let q = queue();
  const c = q.find(x => x.op === "create" && x.id === item.id && !x.fehler);
  if (c && item.op === "patch") c.body = { ...c.body, ...item.body, ...(item.body.trip && { trip: { ...c.body.trip, ...item.body.trip } }) };
  else if (c && item.op === "doku") c.body.doku = item.text || null;
  else if (c && item.op === "delete") q = q.filter(x => x.id !== item.id);
  else {
    if (item.op === "delete") q = q.filter(x => x.id !== item.id || x.fehler);
    q.push({ qid: crypto.randomUUID(), ...item });
  }
  setQueue(q);
}

// Sendet der Reihe nach. Netzfehler: Rest bleibt. Anderer Fehler: Eintrag wird markiert (und alles, was von ihm abhängt), Rest läuft weiter.
let laeuft = null;  // nie zwei Läufe gleichzeitig (sonst doppelte Anfragen und falsche Fehlermarken)
export const flush = () => (laeuft ||= sendQueue().finally(() => { laeuft = null; }));

async function sendQueue() {
  let q = queue(), sent = 0; const kaputt = new Set(q.filter(x => x.fehler).map(x => x.id));
  for (const it of q) {
    if (it.fehler) continue;
    if (it.id && kaputt.has(it.id)) { it.fehler = "hängt von einem nicht übertragenen Eintrag ab"; continue; }
    try { await OPS[it.op](it); sent++; it.fertig = true; }
    catch (e) {
      if (e instanceof OfflineError) break;
      if (SCHON[it.op]?.test(e.message)) it.fertig = true;
      else { it.fehler = e.message; if (it.id) kaputt.add(it.id); }
    }
  }
  setQueue(q.filter(x => !x.fertig));
  return sent;
}

const t5 = t => (t && t.length === 5 ? t + ":00" : t);

// Blatt so zeigen, wie es nach dem Senden aussehen wird
export function overlay(sheet, q) {
  const mine = q.filter(x => x.sheet === sheet.id && !x.fehler);
  if (!mine.length) return sheet;
  let entries = sheet.entries.map(e => ({ ...e }));
  for (const it of mine) {
    const e = entries.find(x => x.id === it.id);
    if (it.op === "create") { if (!e) entries.push({ id: it.id, typ: it.body.typ, von: t5(it.body.von), bis: t5(it.body.bis), location_id: it.body.location_id || null, name: it.body.name || null, client_id: it.body.client_id || null,
      doku: it.body.doku || null, aktiv: true, version: 1, signed: false, trip: it.body.trip ? { ...it.body.trip } : null, pending: true }); }
    else if (!e) continue;
    else if (it.op === "delete") entries = entries.filter(x => x !== e);
    else if (it.op === "doku") { e.doku = it.text || null; e.pending = true; }
    else if (it.op === "sign") { e.signed = true; e.signer_name = it.body.signer_name; e.pending = true; }
    else if (it.op === "patch") { const { trip, kommentar, ...rest } = it.body; Object.assign(e, { ...rest, von: t5(rest.von ?? e.von), bis: t5(rest.bis ?? e.bis) }); if (trip) e.trip = { ...e.trip, ...trip }; e.pending = true; }
  }
  entries.sort((a, b) => (a.von || "").localeCompare(b.von || ""));
  return { ...sheet, entries, calc: null };  // Summen gibt es erst vom Server
}
