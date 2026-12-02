"use client";

import { useEffect, useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { SampleBadge } from "@/components/sample-badge";
import { getJSON } from "@/lib/api";

export default function FeedPage() {
  const [feed, setFeed] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getJSON("/feed").then(setFeed).catch((e) => setError(String(e)));
  }, []);

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <h1 className="text-2xl font-semibold">Feed</h1>
        <SampleBadge sample={feed?.sample} />
      </div>
      <p className="text-sm text-muted-foreground">Restriction and forecast changes for your parcels, newest first.</p>
      {error && <p className="text-sm text-destructive">API unreachable: {error}</p>}
      {feed?.items?.map((it: any) => (
        <Card key={it.id}>
          <CardHeader className="flex flex-row items-center gap-2 space-y-0">
            <Badge>{it.kind === "forecast_change" ? "Forecast" : "In force"}</Badge>
            <CardTitle className="text-base">{it.title}</CardTitle>
          </CardHeader>
          <CardContent className="text-sm text-muted-foreground">
            Zone {it.zone_id}
            {it.order && <> · {it.order.title}, {it.order.article}</>}
            {it.forecast && <> · uncertainty: {it.forecast.uncertainty}</>}
            {" · data date: "}{it.data_date ?? "unknown"}
          </CardContent>
        </Card>
      ))}
    </div>
  );
}
