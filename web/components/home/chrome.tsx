"use client";

// The home (/) is a full dark screen with its own header: no old top bar there. Every other page keeps the top bar and
// the plain layout as before.
import { usePathname } from "next/navigation";
import { Shell } from "@/components/shell";
import { TopBar } from "@/components/top-bar";

export function Chrome({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  if (path === "/") return <>{children}</>;
  return (
    <>
      <TopBar />
      <Shell>{children}</Shell>
    </>
  );
}
