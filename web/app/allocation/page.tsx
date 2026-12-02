"use client";

import { useEffect, useMemo, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { getJSON } from "@/lib/api";
import { useDemo } from "@/lib/demo";

// Water allocation view (GET /allocation): per zone and water use, what is allowed in force TODAY and at the
// FORECAST date, kept visibly apart, with the 2022 BNPE withdrawal volumes. Everything is computed by code.

const DEFAULT_ZONE = "75_86_0012|SOU";
const HORIZONS = [7, 14, 21] as const;

const LEVEL_FR: Record<string, string> = {
  aucune: "aucune restriction", vigilance: "vigilance", alerte: "alerte",
  alerte_renforcee: "alerte renforcée", crise: "crise",
};

const fmtDate = (iso?: string | null) => (iso ? iso.split("-").reverse().join("/") : "?");
const fmtVol = (v: number | null | undefined) =>
  v === null || v === undefined ? "—" : `${Math.round(v).toLocaleString("fr-FR")}`;
const pct = (p: number | null | undefined) => (p === null || p === undefined ? "n.d." : `${Math.round(p * 100)} %`);

function MeasureBadge({ measure }: { measure: string | null }) {
  if (measure === "interdit") return <Badge variant="destructive">interdit</Badge>;
  if (measure === "restreint") return <Badge>restreint</Badge>;
  if (measure === "sensibilisation") return <Badge variant="secondary">sensibilisation</Badge>;
  if (measure === "autorise") return <Badge variant="outline">autorisé</Badge>;
  if (measure === "aucune_restriction") return <Badge variant="outline">aucune restriction</Badge>;
  if (measure === "selon_usage") return <Badge variant="outline">selon l&apos;usage</Badge>;
  return null;
}

function Side({ b }: { b: any }) {
  if (b.measure === "selon_usage") {
    // Public network: one measure per use of tap water, never one strictest badge for the whole row.
    return (
      <div className="max-w-[22rem] space-y-1 whitespace-normal">
        <MeasureBadge measure="selon_usage" />
        {b.by_measure?.map((g: any) => (
          <div key={g.measure} className="flex items-start gap-1.5 text-xs">
            <span className="shrink-0"><MeasureBadge measure={g.measure} /></span>
            <span>{g.uses.join(", ")}</span>
          </div>
        ))}
      </div>
    );
  }
  const showSummary = b.summary && !["interdit", "autorisé", "aucune restriction"].includes(b.summary);
  return (
    <div className="max-w-[22rem] space-y-1 whitespace-normal">
      <div className="flex flex-wrap items-center gap-1.5">
        <MeasureBadge measure={b.measure} />
        {b.measure === null && <span className="text-xs italic text-muted-foreground">{b.summary}</span>}
      </div>
      {b.measure !== null && showSummary && <p className="text-xs">{b.summary}</p>}
      {b.strictest_from === "règle générale (tous prélèvements)" && (
        <p className="text-[11px] text-muted-foreground">mesure la plus stricte : règle générale (tous prélèvements)</p>
      )}
      {b.period_to_check?.length > 0 && (
        <p className="text-[11px] text-muted-foreground">période à vérifier : {b.period_to_check.join(", ")}</p>
      )}
    </div>
  );
}

function Articles({ arts }: { arts: any[] }) {
  if (!arts?.length) return <span className="text-xs text-muted-foreground">—</span>;
  const short = (a: string) => (a.length > 28 ? a.slice(0, 27) + "…" : a);
  const shown = arts.slice(0, 3);
  return (
    <div className="max-w-[14rem] space-y-0.5 whitespace-normal text-[11px] leading-tight text-muted-foreground">
      {shown.map((a, i) => (
        <div key={i} title={`${a.article} — arrêté ${a.doc_numero}, p. ${a.page}`}>
          {short(a.article)} <span className="opacity-70">(p. {a.page})</span>
        </div>
      ))}
      {arts.length > 3 && (
        <div title={arts.slice(3).map((a) => `${a.article} (p. ${a.page})`).join("\n")}>+ {arts.length - 3} autres</div>
      )}
      <div className="opacity-70">arrêté {arts[0].doc_numero}</div>
    </div>
  );
}

const CHANGE_STYLE: Record<string, string> = {
  "plus strict": "text-destructive font-medium",
  "moins strict": "text-primary font-medium",
  identique: "text-muted-foreground",
};

export default function AllocationPage() {
  const { today, profile } = useDemo(); // shared demo "today" and profile (top bar)
  const [h, setH] = useState<number>(21);
  const [zoneKey, setZoneKey] = useState<string>(DEFAULT_ZONE);

  // start on the zone of the signed-in profile's first site
  useEffect(() => {
    const z = profile?.sites[0]?.zones[0];
    if (z) setZoneKey(`${z.code}|${z.type}`);
  }, [profile]);
  const [data, setData] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setError(null);
    getJSON(`/allocation?today=${today}&h=${h}`).then(setData).catch((e) => setError(String(e)));
  }, [today, h]);

  const zone = useMemo(
    () => data?.zones?.find((z: any) => `${z.zone_code}|${z.zone_type}` === zoneKey),
    [data, zoneKey],
  );
  const fc = zone?.forecast;
  const inf = zone?.in_force_today;
  const notes: string[] = useMemo(() => {
    const s = new Set<string>();
    zone?.uses?.forEach((u: any) => u.volume_note && s.add(u.volume_note));
    return [...s];
  }, [zone]);

  const todayHead = "bg-muted";
  const fcHead = "bg-primary/10";
  const sep = "border-l-2 border-l-primary/40";

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-semibold">Allocation</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Ce qui est permis pour chaque usage de l&apos;eau dans une zone d&apos;alerte de la Vienne : en vigueur
          aujourd&apos;hui (arrêté publié) et à la date de prévision (notre modèle), avec les volumes prélevés en 2022.
        </p>
      </div>

      <div className="flex flex-wrap items-end gap-4">
        <label className="flex min-w-0 flex-col gap-1 text-xs text-muted-foreground">
          Zone d&apos;alerte
          <select
            className="h-8 w-[min(100%,28rem)] max-w-full rounded-lg border bg-background px-2 text-sm text-foreground"
            value={zoneKey}
            onChange={(e) => setZoneKey(e.target.value)}
          >
            {data?.zones?.map((z: any) => (
              <option key={`${z.zone_code}|${z.zone_type}`} value={`${z.zone_code}|${z.zone_type}`}>
                {z.zone_code} {z.zone_type} — {z.name}
              </option>
            )) ?? <option value={DEFAULT_ZONE}>{DEFAULT_ZONE.replace("|", " ")}</option>}
          </select>
        </label>
        <div className="flex flex-col gap-1 text-xs text-muted-foreground">
          Horizon de prévision
          <div className="flex gap-1">
            {HORIZONS.map((x) => (
              <Button key={x} size="sm" variant={x === h ? "default" : "outline"} onClick={() => setH(x)}>
                {x} jours
              </Button>
            ))}
          </div>
        </div>
      </div>

      {error && <p className="text-sm text-destructive">API injoignable : {error}</p>}
      {!data && !error && <p className="text-sm text-muted-foreground">Chargement…</p>}

      {zone && (
        <div className="grid gap-3 sm:grid-cols-2">
          <Card size="sm" className="bg-muted/60">
            <CardContent className="space-y-1 text-sm">
              <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                En vigueur aujourd&apos;hui · {fmtDate(data.today)}
              </p>
              <p className="text-base font-semibold">{LEVEL_FR[inf.level] ?? inf.level}</p>
              <p className="text-xs text-muted-foreground">
                {inf.order
                  ? <>arrêté {inf.order.numero}, depuis le {fmtDate(inf.order.date_debut)}{inf.order.date_fin ? ` jusqu'au ${fmtDate(inf.order.date_fin)}` : ""}</>
                  : "aucun arrêté de restriction en vigueur"}
                {" "}· source VigiEau 2022 · {zone.zone_type_label}
              </p>
            </CardContent>
          </Card>
          <Card size="sm" className="bg-primary/10">
            <CardContent className="space-y-1 text-sm">
              <p className="text-xs font-medium uppercase tracking-wide text-primary">
                Prévision · {fmtDate(data.forecast_date)} (dans {data.h} jours)
              </p>
              {fc.has_forecast ? (
                <>
                  <p className="text-base font-semibold">
                    {LEVEL_FR[fc.level] ?? fc.level}{" "}
                    <span className="text-sm font-normal text-muted-foreground">probabilité {pct(fc.probability)}</span>
                  </p>
                  <p className="text-xs text-muted-foreground">
                    niveau le plus probable selon notre modèle (pas une décision du préfet) · mesures du {fmtDate(fc.data_date)}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    une prévision par zone : même niveau prévu pour les eaux superficielles (SUP) et souterraines (SOU)
                  </p>
                </>
              ) : (
                <p className="text-xs text-muted-foreground">{fc.note}</p>
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {zone && (
        <Table className="border">
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead rowSpan={2} className="align-bottom">Usage</TableHead>
              <TableHead colSpan={2} className={`${todayHead} text-center`}>
                En vigueur aujourd&apos;hui ({fmtDate(data.today)})
              </TableHead>
              <TableHead colSpan={3} className={`${fcHead} ${sep} text-center text-primary`}>
                Prévision ({fmtDate(data.forecast_date)}
                {fc.has_forecast ? `, ${LEVEL_FR[fc.level] ?? fc.level}, probabilité ${pct(fc.probability)}` : ", pas de prévision"})
              </TableHead>
              <TableHead colSpan={2} className="border-l text-center">Volumes 2022 (m³)¹</TableHead>
            </TableRow>
            <TableRow className="hover:bg-transparent">
              <TableHead className={todayHead}>Mesure</TableHead>
              <TableHead className={todayHead}>Articles</TableHead>
              <TableHead className={`${fcHead} ${sep}`}>Mesure</TableHead>
              <TableHead className={fcHead}>Articles</TableHead>
              <TableHead className={fcHead}>Évolution</TableHead>
              <TableHead className="border-l text-right">Prélevé</TableHead>
              <TableHead className="text-right">Soumis à la mesure prévue²</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {zone.uses.map((u: any) => (
              <TableRow key={u.use} className="align-top">
                <TableCell className="max-w-[11rem] whitespace-normal align-top font-medium">{u.label}</TableCell>
                <TableCell className="bg-muted/40 align-top"><Side b={u.today} /></TableCell>
                <TableCell className="bg-muted/40 align-top"><Articles arts={u.today.articles} /></TableCell>
                <TableCell className={`bg-primary/5 ${sep} align-top`}><Side b={u.forecast} /></TableCell>
                <TableCell className="bg-primary/5 align-top"><Articles arts={u.forecast.articles} /></TableCell>
                <TableCell className={`bg-primary/5 align-top text-xs ${CHANGE_STYLE[u.change] ?? "text-muted-foreground"}`}>
                  {u.change}
                </TableCell>
                <TableCell className="border-l text-right align-top tabular-nums">{fmtVol(u.volume_2022_m3)}</TableCell>
                <TableCell className="text-right align-top tabular-nums">
                  {u.volume_2022_m3 === null ? "—" : u.volume_affected_by_forecast_m3 === null ? "non chiffré" : fmtVol(u.volume_affected_by_forecast_m3)}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}

      {data && (
        <div className="space-y-1.5 text-xs text-muted-foreground">
          <p>
            <span className="font-medium text-foreground">Incertitude de la prévision.</span> {data.uncertainty}
          </p>
          <p>
            ¹ Source : {data.volume_source ?? "volumes BNPE non disponibles"} (prélèvements déclarés, points BNPE
            situés dans la zone et le type d&apos;eau). La BNPE ne distingue que l&apos;irrigation, l&apos;industrie et les
            activités économiques (golfs, stations de lavage… y sont comptés, non séparés) et l&apos;eau potable ; « — » =
            usage non distingué dans la BNPE.
          </p>
          <p>
            ² Volume annuel 2022 des prélèvements soumis à la mesure prévue quand elle est « interdit » ou « restreint »,
            sinon 0. Ce n&apos;est pas un volume économisé : la mesure ne dure qu&apos;une partie de l&apos;année et
            ses réductions ne s&apos;appliquent pas à tout le volume.
          </p>
          {notes.map((n) => <p key={n}>{n}</p>)}
          <p>
            Quand plusieurs règles s&apos;appliquent, la plus stricte est résumée (interdit &gt; restreint &gt;
            sensibilisation &gt; autorisé) ; tous les articles sont gardés (survoler pour le détail). « pas de règle
            trouvée » : aucune ligne des arrêtés lus pour cet usage à ce niveau — rien n&apos;est deviné.
          </p>
        </div>
      )}
    </div>
  );
}
