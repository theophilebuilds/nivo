"use client";

// Time control. Left of "today": real days (orders really in force; only outlines change on the map).
// Right of "today": the forecast; the cursor snaps to +7 / +14 / +21 days, the only horizons the forecast computes.
import { useRef } from "react";
import { IN_FORCE, dryColor } from "@/lib/dryness";
import { LEVEL_SHORT_FR, addDays, frShort, pct } from "@/lib/levels";

export const PAST = 14;
export const FUTURE = 21;
const N = PAST + FUTURE + 1; // 36 columns: offsets -14 .. +21
export const NOTCHES = [7, 14, 21];

export function snap(offset: number): number {
  if (offset <= 0) return Math.max(-PAST, Math.round(offset));
  if (offset <= 10) return 7;
  if (offset <= 17) return 14;
  return 21;
}
export function step(h: number, dir: 1 | -1): number {
  if (dir === 1) return h < 0 ? h + 1 : h === 0 ? 7 : Math.min(21, h + 7);
  return h > 7 ? h - 7 : h === 7 ? 0 : Math.max(-PAST, h - 1);
}

type Past = { offset: number; date: string; level: string };
type Horizon = { horizon_days: number; available: boolean; level?: string; probability?: number; p_ge?: any };

function dryOf(hz?: Horizon): number | null {
  const p = hz?.p_ge;
  if (!hz?.available || !p) return null;
  return ["vigilance", "alerte", "alerte_renforcee", "crise"].reduce((s, k) => s + (p[k] ?? 0), 0) / 4;
}

function pastCellStyle(level: string): React.CSSProperties {
  const w = IN_FORCE[level]?.weight ?? 0.75;
  return {
    borderWidth: Math.max(1, Math.round(w)),
    borderStyle: level === "aucune" ? "dotted" : level === "vigilance" ? "dashed" : "solid",
    borderColor: level === "aucune" ? "#d1d5db" : "#111827",
  };
}

