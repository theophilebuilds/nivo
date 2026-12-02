import { DRY_STOPS, IN_FORCE, NO_FORECAST } from "@/lib/dryness";

const FILL_LABELS = ["Aucune", "Vigilance", "Alerte", "Alerte renforcée", "Crise"];

// Two blocks, never mixed: colour = forecast only; outline + label = in force.
export function MapLegend({ momentLabel, inForceLabel }: { momentLabel: string; inForceLabel: string }) {
  return (
    <div className="w-52 space-y-2 rounded-lg border bg-background/95 p-3 text-[11px] leading-tight shadow-sm">
      <div className="space-y-1">
        <p className="text-xs font-semibold">Couleur = prévision seule</p>
        <p className="text-muted-foreground">niveau attendu · {momentLabel}</p>
        {DRY_STOPS.map((c, i) => (
          <div key={c} className="flex items-center gap-2">
            <span className="inline-block h-3 w-5 border border-black/20" style={{ background: c }} />
            {FILL_LABELS[i]}
          </div>
        ))}
        <div className="flex items-center gap-2">
          <span className="inline-block h-3 w-5 border border-black/20" style={{ background: NO_FORECAST }} />
          Pas de prévision
        </div>
      </div>
      <div className="space-y-1">
        <p className="text-xs font-semibold">Contour + étiquette = en vigueur</p>
        <p className="text-muted-foreground">{inForceLabel}, jamais dans la couleur</p>
        {Object.entries(IN_FORCE)
          .filter(([k]) => k !== "aucune")
          .map(([k, v]) => (
            <div key={k} className="flex items-center gap-2">
              <svg width="20" height="10" aria-hidden>
                <line x1="0" y1="5" x2="20" y2="5" stroke="#111827" strokeWidth={v.weight} strokeDasharray={v.dash} />
              </svg>
              <span className="rounded-sm border border-black px-1 text-[10px] font-semibold">{v.short}</span>
              {v.label}
            </div>
          ))}
      </div>
    </div>
  );
}
