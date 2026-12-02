// The big centred sentence (from /situation?lang=en, written by code, never by the model) and the "Ask Nivo" link:
// WhatsApp (wa.me to the sandbox number, NEXT_PUBLIC_WHATSAPP_NUMBER) when it is set, else the Assistant page.
import Link from "next/link";
import { MessageCircle } from "lucide-react";

const WA = (process.env.NEXT_PUBLIC_WHATSAPP_NUMBER ?? "").replace(/[^\d]/g, "");

export function Headline({ sentence, detail, loading }: { sentence: string | null; detail?: string; loading?: boolean }) {
  const s = sentence ?? "";
  // one line at 44 px as in the mockup; longer sentences get smaller so the block stays above the "Ask" link (<= 2 lines)
  const size = s.length <= 44 ? "text-[44px] leading-[52px]" : s.length <= 58 ? "text-[34px] leading-[44px]" : "text-[28px] leading-[33px]";
  return (
    <div className="flex flex-col items-center">
      <h1
        title={detail}
        className={`mx-auto max-w-[1040px] text-center font-medium tracking-[-0.022em] text-[var(--h-text)] ${size} ${loading ? "opacity-60" : ""}`}
      >
        {sentence ?? " "}
      </h1>
    </div>
  );
}

export function AskLink() {
  const href = WA ? `https://wa.me/${WA}?text=${encodeURIComponent("Can I irrigate tomorrow?")}` : "/assistant";
  const inner = (
    <>
      <span className="flex items-center gap-[11px] text-[16px] leading-[20px] text-[var(--h-text)]">
        <MessageCircle aria-hidden className="h-[16px] w-[16px] text-[var(--h-text-2)]" strokeWidth={1.75} />
        Ask Nivo a question
      </span>
      <span className="mt-[7px] text-[12.5px] leading-[16px] text-[var(--h-muted)]">{WA ? "On WhatsApp" : "In the assistant"}</span>
    </>
  );
  return WA ? (
    <a href={href} target="_blank" rel="noreferrer" className="flex flex-col items-center hover:opacity-80">
      {inner}
    </a>
  ) : (
    <Link href={href} className="flex flex-col items-center hover:opacity-80">
      {inner}
    </Link>
  );
}
