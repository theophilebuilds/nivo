"use client";

import "leaflet/dist/leaflet.css";
import { GeoJSON, MapContainer, TileLayer } from "react-leaflet";

const LEVEL_OPACITY: Record<string, number> = { vigilance: 0.15, alerte: 0.35, alerte_renforcee: 0.55, crise: 0.8 };

export default function ZoneMap({ zones }: { zones: any }) {
  return (
    <MapContainer center={[46.35, -0.2]} zoom={9} className="h-[520px] w-full rounded-md border">
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      <GeoJSON
        key={JSON.stringify(zones).length}
        data={zones}
        style={(f: any) => ({
          color: "var(--primary)",
          weight: 1.5,
          fillColor: "var(--primary)",
          fillOpacity: LEVEL_OPACITY[f?.properties?.in_force_today?.level] ?? 0.1,
        })}
        onEachFeature={(f: any, layer) => {
          const p = f.properties;
          layer.bindPopup(
            `<b>${p.name}</b><br/>In force today: ${p.in_force_today?.level ?? "unknown"}<br/>` +
              `Forecast (${p.forecast?.horizon_days ?? "?"} d): ${p.forecast?.level ?? "unknown"} — ${p.forecast?.uncertainty ?? ""}`
          );
        }}
      />
    </MapContainer>
  );
}
