"use client";

// The home screen (English, desktop >= 1280 px), from the person's mockup: status pill and one sentence about the
// business (GET /situation?lang=en, code, no model), its map (real RPG parcels for the farm; fill = forecast for the
// selected day, outline = in force today), the day strip (forecast seen from today, today .. +21 days) with the demo
// clock buttons (POST /demo/advance), the activity feed (/feed + the advisor on demand) and today's rules (/allocation).
// Everything shown comes from the API; what is fake is said in the header note and the profile dialog.
import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useState } from "react";
import { getJSON } from "@/lib/api";
import { useDemo } from "@/lib/demo";
import { addDays, horizonFor, levelColor, worst } from "@/lib/home";
import { ActivityFeed } from "./activity-feed";
import { AlertsPanel, useDemoClock } from "./advance-control";
import { DayStrip, type DayInfo } from "./day-strip";
import { inter } from "./font";
import { HomeHeader } from "./header";
import { Headline } from "./headline";
import { AskChat } from "./chat-popup";
import type { MapSite } from "./parcel-map";
import { DEMO_BUSINESSES, ProfileButton, ProfileDialog } from "./profile-dialog";
import { RulesPanel } from "./rules-panel";
import { StatusPill } from "./status-pill";

const ParcelMap = dynamic(() => import("./parcel-map"), { ssr: false });

const USE: Record<string, string> = { "ferme-vonne": "irrigation_agricole", "golf-clain": "golfs_terrains_sport" };
const PLACE: Record<string, [string, string]> = {
  "ferme-vonne": ["Coulombiers · Vienne", "Real map · Colours = Nivo forecast"],
  "golf-clain": ["Golf du Clain (fictitious) · Vienne", "Real map · Colours = Nivo forecast"],
};
const NOTE: Record<string, string> = {
  "ferme-vonne": "Demo · summer 2022 replayed · fictitious farm on real RPG parcels",
  "golf-clain": "Demo · summer 2022 replayed · fictitious golf course",
};

