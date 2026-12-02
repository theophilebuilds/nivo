"use client";

import dynamic from "next/dynamic";
import { useEffect, useState } from "react";
import { SampleBadge } from "@/components/sample-badge";
import { DEMO_TODAY, getJSON } from "@/lib/api";
import { DRY_STOPS, IN_FORCE, NO_FORECAST } from "@/lib/dryness";

const ZoneMap = dynamic(() => import("@/components/zone-map"), { ssr: false });

export default function MapPage() {
  const [zones, setZones] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getJSON(`/zones?today=${DEMO_TODAY}`).then(setZones).catch((e) => setError(String(e)));
  }, []);

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <h1 className="text-2xl font-semibold">Map</h1>
        <SampleBadge sample={zones?.sample} />
      </div>
      <p className="text-sm text-muted-foreground">
        Colour = our forecast for the next 21 days (redder = drier). Outline and label = the restriction in force today.
      </p>
      {error && <p className="text-sm text-destructive">API unreachable: {error}</p>}
      {zones && <ZoneMap zones={zones} />}
      <div className="flex flex-wrap gap-8 text-xs text-muted-foreground">
        <div className="space-y-1">
          <p className="font-medium text-foreground">Forecast, 21 days (fill)</p>
          <div className="flex items-center gap-2">
            <span>dry risk low</span>
            <span className="flex">
              {DRY_STOPS.map((c) => <span key={c} className="h-3 w-6" style={{ background: c }} />)}
            </span>
            <span>high</span>
            <span className="ml-3 inline-block h-3 w-6 border" style={{ background: NO_FORECAST }} />
            <span>no forecast (no threshold in the framework order)</span>
          </div>
        </div>
        <div className="space-y-1">
          <p className="font-medium text-foreground">In force today (outline)</p>
          <div className="flex items-center gap-3">
            {Object.entries(IN_FORCE).map(([k, v]) => (
              <span key={k} className="flex items-center gap-1">
                <svg width="22" height="10"><line x1="0" y1="5" x2="22" y2="5" stroke="#111827" strokeWidth={v.weight} strokeDasharray={v.dash} /></svg>
                {v.short ? `${v.short} = ${v.label}` : "none"}
              </span>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
