"""WhatsApp bot for the demo, through the Twilio WhatsApp Sandbox. Demo phone only, no real customer messaging.

- POST /whatsapp/webhook: Twilio calls it for each incoming WhatsApp message. Each demo phone is tied to one demo profile
  (farm, golf, industrial site); the text is forwarded to the API's /ask with that profile and the answer is sent back as
  TwiML. Only the demo phones are answered; the Twilio signature is checked.
- POST /whatsapp/send-feed-alerts (or `python -m bot.whatsapp_bot`): sends new /feed items to every configured demo phone.

Credentials from .env (filled by the person, never by code): TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_WHATSAPP_FROM
(the sandbox number, e.g. whatsapp:+14155238886), and the demo phones DEMO_PHONE_FARM, DEMO_PHONE_GOLF,
DEMO_PHONE_INDUSTRY (e.g. +33612345678 or whatsapp:+33612345678; each phone must have joined the sandbox).
DEMO_WHATSAPP_TO (older single-phone setting) still works and counts as the farm phone. Optional NIVO_API_URL.
No Twilio SDK: TwiML and the REST call are plain HTTP, so no new dependency.
"""

import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
from urllib.parse import parse_qs
from xml.sax.saxutils import escape

import requests
from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
SENT_FILE = ROOT / "data" / "whatsapp_sent.json"
TWILIO_API = "https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
MAX_LEN = 1500  # WhatsApp messages via Twilio are capped at 1,600 characters

router = APIRouter(prefix="/whatsapp", tags=["whatsapp"])


def env(name):
    return os.getenv(name) or ""


def api_url():
    return env("NIVO_API_URL") or "http://localhost:8000"


# demo phone env var -> demo profile (src/assistant/demo_profiles.json)
DEMO_PHONES = {"DEMO_PHONE_FARM": "ferme-vonne", "DEMO_PHONE_GOLF": "golf-clain", "DEMO_PHONE_INDUSTRY": "usine-boivre",
               "DEMO_WHATSAPP_TO": "ferme-vonne"}


def wa(number):
    """Normalise a phone number to Twilio's WhatsApp address form: 'whatsapp:+33612345678'."""
    n = "".join((number or "").split())
    if not n:
        return ""
    return n if n.startswith("whatsapp:") else f"whatsapp:{n}"


def demo_phones():
    """{whatsapp address: profile_id} for every demo phone set in the environment (first setting wins)."""
    out = {}
    for var, profile in DEMO_PHONES.items():
        addr = wa(env(var))
        if addr and addr not in out:
            out[addr] = profile
    return out


def valid_signature(url, params, signature, token):
    """Twilio request validation: base64(HMAC-SHA1(token, url + sorted key+value pairs))."""
    data = url + "".join(k + params[k] for k in sorted(params))
    expected = base64.b64encode(hmac.new(token.encode(), data.encode(), hashlib.sha1).digest()).decode()
    return hmac.compare_digest(expected, signature or "")


def format_answer(a):
    """/ask JSON -> WhatsApp text. Keeps 'in force today' apart from 'forecast', with article and data date."""
    order = (a.get("in_force_today") or {}).get("order") or {}
    f = a.get("forecast") or {}
    lines = [a.get("answer") or "Pas de réponse.",
             "",
             f"En vigueur : {(a.get('in_force_today') or {}).get('level') or 'inconnu'} — {order.get('title', '?')}, "
             f"{order.get('article', 'article ?')} (données du {(a.get('in_force_today') or {}).get('data_date') or 'date inconnue'})",
             f"Prévision : {f.get('level') or 'aucune'} — incertitude : {f.get('uncertainty') or 'inconnue'}"]
    if a.get("sample"):
        lines.append("\n[Démo : données d'exemple]")
    return "\n".join(lines)[:MAX_LEN]


def _fr(iso):
    """'2022-05-20' -> '20/05/2022' (the date format of the feed titles); None -> 'date inconnue'."""
    return "/".join(reversed(iso.split("-"))) if iso else "date inconnue"


