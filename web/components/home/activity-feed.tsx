"use client";

// Right column, top: the activity feed. 1. "Your local situation" (IN FORCE): the latest change in force from /feed, or
// what is in force today. 2. "A trend to watch" (FORECAST): the Nivo 3-week outlook with its 80 % range and
// uncertainty. 3. "Your agent's briefing" (NIVO): asks the advisor (POST /ask, Nebius model) for a plan, on click only
// (it costs tokens).
import { ChartNoAxesColumnIncreasing, LoaderCircle, MessageCircle, ShieldCheck, X } from "lucide-react";
import { useState } from "react";
import { postJSON } from "@/lib/api";
import { LEVEL_EN, cap, feedItemEn, pct, shortDate, whoEn, worst } from "@/lib/home";

function Row({
  icon,
  title,
  sub,
  tag,
  tip,
  children,
  last,
}: {
  icon: React.ReactNode;
  title: string;
  sub: React.ReactNode;
  tag: string;
  tip?: string;
  children?: React.ReactNode;
  last?: boolean;
}) {
  return (
    <li className="relative flex gap-[14px] pb-[15px]" title={tip}>
      <span className="absolute left-[-30px] top-[11px] h-[8px] w-[8px] rounded-full bg-[#bbc1cb]" />
      {!last && <span className="absolute left-[-27px] top-[26px] bottom-[2px] w-[2px] bg-[var(--h-line-2)]" />}
      <span className="flex h-[32px] w-[32px] shrink-0 items-center justify-center rounded-[8px] bg-[var(--h-icon-bg)] text-[var(--h-text-2)]">
        {icon}
      </span>
      <div className="min-w-0">
        <p className="text-[16px] leading-[20px] text-[var(--h-text)]">{title}</p>
        <div className="mt-[6px] line-clamp-2 text-[13px] leading-[17px] text-[var(--h-text-2)]">{sub}</div>
        <p className="mt-[7px] text-[10.5px] uppercase leading-[13px] tracking-[0.03em] text-[var(--h-muted)]">{tag}</p>
        {children}
      </div>
    </li>
  );
}

