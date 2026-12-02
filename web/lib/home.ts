// Helpers of the home screen (English UI). Levels, dates and short English summaries of /feed items, built from the
// structured fields the API returns (levels, dates, order numbers, probabilities): nothing here computes a forecast
// or a rule.

export const LEVEL_EN: Record<string, string> = {
  aucune: "no restriction",
  vigilance: "vigilance",
  alerte: "alert",
  alerte_renforcee: "reinforced alert",
  crise: "crisis",
};
export const LEVEL_RANK: Record<string, number> = { aucune: 0, vigilance: 1, alerte: 2, alerte_renforcee: 3, crise: 4 };
export const LEVEL_SHORT: Record<string, string> = { aucune: "", vigilance: "V", alerte: "A", alerte_renforcee: "AR", crise: "C" };

// Wet -> dry scale of the home (measured on the mockup): one colour per level.
export const LEVEL_COLOR: Record<string, string> = {
  aucune: "#8ebb9e",
  vigilance: "#b5c28d",
  alerte: "#e1b17a",
  alerte_renforcee: "#df7e76",
  crise: "#c95f63",
};
export const NO_FORECAST_COLOR = "#3a3f47";
export function levelColor(level?: string | null): string {
  return level ? LEVEL_COLOR[level] ?? NO_FORECAST_COLOR : NO_FORECAST_COLOR;
}
export function worst(levels: (string | null | undefined)[]): string {
  return levels.reduce<string>((a, b) => ((LEVEL_RANK[b ?? ""] ?? -1) > (LEVEL_RANK[a] ?? -1) ? (b as string) : a), "aucune");
}

export function cap(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}
export function pct(p?: number | null): string {
  return p === null || p === undefined ? "n/a" : `${Math.round(p * 100)} %`;
}

const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const DAYS_LONG = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MONTHS_LONG = [
  "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December",
];

function d(iso: string): Date {
  return new Date(`${iso}T12:00:00Z`);
}
export function addDays(iso: string, n: number): string {
  const x = d(iso);
  x.setUTCDate(x.getUTCDate() + n);
  return x.toISOString().slice(0, 10);
}
export function diffDays(a: string, b: string): number {
  return Math.round((d(b).getTime() - d(a).getTime()) / 86400000);
}
export const weekday = (iso: string) => DAYS[d(iso).getUTCDay()];
export const dayNum = (iso: string) => d(iso).getUTCDate();
export const monthYear = (iso: string) => `${MONTHS_LONG[d(iso).getUTCMonth()]} ${d(iso).getUTCFullYear()}`;
export const longDate = (iso: string) =>
  `${DAYS_LONG[d(iso).getUTCDay()]}, ${MONTHS_LONG[d(iso).getUTCMonth()]} ${d(iso).getUTCDate()}, ${d(iso).getUTCFullYear()}`;
export const shortDate = (iso?: string | null) => (iso ? `${d(iso).getUTCDate()} ${MONTHS[d(iso).getUTCMonth()]}` : "?");
export const numDate = (iso?: string | null) => (iso ? iso.split("-").reverse().join("/") : "?");

// Forecast horizon used for a day `k` days after today: 1-7 -> h7, 8-14 -> h14, 15-21 -> h21, else none.
export function horizonFor(k: number): 0 | 7 | 14 | 21 | null {
  if (k <= 0) return 0;
  if (k <= 7) return 7;
  if (k <= 14) return 14;
  if (k <= 21) return 21;
  return null;
}

export const SOURCE_EN: Record<string, string> = { nappe: "borehole", riviere: "river pumping" };
export const TYPE_EN: Record<string, string> = { SOU: "groundwater", SUP: "surface water" };

// Who an item is about, by water source: "your boreholes", "your river pumping".
export function whoEn(sites: { water_source?: string | null }[] | undefined): string {
  const src = (sites ?? []).map((s) => s.water_source);
  const n = src.filter((s) => s === "nappe").length;
  const r = src.filter((s) => s === "riviere").length;
  const parts = [];
  if (n) parts.push(`your borehole${n > 1 ? "s" : ""}`);
  if (r) parts.push("your river pumping");
  return parts.join(" and ") || "your site";
}

