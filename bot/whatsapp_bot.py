"""WhatsApp bot for the demo, through the Twilio WhatsApp Sandbox. Demo phone only, no real customer messaging.

- POST /whatsapp/webhook: Twilio calls it for each incoming WhatsApp message. The text is forwarded to the API's /ask and the
  answer is sent back as TwiML. Only messages from DEMO_WHATSAPP_TO are answered; the Twilio signature is checked.
- POST /whatsapp/send-feed-alerts (or `python -m bot.whatsapp_bot`): sends new /feed items to DEMO_WHATSAPP_TO.

Credentials from .env: TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_WHATSAPP_FROM (e.g. whatsapp:+14155238886),
DEMO_WHATSAPP_TO (e.g. whatsapp:+33...). Optional NIVO_API_URL (default http://localhost:8000).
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


def format_feed_item(it):
    if it.get("kind") == "forecast_change":
        f = it.get("forecast") or {}
        body = f"Prévision : {it.get('title')} (incertitude : {f.get('uncertainty') or 'inconnue'})"
    else:
        o = it.get("order") or {}
        body = f"En vigueur : {it.get('title')} — {o.get('title', '?')}, {o.get('article', 'article ?')}"
    return f"Nivo — zone {it.get('zone_id')}\n{body}\nDonnées du {it.get('data_date') or 'date inconnue'}"[:MAX_LEN]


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
    if params.get("From") != env("DEMO_WHATSAPP_TO"):
        return twiml("Nivo est en démo : seul le téléphone de démonstration reçoit des réponses.")
    question = (params.get("Body") or "").strip()
    if not question:
        return twiml("Envoyez une question, par exemple : « Puis-je irriguer la parcelle P1 mardi ? »")
    try:
        # In a thread: a blocking call from this async route back into the same server would block its event loop
        r = await run_in_threadpool(requests.post, f"{api_url()}/ask", json={"question": question}, timeout=60)
        r.raise_for_status()
        return twiml(format_answer(r.json()))
    except requests.RequestException:
        return twiml("Le service Nivo ne répond pas pour le moment. Réessayez dans un instant.")


def send_whatsapp(text):
    sid, token = env("TWILIO_ACCOUNT_SID"), env("TWILIO_AUTH_TOKEN")
    frm, to = env("TWILIO_WHATSAPP_FROM"), env("DEMO_WHATSAPP_TO")
    missing = [n for n, v in [("TWILIO_ACCOUNT_SID", sid), ("TWILIO_AUTH_TOKEN", token),
                              ("TWILIO_WHATSAPP_FROM", frm), ("DEMO_WHATSAPP_TO", to)] if not v]
    if missing:
        raise RuntimeError(f"missing in .env: {', '.join(missing)}")
    r = requests.post(TWILIO_API.format(sid=sid), data={"From": frm, "To": to, "Body": text}, auth=(sid, token), timeout=30)
    r.raise_for_status()
    return r.json().get("sid")


def send_feed_alerts(profile_id=None):
    """Send /feed items not sent before to DEMO_WHATSAPP_TO. Returns the ids sent."""
    sent = set(json.loads(SENT_FILE.read_text())) if SENT_FILE.exists() else set()
    params = {"profile_id": profile_id} if profile_id else None
    items = requests.get(f"{api_url()}/feed", params=params, timeout=30).json().get("items", [])
    new = [it for it in items if it.get("id") not in sent]
    for it in new:
        send_whatsapp(format_feed_item(it))
        sent.add(it["id"])
        SENT_FILE.parent.mkdir(parents=True, exist_ok=True)
        SENT_FILE.write_text(json.dumps(sorted(sent)))
    return [it["id"] for it in new]


@router.post("/send-feed-alerts")
def send_feed_alerts_route(profile_id: str | None = None):
    try:
        return {"sent": send_feed_alerts(profile_id)}
    except RuntimeError as e:
        raise HTTPException(503, str(e))


if __name__ == "__main__":
    print("sent:", send_feed_alerts())
