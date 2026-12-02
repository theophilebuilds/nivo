"""English output for the advisor (home chat, lang=en). The advisor reasons and is verified in French; this step only
translates its user-facing texts (answer, clarification question, plan) with the Nebius model, then code checks that
the translation carries exactly the same numbers. If the check fails or the model errors, the French answer is kept
and `lang` says so."""

import json
import re
from collections import Counter

from src import llm

PROMPT = """Translate these texts from French to plain English for a farmer or a site manager.
Rules: keep every number, date, hour, percentage and article reference exactly as written (do not convert 11h to
11:00, keep "Article 4.1.1" as is); keep level names in French in quotes when they are official ("alerte renforcée");
no added content. Answer with JSON only: {"answer": "...", "clarification_question": "..." or null,
"plan": [{"when": "...", "action": "..."}, ...]} with the same number of plan items, in the same order."""


def _numbers(texts):
    return Counter(n for t in texts if t for n in re.findall(r"\d+", t))


def _texts(d):
    return [d.get("answer"), d.get("clarification_question")] + [x for p in d.get("plan") or []
                                                                  for x in (p.get("when"), p.get("action"))]


def to_english(out, chat=None):
    chat = chat or llm.chat
    src = {"answer": out.get("answer"), "clarification_question": out.get("clarification_question"),
           "plan": [{"when": p.get("when"), "action": p.get("action")} for p in out.get("plan") or []]}
    if not src["answer"]:
        return {**out, "lang": "fr"}
    en = None
    for attempt in range(2):  # the model sometimes copies short French texts back unchanged: retry once, firmer
        system = PROMPT if attempt == 0 else PROMPT + "\nThe input is French. Every text you return MUST be in English."
        try:
            res = chat("nebius", [{"role": "system", "content": system},
                                  {"role": "user", "content": json.dumps(src, ensure_ascii=False)}],
                       temperature=0, max_tokens=3000, extra_body={"chat_template_kwargs": {"thinking": False}})
            text = res["text"] or ""
            en = json.loads(text[text.find("{"): text.rfind("}") + 1])
        except Exception:
            en = None
            continue
        if (en.get("answer") or "").strip() != (src["answer"] or "").strip():
            break
    if en is None or (en.get("answer") or "").strip() == (src["answer"] or "").strip():
        return {**out, "lang": "fr", "translation_note": "translation failed: French answer kept"}
    if len(en.get("plan") or []) != len(src["plan"]) or _numbers(_texts(en)) != _numbers(_texts(src)):
        return {**out, "lang": "fr", "translation_note": "numbers changed in translation: French answer kept"}
    plan = [{**p, "when": e.get("when"), "action": e.get("action")} for p, e in zip(out.get("plan") or [], en["plan"])]
    return {**out, "answer": en.get("answer") or out["answer"],
            "clarification_question": en.get("clarification_question") if out.get("clarification_question") else None,
            "plan": plan, "lang": "en", "answer_fr": out["answer"]}
