// Map encoding (decision 2026-12-02): fill = FORECAST only (dryness 0..1, redder = drier);
// the level IN FORCE today is never mixed into the fill: it is the zone outline and a label.

export const NO_FORECAST = "#e5e7eb";
export const DRY_STOPS = ["#fff5f0", "#fcbba1", "#fb6a4a", "#de2d26", "#a50f15"];

export function dryColor(d: number | null | undefined): string {
  if (d === null || d === undefined) return NO_FORECAST;
  const x = Math.max(0, Math.min(1, d)) * (DRY_STOPS.length - 1);
  return DRY_STOPS[Math.round(x)];
}

export const IN_FORCE: Record<string, { label: string; short: string; weight: number; dash?: string }> = {
  aucune: { label: "", short: "", weight: 0.75, dash: "2 3" },
  vigilance: { label: "Vigilance", short: "V", weight: 1.5, dash: "5 4" },
  alerte: { label: "Alerte", short: "A", weight: 2.5 },
  alerte_renforcee: { label: "Alerte renforcée", short: "AR", weight: 3.5 },
  crise: { label: "Crise", short: "C", weight: 5 },
};

// Fill at a forecast horizon h (7/14/21): the same formula as the API's `dryness` (api/main.py zone_props, which uses
// h = 21): mean of P(>= vigilance), P(>= alerte), P(>= alerte renforcée), P(>= crise) at that horizon, a missing
// level counting 0. Null when the zone has no forecast at that horizon. Forecast only, never the level in force.
export function drynessAt(props: any, h: number): number | null {
  if (h <= 0) return props?.dryness ?? null;
  const row = (props?.forecast?.horizons ?? []).find((x: any) => x.horizon_days === h);
  const p = row?.p_ge;
  if (!p || Object.values(p).every((v) => v === null || v === undefined)) return null;
  const keys = ["vigilance", "alerte", "alerte_renforcee", "crise"];
  return keys.reduce((s, k) => s + ((p[k] as number | null) ?? 0), 0) / 4;
}
