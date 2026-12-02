// The status pill above the headline: a dot and a short state ("Stable conditions", "Alert in force", "Alert likely"),
// coloured by the level it names (the wet -> dry scale of the home).
import { levelColor } from "@/lib/home";

export function StatusPill({ text, level, title }: { text: string; level?: string | null; title?: string }) {
  const c = levelColor(level ?? "aucune");
  return (
    <div
      title={title}
      className="inline-flex h-[28px] items-center gap-[9px] rounded-full pl-[14px] pr-[16px] text-[12.5px] font-medium"
      style={{
        background: `color-mix(in srgb, ${c} 22%, #0b0d0e)`,
        color: `color-mix(in srgb, ${c} 45%, #e8ece9)`,
      }}
    >
      <span className="h-[7px] w-[7px] rounded-full" style={{ background: c }} />
      {text}
    </div>
  );
}