export function Timeline({
  today,
  h,
  setH,
  past,
  horizons,
  zoneLabel,
}: {
  today: string;
  h: number;
  setH: (h: number) => void;
  past: Past[];
  horizons: Horizon[];
  zoneLabel: string;
}) {
  const track = useRef<HTMLDivElement>(null);
  const dragging = useRef(false);

  const fromX = (clientX: number) => {
    const r = track.current?.getBoundingClientRect();
    if (!r) return h;
    const col = Math.floor(((clientX - r.left) / r.width) * N);
    return snap(Math.min(N - 1, Math.max(0, col)) - PAST);
  };
  const center = (offset: number) => `${((offset + PAST + 0.5) / N) * 100}%`;
  const blocks = NOTCHES.map((n, i) => ({ n, from: i === 0 ? 1 : NOTCHES[i - 1] + 1, hz: horizons.find((x) => x.horizon_days === n) }));
  const ticks = [-14, -7, 0, 7, 14, 21];

  return (
    <div className="select-none space-y-1.5 px-4 pb-3 pt-2 md:px-6">
      <div className="flex justify-between text-[11px] text-muted-foreground">
        <span>◀ passé : arrêtés réellement en vigueur (la couleur reste la prévision du jour)</span>
        <span>futur : prévision Nivo à 7 / 14 / 21 jours ▶</span>
      </div>
      <div className="grid grid-cols-[4.5rem_1fr] items-center gap-x-2 gap-y-1">
        <span className="truncate text-xs font-medium" title={zoneLabel}>
          Ma zone
        </span>
        <div className="grid gap-[2px]" style={{ gridTemplateColumns: `repeat(${N}, minmax(0, 1fr))` }}>
          {past.map((d) => (
            <button
              key={d.offset}
              type="button"
              title={`${frShort(d.date)} : ${IN_FORCE[d.level]?.label || "aucune restriction"} en vigueur`}
              onClick={() => setH(d.offset)}
              className="h-5 rounded-[2px] bg-white"
              style={pastCellStyle(d.level)}
            />
          ))}
          {blocks.map((b) => (
            <button
              key={b.n}
              type="button"
              onClick={() => setH(b.n)}
              title={`Prévision à +${b.n} j`}
              className="flex h-5 items-center justify-center overflow-hidden rounded-[2px] border border-black/10"
              style={{ gridColumn: `span ${b.n - b.from + 1}`, background: dryColor(dryOf(b.hz)) }}
            >
              <span className="truncate rounded-sm bg-white/90 px-1 text-[10px] font-medium text-black">
                {b.hz?.available ? `${LEVEL_SHORT_FR[b.hz.level ?? ""] ?? b.hz.level} · ${pct(b.hz.probability)}` : "pas de prévision"}
              </span>
            </button>
          ))}
        </div>

        <span className="text-xs font-medium">Date</span>
        <div
          ref={track}
          role="slider"
          tabIndex={0}
          aria-label="Moment affiché"
          aria-valuemin={-PAST}
          aria-valuemax={FUTURE}
          aria-valuenow={h}
          aria-valuetext={h === 0 ? "aujourd'hui" : h < 0 ? `${h} jours` : `+${h} jours`}
          className="relative h-7 cursor-pointer touch-none outline-none focus-visible:ring-2 focus-visible:ring-primary/40"
          onPointerDown={(e) => {
            dragging.current = true;
            (e.target as HTMLElement).setPointerCapture?.(e.pointerId);
            setH(fromX(e.clientX));
          }}
          onPointerMove={(e) => dragging.current && setH(fromX(e.clientX))}
          onPointerUp={() => (dragging.current = false)}
          onKeyDown={(e) => {
            if (e.key === "ArrowRight") setH(step(h, 1));
            if (e.key === "ArrowLeft") setH(step(h, -1));
          }}
        >
          <div className="absolute top-1/2 h-0 border-t-2 border-foreground" style={{ left: center(-PAST), width: `calc(${center(0)} - ${center(-PAST)})` }} />
          <div className="absolute top-1/2 h-0 border-t-2 border-dashed border-foreground/60" style={{ left: center(0), right: `calc(100% - ${center(FUTURE)})` }} />
          {ticks.map((t) => (
            <div
              key={t}
              className={`absolute top-1/2 -translate-x-1/2 -translate-y-1/2 bg-foreground ${t === 0 ? "h-5 w-0.5" : "h-3 w-px"}`}
              style={{ left: center(t) }}
            />
          ))}
          <div
            className="absolute top-1/2 size-4 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-background bg-primary shadow transition-[left] duration-150"
            style={{ left: center(h) }}
          />
        </div>

        <span />
        <div className="relative h-4 text-[11px]">
          {ticks.map((t) => {
            const label = t === 0 ? `aujourd'hui · ${frShort(today)}` : `${t > 0 ? "+" : ""}${t} j · ${frShort(addDays(today, t))}`;
            const on = t === h;
            const edge = t === -14 ? "translate-x-0" : t === 21 ? "-translate-x-full" : "-translate-x-1/2";
            return (
              <span
                key={t}
                className={`absolute whitespace-nowrap ${edge} ${on || t === 0 ? "font-semibold text-foreground" : "text-muted-foreground"} ${on ? "text-primary" : ""}`}
                style={{ left: t === -14 ? `calc(${center(t)} - 0.5rem)` : t === 21 ? `calc(${center(t)} + 0.5rem)` : center(t) }}
              >
                {label}
              </span>
            );
          })}
        </div>
      </div>
    </div>
  );
}

// Phone: four chips instead of the slider, and a thin ribbon of the next 21 days.
export function TimelineChips({ h, setH, horizons }: { h: number; setH: (h: number) => void; horizons: Horizon[] }) {
  const chips = [
    { v: 0, l: "Aujourd'hui" },
    { v: 7, l: "+7 j" },
    { v: 14, l: "+14 j" },
    { v: 21, l: "+21 j" },
  ];
  return (
    <div className="space-y-2">
      <div className="grid grid-cols-4 gap-2">
        {chips.map((c) => (
          <button
            key={c.v}
            type="button"
            onClick={() => setH(c.v)}
            aria-pressed={h === c.v}
            className={`whitespace-nowrap rounded-full border px-1 py-1.5 text-[13px] ${h === c.v ? "border-primary bg-primary font-semibold text-primary-foreground" : "bg-background"}`}
          >
            {c.l}
          </button>
        ))}
      </div>
      <div className="grid grid-cols-21 gap-[2px]" style={{ gridTemplateColumns: "repeat(21, minmax(0, 1fr))" }}>
        {Array.from({ length: 21 }, (_, i) => i + 1).map((d) => {
          const n = d <= 7 ? 7 : d <= 14 ? 14 : 21;
          return (
            <span
              key={d}
              className="h-2.5 rounded-[1px] border border-black/10"
              style={{ background: dryColor(dryOf(horizons.find((x) => x.horizon_days === n))) }}
            />
          );
        })}
      </div>
    </div>
  );
}
