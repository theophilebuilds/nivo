"""The demo clock: a server-side demo "today" per demo profile (summer 2022 replayed), and the "Advance" logic.

- The clock: one day per demo profile, kept IN MEMORY and mirrored to data/demo_clock.json (git-ignored) so a local
  restart keeps it. On Render the disk is ephemeral and the memory is lost on restart, so the web page also sends its
  own day (`from`) with every advance: when given, it is trusted over the stored one.
- Advance: moves the clock forward (`to` a day, `days` ahead, or `next_alert`: the next day with a new /feed item),
  lists the /feed items dated in (old day, new day] (exactly the new items of the update feed, src/assistant/feed.py,
  computed by code) and hands them to the WhatsApp bot (bot/whatsapp_bot.py send_feed_alerts), which sends them to the
  profile's demo phone only, oldest first, never twice the same item. When Twilio or the demo phone is not set, nothing
  is sent and the items come back as "would send" (dry run): the advance never fails because of WhatsApp.
- Going back (`to` an earlier day) only moves the clock: nothing is sent.
Nothing here computes a forecast or a rule: the feed reads the orders and the forecast files.
"""

import json
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLOCK_FILE = ROOT / "data" / "demo_clock.json"
START = {"ferme-vonne": date(2022, 5, 5), "golf-clain": date(2022, 4, 29)}  # default demo start per profile
DEFAULT_START = date(2022, 4, 29)
FIRST_DAY, LAST_DAY = date(2022, 1, 2), date(2022, 12, 31)  # the replay serves 2022 only
NEXT_ALERT_MAX_DAYS = 120  # "Next alert" looks this far ahead at most
STORAGE = ("in memory, mirrored to data/demo_clock.json (git-ignored; lost on a Render restart, so the page also "
           "sends its own day as `from`)")
TWILIO_VARS = ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_WHATSAPP_FROM")

_CLOCK = {}
_LOADED = False


def _load():
    global _LOADED
    if _LOADED:
        return
    _LOADED = True
    try:
        for k, v in json.loads(CLOCK_FILE.read_text()).items():
            _CLOCK.setdefault(k, date.fromisoformat(v))
    except (OSError, ValueError, AttributeError):
        pass  # no file yet, or unreadable: start from the defaults


def _save():
    try:
        CLOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
        CLOCK_FILE.write_text(json.dumps({k: v.isoformat() for k, v in _CLOCK.items()}, indent=1))
    except OSError:
        pass  # read-only disk: the clock stays in memory


def _profile(profile_id):
    from src.assistant import context as C
    return C.get_parcel(profile_id)[0]  # LookupError for an unknown profile


def _check(d, what="today"):
    if not FIRST_DAY <= d <= LAST_DAY:
        raise ValueError(f"{what}={d} is outside {FIRST_DAY} .. {LAST_DAY}: the demo replays 2022 only.")
    return d


def start_of(profile_id):
    return START.get(profile_id, DEFAULT_START)


def get_clock(profile_id):
    prof = _profile(profile_id)
    pid = prof["profile_id"]
    _load()
    today = _CLOCK.get(pid, start_of(pid))
    return {"profile_id": pid, "today": today.isoformat(), "start": start_of(pid).isoformat(), "storage": STORAGE,
            "fictitious": True, "profile": profile_card(prof)}


KIND_EN = {"exploitation_irrigante": "Agricultural business", "golf": "Golf course", "industrie": "Industrial site"}


def profile_card(prof):
    """What the home screen's profile dialog shows (Account / Info): names, address, activity and the sites, as written
    in src/assistant/demo_profiles.json (FICTITIOUS businesses; the farm's parcels are real RPG 2022 parcels)."""
    return {"profile_id": prof["profile_id"], "kind": prof.get("kind"), "kind_en": KIND_EN.get(prof.get("kind")),
            "name": prof["name"], "name_en": prof.get("name_en") or prof["name"],
            "address": prof.get("address"), "activity": prof.get("activity"), "parcels_note": prof.get("parcels_note"),
            "sites": [{k: p.get(k) for k in ("parcel_id", "name", "rpg_id", "crop", "crop_en", "code_cultu",
                                             "surface_ha", "commune", "water_source", "activity", "lon", "lat")}
                      for p in prof["parcels"]]}


def set_clock(profile_id, today=None):
    """Set the profile's demo day (None = back to its start day). Nothing is sent."""
    prof = _profile(profile_id)
    pid = prof["profile_id"]
    _load()
    _CLOCK[pid] = _check(today or start_of(pid))
    _save()
    return get_clock(pid)


def _feed(profile_id, today, days, feed_fn=None):
    if feed_fn is None:
        from src.assistant import feed as F
        feed_fn = F.build_feed
    return feed_fn(profile_id, today, days)["items"]


