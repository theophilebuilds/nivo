"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { TODAY_MAX, TODAY_MIN, useDemo } from "@/lib/demo";

const NAV = [
  { href: "/map", label: "Carte" },
  { href: "/allocation", label: "Allocation" },
  { href: "/feed", label: "Fil" },
  { href: "/assistant", label: "Assistant" },
  { href: "/benchmark", label: "Benchmark" },
];

export function TopBar() {
  const path = usePathname();
  const router = useRouter();
  const { profiles, profileId, today, signIn, setToday } = useDemo();
  const onSignIn = path === "/connexion";

  return (
    <header className="border-b bg-background">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 px-4 py-2.5 md:h-[52px] md:flex-nowrap md:px-6 md:py-0">
        <Link href={profileId ? "/map" : "/connexion"} className="text-xl font-bold tracking-tight text-foreground">
          nivo
        </Link>
        <span className="ml-auto rounded-md bg-muted px-2 py-1 text-xs text-muted-foreground sm:hidden">
          DÉMO · été 2022 rejoué
        </span>
        {!onSignIn && (
          <nav className="order-3 flex w-full gap-x-4 text-sm sm:order-none sm:w-auto sm:gap-x-5">
            {NAV.map((n) => {
              const active = path === n.href || (n.href === "/map" && path === "/");
              return (
                <Link
                  key={n.href}
                  href={n.href}
                  aria-current={active ? "page" : undefined}
                  className={
                    active
                      ? "border-b-2 border-primary pb-0.5 font-semibold text-primary"
                      : "pb-0.5 text-muted-foreground hover:text-foreground"
                  }
                >
                  {n.label}
                </Link>
              );
            })}
          </nav>
        )}
        <div className="flex w-full min-w-0 flex-wrap items-center gap-2 text-xs sm:ml-auto sm:w-auto sm:justify-end">
          <span className="hidden rounded-md bg-muted px-2 py-1 text-muted-foreground lg:inline">
            DÉMO · données de l&apos;été 2022 rejouées
          </span>
          <span className="hidden rounded-md bg-muted px-2 py-1 text-muted-foreground sm:inline lg:hidden">DÉMO 2022</span>
          {!onSignIn && profiles && (
            <label className="flex min-w-0 items-center gap-1 rounded-md border px-2 py-1">
              <span className="hidden text-muted-foreground sm:inline">Profil :</span>
              <select
                aria-label="Profil de démonstration (fictif)"
                className="max-w-[9.5rem] truncate bg-transparent font-medium outline-none sm:max-w-none"
                value={profileId ?? ""}
                onChange={(e) => {
                  if (e.target.value === "__out") {
                    router.push("/connexion");
                    return;
                  }
                  signIn(e.target.value);
                }}
              >
                {!profileId && <option value="">choisir…</option>}
                {profiles.map((p) => (
                  <option key={p.profile_id} value={p.profile_id}>
                    {p.display_name} (fictif)
                  </option>
                ))}
                <option value="__out">Changer de profil…</option>
              </select>
            </label>
          )}
          <label className="flex items-center gap-1 rounded-md border px-2 py-1">
            <span className="text-muted-foreground">
              <span className="sm:hidden">Auj. =</span>
              <span className="hidden sm:inline">Aujourd&apos;hui =</span>
            </span>
            <input
              type="date"
              aria-label="Date du jour de la démo (2022)"
              className="bg-transparent font-medium outline-none"
              min={TODAY_MIN}
              max={TODAY_MAX}
              value={today}
              onChange={(e) => e.target.value && setToday(e.target.value)}
            />
          </label>
        </div>
      </div>
    </header>
  );
}