export default function HomeScreen() {
  const demo = useDemo();
  const known = DEMO_BUSINESSES.map((b) => b.id);
  const profileId = demo.ready && demo.profileId && known.includes(demo.profileId) ? demo.profileId : "ferme-vonne";
  const clock = useDemoClock(profileId);
  const today = clock.today;

  const [sel, setSel] = useState(0);
  const [mode, setMode] = useState<"2w" | "month">("2w");
  const [sit0, setSit0] = useState<any>(null);
  const [sitH, setSitH] = useState<Record<string, any>>({});
  const [zones, setZones] = useState<any>(null);
  const [feed, setFeed] = useState<any>(null);
  const [alloc, setAlloc] = useState<Record<string, any>>({});
  const [parcels, setParcels] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const [dialog, setDialog] = useState(false);

  // the farm's real parcels (static file)
  useEffect(() => {
    fetch("/demo/parcels-ferme.geojson")
      .then((r) => r.json())
      .then(setParcels)
      .catch(() => setParcels(null));
  }, []);

  // keep the other pages on the same demo day and profile
  const { setToday: shareToday } = demo;
  useEffect(() => {
    if (today) shareToday(today);
  }, [today, shareToday]);

  // everything that depends on (profile, today)
  useEffect(() => {
    if (!today) return;
    let off = false;
    setSel(0);
    setSitH({});
    setError(null);
    getJSON(`/situation?profile_id=${profileId}&today=${today}&h=0&lang=en`)
      .then((r) => !off && setSit0(r))
      .catch((e) => !off && setError(String(e)));
    getJSON(`/zones?today=${today}`)
      .then((r) => !off && setZones(r))
      .catch(() => !off && setZones(null));
    getJSON(`/feed?profile_id=${profileId}&today=${today}&days=60`)
      .then((r) => !off && setFeed(r))
      .catch(() => !off && setFeed({ items: [] }));
    return () => {
      off = true;
    };
  }, [profileId, today]);

  const h = horizonFor(sel) ?? 0;
  // the headline and rules of the selected day (h = 7/14/21 bucket), fetched on demand
  useEffect(() => {
    if (!today || h === 0 || sitH[`${today}-${h}`]) return;
    getJSON(`/situation?profile_id=${profileId}&today=${today}&h=${h}&lang=en`)
      .then((r) => setSitH((m) => ({ ...m, [`${today}-${h}`]: r })))
      .catch(() => undefined);
  }, [profileId, today, h, sitH]);
  useEffect(() => {
    if (!today) return;
    const ah = h === 0 ? 7 : h; // the "today" block is the same for every h
    const key = `${today}-${ah}`;
    if (alloc[key]) return;
    getJSON(`/allocation?today=${today}&h=${ah}`)
      .then((r) => setAlloc((m) => ({ ...m, [key]: r })))
      .catch(() => undefined);
  }, [today, h, alloc]);

  const sit = sel === 0 ? sit0 : sitH[`${today}-${h}`];
  const sites: any[] = useMemo(() => sit0?.sites ?? [], [sit0]);

  // strip: per day k, the most likely level of its horizon (worst over the sites' zones); day 0 = level in force
  const days: DayInfo[] = useMemo(() => {
    const out: DayInfo[] = [];
    for (let k = 0; k <= 21; k++) {
      const hk = horizonFor(k);
      if (k === 0) {
        out.push({ level: worst(sites.map((s) => s.in_force_today?.level)), horizon: 0 });
        continue;
      }
      const rows = sites
        .map((s) => (s.forecast?.horizons ?? []).find((x: any) => x.horizon_days === hk && x.available))
        .filter(Boolean);
      const lvl = rows.length ? worst(rows.map((r: any) => r.level)) : null;
      const p = rows.find((r: any) => r.level === lvl)?.probability ?? null;
      out.push({ level: lvl, probability: p, horizon: hk });
    }
    return out;
  }, [sites]);

  // map: fill = forecast for the selected day (today: the 3-week outlook, as the headline), outline = in force today
  const mapSites: MapSite[] = useMemo(() => {
    const fh = h === 0 ? 21 : h;
    return sites.map((s) => {
      const p = s;
      const geo = parcels?.features?.find((f: any) => f.properties.parcel_id === p.parcel_id)?.properties;
      const prof = clock.card?.sites?.find((x: any) => x.parcel_id === p.parcel_id);
      const row = (p.forecast?.horizons ?? []).find((x: any) => x.horizon_days === fh && x.available);
      return {
        parcel_id: p.parcel_id,
        name: p.short_name ?? p.name,
        lon: geo?.lon ?? prof?.lon ?? null,
        lat: geo?.lat ?? prof?.lat ?? null,
        fill: row?.level ?? null,
        inForce: p.in_force_today?.level ?? "aucune",
      };
    }).filter((x): x is MapSite => x.lon !== null && x.lat !== null); // coordinates of this profile only
  }, [sites, parcels, h, clock.card]);

  const zoneCode = sites[0]?.zone_code;
  const zoneFeature = useMemo(
    () => zones?.features?.find((f: any) => f.properties.zone_id === zoneCode) ?? null,
    [zones, zoneCode],
  );
  const zoneInForce = worst(sites.map((s) => s.in_force_today?.level));
  const lines = useMemo(() => {
    const seen = new Map<string, { zone: string; type: "SUP" | "SOU"; level: string }>();
    for (const s of sites) {
      const k = `${s.zone_code}-${s.zone_type}`;
      if (!seen.has(k)) seen.set(k, { zone: s.zone_code, type: s.zone_type, level: s.in_force_today?.level ?? "aucune" });
    }
    return [...seen.values()].sort((a) => (a.type === "SOU" ? -1 : 1));
  }, [sites]);

  const choose = useCallback(
    (id: string) => {
      demo.signIn(id);
      clock.clearResult();
    },
    [demo, clock],
  );

  const isFarm = profileId === "ferme-vonne";
  const allocKey = today ? `${today}-${h === 0 ? 7 : h}` : "";
  const selDay = today ? addDays(today, sel) : null;
  const mainSite = sites[0]?.short_name ?? "my site";

  return (
    <div className={`home-dark relative h-[900px] min-w-[1280px] overflow-hidden ${inter.className}`}>
      <HomeHeader note={NOTE[profileId] ?? "Demo · summer 2022 replayed · fictitious business"} />

      <div className="absolute inset-x-0 top-[49px] flex justify-center">
        {sit ? <StatusPill text={sit.pill?.text ?? ""} level={sit.pill?.level} title={sit.detail} /> : <div className="h-[28px]" />}
      </div>
      <div className="absolute inset-x-0 top-[101px] px-[200px]">
        <Headline sentence={sit?.sentence ?? (error ? "The Nivo API does not answer." : null)} detail={sit ? `${sit.detail}\n\n${sit.uncertainty}` : error ?? undefined} loading={!sit} />
      </div>
      <div className="absolute inset-x-0 top-[180px] flex justify-center">
        <AskChat profileId={profileId} day={today ?? null} />
      </div>

      {/* left column: map, strip, profile */}
      <div className="absolute left-[57px] top-[258px] w-[calc(100%-57px-450px)] max-w-[933px]">
        <div className="relative ml-[9px] h-[414px] overflow-hidden rounded-[14px]">
          <div
            className="absolute inset-0"
            style={{
              WebkitMaskImage: "radial-gradient(ellipse 80% 78% at 50% 50%, #000 62%, transparent 100%)",
              maskImage: "radial-gradient(ellipse 80% 78% at 50% 50%, #000 62%, transparent 100%)",
            }}
          >
            {today && (
              <ParcelMap
                parcels={isFarm ? parcels : null}
                sites={mapSites}
                zone={zoneFeature}
                zoneInForce={zoneInForce}
                fitKey={`${profileId}-${clock.card?.profile_id}-${parcels ? 1 : 0}-${mapSites.length}`}
              />
            )}
          </div>
          <div className="pointer-events-none absolute inset-x-0 top-0 z-[450] h-[78px] bg-gradient-to-b from-[#0f1113]/90 to-transparent" />
          <div className="pointer-events-none absolute inset-x-0 bottom-0 z-[450] h-[52px] bg-gradient-to-t from-[#16191d]/90 to-transparent" />
          <div className="pointer-events-none absolute left-[17px] top-[13px] z-[500]">
            <p className="text-[14.5px] leading-[18px] text-[var(--h-text)] [text-shadow:0_1px_2px_rgba(0,0,0,.6)]">{PLACE[profileId]?.[0]}</p>
            <p className="mt-[2px] text-[11.5px] leading-[15px] text-[var(--h-text-2)] [text-shadow:0_1px_2px_rgba(0,0,0,.6)]">
              {PLACE[profileId]?.[1]}
              {h === 0 ? " (3-week outlook)" : ` (${h}-day horizon)`} · outline = in force today
            </p>
          </div>
          <div className="pointer-events-none absolute bottom-[7px] left-[16px] z-[500] flex items-center gap-[46px] text-[11px] text-[var(--h-text)]">
            <span>Wet</span>
            <span
              className="h-[3px] w-[106px] rounded-full"
              style={{ background: `linear-gradient(90deg, ${levelColor("aucune")}, ${levelColor("alerte")}, ${levelColor("alerte_renforcee")})` }}
            />
            <span className="-ml-[33px]">Dry</span>
          </div>
          <p className="pointer-events-none absolute bottom-[7px] right-[18px] z-[500] text-[10.5px] text-[var(--h-text-2)]">
            Basemap © Esri{isFarm ? " · Parcels © IGN RPG 2022" : " · Site position fictitious"}
          </p>
          <AlertsPanel result={clock.result} onClose={clock.clearResult} />
        </div>

        <div className="ml-[8px] mt-[35px] w-[912px] max-w-[calc(100%-8px)]">
          {today ? (
            <DayStrip
              today={today}
              days={days}
              selected={sel}
              onSelect={setSel}
              mode={mode}
              setMode={setMode}
              onBack={() => clock.move("back")}
              onForward={() => clock.move("forward")}
              onNextAlert={() => clock.move("next")}
              busy={clock.busy}
            />
          ) : (
            <p className="text-[13px] text-[var(--h-muted)]">{clock.error ? `Demo clock unavailable: ${clock.error}` : "Loading the demo clock…"}</p>
          )}
        </div>
      </div>

      <div className="absolute bottom-[68px] left-[57px]">
        <ProfileButton onClick={() => setDialog(true)} />
      </div>

      {/* right column: activity feed and rules */}
      <aside className="absolute right-[56px] top-[244px] w-[239px]">
        {today && (
          <>
            <ActivityFeed situation={sit0} feed={feed} profileId={profileId} today={today} mainSite={mainSite} />
            <div className="mt-[6px]">
              <RulesPanel
                allocation={alloc[allocKey]}
                lines={lines}
                use={USE[profileId] ?? "irrigation_agricole"}
                day={selDay ?? today}
                horizon={h}
                loading={!alloc[allocKey]}
              />
            </div>
          </>
        )}
      </aside>

      <ProfileDialog open={dialog} onClose={() => setDialog(false)} profileId={profileId} onChoose={choose} />
    </div>
  );
}
