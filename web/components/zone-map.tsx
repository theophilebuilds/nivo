"use client";

// Map of the alert zones. Encoding (decision 2026-12-02): fill = FORECAST only (white -> red, redder = drier);
// the level IN FORCE is the outline (width/dash) + a label V / A / AR / C, never the fill. The open zone gets an
// outline in the accent colour. Sites of the signed-in (fictitious) business are pinned on top.
import "leaflet/dist/leaflet.css";
import L from "leaflet";
import { useEffect, useMemo } from "react";
import { CircleMarker, GeoJSON, MapContainer, Pane, TileLayer, Tooltip, ZoomControl, useMap } from "react-leaflet";

import type { Site } from "@/lib/demo";
import { IN_FORCE, dryColor, drynessAt } from "@/lib/dryness";

export type InForceByZone = Record<string, { zone_type: string; level: string }[]>;

// Neighbouring départements, as plain map labels (approximate centres, for orientation only).
const NEIGHBOURS: [string, number, number][] = [
  ["Indre-et-Loire (37)", 47.22, 0.68],
  ["Maine-et-Loire (49)", 47.12, -0.32],
  ["Deux-Sèvres (79)", 46.5, -0.38],
  ["Charente (16)", 45.86, 0.22],
  ["Haute-Vienne (87)", 46.0, 1.3],
  ["Indre (36)", 46.72, 1.45],
];

export const ACCENT = "#1d4ed8";

export function levelOf(byType: { zone_type: string; level: string }[] | undefined, layer: string): string {
  return byType?.find((x) => x.zone_type === layer)?.level ?? "aucune";
}

function Fit({ zones, sites, mode, nonce }: { zones: any; sites: Site[]; mode: "departement" | "sites"; nonce: number }) {
  const map = useMap();
  useEffect(() => {
    const fit = () => {
      map.invalidateSize();
      if (mode === "sites" && sites.length) {
        const lat = sites.reduce((s, x) => s + x.lat, 0) / sites.length;
        const lon = sites.reduce((s, x) => s + x.lon, 0) / sites.length;
        map.setView([lat, lon], 9);
        return;
      }
      const b = L.geoJSON(zones).getBounds();
      if (b.isValid()) map.fitBounds(b, { padding: [12, 12] });
    };
    const t = window.setTimeout(fit, 50); // after the layout has given the container its final size
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nonce, mode]);
  return null;
}

export default function ZoneMap({
  zones,
  h,
  layer,
  inForce,
  sites,
  selected,
  onSelect,
  fitMode = "departement",
  fitNonce = 0,
}: {
  zones: any;
  h: number;
  layer: "SOU" | "SUP";
  inForce: InForceByZone; // level in force per zone and type on the day the outlines show
  sites: Site[];
  selected: string | null;
  onSelect: (code: string) => void;
  fitMode?: "departement" | "sites";
  fitNonce?: number;
}) {
  const fillH = h > 0 ? h : 0; // past days and today: the fill stays the forecast made on "today" (21 days)
  const outlineSig = zones.features.map((f: any) => levelOf(inForce[f.properties.zone_id], layer)).join(",");
  const key = `${zones.today}-${fillH}-${layer}-${outlineSig}`;
  const selectedFeature = useMemo(
    () => zones.features.find((f: any) => f.properties.zone_id === selected) ?? null,
    [zones, selected],
  );

  return (
    <MapContainer center={[46.6, 0.45]} zoom={8} zoomControl={false} zoomSnap={0.25} className="h-full w-full">
      <TileLayer
        attribution="Fond de carte &copy; Esri (World Light Gray Canvas)"
        url="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}"
        maxZoom={16}
      />
      <ZoomControl position="topright" />
      <Fit zones={zones} sites={sites} mode={fitMode} nonce={fitNonce} />

      {/* 1. forecast fill + white halo under the in-force outline (a thick outline stays visible on dark red) */}
      <GeoJSON
        key={`fill-${key}`}
        data={zones}
        interactive={false}
        style={(f: any) => {
          const p = f?.properties ?? {};
          const inf = IN_FORCE[levelOf(inForce[p.zone_id], layer)] ?? IN_FORCE.aucune;
          return {
            fillColor: dryColor(drynessAt(p, fillH)),
            fillOpacity: 0.8,
            color: "#ffffff",
            weight: inf.weight + 2,
            opacity: 0.9,
          };
        }}
      />
      {/* 2. in-force outline + label, clickable */}
      <GeoJSON
        key={`line-${key}`}
        data={zones}
        style={(f: any) => {
          const p = f?.properties ?? {};
          const inf = IN_FORCE[levelOf(inForce[p.zone_id], layer)] ?? IN_FORCE.aucune;
          return { fill: true, fillOpacity: 0, color: "#111827", weight: inf.weight, dashArray: inf.dash };
        }}
        onEachFeature={(f: any, lyr) => {
          const p = f.properties;
          const short = IN_FORCE[levelOf(inForce[p.zone_id], layer)]?.short;
          if (short) lyr.bindTooltip(short, { permanent: true, direction: "center", className: "zone-label" });
          lyr.on("click", () => onSelect(p.zone_id));
          lyr.on("mouseover", (e: any) => e.target.setStyle({ fillOpacity: 0.08, fillColor: "#111827" }));
          lyr.on("mouseout", (e: any) => e.target.setStyle({ fillOpacity: 0 }));
        }}
      />
      {/* 3. the open zone, in the accent colour (a thick black outline means "crise in force") */}
      {selectedFeature && (
        <GeoJSON
          key={`sel-${selected}`}
          data={selectedFeature}
          interactive={false}
          style={() => ({ fill: false, color: ACCENT, weight: 4, opacity: 1 })}
        />
      )}

      <Pane name="labels" style={{ zIndex: 640 }}>
        {NEIGHBOURS.map(([name, lat, lon]) => (
          <CircleMarker key={name} center={[lat, lon]} radius={0} stroke={false} interactive={false}>
            <Tooltip permanent direction="center" className="dept-label">
              {name}
            </Tooltip>
          </CircleMarker>
        ))}
      </Pane>
      <Pane name="sites" style={{ zIndex: 650 }}>
        {sites.map((s, i) => (
          <CircleMarker
            key={s.parcel_id}
            center={[s.lat, s.lon]}
            radius={7}
            pathOptions={{ color: "#111827", weight: 3, fillColor: "#ffffff", fillOpacity: 1 }}
            eventHandlers={{ click: () => s.zones[0] && onSelect(s.zones[0].code) }}
          >
            <Tooltip
              permanent
              direction={sites.length > 1 ? (i % 2 ? "bottom" : "top") : "right"}
              offset={sites.length > 1 ? [0, i % 2 ? 8 : -8] : [8, 0]}
              className="site-label"
            >
              {s.short_name}
            </Tooltip>
          </CircleMarker>
        ))}
      </Pane>
    </MapContainer>
  );
}
