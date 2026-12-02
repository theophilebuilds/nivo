"use client";

// "Mes sites (fictifs)": each site with its level at the chosen moment (in force, or forecast with its probability),
// what is in force today, the last two changes from the feed, and a ready question for the assistant.
import Link from "next/link";
import type { Profile } from "@/lib/demo";
import { LEVEL_FR, LEVEL_SHORT_FR, cap, frShort, levelColor, levelInk, pct, readyQuestion } from "@/lib/levels";

export function MomentBadge({ m }: { m: any }) {
  if (!m) return null;
  if (m.kind === "forecast") {
    if (!m.level) return <span className="rounded border border-dashed px-1.5 py-0.5 text-[11px] text-muted-foreground">pas de prévision</span>;
    return (
      <span
        className="whitespace-nowrap rounded px-1.5 py-0.5 text-[11px] font-semibold"
        style={{ background: levelColor(m.level), color: levelInk(m.level) }}
        title="Prévision Nivo : niveau le plus probable et sa probabilité"
      >
        {cap(LEVEL_SHORT_FR[m.level])} · {pct(m.probability)}
      </span>
    );
  }
  return (
    <span
      className={`whitespace-nowrap rounded border px-1.5 py-0.5 text-[11px] font-semibold ${m.level === "aucune" ? "border-dashed text-muted-foreground" : "border-foreground"}`}
      title="Niveau en vigueur (arrêté VigiEau)"
    >
      {m.level === "aucune" ? "aucune restriction" : `en vigueur : ${LEVEL_SHORT_FR[m.level]}`}
    </span>
  );
}

export function SitesPanel({
  profile,
  situation,
  feed,
  today,
  onSelectZone,
}: {
  profile: Profile;
  situation: any;
  feed: any;
  today: string;
  onSelectZone: (code: string) => void;
}) {
  const states: any[] = situation?.sites ?? [];
  const items: any[] = (feed?.items ?? []).slice(0, 2);
  const q = readyQuestion(profile.kind, profile.sites[0]?.short_name);
  return (
    <div className="space-y-5 px-4 py-4 text-sm">
      <section className="space-y-3">
        <h2 className="font-semibold">Mes sites (fictifs)</h2>
        {profile.sites.map((s) => {
          const st = states.find((x) => x.parcel_id === s.parcel_id);
          const inf = st?.in_force_today;
          return (
            <button
              key={s.parcel_id}
              type="button"
              onClick={() => s.zones[0] && onSelectZone(s.zones[0].code)}
              className="block w-full space-y-0.5 border-b pb-3 text-left hover:bg-muted/50"
            >
              <div className="flex items-start justify-between gap-2">
                <span className="font-medium leading-tight">{s.short_name}</span>
                <MomentBadge m={st?.at_moment} />
              </div>
              <p className="text-xs text-muted-foreground">
                {[s.crop ?? s.activity, s.source_label, st?.zone_name?.replace("Bassin du Clain - ", "")].filter(Boolean).join(" · ")}
              </p>
              {inf && st?.at_moment?.kind === "forecast" && (
                <p className="text-xs text-muted-foreground">
                  Aujourd&apos;hui : {LEVEL_FR[inf.level]}
                  {inf.order ? ` depuis le ${frShort(inf.since)} (arrêté en cours : ${inf.order.numero})` : ""}
                </p>
              )}
            </button>
          );
        })}
      </section>

      <section className="space-y-2">
        <h2 className="font-semibold">Derniers changements</h2>
        {!feed && <p className="text-xs text-muted-foreground">Chargement…</p>}
        {feed && !items.length && <p className="text-xs text-muted-foreground">Aucun changement sur les 30 derniers jours.</p>}
        {items.map((it) => (
          <div key={it.id} className="text-xs">
            <span className="mr-1 font-medium">{frShort(it.date)}</span>
            <span className="mr-1 rounded bg-muted px-1 text-[10px] uppercase">{it.kind === "forecast_change" ? "prévision" : "en vigueur"}</span>
            <span className="text-muted-foreground">{it.title}</span>
          </div>
        ))}
        <Link href="/feed" className="text-xs text-primary underline-offset-2 hover:underline">
          Tout le fil →
        </Link>
      </section>

      <Link
        href={`/assistant?q=${encodeURIComponent(q)}&profile_id=${profile.profile_id}&day=${today}`}
        className="block w-full rounded-lg bg-primary px-3 py-2 text-center text-sm font-medium text-primary-foreground hover:bg-primary/85"
      >
        Demander : « {q} »
      </Link>

      <p className="text-[11px] text-muted-foreground">
        Sources : arrêtés VigiEau 2022, Hub&apos;Eau (nappes et débits), Météo-France, EDO Copernicus ; prévision Nivo. Entreprise et
        sites de démonstration fictifs.
      </p>
    </div>
  );
}
