import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { Shell } from "@/components/shell";
import { TopBar } from "@/components/top-bar";
import { DemoProvider } from "@/lib/demo";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Nivo",
  description: "Restrictions d'eau : alerte précoce et assistant pour les entreprises qui prélèvent l'eau",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="fr" className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      <body className="flex min-h-full flex-col bg-background text-foreground">
        <DemoProvider>
          <TopBar />
          <Shell>{children}</Shell>
        </DemoProvider>
      </body>
    </html>
  );
}
