"use client";

// The business's own map. Farm: its real RPG 2022 parcels (web/public/demo/parcels-ferme.geojson). Golf: its site.
// Encoding (same rule as the main map): FILL = the Nivo FORECAST for the selected day (wet -> dry colours of the home);
// the level IN FORCE today = the parcel / zone OUTLINE (width, dash) and the short label V / A / AR / C. Basemap: the
// one the app already uses (Esri World Light Gray Canvas).
import "leaflet/dist/leaflet.css";
import L from "leaflet";
import { useEffect, useMemo } from "react";
import { CircleMarker, GeoJSON, MapContainer, Pane, TileLayer, Tooltip, useMap } from "react-leaflet";

import { IN_FORCE } from "@/lib/dryness";
import { LEVEL_SHORT, levelColor } from "@/lib/home";

export type MapSite = {
  parcel_id: string;
  name: string;
  lon: number;
  lat: number;
  fill: string | null; // forecast level for the selected day (null = no forecast)
  inForce: string; // level in force today for the site's water type
};

function Fit({ bounds, nonce }: { bounds: L.LatLngBounds | null; nonce: string }) {
  const map = useMap();
  useEffect(() => {
    const t = window.setTimeout(() => {
      map.invalidateSize();
      if (bounds?.isValid()) map.fitBounds(bounds, { paddingTopLeft: [24, 40], paddingBottomRight: [300, 24] }); // right side kept free for the alerts panel
    }, 50);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nonce]);
  return null;
}

export default function ParcelMap({
  parcels,
  sites,
  zone,
  zoneInForce,
  fitKey,
}: {
  parcels: any | null; // FeatureCollection of the farm's parcels (property parcel_id), or null (golf)
  sites: MapSite[];
  zone: any | null; // the alert zone feature (outline only)
  zoneInForce: string;
  fitKey: string;
}) {
  const byId = useMemo(() => Object.fromEntries(sites.map((s) => [s.parcel_id, s])), [sites]);
  const bounds = useMemo(() => {
    if (parcels?.features?.length) return L.geoJSON(parcels).getBounds().pad(0.15);
    if (sites.length) {
      const b = L.latLngBounds(sites.map((s) => [s.lat, s.lon] as [number, number]));
      return b.pad(0.5).extend(L.latLng(b.getNorth() + 0.02, b.getEast() + 0.03)).extend(L.latLng(b.getSouth() - 0.02, b.getWest() - 0.03));
    }
    return null;
  }, [parcels, sites]);
  const sig = sites.map((s) => `${s.parcel_id}:${s.fill}:${s.inForce}`).join("|");
  const zinf = IN_FORCE[zoneInForce] ?? IN_FORCE.aucune;

  return (
    <MapContainer
      center={[46.47, 0.17]}
      zoom={14}
      zoomControl={false}
      attributionControl={false}
      zoomSnap={1}
      scrollWheelZoom={false}
      className="h-full w-full"
    >
      <TileLayer
        url="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}"
        maxZoom={16}
      />
      <Fit bounds={bounds} nonce={fitKey} />
      {zone && (
        <GeoJSON
          key={`zone-${zone.properties?.zone_id}-${zoneInForce}`}
          data={zone}
          interactive={false}
          style={() => ({ fill: false, color: "#1f2937", weight: Math.max(zinf.weight, 1.5), dashArray: zinf.dash ?? undefined, opacity: 0.7 })}
        />
      )}
      {parcels && (
        <GeoJSON
          key={`parcels-${sig}`}
          data={parcels}
          style={(f: any) => {
            const s = byId[f?.properties?.parcel_id];
            const inf = IN_FORCE[s?.inForce ?? "aucune"] ?? IN_FORCE.aucune;
            return {
              fillColor: levelColor(s?.fill),
              fillOpacity: 0.78,
              color: "#111827",
              weight: Math.max(inf.weight, 1.25),
              dashArray: inf.dash ?? undefined,
              opacity: 0.95,
            };
          }}
          onEachFeature={(f: any, lyr) => {
            const s = byId[f.properties.parcel_id];
            const short = LEVEL_SHORT[s?.inForce ?? "aucune"];
            lyr.bindTooltip(`${f.properties.name}${short ? ` · ${short}` : ""}`, {
              permanent: true,
              direction: "right",
              offset: [22, 0],
              className: "parcel-label",
            });
          }}
        />
      )}
      {!parcels && (
        <Pane name="sites" style={{ zIndex: 650 }}>
          {sites.map((s) => {
            const inf = IN_FORCE[s.inForce] ?? IN_FORCE.aucune;
            const short = LEVEL_SHORT[s.inForce];
            return (
              <CircleMarker
                key={`${s.parcel_id}-${sig}`}
                center={[s.lat, s.lon]}
                radius={16}
                pathOptions={{
                  fillColor: levelColor(s.fill),
                  fillOpacity: 0.85,
                  color: "#111827",
                  weight: Math.max(inf.weight, 1.5),
                  dashArray: inf.dash ?? undefined,
                }}
              >
                <Tooltip permanent direction="bottom" offset={[0, 16]} className="parcel-label">
                  {s.name}
                  {short ? ` · ${short}` : ""}
                </Tooltip>
              </CircleMarker>
            );
          })}
        </Pane>
      )}
    </MapContainer>
  );
}
