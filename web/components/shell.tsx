"use client";

import { usePathname } from "next/navigation";

// The main screen (/map) uses the whole window; every other page keeps the plain centred column.
export function Shell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  if (path === "/map") return <main className="flex min-h-0 w-full flex-1 flex-col">{children}</main>;
  return <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 md:px-6">{children}</main>;
}
