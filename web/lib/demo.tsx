"use client";

// The demo "session" (FAKE, no real accounts): which fictitious profile is signed in and the demo "today" (2022).
// Kept in the browser (localStorage) so every page shares it; nothing is sent anywhere but the Nivo API.
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { DEMO_TODAY, getJSON } from "@/lib/api";

export type Site = {
  parcel_id: string;
  name: string;
  short_name: string;
  crop?: string | null;
  activity?: string | null;
  water_source: "nappe" | "riviere";
  source_label: string;
  lon: number;
  lat: number;
  use?: string | null;
  zones: { code: string; type: "SUP" | "SOU"; name: string }[];
  zone_note?: string | null;
};
export type Profile = {
  profile_id: string;
  name: string;
  display_name: string;
  kind: string;
  user_type: string;
  fictitious: boolean;
  center: { lon: number; lat: number };
  sites: Site[];
};

type Demo = {
  ready: boolean;
  profiles: Profile[] | null;
  profilesError: string | null;
  profileId: string | null;
  profile: Profile | null;
  today: string;
  signIn: (id: string) => void;
  signOut: () => void;
  setToday: (iso: string) => void;
};

const Ctx = createContext<Demo | null>(null);
const K_PROFILE = "nivo.demo.profile";
const K_TODAY = "nivo.demo.today";
export const TODAY_MIN = "2022-01-15"; // today - 14 days stays in 2022 (the API serves 2022 only)
export const TODAY_MAX = "2022-12-31";

function read(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}
function write(key: string, v: string | null) {
  try {
    if (v === null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, v);
  } catch {
    /* private mode: the session simply is not remembered */
  }
}

export function DemoProvider({ children }: { children: React.ReactNode }) {
  const [ready, setReady] = useState(false);
  const [profiles, setProfiles] = useState<Profile[] | null>(null);
  const [profilesError, setProfilesError] = useState<string | null>(null);
  const [profileId, setProfileId] = useState<string | null>(null);
  const [today, setTodayState] = useState(DEMO_TODAY);

  useEffect(() => {
    // deep link (demo, WhatsApp link, screenshots): ?profil=golf-clain&aujourdhui=2022-04-29 signs in as that profile
    const q = new URLSearchParams(window.location.search);
    const p = q.get("profil") ?? read(K_PROFILE);
    const t = q.get("aujourdhui") ?? read(K_TODAY);
    if (q.get("profil")) write(K_PROFILE, p);
    if (q.get("aujourdhui") && t && t >= TODAY_MIN && t <= TODAY_MAX) write(K_TODAY, t);
    if (p) setProfileId(p);
    if (t && t >= TODAY_MIN && t <= TODAY_MAX) setTodayState(t);
    setReady(true);
    getJSON("/profiles")
      .then((r) => setProfiles(r.profiles))
      .catch((e) => setProfilesError(String(e)));
  }, []);

  const signIn = useCallback((id: string) => {
    setProfileId(id);
    write(K_PROFILE, id);
  }, []);
  const signOut = useCallback(() => {
    setProfileId(null);
    write(K_PROFILE, null);
  }, []);
  const setToday = useCallback((iso: string) => {
    if (!/^2022-\d\d-\d\d$/.test(iso) || iso < TODAY_MIN || iso > TODAY_MAX) return;
    setTodayState(iso);
    write(K_TODAY, iso);
  }, []);

  const profile = useMemo(
    () => profiles?.find((p) => p.profile_id === profileId) ?? null,
    [profiles, profileId],
  );

  const value = { ready, profiles, profilesError, profileId, profile, today, signIn, signOut, setToday };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useDemo(): Demo {
  const v = useContext(Ctx);
  if (!v) throw new Error("useDemo outside DemoProvider");
  return v;
}