def format_feed_item(it):
    """/feed item -> short French WhatsApp text. An in-force change cites its order; a forecast says it is ours and
    carries its uncertainty; the two are never mixed (src/assistant/feed.py)."""
    sites = ", ".join(s.get("name", "?") for s in (it.get("sites") or [it.get("site") or {}]))
    if it.get("kind") == "forecast_change":
        f = it.get("forecast") or {}
        lines = ["Nivo — PRÉVISION (pas une restriction en vigueur)", it.get("title") or "",
                 f"Prévision Nivo émise le {_fr(f.get('issued_on'))}, horizon {f.get('horizon_days') or '?'} jours, "
                 f"mesures du {_fr(it.get('data_date'))}.",
                 f"Incertitude : {it.get('uncertainty_short') or it.get('uncertainty') or 'inconnue'}"]
    else:
        o = it.get("order") or {}
        when = (f"terminé le {_fr(o.get('date_fin'))}" if o.get("ended") else
                f"en vigueur depuis le {_fr(o.get('date_debut'))}")
        lines = ["Nivo — EN VIGUEUR", it.get("title") or "",
                 f"Arrêté {o.get('numero') or '?'} ({when}) : {o.get('pdf') or 'lien indisponible'}",
                 o.get("article") or "Article : non fourni par VigiEau, à lire dans le PDF de l'arrêté.",
                 f"Données VigiEau du {_fr(it.get('data_date'))}."]
    lines.append(f"Site(s) : {sites}")
    return "\n".join(lines)[:MAX_LEN]


def twiml(text):
    return Response(content=f'<?xml version="1.0" encoding="UTF-8"?><Response><Message>{escape(text)}</Message></Response>',
                    media_type="application/xml")


@router.post("/webhook")
async def webhook(request: Request):
    raw = (await request.body()).decode()
    params = {k: v[0] for k, v in parse_qs(raw, keep_blank_values=True).items()}
    token = env("TWILIO_AUTH_TOKEN")
    if not token:
        raise HTTPException(503, "TWILIO_AUTH_TOKEN missing in .env")
    # Behind a tunnel (ngrok…) the public URL differs from request.url: set TWILIO_WEBHOOK_URL to the URL given to Twilio.
    url = env("TWILIO_WEBHOOK_URL") or str(request.url)
    if not valid_signature(url, params, request.headers.get("X-Twilio-Signature"), token):
        raise HTTPException(403, "invalid Twilio signature")
    profile_id = demo_phones().get(wa(params.get("From")))
    if not profile_id:
        return twiml("Nivo est en démo : seuls les téléphones de démonstration reçoivent des réponses.")
    question = (params.get("Body") or "").strip()
    if not question:
        return twiml("Envoyez une question, par exemple : « Puis-je irriguer la parcelle P1 mardi ? »")
    try:
        # In a thread: a blocking call from this async route back into the same server would block its event loop.
        # conversation_id = the sender's WhatsApp address: the advisor keeps its pending follow-up question per sender.
        r = await run_in_threadpool(requests.post, f"{api_url()}/ask",
                                    json={"question": question, "profile_id": profile_id,
                                          "conversation_id": wa(params.get("From"))}, timeout=60)
        r.raise_for_status()
        a = r.json()
        if a.get("clarification_question"):  # the advisor needs one detail before answering
            return twiml(a["clarification_question"][:MAX_LEN])
        if not a.get("in_force_today"):  # out of scope, site or use not identified: the answer alone, no footer
            return twiml((a.get("answer") or "Pas de réponse.")[:MAX_LEN])
        # The footer (level in force, order, article, data date, forecast) is never cut: the model text is.
        avail = MAX_LEN - len(format_answer({**a, "answer": ""}))
        text = a.get("answer") or ""
        if len(text) > avail:
            cut = text[:max(avail - 1, 0)]
            text = (cut.rsplit(". ", 1)[0] + ".") if ". " in cut else cut.rstrip() + "…"
        plan = a.get("plan") or []
        room = avail - len(text) - len("\n\nPlan :\n")
        if plan and room > 80:  # the plan goes right after the answer, cut to what fits
            steps = "\n".join(f"{i}. {s.get('when')} : {s.get('action')}" for i, s in enumerate(plan, 1))
            steps = steps if len(steps) <= room else steps[:room - 1].rsplit("\n", 1)[0]
            text = f"{text}\n\nPlan :\n{steps}"
        return twiml(format_answer({**a, "answer": text}))
    except requests.RequestException:
        return twiml("Le service Nivo ne répond pas pour le moment. Réessayez dans un instant.")


