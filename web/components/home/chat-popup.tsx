"use client";
// Small chat window on the home: the same advisor as WhatsApp (POST /ask), for the current demo profile and day.
import { useState } from "react";
import { MessageCircle, Send, X } from "lucide-react";
import { postJSON } from "@/lib/api";

type Turn = { role: "user" | "nivo"; text: string; plan?: { when?: string; action?: string }[] };

export function AskChat({ profileId, day }: { profileId: string; day: string | null }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [conv, setConv] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function send(preset?: string) {
    const question = (preset ?? q).trim();
    if (!question || loading) return;
    setQ("");
    setTurns((t) => [...t, { role: "user", text: question }]);
    setLoading(true);
    try {
      const a = await postJSON("/ask", { question, profile_id: profileId, day, conversation_id: conv, lang: "en" });
      setConv(a.conversation_id ?? null);
      setTurns((t) => [...t, { role: "nivo", text: a.answer ?? "No answer.", plan: a.plan ?? [] }]);
    } catch (e) {
      setTurns((t) => [...t, { role: "nivo", text: `The assistant does not answer (${String(e)}).` }]);
    } finally {
      setLoading(false);
    }
  }

  return (
    <>
      <button onClick={() => setOpen(true)} className="flex flex-col items-center hover:opacity-80">
        <span className="flex items-center gap-[11px] text-[16px] leading-[20px] text-[var(--h-text)]">
          <MessageCircle aria-hidden className="h-[16px] w-[16px] text-[var(--h-text-2)]" strokeWidth={1.75} />
          Ask Nivo a question
        </span>
        <span className="mt-[7px] text-[12.5px] leading-[16px] text-[var(--h-muted)]">Chat or WhatsApp</span>
      </button>
      {open && (
        <div className="fixed bottom-6 right-6 z-[2000] flex h-[560px] w-[400px] flex-col overflow-hidden rounded-[16px] border border-white/10 bg-[#16181c] text-[var(--h-text)] shadow-2xl">
          <div className="flex items-center justify-between border-b border-white/10 px-4 py-3">
            <div>
              <div className="text-[15px] font-medium">Ask Nivo</div>
              <div className="text-[12px] text-[var(--h-muted)]">Your site, the order in force on {day ?? "?"}, the forecast</div>
            </div>
            <button onClick={() => setOpen(false)} aria-label="Close" className="opacity-70 hover:opacity-100">
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="flex-1 space-y-3 overflow-y-auto px-4 py-3 text-[14px] leading-[20px]">
            {turns.length === 0 && (
              <button
                onClick={() => setQ("Can I irrigate tomorrow morning?")}
                className="rounded-[10px] border border-white/15 px-3 py-2 text-left text-[var(--h-text-2)] hover:bg-white/5"
              >
                Try: “Can I irrigate tomorrow morning?”
              </button>
            )}
            {turns.map((t, i) => (
              <div key={i} className={t.role === "user" ? "ml-10 rounded-[12px] bg-[#0b5cad] px-3 py-2" : "mr-6 rounded-[12px] bg-white/5 px-3 py-2"}>
                <div className="whitespace-pre-wrap">{t.text}</div>
                {t.plan && t.plan.length > 0 && (
                  <ol className="mt-2 list-decimal space-y-1 pl-5 text-[13px] text-[var(--h-text-2)]">
                    {t.plan.map((p, j) => (
                      <li key={j}>
                        {p.when ? <b>{p.when}: </b> : null}
                        {p.action}
                      </li>
                    ))}
                  </ol>
                )}
              </div>
            ))}
            {!loading && turns.length > 0 && turns[turns.length - 1].role === "nivo" && /borehole/i.test(turns[turns.length - 1].text) && /river/i.test(turns[turns.length - 1].text) && turns[turns.length - 1].text.trim().endsWith("?") && (
              <div className="flex flex-wrap gap-2">
                {["From the borehole", "From the river"].map((r) => (
                  <button key={r} onClick={() => send(r)} className="rounded-full border border-white/20 px-3 py-1 text-[13px] hover:bg-white/10">
                    {r}
                  </button>
                ))}
              </div>
            )}
            {loading && <div className="text-[13px] text-[var(--h-muted)]">Nivo is reading the rules…</div>}
          </div>
          <div className="flex gap-2 border-t border-white/10 p-3">
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && send()}
              placeholder="Ask about your site…"
              className="flex-1 rounded-[10px] border border-white/15 bg-transparent px-3 py-2 text-[14px] outline-none focus:border-white/40"
            />
            <button onClick={() => send()} disabled={loading || !q.trim()} aria-label="Send" className="rounded-[10px] bg-[#0b5cad] px-3 disabled:opacity-40">
              <Send className="h-4 w-4" />
            </button>
          </div>
        </div>
      )}
    </>
  );
}