// One /feed item in plain English (title of an alert). In force: the new level and the order that sets it.
// Forecast: the most likely level within 21 days and its probability, said to be a forecast.
export function feedItemEn(it: any): { title: string; detail: string; tag: "IN FORCE" | "FORECAST" } {
  if (it?.kind === "forecast_change") {
    const f = it.forecast ?? {};
    return {
      tag: "FORECAST",
      title: `${cap(LEVEL_EN[f.level] ?? f.level)} most likely within ${f.horizon_days ?? 21} days (${pct(f.probability)})`,
      detail:
        `Nivo forecast issued ${shortDate(f.issued_on)}, was ${LEVEL_EN[f.previous_level] ?? f.previous_level}; ` +
        `P(at least alert) ${pct(f.p_ge_alerte)}. Not an order. Measurements of ${shortDate(it.data_date)}.`,
    };
  }
  const inf = it?.in_force ?? {};
  const o = it?.order ?? {};
  const who = whoEn(it?.sites);
  const title =
    inf.level === "aucune"
      ? `Restrictions lifted on ${who}`
      : `${cap(LEVEL_EN[inf.level] ?? inf.level)} in force on ${who} from ${shortDate(it?.date)}`;
  return {
    tag: "IN FORCE",
    title,
    detail:
      `${inf.direction === "down" ? "Down" : "Up"} from ${LEVEL_EN[inf.previous_level] ?? inf.previous_level}. ` +
      `Order ${o.numero ?? "?"}${o.ended ? ` (ended ${numDate(o.date_fin)})` : ` of ${numDate(o.date_debut)}`}; ` +
      `article not provided by VigiEau (read the order's PDF).`,
  };
}

// Time slot written in an order's text ("Interdit entre 11h et 18h" -> "11:00–18:00"), or null.
export function timeSlot(text?: string | null): string | null {
  if (!text) return null;
  const m = text.match(/(\d{1,2})\s*h\s*(\d{2})?\s*(?:et|à|-|–)\s*(\d{1,2})\s*h\s*(\d{2})?/i);
  if (!m) return null;
  const hh = (h: string, mm?: string) => `${h.padStart(2, "0")}:${mm ?? "00"}`;
  return `${hh(m[1], m[2])}–${hh(m[3], m[4])}`;
}

// "Bassin_CLAIN_DDT86-16-79_ACI n°156_2022" -> "ACI n°156/2022"; articles -> "Art. 4.2 p. 8 · Ann. 2 p. 23".
export function shortDoc(numero?: string | null): string {
  if (!numero) return "?";
  const m = numero.match(/(ACI|AP|ARR)[^n]*n°\s*(\d+)[_ /-](\d{4})/i);
  return m ? `${m[1].toUpperCase()} n°${m[2]}/${m[3]}` : numero;
}
export function shortArticle(a: string): string {
  const t = a.trim();
  if (/^annexe/i.test(t)) {
    const m = t.match(/^annexe\s*(\d+)/i);
    return m ? `Ann. ${m[1]}` : "Ann.";
  }
  return `Art. ${t.split(" ")[0]}`;
}
export function articlesLine(arts: { doc_numero?: string; article: string; page?: number }[] | undefined, max = 3): string {
  if (!arts?.length) return "";
  const doc = shortDoc(arts[0].doc_numero);
  const seen = new Set<string>();
  const bits: string[] = [];
  for (const a of arts) {
    const s = `${shortArticle(a.article)}${a.page ? ` p. ${a.page}` : ""}`;
    if (!seen.has(s)) {
      seen.add(s);
      bits.push(s);
    }
  }
  return `framework order ${doc}, ${bits.slice(0, max).join(", ")}`;
}
