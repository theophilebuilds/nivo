// Reference station curve: measured values up to today, the forecast band (our quantiles, 7/14/21 days) and the
// framework-order thresholds that apply on the chosen date, as dashed lines. Plain SVG, no chart library.
import { LEVEL_FR, addDays, frNum, frShort } from "@/lib/levels";

const W = 340;
const H = 170;
const PAD = { l: 44, r: 74, t: 10, b: 22 };
const DAYS_BACK = 60;

const dayIndex = (today: string, iso: string) =>
  Math.round((Date.parse(`${iso}T12:00:00Z`) - Date.parse(`${today}T12:00:00Z`)) / 86400000);

function fmt(v: number, unit: string) {
  const a = Math.abs(v);
  const s = a >= 100 ? v.toFixed(0) : a >= 10 ? v.toFixed(1) : v.toFixed(2);
  return `${s.replace(".", ",")} ${unit}`;
}

export function StationChart({ st, today, at }: { st: any; today: string; at: string }) {
  const hist = (st.history ?? []).filter((x: any) => x.value !== null && dayIndex(today, x.date) >= -DAYS_BACK);
  const fc = (st.forecast ?? []).filter((x: any) => x.value?.q50 !== null && x.value?.q50 !== undefined);
  const thr = (st.thresholds ?? []).filter(
    (t: any) => t.value !== null && t.period_start <= at && at <= t.period_end,
  );
  const later = (st.thresholds ?? []).filter((t: any) => t.value !== null && t.period_start > at);
  const vals = [
    ...hist.map((x: any) => x.value),
    ...fc.flatMap((x: any) => [x.value.q05, x.value.q95]),
    ...thr.map((t: any) => t.value),
  ].filter((v: any) => typeof v === "number");
  if (!hist.length && !fc.length) {
    return <p className="text-xs text-muted-foreground">Pas de mesure pour cette station à cette date.</p>;
  }
  let lo = Math.min(...vals);
  let hi = Math.max(...vals);
  const pad = (hi - lo || Math.abs(hi) * 0.1 || 1) * 0.08;
  lo -= pad;
  hi += pad;
  const x = (d: number) => PAD.l + ((d + DAYS_BACK) / (DAYS_BACK + 21)) * (W - PAD.l - PAD.r);
  const y = (v: number) => PAD.t + (1 - (v - lo) / (hi - lo)) * (H - PAD.t - PAD.b);

  const line = hist.map((p: any, i: number) => `${i ? "L" : "M"}${x(dayIndex(today, p.date)).toFixed(1)},${y(p.value).toFixed(1)}`).join(" ");
  const v0 = st.value_today ?? hist[hist.length - 1]?.value;
  const band = (a: string, b: string) =>
    v0 === null || v0 === undefined || !fc.length
      ? ""
      : [
          `M${x(0)},${y(v0)}`,
          ...fc.map((f: any) => `L${x(f.horizon_days)},${y(f.value[a])}`),
          ...[...fc].reverse().map((f: any) => `L${x(f.horizon_days)},${y(f.value[b])}`),
          "Z",
        ].join(" ");
  const median =
    v0 === null || v0 === undefined ? "" : [`M${x(0)},${y(v0)}`, ...fc.map((f: any) => `L${x(f.horizon_days)},${y(f.value.q50)}`)].join(" ");
  const unit = st.unit === "m3/s" ? "m³/s" : st.unit;

  // spread overlapping threshold labels
  const labels = thr
    .map((t: any) => ({ t, yy: y(t.value) }))
    .sort((a: any, b: any) => a.yy - b.yy);
  for (let i = 1; i < labels.length; i++) labels[i].yy = Math.max(labels[i].yy, labels[i - 1].yy + 11);

  return (
    <div className="space-y-1">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label={`Courbe de la station ${st.name}`}>
        <rect x={PAD.l} y={PAD.t} width={W - PAD.l - PAD.r} height={H - PAD.t - PAD.b} fill="#fff" stroke="#e5e7eb" />
        {band("q05", "q95") && <path d={band("q05", "q95")} fill="#e5e7eb" />}
        {band("q25", "q75") && <path d={band("q25", "q75")} fill="#cbd5e1" />}
        {thr.map((t: any, i: number) => (
          <line key={i} x1={PAD.l} x2={W - PAD.r} y1={y(t.value)} y2={y(t.value)} stroke="#111827" strokeWidth={1} strokeDasharray="4 3" />
        ))}
        {labels.map(({ t, yy }: any, i: number) => (
          <text key={i} x={W - PAD.r + 4} y={yy + 3} fontSize={9} fill="#111827">
            {LEVEL_FR[t.level] ?? t.level}
          </text>
        ))}
        <path d={line} fill="none" stroke="#111827" strokeWidth={1.6} />
        {median && <path d={median} fill="none" stroke="#475569" strokeWidth={1.2} strokeDasharray="3 2" />}
        <line x1={x(0)} x2={x(0)} y1={PAD.t} y2={H - PAD.b} stroke="#111827" strokeWidth={1} />
        <text x={x(0) + 3} y={PAD.t + 9} fontSize={9} fill="#111827">aujourd&apos;hui</text>
        <text x={PAD.l - 3} y={PAD.t + 8} fontSize={8.5} textAnchor="end" fill="#6b7280">{fmt(hi, "")}</text>
        <text x={PAD.l - 3} y={H - PAD.b} fontSize={8.5} textAnchor="end" fill="#6b7280">{fmt(lo, "")}</text>
        <text x={PAD.l} y={H - 6} fontSize={8.5} fill="#6b7280">{frShort(addDays(today, -DAYS_BACK))}</text>
        <text x={W - PAD.r} y={H - 6} fontSize={8.5} textAnchor="end" fill="#6b7280">+21 j</text>
      </svg>
      <p className="text-[11px] leading-snug text-muted-foreground">
        Unité : {unit}
        {st.kind === "piezo" && st.unit === "m" ? " (profondeur de la nappe, négative : plus bas = plus sec)" : " (plus bas = plus sec)"}.
        Trait plein = mesuré (Hub&apos;Eau, dernière mesure le {frNum(st.data_date)}) · gris = fourchette prévue (90 % clair,
        50 % foncé) · pointillés = seuils de l&apos;arrêté-cadre applicables le {frNum(at)}
        {thr[0] ? ` (${thr[0].cadre_numero}, ${thr[0].article}, p. ${thr[0].page})` : ""}.
        {!thr.length && " Aucun seuil applicable à cette date."}
        {!thr.length && later[0] ? ` Prochains seuils à partir du ${frNum(later[0].period_start)}.` : ""}
      </p>
    </div>
  );
}
