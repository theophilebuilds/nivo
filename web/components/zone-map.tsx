"use client";

import "leaflet/dist/leaflet.css";
import { GeoJSON, MapContainer, TileLayer } from "react-leaflet";

import { IN_FORCE, dryColor } from "@/lib/dryness";

function pct(p: number | null | undefined) {
  return p === null || p === undefined ? "?" : `${Math.round(p * 100)} %`;
}

export default function ZoneMap({ zones }: { zones: any }) {
  return (
    <MapContainer center={[46.65, 0.4]} zoom={9} className="h-[560px] w-full rounded-md border">
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      <GeoJSON
        key={`${zones.today}-${zones.features?.length}`}
        data={zones}
        style={(f: any) => {
          const p = f?.properties ?? {};
          const inf = IN_FORCE[p.in_force_today?.level] ?? IN_FORCE.aucune;
          return {
            fillColor: dryColor(p.dryness),
            fillOpacity: 0.75,
            color: "#111827",
            weight: inf.weight,
            dashArray: inf.dash,
          };
        }}
        onEachFeature={(f: any, layer) => {
          const p = f.properties;
          const inf = p.in_force_today ?? {};
          const label = IN_FORCE[inf.level]?.label;
          const short = IN_FORCE[inf.level]?.short;
          if (short) {
            layer.bindTooltip(short, { permanent: true, direction: "center", className: "zone-label" });
          }
          const fc = p.forecast ?? {};
          const order = inf.order ? ` — arrêté ${inf.order.numero ?? ""}` : "";
          layer.bindPopup(
            `<b>${p.name ?? p.zone_id}</b><br/>` +
              `<b>En vigueur</b> (${p.today}) : ${label || "aucune restriction"}${order}<br/>` +
              (p.has_thresholds
                ? `<b>Prévision 21 j</b> : ${fc.level ?? "?"} · P(≥ alerte) ${pct(fc.p_ge_alerte)} · P(crise) ${pct(fc.p_ge_crise)}<br/>` +
                  `<span style="color:#6b7280">${fc.uncertainty ?? ""}</span>`
                : `<b>Prévision</b> : aucune — ${p.thresholds_reason ?? "pas de seuil dans l'arrêté-cadre"}`)
          );
        }}
      />
    </MapContainer>
  );
}
