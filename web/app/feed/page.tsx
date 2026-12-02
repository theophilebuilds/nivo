"use client";

import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { SampleBadge } from "@/components/sample-badge";
import { DEMO_TODAY, getJSON } from "@/lib/api";

// The 3 demo profiles (FICTITIOUS, src/assistant/demo_profiles.json). The feed itself comes from GET /feed.
const PROFILES = [
  { id: "ferme-vonne", label: "EARL des Grands Champs (exploitation irrigante)" },
  { id: "golf-clain", label: "Golf du Clain" },
  { id: "usine-boivre", label: "Laiterie de la Boivre (site industriel)" },
];
const WINDOWS = [30, 90];

const fmtDate = (iso?: string | null) => (iso ? iso.split("-").reverse().join("/") : "?");

function InForceItem({ it }: { it: any }) {
  const o = it.order ?? {};
  return (
    <Card size="sm" className="bg-muted/60">
      <CardContent className="space-y-1.5 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="secondary">En vigueur</Badge>
          <span className="text-xs text-muted-foreground">{fmtDate(it.date)} · arrêté publié (VigiEau)</span>
        </div>
        <p className="font-medium">{it.title}</p>
        <p className="text-xs text-muted-foreground">
          Arrêté{" "}
          {o.pdf ? (
            <a className="underline underline-offset-2" href={o.pdf} target="_blank" rel="noreferrer">
              {o.numero}
            </a>
          ) : (
            o.numero
          )}
          {o.ended ? `, terminé le ${fmtDate(o.date_fin)}` : `, depuis le ${fmtDate(o.date_debut)}`}
          {!o.ended && o.date_fin ? ` jusqu'au ${fmtDate(o.date_fin)}` : ""} · {o.article ?? o.article_note}
        </p>
        <p className="text-xs text-muted-foreground">
          Site : {(it.sites ?? [it.site]).map((s: any) => s?.name).join(", ")} · {it.zone_type_label} · données du{" "}
          {fmtDate(it.data_date)}
        </p>
      </CardContent>
    </Card>
  );
}

function ForecastItem({ it }: { it: any }) {
  const f = it.forecast ?? {};
  return (
    <Card size="sm" className="border-l-2 border-l-primary/60 bg-primary/5">
      <CardContent className="space-y-1.5 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <Badge>Prévision Nivo</Badge>
          <span className="text-xs text-muted-foreground">
            {fmtDate(it.date)} · notre modèle, pas une restriction en vigueur
          </span>
        </div>
        <p className="font-medium">{it.title}</p>
        <p className="text-xs text-muted-foreground">
          Émise le {fmtDate(f.issued_on)} pour les {f.horizon_days} jours suivants (jusqu&apos;au{" "}
          {fmtDate(f.target_date)}) · mesures du {fmtDate(it.data_date)}
        </p>
        <p className="text-xs text-muted-foreground">Incertitude : {it.uncertainty}</p>
        <p className="text-xs text-muted-foreground">
          Sites : {(it.sites ?? [it.site]).map((s: any) => s?.name).join(", ")}
        </p>
      </CardContent>
    </Card>
  );
}

export default function FeedPage() {
  const [profile, setProfile] = useState(PROFILES[0].id);
  const [today, setToday] = useState(DEMO_TODAY);
  const [days, setDays] = useState(30);
  const [feed, setFeed] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!/^2022-\d\d-\d\d$/.test(today)) return;
    setError(null);
    setFeed(null);
    getJSON(`/feed?profile_id=${profile}&today=${today}&days=${days}`)
      .then(setFeed)
      .catch((e) => setError(String(e)));
  }, [profile, today, days]);

  return (
    <div className="space-y-5">
      <div>
        <div className="flex items-center gap-3">
          <h1 className="text-2xl font-semibold">Fil d&apos;actualité</h1>
          <SampleBadge sample={feed?.sample} />
        </div>
        <p className="mt-1 text-sm text-muted-foreground">
          Ce qui a changé pour les sites du profil, du plus récent au plus ancien : changements de niveau en vigueur
          (arrêtés publiés) et changements de notre prévision (avec son incertitude). Les mêmes éléments partent en
          alerte WhatsApp sur le téléphone de démo.
        </p>
        <p className="mt-1 text-xs text-muted-foreground">
          Profils de démonstration fictifs (entreprises et sites inventés). « Aujourd&apos;hui » rejoue l&apos;été 2022.
        </p>
      </div>

      <div className="flex flex-wrap items-end gap-4">
        <label className="flex min-w-0 flex-col gap-1 text-xs text-muted-foreground">
          Profil (fictif)
          <select
            className="h-8 w-[min(100%,24rem)] max-w-full rounded-lg border bg-background px-2 text-sm text-foreground"
            value={profile}
            onChange={(e) => setProfile(e.target.value)}
          >
            {PROFILES.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted-foreground">
          Aujourd&apos;hui (2022)
          <input
            type="date"
            className="h-8 rounded-lg border bg-background px-2 text-sm text-foreground"
            min="2022-01-02"
            max="2022-12-31"
            value={today}
            onChange={(e) => e.target.value && setToday(e.target.value)}
          />
        </label>
        <div className="flex flex-col gap-1 text-xs text-muted-foreground">
          Période
          <div className="flex gap-1">
            {WINDOWS.map((x) => (
              <Button key={x} size="sm" variant={x === days ? "default" : "outline"} onClick={() => setDays(x)}>
                {x} jours
              </Button>
            ))}
          </div>
        </div>
      </div>

      {error && <p className="text-sm text-destructive">API injoignable : {error}</p>}
      {!feed && !error && <p className="text-sm text-muted-foreground">Chargement…</p>}

      {feed && (
        <div className="space-y-3">
          <p className="text-xs text-muted-foreground">
            {feed.items.length} changement{feed.items.length > 1 ? "s" : ""} du {fmtDate(feed.window?.from)} au{" "}
            {fmtDate(feed.window?.to)} · {feed.sites?.map((s: any) => `${s.name} → ${s.zone_name} (${s.zone_type})`).join(" · ")}
          </p>
          {feed.items.length === 0 && (
            <p className="text-sm text-muted-foreground">Aucun changement sur cette période.</p>
          )}
          {feed.items.map((it: any) =>
            it.kind === "forecast_change" ? <ForecastItem key={it.id} it={it} /> : <InForceItem key={it.id} it={it} />,
          )}
          <p className="text-xs text-muted-foreground">Règle : {feed.rule}</p>
        </div>
      )}
    </div>
  );
}
