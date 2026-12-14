export const TYP = { weg: "Weg", arbeit: "Arbeitspunkt", heim: "Heimarbeit" };
export const hm = t => (t ? t.slice(0, 5) : "–");
export const fmtDay = s => new Date(s + "T12:00").toLocaleDateString("de-AT", { weekday: "long", day: "numeric", month: "long" });
