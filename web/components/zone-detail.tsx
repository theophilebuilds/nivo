"use client";

// Zone detail: "En vigueur aujourd'hui" (official, solid border) kept apart from "Prévision Nivo (pas un arrêté)"
// (grey background), then the reference station curve against the framework-order thresholds, and what the rules
// table says for the business's use at the forecast date (with its articles).
import Link from "next/link";
import { useEffect, useState } from "react";
import { X } from "lucide-react";
import { StationChart } from "@/components/station-chart";
import { buttonVariants } from "@/components/ui/button";
import { getJSON } from "@/lib/api";
import type { Profile } from "@/lib/demo";
import { LEVEL_FR, LEVEL_SHORT_FR, addDays, cap, frNum, frShort, levelColor, levelInk, levelRange, pct, rangeText, readyQuestion } from "@/lib/levels";

const TYPE_FR: Record<string, string> = { SOU: "nappe (eaux souterraines)", SUP: "rivière (eaux superficielles)" };

export function ZoneDetail({
  zoneId,
  zoneProps,
  today,
  h,
  profile,
  onClose,
}: {
  zoneId: string;
  zoneProps: any;
  today: string;
  h: number;
  profile: Profile;
  onClose: () => void;
}) {
  const [fc, setFc] = useState<any>(null);
  const [alloc, setAlloc] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const ah = h > 0 ? h : 21;

  useEffect(() => {
    setFc(null);
    setErr(null);
    getJSON(`/forecast?zone_id=${zoneId}&today=${today}`).then(setFc).catch((e) => setErr(String(e)));
  }, [zoneId, today]);
  useEffect(() => {
    setAlloc(null);
    getJSON(`/allocation?today=${today}&h=${ah}`).then(setAlloc).catch(() => setAlloc({ error: true }));
  }, [today, ah]);

  const mySites = profile.sites.filter((s) => s.zones.some((z) => z.code === zoneId));
  const inf = zoneProps?.in_force_today;
  const hz = (zoneProps?.forecast?.horizons ?? []) as any[];
  const shownH = h > 0 ? h : 21;
  const shownRow = hz.find((x) => x.horizon_days === shownH);
  const at = addDays(today, h > 0 ? h : 0);
  const site = mySites[0];
  const siteZone = site?.zones.find((z) => z.code === zoneId);
  const allocZone = alloc?.zones?.find((z: any) => z.zone_code === zoneId && z.zone_type === siteZone?.type);
  const allocUse = allocZone?.uses?.find((u: any) => u.use === site?.use);
  const q = readyQuestion(profile.kind, site?.short_name);

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-start justify-between gap-2 border-b px-4 py-3">
        <div className="min-w-0">
          <h2 className="text-lg font-semibold leading-tight">{zoneProps?.name ?? zoneId}</h2>
          <p className="text-xs text-muted-foreground">
            zone d&apos;alerte {zoneId} · VigiEau 2022
            {mySites.length ? ` · contient : ${mySites.map((s) => s.short_name).join(", ")}` : " · aucun de vos sites"}
          </p>
        </div>
        <button type="button" onClick={onClose} aria-label="Fermer le détail de la zone" className="rounded p-1 hover:bg-muted">
          <X className="size-5" />
        </button>
      </div>

      <div className="flex-1 space-y-3 overflow-y-auto px-4 py-3 text-sm">
        {/* In force today: the official side */}
        <section className="rounded-lg border-2 border-foreground px-3 py-2">
          <p className="text-[11px] font-semibold uppercase tracking-wide">En vigueur aujourd&apos;hui · {frShort(today)}</p>
          {(inf?.by_type?.length ? inf.by_type : [null]).map((b: any, i: number) =>
            b ? (
              <div key={i} className="mt-1">
                <p className="text-base font-semibold">
                  {cap(LEVEL_FR[b.level] ?? b.level)} <span className="text-xs font-normal text-muted-foreground">· {TYPE_FR[b.zone_type]}</span>
                </p>
                <p className="text-xs text-muted-foreground">
                  Arrêté{" "}
                  {b.order?.url ? (
                    <a className="underline underline-offset-2" href={b.order.url} target="_blank" rel="noreferrer">
                      {b.order.reference}
                    </a>
                  ) : (
                    b.order?.reference
                  )}{" "}
                  du {frNum(b.order?.start)}
                  {b.order?.end ? ` au ${frNum(b.order.end)}` : ""} · article : non fourni par VigiEau, à lire dans le PDF
                </p>
              </div>
            ) : (
              <div key={i} className="mt-1">
                <p className="text-base font-semibold">
                  Aucune restriction <span className="text-xs font-normal text-muted-foreground">· aucun arrêté VigiEau 2022 ce jour</span>
                </p>
              </div>
            ),
          )}
        </section>

        {/* Forecast: ours, never an order */}
        <section className="rounded-lg bg-muted px-3 py-2">
          <p className="text-[11px] font-semibold uppercase tracking-wide">Prévision Nivo (pas un arrêté)</p>
          {!zoneProps?.has_thresholds ? (
            <p className="mt-1 text-xs text-muted-foreground">Pas de prévision : {zoneProps?.thresholds_reason}</p>
          ) : (
            <div className="mt-1.5 space-y-1">
              {hz.map((r: any) => (
                <div
                  key={r.horizon_days}
                  className={`grid grid-cols-[5.5rem_1fr_auto] items-center gap-2 text-xs ${r.horizon_days === shownH ? "font-semibold" : ""}`}
                >
                  <span>
                    +{r.horizon_days} j · {frShort(addDays(today, r.horizon_days))}
                  </span>
                  {r.level ? (
                    <>
                      <span className="h-2.5 overflow-hidden rounded-full bg-background">
                        <span className="block h-full" style={{ width: pct(r.probability), background: levelColor(r.level) }} />
                      </span>
                      <span className="rounded px-1.5 py-0.5" style={{ background: levelColor(r.level), color: levelInk(r.level) }}>
                        {LEVEL_SHORT_FR[r.level]} · {pct(r.probability)}
                      </span>
                    </>
                  ) : (
                    <span className="col-span-2 text-muted-foreground">pas de prévision ({r.uncertainty})</span>
                  )}
                </div>
              ))}
              {shownRow?.p_ge && (
                <p className="text-[11px] leading-snug text-muted-foreground">
                  Fourchette à 80 % le {frShort(addDays(today, shownH))} : {rangeText(levelRange(shownRow.p_ge))} · P(au moins
                  alerte) {pct(shownRow.p_ge.alerte)}
                  {shownRow.p_ge.crise !== null ? ` · P(crise) ${pct(shownRow.p_ge.crise)}` : " · pas de seuil de crise sur cette période"} ·
                  calculé par notre modèle, jamais par le modèle de langage ; trop sûr de lui en 2022.
                </p>
              )}
            </div>
          )}
        </section>

        {/* Reference station curve */}
        {err && <p className="text-xs text-destructive">Prévision détaillée indisponible : {err}</p>}
        {!fc && !err && zoneProps?.has_thresholds && <p className="text-xs text-muted-foreground">Chargement de la station…</p>}
        {fc?.stations?.map((st: any) => (
          <section key={st.code} className="space-y-1">
            <p className="text-xs font-semibold">
              {st.kind === "piezo" ? "Piézomètre" : "Station de débit"} de référence {st.code} · {st.name}
            </p>
            <StationChart st={st} today={today} at={at} />
          </section>
        ))}

        {/* What the rules say for my use at the forecast date */}
        {site && (
          <section className="space-y-1 border-t pt-3">
            <p className="text-xs font-semibold">
              À +{ah} j ({frShort(addDays(today, ah))}), si le niveau le plus probable (
              {LEVEL_FR[allocZone?.forecast?.level] ?? "?"}) s&apos;applique, pour {site.short_name} ({allocUse?.label ?? site.use}) :
            </p>
            {!alloc && <p className="text-xs text-muted-foreground">Chargement des règles…</p>}
            {alloc?.error && <p className="text-xs text-muted-foreground">Règles indisponibles (API /allocation).</p>}
            {alloc && !alloc.error && !allocUse && (
              <p className="text-xs text-muted-foreground">Pas de règle extraite pour cet usage dans cette zone : à lire dans l&apos;arrêté-cadre.</p>
            )}
            {allocUse && (
              <div className="space-y-1 text-xs">
                <p>
                  <span className="font-medium">{allocUse.forecast?.measure_text ?? allocUse.forecast?.summary}</span>
                  {allocUse.forecast?.measure_text && allocUse.forecast?.summary ? ` (${allocUse.forecast.summary})` : ""}
                </p>
                {allocUse.forecast?.articles?.length ? (
                  <p className="text-muted-foreground">
                    Source : {allocUse.forecast.articles[0].doc_numero},{" "}
                    {allocUse.forecast.articles
                      .slice(0, 2)
                      .map((a: any) => `art. ${a.article} (p. ${a.page})`)
                      .join(" ; ")}
                    {allocUse.forecast.articles.length > 2 ? ` et ${allocUse.forecast.articles.length - 2} autre(s)` : ""}.
                  </p>
                ) : null}
                <p className="text-muted-foreground">
                  Aujourd&apos;hui : {allocUse.today?.summary ?? "?"}. Détail par usage : page Allocation.
                </p>
              </div>
            )}
          </section>
        )}
      </div>

      <div className="grid grid-cols-2 gap-2 border-t px-4 py-3">
        <Link
          className={buttonVariants({ className: "h-9" })}
          href={`/assistant?q=${encodeURIComponent(q)}&profile_id=${profile.profile_id}&day=${today}${site ? `&parcel_id=${site.parcel_id}` : ""}`}
        >
          Poser une question
        </Link>
        <Link className={buttonVariants({ variant: "outline", className: "h-9" })} href="/feed">
          Alertes WhatsApp (Fil)
        </Link>
      </div>
    </div>
  );
}
