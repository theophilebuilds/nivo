"use client";

import dynamic from "next/dynamic";
import { useEffect, useState } from "react";
import { SampleBadge } from "@/components/sample-badge";
import { getJSON } from "@/lib/api";

const ZoneMap = dynamic(() => import("@/components/zone-map"), { ssr: false });

export default function MapPage() {
  const [zones, setZones] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getJSON("/zones").then(setZones).catch((e) => setError(String(e)));
  }, []);

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <h1 className="text-2xl font-semibold">Map</h1>
        <SampleBadge sample={zones?.sample} />
      </div>
      <p className="text-sm text-muted-foreground">Alert zones, restriction level in force today, and forecast.</p>
      {error && <p className="text-sm text-destructive">API unreachable: {error}</p>}
      {zones && <ZoneMap zones={zones} />}
    </div>
  );
}
