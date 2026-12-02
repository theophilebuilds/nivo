// Shared French labels and small formatters. Levels come from the API; nothing here computes a forecast.
import { DRY_STOPS, NO_FORECAST } from "@/lib/dryness";

export const LEVELS = ["vigilance", "alerte", "alerte_renforcee", "crise"] as const;
export const LEVEL_RANK: Record<string, number> = { aucune: 0, vigilance: 1, alerte: 2, alerte_renforcee: 3, crise: 4 };

export const LEVEL_FR: Record<string, string> = {
  aucune: "aucune restriction",
  vigilance: "vigilance",
  alerte: "alerte",
  alerte_renforcee: "alerte renforcée",
  crise: "crise",
};
export const LEVEL_SHORT_FR: Record<string, string> = {
  aucune: "aucune",
  vigilance: "vigilance",
  alerte: "alerte",
  alerte_renforcee: "alerte renf.",
  crise: "crise",
};

const MONTHS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];

export function addDays(iso: string, n: number): string {
  const d = new Date(`${iso}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}
export function frShort(iso?: string | null): string {
  if (!iso) return "?";
  const [, m, d] = iso.split("-").map(Number);
  return `${d}${d === 1 ? "er" : ""} ${MONTHS[m - 1]}`;
}
export function frLong(iso?: string | null): string {
  if (!iso) return "?";
  return `${frShort(iso)} ${iso.slice(0, 4)}`;
}
export function frNum(iso?: string | null): string {
  return iso ? iso.split("-").reverse().join("/") : "?";
}
export function pct(p?: number | null): string {
  return p === null || p === undefined ? "n.d." : `${Math.round(p * 100)} %`;
}
export function cap(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

// Fill colour of one expected level (same steps as the map: DRY_STOPS indexed by level rank).
export function levelColor(level?: string | null): string {
  if (!level) return NO_FORECAST;
  return DRY_STOPS[LEVEL_RANK[level] ?? 0];
}
// Dark text on light fills, white on the two darkest steps.
export function levelInk(level?: string | null): string {
  return (LEVEL_RANK[level ?? ""] ?? 0) >= 3 ? "#ffffff" : "#111827";
}

// 80 % range of levels from P(>= level), the rule of src/assistant/situation.py level_range:
// from the level reached with P >= 0.9 to the level reached with P >= 0.1.
export function levelRange(pGe?: Record<string, number | null> | null): [string, string] | null {
  if (!pGe || LEVELS.every((l) => pGe[l] === null || pGe[l] === undefined)) return null;
  let lo = "aucune";
  let hi = "aucune";
  for (const l of LEVELS) {
    const p = pGe[l];
    if (p === null || p === undefined) continue;
    if (p >= 0.9) lo = l;
    if (p >= 0.1) hi = l;
  }
  return [lo, hi];
}
export function rangeText(r: [string, string] | null): string {
  if (!r) return "n.d.";
  return r[0] === r[1] ? LEVEL_FR[r[0]] : `${LEVEL_FR[r[0]]} → ${LEVEL_FR[r[1]]}`;
}

export const KIND_FR: Record<string, string> = {
  exploitation_irrigante: "Exploitation agricole irrigante",
  golf: "Golf",
  industrie: "Site industriel",
};

// A ready question for the assistant, per kind of business (prefilled, the user can edit it there).
export function readyQuestion(kind?: string | null, siteName?: string | null): string {
  if (kind === "golf") return "Puis-je arroser les greens samedi ?";
  if (kind === "industrie") return "Puis-je continuer à prélever en rivière pour le refroidissement samedi ?";
  return `Puis-je irriguer ${siteName ?? "ma parcelle"} samedi ?`;
}
