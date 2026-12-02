"use client";

// Right column, bottom: "Today's rules" for the business's main water use (irrigation for the farm, golf watering for
// the golf), one line per water type it draws from (boreholes = groundwater zone, river pumping = surface-water zone),
// from /allocation (code, no model). Today: the level in force (VigiEau order). A selected future day: what the
// framework order says at the most likely forecast level (a forecast, not an order). The order's own words are shown
// in French with their article; a time slot written in them is pulled out ("11:00–18:00").
import { CircleCheck, CircleX, CircleAlert } from "lucide-react";
import { LEVEL_EN, articlesLine, cap, pct, shortDate, shortDoc, timeSlot } from "@/lib/home";

const STATUS: Record<string, { label: string; color: string; Icon: any }> = {
  aucune_restriction: { label: "Allowed", color: "var(--h-ok)", Icon: CircleCheck },
  autorise: { label: "Allowed", color: "var(--h-ok)", Icon: CircleCheck },
  sensibilisation: { label: "Allowed · be sparing", color: "var(--h-ok)", Icon: CircleCheck },
  restreint: { label: "Restricted", color: "var(--h-warn)", Icon: CircleAlert },
  interdit: { label: "Not allowed", color: "var(--h-no)", Icon: CircleX },
  selon_usage: { label: "Depends on the use", color: "var(--h-warn)", Icon: CircleAlert },
};

const USE_EN: Record<string, string> = {
  irrigation_agricole: "Irrigation",
  golfs_terrains_sport: "Watering the golf course",
  industrie: "Industrial withdrawal",
};
const SRC_EN: Record<string, string> = { SOU: "from your boreholes", SUP: "by river pumping" };

export function RulesPanel({
  allocation,
  lines,
  use,
  day,
  horizon,
  loading,
}: {
  allocation: any;
  lines: { zone: string; type: "SUP" | "SOU"; level: string }[]; // the site types to show, with the level in force today
  use: string;
  day: string; // the selected day
  horizon: 0 | 7 | 14 | 21;
  loading: boolean;
}) {
  const side = horizon === 0 ? "today" : "forecast";
  const rows = lines.map((l) => {
    const z = (allocation?.zones ?? []).find((x: any) => x.zone_code === l.zone && x.zone_type === l.type);
    const u = z?.uses?.find((x: any) => x.use === use);
    return { ...l, z, block: u?.[side] };
  });
  const z0 = rows[0]?.z;
  const sub =
    horizon === 0
      ? `${USE_EN[use] ?? use} · in force today (VigiEau orders)`
      : z0?.forecast?.has_forecast
        ? `${USE_EN[use] ?? use} · if the most likely level by ${shortDate(z0.forecast.date)} applies (${LEVEL_EN[z0.forecast.level]}, ${pct(z0.forecast.probability)}) · forecast, not an order`
        : `${USE_EN[use] ?? use} · no forecast for this day`;
  const ref = rows.map((r) => r.block?.articles).find((a) => a?.length);
  const order = rows.map((r) => r.z?.in_force_today?.order).find(Boolean);

  return (
    <section className={loading ? "opacity-60" : ""}>
      <h2 className="text-[20px] font-medium leading-[26px] tracking-[-0.01em] text-[var(--h-text)]">
        {horizon === 0 ? "Today’s rules" : `Rules on ${shortDate(day)}`}
      </h2>
      <p className="mt-[3px] text-[11.5px] leading-[15px] text-[var(--h-muted)]">{sub}</p>
      <ul className="mt-[12px] space-y-[10px]">
        {rows.map((r) => {
          const b = r.block;
          if (!allocation) return null;
          if (!b || b.measure === null || b.measure === undefined) {
            return (
              <li key={r.type} className="text-[12.5px] text-[var(--h-muted)]">
                {cap(SRC_EN[r.type] ?? r.type)}: no rule found in the framework order for this use and level.
              </li>
            );
          }
          const st = STATUS[b.measure] ?? STATUS.selon_usage;
          const slot = timeSlot(b.measure_text);
          return (
            <li key={r.type}>
              <p className="flex items-center gap-[8px] text-[12.5px] font-medium leading-[16px]" style={{ color: st.color }}>
                <st.Icon className="h-[14px] w-[14px]" strokeWidth={1.75} />
                {st.label}
              </p>
              <p className="mt-[5px] pl-[23px] text-[14.5px] leading-[19px] text-[var(--h-text)]">
                {USE_EN[use] ?? use} {SRC_EN[r.type]}
                {slot ? <span className="block text-[13.5px] text-[var(--h-text-2)]">{slot}</span> : null}
              </p>
              <p title={b.measure_text ?? undefined} className="mt-[3px] line-clamp-2 pl-[23px] text-[11px] leading-[14px] text-[var(--h-muted)]">
                {b.measure === "aucune_restriction"
                  ? horizon === 0
                    ? "No restriction order in force today."
                    : "No restriction at this level."
                  : `${articlesLine(b.articles, 2).replace(/^framework order [^,]*, /, "")} · ${b.measure_text ? `« ${b.measure_text} »` : b.summary}`}
              </p>
            </li>
          );
        })}
      </ul>
      <p className="mt-[12px] text-[10px] leading-[13px] text-[var(--h-muted)]">
        {cap(
          (horizon === 0 && order ? `restriction order ${order.numero} of ${shortDate(order.date_debut)} · ` : "") +
            (ref ? `framework order ${shortDoc(ref[0]?.doc_numero)} (rule text in French)` : "no article: no restriction applies."),
        )}
      </p>
    </section>
  );
}
