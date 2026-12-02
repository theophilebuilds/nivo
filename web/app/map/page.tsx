"use client";

// Main screen: one sentence on top (computed by code, GET /situation), the map of the area in the middle (fill =
// forecast only, outline + label = in force), the sites panel or the zone detail on the right, the timeline at the
// bottom (-14 days .. +21 days, snapping to +7/+14/+21 on the forecast side). Phone: same content, stacked.
import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { LocateFixed } from "lucide-react";
import { MapLegend } from "@/components/map-legend";
import { MomentBadge, SitesPanel } from "@/components/sites-panel";
import { Timeline, TimelineChips, step } from "@/components/timeline";
import { ZoneDetail } from "@/components/zone-detail";
import type { InForceByZone } from "@/components/zone-map";
import { getJSON } from "@/lib/api";
import { useDemo } from "@/lib/demo";
import { addDays, frShort } from "@/lib/levels";

const ZoneMap = dynamic(() => import("@/components/zone-map"), { ssr: false });

function inForceOf(zones: any): InForceByZone {
  const out: InForceByZone = {};
  for (const f of zones?.features ?? []) out[f.properties.zone_id] = f.properties.in_force_today?.by_type ?? [];
  return out;
}

function useIsPhone() {
  const [phone, setPhone] = useState(false);
  useEffect(() => {
    const m = window.matchMedia("(max-width: 767px)");
    const on = () => setPhone(m.matches);
    on();
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  return phone;
}

export default function MapPage() {
  const router = useRouter();
  const { ready, profileId, profile, profiles, today } = useDemo();
  const phone = useIsPhone();
  const [h, setH] = useState(0);
  const [layerChoice, setLayerChoice] = useState<"SOU" | "SUP" | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [zones, setZones] = useState<any>(null);
  const [past, setPast] = useState<Record<string, InForceByZone>>({});
  const [situation, setSituation] = useState<any>(null);
  const [feed, setFeed] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const [fitNonce, setFitNonce] = useState(0);
  const [legendOpen, setLegendOpen] = useState(false);
  const [uncOpen, setUncOpen] = useState(false);

  // deep link: ?h=14 (moment on the timeline) and ?zone=75_86_0031 (zone detail open)
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    const hq = Number(q.get("h"));
    if (q.get("h") !== null && Number.isInteger(hq) && ((hq >= -14 && hq <= 0) || [7, 14, 21].includes(hq))) setH(hq);
    if (q.get("zone")) setSelected(q.get("zone"));
  }, []);

  // FAKE sign-in: no profile chosen -> the "Se connecter en tant que…" screen
  useEffect(() => {
    if (!ready) return;
    if (!profileId || (profiles && !profiles.some((p) => p.profile_id === profileId))) router.replace("/connexion");
  }, [ready, profileId, profiles, router]);

  // default layer: the water type used by most of the business's sites
  const defaultLayer = useMemo<"SOU" | "SUP">(() => {
    const n = profile?.sites.filter((s) => s.water_source === "nappe").length ?? 0;
    return n * 2 >= (profile?.sites.length ?? 0) ? "SOU" : "SUP";
  }, [profile]);
  const layer = layerChoice ?? defaultLayer;
  const [prevProfile, setPrevProfile] = useState(profileId);
  if (prevProfile !== profileId) {
    setPrevProfile(profileId);
    setLayerChoice(null);
    if (prevProfile) setSelected(null);
  }

  useEffect(() => {
    setZones(null);
    setPast({});
    setError(null);
    getJSON(`/zones?today=${today}`).then(setZones).catch((e) => setError(String(e)));
  }, [today]);

  const pastDay = h < 0 ? addDays(today, h) : null;
  useEffect(() => {
    if (!pastDay || past[pastDay]) return;
    getJSON(`/zones?today=${pastDay}`)
      .then((z) => setPast((p) => ({ ...p, [pastDay]: inForceOf(z) })))
      .catch((e) => setError(String(e)));
  }, [pastDay, past]);

  useEffect(() => {
    if (!profileId) return;
    let live = true;
    getJSON(`/situation?profile_id=${profileId}&today=${today}&h=${h}`)
      .then((s) => live && setSituation(s))
      .catch((e) => live && setError(String(e)));
    return () => {
      live = false;
    };
  }, [profileId, today, h]);

  useEffect(() => {
    if (!profileId) return;
    setFeed(null);
    getJSON(`/feed?profile_id=${profileId}&today=${today}&days=30`).then(setFeed).catch(() => setFeed({ items: [] }));
  }, [profileId, today]);

  // keyboard: ← / → move the cursor one notch, Esc closes the zone detail
  const onKey = useCallback((e: KeyboardEvent) => {
    const t = e.target as HTMLElement;
    if (["INPUT", "SELECT", "TEXTAREA"].includes(t.tagName) || t.getAttribute("role") === "slider") return;
    if (e.key === "ArrowRight") setH((x) => step(x, 1));
    if (e.key === "ArrowLeft") setH((x) => step(x, -1));
    if (e.key === "Escape") setSelected(null);
  }, []);
  useEffect(() => {
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onKey]);

  const todayInForce = useMemo(() => inForceOf(zones), [zones]);
  const inForce = pastDay ? (past[pastDay] ?? todayInForce) : todayInForce;
  const selectedProps = zones?.features.find((f: any) => f.properties.zone_id === selected)?.properties;
  const sitesState: any[] = situation?.sites ?? [];
  const mainSite = sitesState[0];
  const momentLabel = h > 0 ? `à +${h} j (${frShort(addDays(today, h))})` : `d'ici 21 j (prévision du ${frShort(today)})`;
  const inForceLabel = pastDay ? `arrêtés du ${frShort(pastDay)}` : `arrêtés du jour (${frShort(today)})`;
  const stale = situation && (situation.h !== h || situation.today !== today || situation.profile_id !== profileId);

  if (!profile) {
    return <p className="p-6 text-sm text-muted-foreground">Chargement du profil de démonstration…</p>;
  }

  const sentence = (
    <div className={`space-y-1 px-4 py-3 md:px-6 ${stale ? "opacity-60" : ""}`}>
      <p className="text-[11px] font-medium uppercase tracking-wide text-primary">
        {h < 0
          ? `Passé · il y a ${-h} j · ${frShort(pastDay)} · arrêtés en vigueur ce jour-là`
          : h === 0
            ? `Aujourd'hui · ${frShort(today)} · prévision sur 3 semaines`
            : `Prévision à +${h} jours · ${frShort(addDays(today, h))}`}
      </p>
      <h1 className="text-[22px] font-bold leading-tight tracking-tight md:text-[28px]">{situation?.sentence ?? "…"}</h1>
      {situation && (
        <>
          <p className="text-xs text-muted-foreground">{situation.detail}</p>
          <button
            type="button"
            onClick={() => setUncOpen((o) => !o)}
            title={situation.uncertainty}
            className={`w-full text-left text-[11px] text-muted-foreground/90 ${uncOpen ? "" : "line-clamp-1"}`}
          >
            Incertitude : {situation.uncertainty}
          </button>
        </>
      )}
      {error && <p className="text-xs text-destructive">API injoignable : {error}</p>}
    </div>
  );

  const layerSwitch = (
    <div className="flex overflow-hidden rounded-md border bg-background text-xs shadow-sm">
      {(["SOU", "SUP"] as const).map((l) => (
        <button
          key={l}
          type="button"
          onClick={() => setLayerChoice(l)}
          aria-pressed={layer === l}
          className={`px-2.5 py-1.5 ${layer === l ? "bg-foreground font-semibold text-background" : "hover:bg-muted"}`}
        >
          {l === "SOU" ? "Nappes (forages)" : "Rivières (pompages)"}
        </button>
      ))}
    </div>
  );

  const map = zones ? (
    <ZoneMap
      zones={zones}
      h={h}
      layer={layer}
      inForce={inForce}
      sites={profile.sites}
      selected={selected}
      onSelect={setSelected}
      fitMode={phone ? "sites" : "departement"}
      fitNonce={fitNonce}
    />
  ) : (
    <div className="flex h-full items-center justify-center text-sm text-muted-foreground">Chargement de la carte…</div>
  );

  const detail = selected ? (
    <ZoneDetail zoneId={selected} zoneProps={selectedProps} today={today} h={h} profile={profile} onClose={() => setSelected(null)} />
  ) : null;

  if (phone) {
    return (
      <div className="flex flex-col">
        {sentence}
        <div className="relative h-[52vh] min-h-[320px] border-y">
          {map}
          <div className="absolute left-2 top-2 z-[500]">{layerSwitch}</div>
          <div className="absolute bottom-2 left-2 z-[500]">
            {legendOpen ? (
              <div onClick={() => setLegendOpen(false)}>
                <MapLegend momentLabel={momentLabel} inForceLabel={inForceLabel} />
              </div>
            ) : (
              <button
                type="button"
                onClick={() => setLegendOpen(true)}
                className="rounded-md border bg-background px-2 py-1 text-xs shadow-sm"
              >
                Légende ▾
              </button>
            )}
          </div>
        </div>
        <div className="space-y-3 px-4 py-3">
          <TimelineChips h={h < 0 ? 0 : h} setH={setH} horizons={mainSite?.forecast?.horizons ?? []} />
          <h2 className="pt-1 text-sm font-semibold">Mes sites (fictifs)</h2>
          <ul className="divide-y text-sm">
            {profile.sites.map((s) => {
              const st = sitesState.find((x) => x.parcel_id === s.parcel_id);
              return (
                <li key={s.parcel_id}>
                  <button
                    type="button"
                    className="flex w-full items-center justify-between gap-2 py-2 text-left"
                    onClick={() => s.zones[0] && setSelected(s.zones[0].code)}
                  >
                    <span className="min-w-0 truncate font-medium">{s.short_name}</span>
                    <MomentBadge m={st?.at_moment} />
                  </button>
                </li>
              );
            })}
          </ul>
          <p className="text-[11px] text-muted-foreground">Entreprise et sites fictifs · données de l&apos;été 2022 rejouées.</p>
        </div>
        {detail && <div className="fixed inset-0 z-[1000] bg-background">{detail}</div>}
      </div>
    );
  }

  return (
    <div className="flex h-[calc(100dvh-53px)] min-h-[640px] flex-col">
      {sentence}
      <div className="flex min-h-0 flex-1 border-t">
        <div className="relative min-w-0 flex-1">
          {map}
          <div className="absolute left-3 top-3 z-[500]">{layerSwitch}</div>
          <button
            type="button"
            onClick={() => setFitNonce((n) => n + 1)}
            title="Revenir à la vue du département avec mes sites"
            aria-label="Revenir à la vue du département avec mes sites"
            className="absolute right-[10px] top-[84px] z-[500] rounded border-2 border-black/20 bg-background p-1 hover:bg-muted"
          >
            <LocateFixed className="size-4" />
          </button>
          <div className="absolute bottom-6 left-3 z-[500]">
            <MapLegend momentLabel={momentLabel} inForceLabel={inForceLabel} />
          </div>
        </div>
        <aside className="w-[360px] shrink-0 overflow-y-auto border-l">
          {detail ?? (
            <SitesPanel profile={profile} situation={situation} feed={feed} today={today} onSelectZone={setSelected} />
          )}
        </aside>
      </div>
      <div className="border-t">
        <Timeline
          today={today}
          h={h}
          setH={setH}
          past={situation?.ribbon?.[mainSite?.parcel_id] ?? []}
          horizons={mainSite?.forecast?.horizons ?? []}
          zoneLabel={mainSite ? `${mainSite.short_name} · ${mainSite.zone_name}` : ""}
        />
      </div>
    </div>
  );
}
