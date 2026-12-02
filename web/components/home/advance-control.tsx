"use client";

// The demo clock (server-side "today" per demo profile: GET /demo/clock) and the Advance actions (POST /demo/advance):
// "‹ Back" and "Advance 1 day ›" move one day, "Next alert »" jumps to the next day with a new feed item. Each advance
// returns the alerts it created and what WhatsApp did with them (sent to the demo phone, or "would send" when Twilio
// is not configured). The page sends its own day as `from` (the server's memory is lost on a Render restart).
import { useCallback, useEffect, useState } from "react";
import { BellRing, X } from "lucide-react";
import { getJSON, postJSON } from "@/lib/api";
import { feedItemEn, shortDate } from "@/lib/home";

export type Busy = "back" | "forward" | "next" | null;

export function useDemoClock(profileId: string) {
  const [today, setToday] = useState<string | null>(null);
  const [card, setCard] = useState<any>(null);
  const [busy, setBusy] = useState<Busy>(null);
  const [result, setResult] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let off = false;
    setToday(null);
    setResult(null);
    getJSON(`/demo/clock?profile_id=${profileId}`)
      .then((r) => {
        if (off) return;
        setToday(r.today);
        setCard(r.profile);
      })
      .catch((e) => !off && setError(String(e)));
    return () => {
      off = true;
    };
  }, [profileId]);

  const move = useCallback(
    async (kind: "back" | "forward" | "next") => {
      if (!today || busy) return;
      setBusy(kind);
      setError(null);
      const body: any = { profile_id: profileId, from: today };
      if (kind === "next") body.next_alert = true;
      else if (kind === "forward") body.days = 1;
      else body.days = -1;
      try {
        const r = await postJSON("/demo/advance", body);
        setToday(r.today);
        setResult(r);
      } catch (e) {
        setError(String(e));
      } finally {
        setBusy(null);
      }
    },
    [today, busy, profileId],
  );

  const reset = useCallback(async () => {
    const r = await postJSON("/demo/clock", { profile_id: profileId });
    setToday(r.today);
    setResult(null);
  }, [profileId]);

  return { today, card, busy, result, error, move, reset, clearResult: () => setResult(null) };
}

// What the last advance created: the new alerts (in force / forecast) and the WhatsApp status.
export function AlertsPanel({ result, onClose }: { result: any; onClose: () => void }) {
  if (!result) return null;
  const alerts: any[] = result.alerts ?? [];
  const w = result.whatsapp ?? {};
  const wa =
    w.status === "sent"
      ? `Sent on WhatsApp to the demo phone (${(w.phones ?? []).join(", ")})${w.already_sent?.length ? ` · ${w.already_sent.length} already sent before` : ""}`
      : w.status === "dry_run"
        ? `Would send on WhatsApp · ${String(w.note ?? "").replace(/^would send on WhatsApp \(/, "").replace(/\)$/, "")}`
        : w.status === "error"
          ? `WhatsApp: ${w.note}`
          : null;
  const head =
    result.direction === "back"
      ? `Back to ${shortDate(result.today)} · nothing is sent`
      : !result.moved
        ? result.note ?? "No move"
        : alerts.length
          ? `${alerts.length} new alert${alerts.length > 1 ? "s" : ""} · ${shortDate(result.from)} → ${shortDate(result.today)}`
          : `No new alert · ${shortDate(result.from)} → ${shortDate(result.today)}`;
  return (
    <div className="absolute right-[14px] top-[14px] z-[1000] w-[330px] rounded-[10px] border border-[var(--h-line)] bg-[#111418]/95 p-[14px] text-[12.5px] shadow-xl backdrop-blur">
      <div className="flex items-start justify-between gap-2">
        <p className="flex items-center gap-2 font-medium text-[var(--h-text)]">
          <BellRing className="h-[14px] w-[14px] text-[var(--h-warn)]" />
          {head}
        </p>
        <button type="button" aria-label="Close" onClick={onClose} className="text-[var(--h-muted)] hover:text-[var(--h-text)]">
          <X className="h-4 w-4" />
        </button>
      </div>
      {alerts.length > 0 && (
        <ul className="mt-[10px] max-h-[190px] space-y-[8px] overflow-auto">
          {alerts.map((a) => {
            const e = feedItemEn(a);
            return (
              <li key={a.id} className="border-l-2 pl-[9px]" style={{ borderColor: e.tag === "FORECAST" ? "#5d636d" : "#e1b17a" }}>
                <p className="text-[var(--h-text)]">{e.title}</p>
                <p className="text-[11px] leading-[14px] text-[var(--h-muted)]">
                  <span className="tracking-[0.04em]">{e.tag}</span> · {shortDate(a.date)} · {e.detail}
                </p>
              </li>
            );
          })}
        </ul>
      )}
      {wa && alerts.length > 0 && <p className="mt-[10px] border-t border-[var(--h-line)] pt-[8px] text-[11.5px] text-[var(--h-text-2)]">{wa}</p>}
    </div>
  );
}