def alerts_between(profile_id, since, until, feed_fn=None):
    """The /feed items dated in (since, until], oldest first (the order WhatsApp sends them in)."""
    if until <= since:
        return []
    items = _feed(profile_id, until, (until - since).days, feed_fn)
    items = [it for it in items if since.isoformat() < it["date"] <= until.isoformat()]
    return sorted(items, key=lambda it: it["date"])  # stable: keeps the feed's same-day order


def next_alert_day(profile_id, since, feed_fn=None, max_days=NEXT_ALERT_MAX_DAYS):
    """First day after `since` with at least one new /feed item, or None within `max_days` (or before 31 Dec)."""
    d = since + timedelta(days=1)
    end = min(since + timedelta(days=max_days), LAST_DAY)
    while d <= end:
        if _feed(profile_id, d, 1, feed_fn):
            return d
        d += timedelta(days=1)
    return None


def _mask(addr):
    n = addr.removeprefix("whatsapp:")
    return "whatsapp:" + (n[:3] + "•" * max(len(n) - 5, 0) + n[-2:] if len(n) > 5 else "•••")


def whatsapp_status(profile_id):
    """Is sending possible for this profile? Twilio variables set and a demo phone tied to the profile."""
    from bot import whatsapp_bot as B
    missing = [v for v in TWILIO_VARS if not B.env(v)]
    phones = [p for p, prof in B.demo_phones().items() if prof == profile_id]
    if missing:
        reason = "Twilio not configured (missing " + ", ".join(missing) + ")"
    elif not phones:
        reason = "no demo phone for this profile (DEMO_PHONE_FARM / DEMO_PHONE_GOLF)"
    else:
        reason = None
    return {"configured": reason is None, "reason": reason, "phones": [_mask(p) for p in phones]}


def deliver(profile_id, since, until, items, send_fn=None):
    """Send `items` (the alerts of (since, until]) on WhatsApp through the bot, or say what would be sent."""
    from bot import whatsapp_bot as B
    st = whatsapp_status(profile_id)
    messages = [{"id": it["id"], "text": B.format_feed_item(it)} for it in items]
    base = {"configured": st["configured"], "phones": st["phones"], "messages": messages}
    if not items:
        return {**base, "status": "nothing_new", "sent": [], "would_send": [], "already_sent": [], "note": None}
    if not st["configured"]:
        return {**base, "status": "dry_run", "sent": [], "would_send": [it["id"] for it in items], "already_sent": [],
                "note": f"would send on WhatsApp ({st['reason']})"}
    send_fn = send_fn or B.send_feed_alerts
    try:
        out = send_fn(profile_id, today=until, since=since)  # {phone: [ids sent]}, demo phones of this profile only
    except Exception as e:  # noqa: BLE001 - WhatsApp must never break the demo; no secret in the message
        return {**base, "status": "error", "sent": [], "would_send": [it["id"] for it in items], "already_sent": [],
                "note": f"sending failed ({type(e).__name__}); the alerts are shown here"}
    sent = sorted({i for ids in out.values() for i in ids})
    already = [it["id"] for it in items if it["id"] not in sent]
    return {**base, "status": "sent", "sent": sent, "would_send": [], "already_sent": already,
            "note": f"sent on WhatsApp to the demo phone ({', '.join(st['phones'])})"
                    + (f"; {len(already)} already sent before" if already else "")}


def advance(profile_id, to=None, days=None, next_alert=False, from_=None, feed_fn=None, send_fn=None):
    """Move the profile's demo day and deliver the alerts it creates. Exactly one of `to`, `days`, `next_alert`.
    `from_` (the page's own day) is trusted over the stored clock (Render's memory is lost on restart)."""
    if sum(x is not None and x is not False for x in (to, days, next_alert)) != 1:
        raise ValueError("give exactly one of `to` (a day), `days` (a number of days) or `next_alert` (true).")
    pid = _profile(profile_id)["profile_id"]
    old = _check(from_, "from") if from_ else date.fromisoformat(get_clock(pid)["today"])
    note = None
    if next_alert:
        new = next_alert_day(pid, old, feed_fn)
        if new is None:
            new = old
            note = f"no new alert in the {NEXT_ALERT_MAX_DAYS} days after {old.isoformat()} (or before 31 Dec 2022)"
    elif days is not None:
        new = old + timedelta(days=int(days))
    else:
        new = to
    _check(new, "to")
    direction = "forward" if new > old else ("back" if new < old else "none")
    items = alerts_between(pid, old, new, feed_fn) if new > old else []
    if direction == "back":
        note = "moved back in time: nothing is sent"
    _load()
    _CLOCK[pid] = new
    _save()
    return {"profile_id": pid, "from": old.isoformat(), "today": new.isoformat(), "direction": direction,
            "moved": new != old, "days": (new - old).days, "alerts": items,
            "whatsapp": deliver(pid, old, new, items, send_fn), "note": note, "storage": STORAGE,
            "rule": "alerts = the /feed items dated after `from` and up to `today` (src/assistant/feed.py), oldest "
                    "first; sent to the profile's demo phone only, never twice the same item."}
