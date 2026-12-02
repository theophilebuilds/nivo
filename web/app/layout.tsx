import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import Link from "next/link";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Nivo",
  description: "Drought restriction early warning and assistant",
};

const NAV = [
  { href: "/map", label: "Map" },
  { href: "/feed", label: "Feed" },
  { href: "/assistant", label: "Assistant" },
  { href: "/allocation", label: "Allocation" },
  { href: "/benchmark", label: "Benchmark" },
];

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      <body className="min-h-full flex flex-col bg-background text-foreground">
        <header className="border-b">
          <div className="mx-auto flex max-w-6xl items-center gap-8 px-6 py-3">
            <Link href="/map" className="text-lg font-semibold text-primary">Nivo</Link>
            <nav className="flex gap-5 text-sm">
              {NAV.map((n) => (
                <Link key={n.href} href={n.href} className="text-muted-foreground hover:text-primary">{n.label}</Link>
              ))}
            </nav>
          </div>
        </header>
        <div className="border-b bg-muted/50">
          <p className="mx-auto max-w-6xl px-6 py-1.5 text-xs text-muted-foreground">
            Demo: single demo user, no login, hardcoded parcels, &ldquo;today&rdquo; replays summer 2022. Map: real 2022 data and our forecast. Feed and Assistant: sample data for now.
          </p>
        </div>
        <main className="mx-auto w-full max-w-6xl flex-1 px-6 py-8">{children}</main>
      </body>
    </html>
  );
}