export function ActivityFeed({
  situation,
  feed,
  profileId,
  today,
  mainSite,
}: {
  situation: any;
  feed: any;
  profileId: string;
  today: string;
  mainSite: string;
}) {
  const [brief, setBrief] = useState<{ state: "idle" | "loading" | "done" | "error"; data?: any; msg?: string }>({ state: "idle" });
  const sites: any[] = situation?.sites ?? [];
  const lastInForce = (feed?.items ?? []).find((it: any) => it.kind === "restriction_change");
  const inForceLevel = worst(sites.map((s) => s.in_force_today?.level));
  const inForceSites = sites.filter((s) => s.in_force_today?.level === inForceLevel);
  const local = lastInForce
    ? feedItemEn(lastInForce).title + "."
    : inForceLevel === "aucune"
      ? "No restriction in force on your sites."
      : `${cap(LEVEL_EN[inForceLevel])} in force on ${whoEn(inForceSites)}.`;
  const localTag = `In force · ${shortDate(lastInForce ? lastInForce.date : today)} · VigiEau`;

  const h21 = sites
    .map((s) => (s.forecast?.horizons ?? []).find((x: any) => x.horizon_days === 21 && x.available))
    .filter(Boolean)
    .sort((a: any, b: any) => (b.probability ?? 0) - (a.probability ?? 0))[0];
  const trend = h21
    ? `${cap(LEVEL_EN[h21.level])} most likely by ${shortDate(h21.date)} (${pct(h21.probability)}).`
    : "No forecast for your zone on this day.";
  const dataDate = sites[0]?.forecast?.data_date;
  const r80 = h21?.range_80;
  const SHORT: Record<string, string> = { aucune: "none", vigilance: "vig.", alerte: "alert", alerte_renforcee: "reinf.", crise: "crisis" };
  const range = r80 ? (r80.from === r80.to ? SHORT[r80.from] : `${SHORT[r80.from]}–${SHORT[r80.to]}`) : "n/a";

  async function ask() {
    setBrief({ state: "loading" });
    try {
      const r = await postJSON("/ask", {
        question: `Give me a short plan for the coming 3 weeks for ${mainSite}: what will I be allowed to do, and what should I prepare?`,
        profile_id: profileId,
        day: today,
        lang: "en",
      });
      setBrief({ state: "done", data: r });
    } catch (e) {
      const s = String(e);
      setBrief({
        state: "error",
        msg: s.includes("503") ? "The model is busy or not configured right now (503). Try again in a moment." : `Could not get the briefing (${s}).`,
      });
    }
  }

  return (
    <section>
      <h2 className="text-[24px] font-medium leading-[30px] tracking-[-0.01em] text-[var(--h-text)]">Activity feed</h2>
      <ol className="ml-[-11px] mt-[39px] pl-0">
        <Row icon={<ShieldCheck className="h-[16px] w-[16px]" strokeWidth={1.75} />} title="Your local situation" sub={local} tag={localTag} />
        <Row
          icon={<ChartNoAxesColumnIncreasing className="h-[16px] w-[16px]" strokeWidth={1.75} />}
          title="A trend to watch"
          sub={trend}
          tag={`Forecast · ${range} (80 %) · data ${shortDate(dataDate)}`}
          tip={situation?.uncertainty}
        />
        <Row
          icon={<MessageCircle className="h-[16px] w-[16px]" strokeWidth={1.75} />}
          title="Your agent’s briefing"
          sub={
            <button type="button" onClick={ask} disabled={brief.state === "loading"} className="text-left hover:text-[var(--h-text)]">
              {brief.state === "loading" ? (
                <span className="flex items-center gap-1.5">
                  <LoaderCircle className="h-3 w-3 animate-spin" /> Nivo is preparing it…
                </span>
              ) : (
                <>The essentials for the period. <span className="text-[var(--h-warn)]">Get&nbsp;it&nbsp;›</span></>
              )}
            </button>
          }
          tag="Nivo · open model on Nebius"
          last
        />
      </ol>
      {(brief.state === "done" || brief.state === "error") && (
        <div className="absolute left-[-12px] right-0 top-[64px] z-20 max-h-[600px] overflow-auto rounded-[10px] border border-[var(--h-line)] bg-[#111418] p-[16px] text-[13px] leading-[18px] shadow-2xl">
          <div className="mb-2 flex items-center justify-between">
            <p className="text-[14px] font-medium text-[var(--h-text)]">Your agent’s briefing</p>
            <button type="button" aria-label="Close" onClick={() => setBrief({ state: "idle" })} className="text-[var(--h-muted)] hover:text-[var(--h-text)]">
              <X className="h-4 w-4" />
            </button>
          </div>
          {brief.state === "error" ? (
            <p className="text-[var(--h-no)]">{brief.msg}</p>
          ) : (
            <Briefing data={brief.data} />
          )}
        </div>
      )}
    </section>
  );
}

function Briefing({ data }: { data: any }) {
  const plan: any[] = data?.plan ?? [];
  const cites: any[] = data?.citations ?? [];
  return (
    <div className="space-y-3 text-[var(--h-text-2)]">
      {data?.clarification_question ? <p>{data.clarification_question}</p> : <p className="whitespace-pre-line">{data?.answer}</p>}
      {plan.length > 0 && (
        <ol className="list-decimal space-y-1 pl-5">
          {plan.map((s, i) => (
            <li key={i}>
              <span className="text-[var(--h-text)]">{s.when}</span> — {s.action}
            </li>
          ))}
        </ol>
      )}
      {cites.length > 0 && (
        <p className="text-[11px] text-[var(--h-muted)]">
          Sources:{" "}
          {cites
            .slice(0, 4)
            .map((c) => [c.title ?? c.doc_numero ?? c.reference, c.article ? `art. ${c.article}` : null].filter(Boolean).join(" "))
            .join(" · ")}
        </p>
      )}
      <p className="text-[11px] text-[var(--h-faint)]">
        {data?.model && data?.verification?.path !== "keyword_pipeline_without_model"
          ? `Written by ${data.model} (open model on Nebius Token Factory) from the facts code gathered (orders, forecast); citations checked by code`
          : "No language model configured on this server: deterministic answer written by code from the order and the forecast (in French)"}
        {data?.latency_ms ? ` · ${(data.latency_ms / 1000).toFixed(1)} s` : ""}.
      </p>
    </div>
  );
}