def send_whatsapp(text, to):
    sid, token, frm = env("TWILIO_ACCOUNT_SID"), env("TWILIO_AUTH_TOKEN"), wa(env("TWILIO_WHATSAPP_FROM"))
    missing = [n for n, v in [("TWILIO_ACCOUNT_SID", sid), ("TWILIO_AUTH_TOKEN", token),
                              ("TWILIO_WHATSAPP_FROM", frm)] if not v]
    if missing:
        raise RuntimeError(f"missing in .env: {', '.join(missing)}")
    if to not in demo_phones():  # never message anyone but a configured demo phone
        raise RuntimeError(f"{to} is not a configured demo phone")
    r = requests.post(TWILIO_API.format(sid=sid), data={"From": frm, "To": to, "Body": text}, auth=(sid, token), timeout=30)
    r.raise_for_status()
    return r.json().get("sid")


def send_feed_alerts(profile_id=None, today=None, since=None):
    """Send /feed items not sent before to each configured demo phone (with its profile), or only to the phones of
    `profile_id`, oldest first (so the latest state is the last message on screen). Returns {phone: [ids sent]}, in sending
    order. Sent ids are remembered per phone in data/whatsapp_sent.json.
    `today` (the demo clock's day, src/assistant/demo_clock.py): the feed is computed up to that day in this process (no
    call back to the API); with `since`, only the items dated after `since` (the alerts an "Advance" created). Without
    `today`, the feed of the API's default demo day is read from /feed, as before."""
    phones = demo_phones()
    if not phones:
        raise RuntimeError("no demo phone set in .env: DEMO_PHONE_FARM, DEMO_PHONE_GOLF or DEMO_PHONE_INDUSTRY")
    sent = json.loads(SENT_FILE.read_text()) if SENT_FILE.exists() else {}
    if isinstance(sent, list):  # older format: one list for the single demo phone
        sent = {}
    out = {}
    for phone, prof in phones.items():
        if profile_id and prof != profile_id:
            continue
        done = set(sent.get(phone, []))
        if today is not None:
            from src.assistant import feed as F
            days = max(1, min(366, (today - since).days)) if since else F.DEFAULT_DAYS
            items = F.build_feed(prof, today, days)["items"]
            if since:
                items = [it for it in items if it["date"] > since.isoformat()]
        else:
            items = requests.get(f"{api_url()}/feed", params={"profile_id": prof}, timeout=30).json().get("items", [])
        # /feed is newest first: send oldest first (stable, so a day keeps the feed's order: in force before forecast)
        new = sorted((it for it in items if it.get("id") not in done), key=lambda it: it.get("date") or "")
        for it in new:
            send_whatsapp(format_feed_item(it), phone)
            done.add(it["id"])
            sent[phone] = sorted(done)
            SENT_FILE.parent.mkdir(parents=True, exist_ok=True)
            SENT_FILE.write_text(json.dumps(sent))
        out[phone] = [it["id"] for it in new]
    return out


@router.post("/send-feed-alerts")
def send_feed_alerts_route(profile_id: str | None = None):
    try:
        return {"sent": send_feed_alerts(profile_id)}
    except RuntimeError as e:
        raise HTTPException(503, str(e))


if __name__ == "__main__":
    print("sent:", send_feed_alerts())
