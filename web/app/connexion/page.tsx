"use client";

import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { useDemo } from "@/lib/demo";
import { KIND_FR, frLong } from "@/lib/levels";

// "Se connecter en tant que…": FAKE sign-in over the fictitious demo profiles (no real accounts).
const JURY = new Set(["golf-clain", "ferme-vonne"]);
const ORDER = ["golf-clain", "ferme-vonne", "usine-boivre"];

export default function SignInAs() {
  const router = useRouter();
  const { profiles, profilesError, profileId, signIn, today } = useDemo();
  const sorted = profiles
    ? [...profiles].sort((a, b) => ORDER.indexOf(a.profile_id) - ORDER.indexOf(b.profile_id))
    : null;

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div className="space-y-2">
        <h1 className="text-3xl font-bold tracking-tight">Se connecter en tant que…</h1>
        <p className="text-muted-foreground">
          Démonstration : il n&apos;y a pas de vrais comptes. Choisissez une entreprise <strong>fictive</strong> qui prélève
          elle-même son eau (forage ou rivière) en Vienne (86). Ses sites sont inventés ; les arrêtés, les mesures et la
          prévision sont les vraies données de l&apos;été 2022, rejouées à partir d&apos;« aujourd&apos;hui » ={" "}
          {frLong(today)} (modifiable en haut à droite).
        </p>
      </div>

      {profilesError && <p className="text-sm text-destructive">API injoignable : {profilesError}</p>}
      {!sorted && !profilesError && <p className="text-sm text-muted-foreground">Chargement des profils…</p>}

      <div className="grid gap-4 md:grid-cols-3">
        {sorted?.map((p) => (
          <div
            key={p.profile_id}
            className={`flex flex-col gap-3 rounded-xl border p-4 ${
              profileId === p.profile_id ? "border-primary ring-1 ring-primary" : ""
            }`}
          >
            <div className="flex items-start justify-between gap-2">
              <p className="text-xs uppercase tracking-wide text-muted-foreground">{KIND_FR[p.kind] ?? p.kind}</p>
              {JURY.has(p.profile_id) && (
                <span className="shrink-0 whitespace-nowrap rounded bg-muted px-1.5 py-0.5 text-[11px] text-muted-foreground">démo jury</span>
              )}
            </div>
            <div>
              <p className="text-lg font-semibold leading-tight">{p.display_name}</p>
              <p className="text-xs text-muted-foreground">profil fictif</p>
            </div>
            <ul className="flex-1 space-y-1.5 text-sm">
              {p.sites.map((s) => (
                <li key={s.parcel_id}>
                  <span className="font-medium">{s.short_name}</span>
                  <span className="block text-xs text-muted-foreground">
                    {[s.crop ?? s.activity, s.source_label, s.zones[0]?.name.replace("Bassin du Clain - ", "")]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                </li>
              ))}
            </ul>
            <Button
              className="w-full"
              onClick={() => {
                signIn(p.profile_id);
                router.push("/map");
              }}
            >
              Se connecter
            </Button>
          </div>
        ))}
      </div>

      <p className="text-xs text-muted-foreground">
        Pas d&apos;authentification : un seul utilisateur de démonstration, qui peut changer de profil à tout moment
        (menu « Profil » en haut). Aucune donnée personnelle n&apos;est collectée.
      </p>
    </div>
  );
}
