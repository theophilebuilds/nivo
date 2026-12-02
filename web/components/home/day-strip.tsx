"use client";

// The day strip: the forecast seen from TODAY for each coming day (it is not a calendar of past data). Card 0 = today
// (bar = level in force today); days 1-7 use the 7-day forecast, 8-14 the 14-day one, 15-21 the 21-day one (bar = the
// most likely level of that horizon); beyond 21 days there is no forecast (greyed). Clicking a card only SELECTS the day
// to view; the ‹ › buttons and "Next alert" move the demo's "today" (AdvanceControl in the parent).
import { ChevronLeft, ChevronRight, ChevronsRight, LoaderCircle } from "lucide-react";
import { LEVEL_EN, addDays, cap, dayNum, levelColor, longDate, monthYear, pct, weekday } from "@/lib/home";

export type DayInfo = { level: string | null; probability?: number | null; horizon: 0 | 7 | 14 | 21 | null };

export function DayStrip({
  today,
  days,
  selected,
  onSelect,
  mode,
  setMode,
  onBack,
  onForward,
  onNextAlert,
  busy,
}: {
  today: string;
  days: DayInfo[]; // index k = today + k
  selected: number;
  onSelect: (k: number) => void;
  mode: "2w" | "month";
  setMode: (m: "2w" | "month") => void;
  onBack: () => void;
  onForward: () => void;
  onNextAlert: () => void;
  busy: "back" | "forward" | "next" | null;
}) {
  const n = mode === "2w" ? 14 : 30;
  const selDay = addDays(today, selected);
  const compact = mode === "month";
  const sq =
    "flex h-[44px] w-[44px] shrink-0 items-center justify-center rounded-[7px] border border-[var(--h-line)] bg-[var(--h-card-2)] text-[var(--h-text)] hover:border-[#3a414c] disabled:opacity-50";
  const d = days[selected];
  const what =
    selected === 0
      ? "today · level in force"
      : d?.horizon
        ? `forecast seen from today · ${d.horizon}-day horizon${d.level ? ` · ${LEVEL_EN[d.level]} most likely (${pct(d.probability)})` : " · no forecast"}`
        : "no forecast beyond 21 days";

  return (
    <div className="relative">
      <div className="flex h-[20px] items-center justify-between pr-[69px] text-[13px] leading-[20px]">
        <span className="text-[var(--h-text)]">{monthYear(selDay)}</span>
        <div className="flex items-center gap-[30px]">
          <button
            type="button"
            onClick={onNextAlert}
            disabled={busy !== null}
            title="Jump to the next day with a new alert (moves the demo's today and sends the alerts)"
            className="flex items-center gap-1 rounded-full border border-[var(--h-amber)] px-[10px] py-[1px] text-[12.5px] text-[#e6c9a3] hover:bg-[#2a241c] disabled:opacity-50"
          >
            {busy === "next" ? <LoaderCircle className="h-3 w-3 animate-spin" /> : null}
            Next alert <ChevronsRight className="h-[14px] w-[14px]" />
          </button>
          <button
            type="button"
            onClick={() => setMode("2w")}
            className={mode === "2w" ? "text-[var(--h-text)]" : "text-[var(--h-muted)] hover:text-[var(--h-text)]"}
          >
            2 weeks
          </button>
          <button
            type="button"
            onClick={() => setMode("month")}
            className={mode === "month" ? "text-[var(--h-text)]" : "text-[var(--h-muted)] hover:text-[var(--h-text)]"}
          >
            Month
          </button>
        </div>
      </div>

      <div className="mt-[9px] flex items-center gap-[24px] pl-[14px]">
        <div className="relative">
          <span className="absolute -top-[17px] left-1/2 -translate-x-1/2 whitespace-nowrap text-[10.5px] text-[var(--h-muted)]">
            Back
          </span>
          <button type="button" aria-label="Back one day (demo time)" title="‹ Back one day (demo time)" onClick={onBack} disabled={busy !== null} className={sq}>
            {busy === "back" ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <ChevronLeft className="h-[18px] w-[18px]" strokeWidth={2} />}
          </button>
        </div>

        <div className={`flex min-w-0 flex-1 justify-between ${compact ? "gap-[3px]" : "gap-[9px]"}`}>
          {Array.from({ length: n }, (_, k) => {
            const iso = addDays(today, k);
            const info = days[k];
            const none = k > 21 || !info;
            const sel = k === selected;
            return (
              <button
                key={iso}
                type="button"
                disabled={none}
                onClick={() => onSelect(k)}
                title={
                  none
                    ? "No forecast beyond 21 days"
                    : k === 0
                      ? `Today: ${LEVEL_EN[info.level ?? "aucune"]} in force`
                      : info.level
                        ? `${cap(LEVEL_EN[info.level])} most likely (${pct(info.probability)}), ${info.horizon}-day forecast`
                        : "No forecast for this day"
                }
                className={`flex h-[75px] min-w-0 flex-1 flex-col items-center rounded-[6px] ${compact ? "max-w-[26px]" : "max-w-[46px]"} ${
                  sel ? "border-[1.5px] border-[var(--h-amber)] bg-[#1c2027]" : "border-[1.5px] border-transparent bg-[var(--h-card)]"
                } ${none ? "cursor-not-allowed opacity-35" : "hover:bg-[#1a1e24]"}`}
              >
                <span className={`mt-[11px] text-[12.5px] leading-[15px] ${sel ? "text-[var(--h-text-2)]" : "text-[var(--h-muted)]"}`}>
                  {k === 0 ? (compact ? "T" : "Today") : compact ? weekday(iso).charAt(0) : weekday(iso)}
                </span>
                <span className={`mt-[6px] leading-[22px] text-[var(--h-text)] ${compact ? "text-[13px]" : "text-[18px]"}`}>{dayNum(iso)}</span>
                <span
                  className="mt-[10px] h-[3px] rounded-full"
                  style={{
                    width: compact ? 12 : 16,
                    background: none ? "transparent" : levelColor(info.level),
                  }}
                />
              </button>
            );
          })}
        </div>

        <div className="relative">
          <span className="absolute -top-[17px] left-1/2 -translate-x-1/2 whitespace-nowrap text-[10.5px] text-[var(--h-muted)]">
            Advance 1 day
          </span>
          <button type="button" aria-label="Advance one day (demo time)" title="Advance 1 day › (demo time; sends the new alerts)" onClick={onForward} disabled={busy !== null} className={sq}>
            {busy === "forward" ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <ChevronRight className="h-[18px] w-[18px]" strokeWidth={2} />}
          </button>
        </div>
      </div>

      <p className="mt-[10px] text-center text-[12.5px] leading-[16px] text-[var(--h-muted)]">
        {longDate(selDay)}
        <span className="text-[var(--h-faint)]"> · {what}</span>
      </p>
      {mode === "month" && (
        <p className="mt-[2px] text-center text-[11px] text-[var(--h-faint)]">No forecast beyond 21 days (greyed).</p>
      )}
    </div>
  );
}
