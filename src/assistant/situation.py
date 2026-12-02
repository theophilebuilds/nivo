"""The top sentence of the main screen and the sites summary, computed by CODE (a template, no model call).

For one demo profile (FICTITIOUS), a demo "today" (2022) and a moment `h` chosen on the timeline:
- h < 0 (from -14 to -1): a past day; only what was IN FORCE that day (VigiEau orders), no forecast;
- h = 0: today; the forecast part looks at the next 21 days (headline horizon, as on the map);
- h = 7, 14 or 21: the forecast made on `today`, P(zone >= level within h days) (src/forecast, read, never computed).

Rules (docs/interface.md, "The top sentence"; docs/interface_impl.md):
1. One sentence about the business's sites, never about zone codes; about 20 words at most (MAX_WORDS): when longer,
   the "since" date, then the less severe levels in force, move to the grey line.
2. In force first: a restriction in force today opens the sentence (level, sites, since when). "Since" is the first day
   of the unbroken run at that level for the site's zone and type (an order renewed at the same level does not move
   it). The order number, its date and the article note go in the grey line (VigiEau does not store the article).
3. ONE reading of the forecast on the whole main screen (map fill, badges, ribbon, zone detail, /allocation, /feed):
   the MOST LIKELY level at the horizon and its probability ("Alerte la plus probable sur votre forage d'ici 2 semaines
   (51 %)"). Only a level worse than the one in force on the site is said. The chance of reaching AT LEAST a level is
   only in the grey line, worded as such ("au moins vigilance : plus de 9 chances sur 10").
4. Nothing to say: say it plainly ("Rien à signaler ..."). Missing forecast: say it and why.
5. The grey line gives the date the sentence is about, the most likely level, the chances of reaching at least each
   level, the 80 % range, what is in force today (order, date) and the date of each source. The uncertainty of the
   model (too confident in 2022) is always returned.
"""

import math
from datetime import date, timedelta

from src.assistant import context as C
from src.forecast import thresholds as T

PAST_DAYS = 14
HORIZONS = C.HORIZONS  # 7, 14, 21: the only horizons the forecast computes
HEADLINE = C.HEADLINE_HORIZON  # 21
MAX_WORDS = 22
FIRST_DAY = date(2022, 1, 1)  # orders before 2022 are not loaded: a run cannot be traced further back
RANGE_LO, RANGE_HI = 0.9, 0.1  # 80 % range of levels: from the level reached with P >= 0.9 to the one with P >= 0.1

# Profile kind -> water use of the rules table (src/assistant/allocation.py uses), for the zone detail.
SITE_USE = {"exploitation_irrigante": "irrigation_agricole", "golf": "golfs_terrains_sport",
            "industrie": "industrie"}
SOURCE_LABEL = {"nappe": "forage", "riviere": "pompage en rivière"}
LEVEL_SHORT = {"aucune": "aucune", "vigilance": "vigilance", "alerte": "alerte",
               "alerte_renforcee": "alerte renf.", "crise": "crise"}
MONTHS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
ARTICLE_NOTE = ("article de l'arrêté de restriction non fourni par VigiEau : à lire dans le PDF de l'arrêté")
FICTITIOUS_NOTE = "Profil de démonstration fictif (entreprise et sites inventés)."
RULE = ("Phrase écrite par un modèle de texte fixe (code), jamais par le modèle de langage : en vigueur d'abord "
        "(depuis le premier jour au même niveau), puis le niveau le plus probable à l'échéance et sa probabilité, "
        "s'il est plus sévère que celui en vigueur ; la probabilité d'atteindre au moins un niveau est dans la ligne "
        "grise.")


# ---------- small French formatting helpers ----------

def fr_short(d):
    d = date.fromisoformat(d) if isinstance(d, str) else d
    return f"{d.day}{'er' if d.day == 1 else ''} {MONTHS[d.month - 1]}"


def fr_full(d):
    d = date.fromisoformat(d) if isinstance(d, str) else d
    return d.strftime("%d/%m/%Y")


def label(level):
    return C.LEVEL_LABEL.get(level, level)


def cap(s):
    return s[:1].upper() + s[1:]


def chances(p):
    """Probability in words, rounded to tenths; the model clips at 2 % and 98 %, so the ends are open."""
    if p >= 0.95:
        return "plus de 9 chances sur 10"
    if p < 0.05:
        return "moins d'1 chance sur 10"
    n = round(p * 10)
    return f"{n} chance{'s' if n > 1 else ''} sur 10"


def pct(p):
    """Percent rounded half up, as the web app shows it (JavaScript Math.round), so the sentence and badges agree."""
    return "n.d." if p is None else f"{math.floor(p * 100 + 0.5)} %"


def within(h):
    return {7: "d'ici 7 jours", 14: "d'ici 2 semaines", 21: "d'ici 3 semaines"}.get(h, f"d'ici {h} jours")


def period_words(h):
    return {7: "les 7 prochains jours", 14: "les 2 prochaines semaines",
            21: "les 3 prochaines semaines"}.get(h, f"les {h} prochains jours")


def level_range(p_ge):
    """80 % range of levels from P(>= level): (level reached with P >= 0.9, level reached with P >= 0.1)."""
    lo, hi = "aucune", "aucune"
    for lvl in T.LEVELS:
        p = p_ge.get(lvl)
        if p is None:
            continue
        if p >= RANGE_LO:
            lo = lvl
        if p >= RANGE_HI:
            hi = lvl
    return lo, hi


def range_text(rng):
    lo, hi = rng
    return label(lo) if lo == hi else f"{label(lo)} → {label(hi)}"


# ---------- profiles (FAKE) ----------

def short_name(site):
    return site["name"].split(" (")[0]


def site_ref(site, n_sites):
    """How the sentence names a site: 'votre forage' when the profile has one site, else its name."""
    if n_sites == 1:
        return f"votre {SOURCE_LABEL.get(site.get('water_source'), 'site')}"
    return short_name(site)


def join_fr(xs):
    xs = list(dict.fromkeys(xs))
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " et " + xs[-1]


def profiles(zones_fn=None):
    """The demo profiles with their sites, each site with its alert zone(s) and the water use it maps to."""
    zones_fn = zones_fn or C.parcel_zones
    data = C.load_profiles()
    out = []
    for p in data["profiles"]:
        sites = []
        for s in p["parcels"]:
            pz = zones_fn(s)
            sites.append({
                "parcel_id": s["parcel_id"], "name": s["name"], "short_name": short_name(s),
                "crop": s.get("crop"), "activity": s.get("activity"), "water_source": s.get("water_source"),
                "source_label": SOURCE_LABEL.get(s.get("water_source")), "lon": s["lon"], "lat": s["lat"],
                "use": SITE_USE.get(p.get("kind")),
                "zones": pz["zones"], "zone_note": pz["note"]})
        lons, lats = [s["lon"] for s in sites], [s["lat"] for s in sites]
        out.append({"profile_id": p["profile_id"], "name": p["name"], "display_name": p["name"].split(" (")[0],
                    "kind": p.get("kind"), "user_type": p.get("user_type"), "fictitious": True,
                    "center": {"lon": sum(lons) / len(lons), "lat": sum(lats) / len(lats)}, "sites": sites})
    return {"fictitious": True, "note": FICTITIOUS_NOTE + " " + data.get("note", ""), "profiles": out}


# ---------- one site ----------

def _order(o):
    if not o:
        return None
    return {"numero": o["numero"], "date_debut": o["date_debut"], "date_fin": o.get("date_fin"), "pdf": o.get("pdf"),
            "article": None, "article_note": ARTICLE_NOTE}


def run_start(zone, day, level, level_fn):
    """First day of the unbroken run at `level` ending on `day` for the zone and type (orders renewed at the same
    level do not break it). (date, open_start): open_start is True when the run reaches 1 January 2022, the first
    day the orders are loaded, so it may have started earlier."""
    d = day
    while d > FIRST_DAY and level_fn(zone["code"], zone["type"], d - timedelta(days=1))["level"] == level:
        d -= timedelta(days=1)
    return d, d == FIRST_DAY


def _in_force(zone, day, level_fn):
    r = level_fn(zone["code"], zone["type"], day)
    since, open_start = (None, False)
    if r["order"]:
        start, open_start = run_start(zone, day, r["level"], level_fn)
        since = start.isoformat()
    return {"date": day.isoformat(), "level": r["level"], "label": label(r["level"]), "order": _order(r["order"]),
            "since": since, "since_open": open_start,
            "since_rule": "premier jour sans interruption à ce niveau (zone et type d'eau), arrêtés renouvelés compris",
            "source": r["source"]}


def _horizons(fc):
    out = []
    for x in fc.get("horizons", []):
        if not x.get("available"):
            out.append({"horizon_days": x["horizon_days"], "available": False,
                        "note": x.get("note") or "pas de prévision pour cette échéance"})
            continue
        rng = level_range(x["p_ge"])
        out.append({"horizon_days": x["horizon_days"], "available": True, "date": x["date"], "level": x["level"],
                    "label": label(x["level"]), "probability": x["probability"], "p_ge": x["p_ge"],
                    "range_80": {"from": rng[0], "to": rng[1], "text": range_text(rng)}})
    return out


def site_state(site, zone, today, h, level_fn, forecast_fn):
    """Everything the side panel and the sentence need for one site, in force and forecast kept apart."""
    inf = _in_force(zone, today, level_fn)
    fc = forecast_fn(zone["code"], today)
    hz = _horizons(fc)
    available = bool(fc.get("available")) or any(x["available"] for x in hz)
    state = {
        "parcel_id": site["parcel_id"], "name": site["name"], "short_name": short_name(site),
        "water_source": site.get("water_source"), "source_label": SOURCE_LABEL.get(site.get("water_source")),
        "zone_code": zone["code"], "zone_type": zone["type"], "zone_name": zone["name"],
        "in_force_today": inf,
        "forecast": {"available": available, "issued_on": today.isoformat(), "horizons": hz,
                     "data_date": fc.get("data_date"),
                     "reason": None if available else (fc.get("uncertainty") or "pas de prévision"),
                     "scope": "prévision par zone (même niveau prévu pour les eaux superficielles et souterraines)",
                     "source": fc.get("source")},
    }
    if h < 0:
        day = today + timedelta(days=h)
        past = _in_force(zone, day, level_fn)
        state["at_moment"] = {"kind": "in_force", "date": day.isoformat(), "level": past["level"],
                              "label": past["label"], "probability": None, "order": past["order"]}
    elif h == 0:
        state["at_moment"] = {"kind": "in_force", "date": today.isoformat(), "level": inf["level"],
                              "label": inf["label"], "probability": None, "order": inf["order"]}
    else:
        x = next((x for x in hz if x["horizon_days"] == h), None)
        if x and x["available"]:
            state["at_moment"] = {"kind": "forecast", "date": x["date"], "horizon_days": h, "level": x["level"],
                                  "label": x["label"], "probability": x["probability"], "range_80": x["range_80"]}
        else:
            state["at_moment"] = {"kind": "forecast", "date": (today + timedelta(days=h)).isoformat(),
                                  "horizon_days": h, "level": None, "label": None, "probability": None,
                                  "note": (x or {}).get("note") or state["forecast"]["reason"]}
    return state


def ribbon(site, zone, today, level_fn):
    """Past part of the 'Ma zone' ribbon: level in force on each of the 14 days before today, and today."""
    out = []
    for k in range(-PAST_DAYS, 1):
        d = today + timedelta(days=k)
        r = level_fn(zone["code"], zone["type"], d)
        out.append({"offset": k, "date": d.isoformat(), "level": r["level"]})
    return out


# ---------- the sentence ----------

def _since_text(state):
    inf = state["in_force_today"]
    return f"depuis au moins le {fr_short(inf['since'])}" if inf.get("since_open") else f"depuis le {fr_short(inf['since'])}"


def _names(states, n):
    return join_fr([s["ref"] for s in states]) if len(states) < n or n == 1 else (
        "vos deux sites" if n == 2 else f"vos {n} sites")


def _groups(states, key):
    """[(level, [states])] worst level first, for the sites whose level (by `key`) is not 'aucune'."""
    hit = [s for s in states if key(s) != "aucune"]
    levels = sorted({key(s) for s in hit}, key=lambda l: -T.LEVEL_RANK[l])
    return [(l, [s for s in hit if key(s) == l]) for l in levels]


def _in_force_clause(groups, n_sites, since=None):
    """'Alerte renforcée en vigueur sur A et alerte sur B[ depuis le X]': same naming rule for today and past days."""
    (l0, g0), rest = groups[0], groups[1:]
    c = f"{label(l0)} en vigueur sur {_names(g0, n_sites)}"
    for l, g in rest:
        c += f" et {label(l)} sur {_names(g, n_sites)}"
    return c + (f" {since}" if since else "")


def _forecast_event(states, H):
    """The forecast part at horizon H, in the one reading of the screen: per site, the MOST LIKELY level at H and its
    probability, kept only when worse than the level in force on that site. Returns the worst one (then the most
    probable) with every site sharing its level and percentage, or None."""
    events = []
    for s in states:
        x = next((x for x in s["forecast"]["horizons"] if x["horizon_days"] == H and x["available"]), None)
        if x is None or T.LEVEL_RANK[x["level"]] <= T.LEVEL_RANK[s["in_force_today"]["level"]]:
            continue
        events.append({"site": s, "level": x["level"], "p": x["probability"], "row": x})
    if not events:
        return None
    top = max(events, key=lambda e: (T.LEVEL_RANK[e["level"]], e["p"]))
    same = [e for e in events if e["level"] == top["level"] and pct(e["p"]) == pct(top["p"])]
    return {"level": top["level"], "p": top["p"], "row": top["row"], "sites": [e["site"] for e in same]}


def words(sentence):
    return len([w for w in sentence.replace("(", " ").replace(")", " ").split() if w not in {";", ",", "%", "."}])


def build_sentence(states, today, h, n_sites):
    """(sentence, kind, focus, moved): `focus` = the forecast event the grey line details; `moved` = parts taken out
    of the sentence to keep it short, shown in the grey line instead."""
    if h < 0:
        day = today + timedelta(days=h)
        when = f"Le {fr_short(day)}"  # the label above the sentence says how many days ago
        groups = _groups(states, lambda s: s["at_moment"]["level"])
        if not groups:
            return f"{when}, aucune restriction n'était en vigueur sur {_names(states, n_sites)}.", "past", None, []
        full = f"{when}, {_in_force_clause(groups, n_sites)}."
        if words(full) <= MAX_WORDS or len(groups) == 1:
            return full, "past", None, []
        moved = [f"aussi en vigueur le {fr_short(day)} : {label(l)} sur {_names(g, n_sites)}" for l, g in groups[1:]]
        return f"{when}, {_in_force_clause(groups[:1], n_sites)}.", "past", None, moved

    H = HEADLINE if h == 0 else h
    groups = _groups(states, lambda s: s["in_force_today"]["level"])
    ev = _forecast_event(states, H)
    missing = [s for s in states if not s["forecast"]["available"]]
    with_fc = [s for s in states if s["forecast"]["available"]]

    def tail(merge_with=None):
        out = []
        if ev:
            who = _names(ev["sites"], n_sites)
            if merge_with is not None:
                out.append(f", la plus probable aussi sur {who} {within(H)} ({pct(ev['p'])})")
            elif groups and n_sites == 1:
                out.append(f" ; {label(ev['level'])} la plus probable {within(H)} ({pct(ev['p'])})")
            else:
                out.append(f"{' ; ' if groups else ''}{label(ev['level'])} la plus probable sur {who} {within(H)} "
                           f"({pct(ev['p'])})")
        elif groups and with_fc:
            out.append(f" ; pas d'aggravation attendue {within(H)}")
        if missing:
            out.append(f"{' ; ' if (groups or ev) else ''}prévision indisponible pour {_names(missing, n_sites)}")
        return "".join(out)

    if not groups:
        if not ev and not missing:
            return (f"Rien à signaler sur {_names(states, n_sites)} pour {period_words(H)}.", "calm", None, [])
        return cap(tail()) + ".", ("forecast_risk" if ev else "missing"), ev, []

    sinces = {(s["in_force_today"]["since"], s["in_force_today"].get("since_open")) for _, g in groups for s in g}
    since = _since_text(groups[0][1][0]) if len(sinces) == 1 else None
    moved = []
    gs, sn = groups, since
    # 1. everything; 2. without the since date; 3. only the worst level in force (the rest to the grey line)
    candidates = [(groups, since), (groups, None), (groups[:1], None)]
    for i, (gs, sn) in enumerate(candidates):
        if len(gs) < len(groups) and ev and ev["level"] == gs[0][0]:
            body = _in_force_clause(gs, n_sites) + tail(merge_with=True)  # "…, la plus probable aussi sur B …"
        else:
            body = _in_force_clause(gs, n_sites, sn) + tail()
        sentence = cap(body) + "."
        if words(sentence) <= MAX_WORDS or i == len(candidates) - 1:
            break
    if sn is None or len(gs) < len(groups):  # what the sentence left out, with each level's own start date
        moved = [f"{label(l)} en vigueur sur {_names(g, n_sites)} {_since_text(g[0])}" for l, g in groups]
    return sentence, "in_force", ev, moved


def _at_least_text(p_ge):
    """'au moins vigilance : plus de 9 chances sur 10, au moins alerte : 5 chances sur 10, …' (levels with a threshold)."""
    parts = [f"au moins {label(l)} : {chances(p_ge[l])}" for l in T.LEVELS if p_ge.get(l) is not None]
    return ", ".join(parts)


def _grey_line(states, today, h, focus, data_dates, moved):
    bits = []
    if h < 0:
        day = today + timedelta(days=h)
        bits.append(f"Arrêtés en vigueur le {fr_full(day)} (VigiEau)")
        bits += moved
        bits.append(f"la couleur de la carte reste la prévision faite le {fr_full(today)}")
    else:
        H = HEADLINE if h == 0 else h
        target = today + timedelta(days=H)
        bits.append(f"Prévision Nivo d'ici le {fr_full(target)} (+{H} j), émise le {fr_full(today)}")
        row = (focus or {}).get("row") or next(
            (x for s in states for x in s["forecast"]["horizons"] if x["horizon_days"] == H and x["available"]), None)
        if row:
            bits.append(f"niveau le plus probable : {label(row['level'])} ({pct(row['probability'])})")
            bits.append("probabilité d'atteindre " + _at_least_text(row["p_ge"]))
            bits.append(f"fourchette à 80 % : {row['range_80']['text']}")
        inf = [s for s in states if s["in_force_today"]["level"] != "aucune"]
        if not inf:
            bits.append(f"aujourd'hui ({fr_full(today)}) : aucun arrêté sur vos sites")
        else:
            bits += moved
            orders = {}
            for s in inf:
                o = s["in_force_today"]["order"]
                orders.setdefault(o["numero"], o)
            bits.append("aujourd'hui : " + ", ".join(f"arrêté {n} du {fr_full(o['date_debut'])}"
                                                     for n, o in orders.items()) + f" ({ARTICLE_NOTE})")
    if h >= 0:
        for s in states:
            if not s["forecast"]["available"]:
                why = (s["forecast"]["reason"] or "").removeprefix("Pas de prévision : ")
                bits.append(f"pas de prévision pour {s['short_name']} : {why}")
    meas = sorted({d for d in data_dates["measurements"].values() if d})
    if meas:
        bits.append("mesures Hub'Eau des stations de référence au " + ", ".join(fr_full(d) for d in meas))
    elif h >= 0:
        bits.append("aucune mesure Hub'Eau utilisée (pas de prévision)")
    bits.append("arrêtés VigiEau 2022")
    return " · ".join(bits)


# ---------- English option (lang="en", the home screen); French stays the default ----------
# Same reading as the French sentence (in force first, then the most likely level at the horizon if worse, with its
# probability), shorter so it fits the home headline: only the worst level in force is in the sentence, the rest goes
# to the grey line. Sites are named by their water source ("your boreholes", "your river pumping").

LABEL_EN = {"aucune": "no restriction", "vigilance": "vigilance", "alerte": "alert",
            "alerte_renforcee": "reinforced alert", "crise": "crisis"}
MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
ARTICLE_NOTE_EN = "article not provided by VigiEau: read it in the order's PDF"


def en_short(d):
    d = date.fromisoformat(d) if isinstance(d, str) else d
    return f"{d.day} {MONTHS_EN[d.month - 1]}"


def within_en(h):
    return {7: "this week", 14: "within 2 weeks", 21: "within 3 weeks"}.get(h, f"within {h} days")


def period_en(h):
    return {7: "this week", 14: "for the next 2 weeks", 21: "for the next 3 weeks"}.get(h, f"for the next {h} days")


def names_en(states, n_sites):
    """'your borehole(s)', 'your river pumping', or 'your sites' when the group is every site of a mixed profile."""
    src = [s.get("water_source") for s in states]
    if len(states) == n_sites and len(set(src)) > 1:
        return "your sites"
    parts = []
    k = src.count("nappe")
    if k:
        parts.append("your borehole" + ("s" if k > 1 else ""))
    k = src.count("riviere")
    if k:
        parts.append("your river pumping" + ("s" if k > 1 else ""))
    if len(src) - src.count("nappe") - src.count("riviere"):
        parts.append("your site")
    return " and ".join(parts)


def build_sentence_en(states, today, h, n_sites):
    """(sentence, kind, focus, moved) in English, same reading as build_sentence."""
    if h < 0:
        day = today + timedelta(days=h)
        groups = _groups(states, lambda s: s["at_moment"]["level"])
        if not groups:
            return f"On {en_short(day)}, no restriction was in force on {names_en(states, n_sites)}.", "past", None, []
        l0, g0 = groups[0]
        moved = [f"also in force on {en_short(day)}: {LABEL_EN[l]} on {names_en(g, n_sites)}" for l, g in groups[1:]]
        return f"On {en_short(day)}, {LABEL_EN[l0]} was in force on {names_en(g0, n_sites)}.", "past", None, moved
    H = HEADLINE if h == 0 else h
    groups = _groups(states, lambda s: s["in_force_today"]["level"])
    ev = _forecast_event(states, H)
    missing = [s for s in states if not s["forecast"]["available"]]
    if not groups and not ev and not missing:
        return f"Nothing to report {period_en(H)}.", "calm", None, []
    fc = ""
    if ev:
        who = "" if len(ev["sites"]) == len(states) else f" on {names_en(ev['sites'], n_sites)}"
        fc = f"{LABEL_EN[ev['level']]} likely{who} {within_en(H)} ({pct(ev['p'])})"
    elif missing and not groups:
        fc = f"forecast unavailable for {names_en(missing, n_sites)}"
    if not groups:
        return cap(fc) + ".", ("forecast_risk" if ev else "missing"), ev, []
    (l0, g0), rest = groups[0], groups[1:]
    inf = g0[0]["in_force_today"]
    since = f" since {'at least ' if inf.get('since_open') else ''}{en_short(inf['since'])}" if inf.get("since") else ""
    body = f"{LABEL_EN[l0]} in force on {names_en(g0, n_sites)}{since}"
    if not ev:
        fc = f"no worsening expected {within_en(H)}" if any(s["forecast"]["available"] for s in states) else ""
    elif ev["level"] == l0:  # same level as the worst in force: "…, and likely on your boreholes within 3 weeks"
        fc = f"and likely on {names_en(ev['sites'], n_sites)} {within_en(H)} ({pct(ev['p'])})"
    sentence = cap(body) + ((", " if fc.startswith("and ") else "; ") + fc if fc else "") + "."
    moved = [f"{LABEL_EN[l]} in force on {names_en(g, n_sites)} since {en_short(g[0]['in_force_today']['since'])}"
             for l, g in rest if g[0]["in_force_today"].get("since")]
    return sentence, "in_force", ev, moved


def pill_of(states, kind, ev, lang="fr"):
    """The status pill above the headline: the worst level said by the sentence (in force first) and its colour key."""
    lab = LABEL_EN if lang == "en" else {k: label(k) for k in LABEL_EN}
    in_force = " in force" if lang == "en" else " en vigueur"
    if kind == "past":
        worst = max((s["at_moment"]["level"] or "aucune" for s in states), key=lambda l: T.LEVEL_RANK[l],
                    default="aucune")
        if worst == "aucune":
            return {"level": "aucune", "kind": "calm", "text": "No restriction" if lang == "en" else "Aucune restriction"}
        return {"level": worst, "kind": "in_force", "text": cap(lab[worst]) + in_force}
    worst_in = max((s["in_force_today"]["level"] for s in states), key=lambda l: T.LEVEL_RANK[l], default="aucune")
    if worst_in != "aucune":  # in force first
        return {"level": worst_in, "kind": "in_force", "text": cap(lab[worst_in]) + in_force}
    if ev:
        return {"level": ev["level"], "kind": "forecast", "probability": ev["p"],
                "text": cap(lab[ev["level"]]) + (" likely" if lang == "en" else " probable")}
    if kind == "missing":
        return {"level": None, "kind": "missing",
                "text": "Forecast unavailable" if lang == "en" else "Prévision indisponible"}
    return {"level": "aucune", "kind": "calm", "text": "Stable conditions" if lang == "en" else "Situation stable"}


def _grey_line_en(states, today, h, focus, data_dates, moved):
    bits = []
    if h < 0:
        bits.append(f"Orders in force on {fr_full(today + timedelta(days=h))} (VigiEau)")
        bits += moved
    else:
        H = HEADLINE if h == 0 else h
        bits.append(f"Nivo forecast to {fr_full(today + timedelta(days=H))} (+{H} d), issued {fr_full(today)}")
        row = (focus or {}).get("row") or next(
            (x for s in states for x in s["forecast"]["horizons"] if x["horizon_days"] == H and x["available"]), None)
        if row:
            lo, hi = row["range_80"]["from"], row["range_80"]["to"]
            bits.append(f"most likely: {LABEL_EN[row['level']]} ({pct(row['probability'])})")
            bits.append("80 % range: " + (LABEL_EN[lo] if lo == hi else f"{LABEL_EN[lo]} → {LABEL_EN[hi]}"))
        inf = [s for s in states if s["in_force_today"]["level"] != "aucune"]
        if not inf:
            bits.append(f"today ({fr_full(today)}): no order in force on your sites")
        else:
            bits += moved
            orders = {}
            for s in inf:
                o = s["in_force_today"]["order"]
                orders.setdefault(o["numero"], o)
            bits.append("today: " + ", ".join(f"order {n} of {fr_full(o['date_debut'])}" for n, o in orders.items())
                        + f" ({ARTICLE_NOTE_EN})")
        for s in states:
            if not s["forecast"]["available"]:
                bits.append(f"no forecast for {s['short_name']}")
    meas = sorted({d for d in data_dates["measurements"].values() if d})
    if meas:
        bits.append("Hub'Eau reference-station measurements of " + ", ".join(fr_full(d) for d in meas))
    bits.append("VigiEau orders 2022")
    return " · ".join(bits)


def uncertainty_en():
    try:
        lo, hi = C._coverage()
    except FileNotFoundError:
        return "Nivo model probabilities (clipped between 2 % and 98 %), per zone; validation data not loaded."
    return (f"Nivo model probabilities (clipped between 2 % and 98 %), per zone. They are overconfident: in 2022 the "
            f"model's 90 % interval contained the real value only {round(lo * 100)} to {round(hi * 100)} % of the "
            "time (2022 is an extreme year; docs/forecast_validation.md).")


def situation(profile_id, today, h=0, *, zones_fn=None, level_fn=None, forecast_fn=None, uncertainty_fn=None,
              lang="fr", uncertainty_en_fn=None):
    """The top sentence, its grey line and the per-site summary for one profile, `today` and moment `h`.
    ValueError for a bad h, a day outside 2022 or an unknown `lang`; LookupError for an unknown profile. `zones_fn`,
    `level_fn`, `forecast_fn`, `uncertainty_fn`, `uncertainty_en_fn` replace the data files (tests). `lang="en"`
    returns the sentence, the grey line and the uncertainty in English (the French sentence stays in sentence_fr)."""
    if lang not in ("fr", "en"):
        raise ValueError(f"lang={lang!r}: must be 'fr' or 'en'.")
    zones_fn = zones_fn or C.parcel_zones
    level_fn = level_fn or C.level_in_force
    forecast_fn = forecast_fn or C.forecast_for
    uncertainty_fn = uncertainty_fn or C.uncertainty_note
    if today.year != 2022:
        raise ValueError(f"today={today} is outside 2022: the demo replays 2022 only.")
    if not (-PAST_DAYS <= h <= 0 or h in HORIZONS):
        raise ValueError(f"h={h}: must be a past day from -{PAST_DAYS} to 0, or one of {list(HORIZONS)} (the "
                         "forecast horizons).")
    if (today + timedelta(days=min(h, 0))).year != 2022:
        raise ValueError(f"today + h = {today + timedelta(days=h)} is outside 2022.")
    prof, _ = C.get_parcel(profile_id)
    sites = prof["parcels"]
    states, notes, ribbons = [], [], {}
    for site in sites:
        pz = zones_fn(site)
        if pz.get("note"):
            notes.append(f"{site['name']} : {pz['note']}")
        if not pz["zones"]:
            continue
        zone = pz["zones"][0]  # the zone of the site's water source (context.parcel_zones)
        st = site_state(site, zone, today, h, level_fn, forecast_fn)
        st["ref"] = site_ref(site, len(sites))
        states.append(st)
        ribbons[site["parcel_id"]] = ribbon(site, zone, today, level_fn)
    if not states:
        raise LookupError(f"no site of {prof['profile_id']} is in a VigiEau 2022 alert zone of Vienne")
    sentence, kind, focus, moved = build_sentence(states, today, h, len(states))
    data_dates = {"orders": "VigiEau, arrêtés de restriction 2022 (état au " + today.isoformat() + ")",
                  "measurements": {s["zone_code"]: s["forecast"]["data_date"] for s in states}}
    if h < 0:
        moment = {"kind": "past", "date": (today + timedelta(days=h)).isoformat(), "horizon_days": None,
                  "label": f"il y a {-h} jour{'s' if -h > 1 else ''}"}
    elif h == 0:
        moment = {"kind": "today", "date": today.isoformat(), "horizon_days": HEADLINE,
                  "label": "aujourd'hui (prévision sur 3 semaines)"}
    else:
        moment = {"kind": "forecast", "date": (today + timedelta(days=h)).isoformat(), "horizon_days": h,
                  "label": f"+{h} jours"}
    for s in states:
        s.pop("ref", None)
    if lang == "en":
        sentence_fr = sentence
        sentence, kind, focus, moved = build_sentence_en(states, today, h, len(states))
        if h < 0:
            moment = {**moment, "label": f"{-h} day{'s' if -h > 1 else ''} ago"}
        elif h == 0:
            moment = {**moment, "label": "today (3-week outlook)"}
        else:
            moment = {**moment, "label": f"+{h} days"}
        return {
            "sample": False, "lang": "en", "profile_id": prof["profile_id"], "profile_name": prof["name"],
            "profile_name_en": prof.get("name_en") or prof["name"],
            "fictitious": True, "fictitious_note": "Fictitious demo profile (business and site names invented).",
            "today": today.isoformat(), "h": h, "moment": moment,
            "sentence": sentence, "sentence_kind": kind, "sentence_words": words(sentence), "sentence_fr": sentence_fr,
            "pill": pill_of(states, kind, focus, "en"),
            "detail": _grey_line_en(states, today, h, focus, data_dates, moved),
            "uncertainty": (uncertainty_en_fn or uncertainty_en)(),
            "data_dates": data_dates, "sites": states, "ribbon": ribbons, "notes": notes,
            "rule": ("Sentence written by a fixed template (code), never by the language model: in force first (since "
                     "the first day at that level), then the most likely level at the horizon and its probability, "
                     "when worse than the level in force."),
            "source": "Code (src/assistant/situation.py) on the VigiEau 2022 orders and the Nivo forecast "
                      "(data/forecast/zone_forecast_2022.csv); no language-model call.",
        }
    return {
        "sample": False, "profile_id": prof["profile_id"], "profile_name": prof["name"],
        "fictitious": True, "fictitious_note": FICTITIOUS_NOTE,
        "today": today.isoformat(), "h": h, "moment": moment,
        "sentence": sentence, "sentence_kind": kind, "sentence_words": words(sentence),
        "pill": pill_of(states, kind, focus, "fr"),
        "detail": _grey_line(states, today, h, focus, data_dates, moved),
        "uncertainty": ("Probabilités du modèle Nivo (plafonnées entre 2 % et 98 %), par zone. " + uncertainty_fn()),
        "data_dates": data_dates,
        "sites": states, "ribbon": ribbons, "notes": notes,
        "rule": RULE,
        "source": "Code (src/assistant/situation.py) sur les arrêtés VigiEau 2022 et la prévision Nivo "
                  "(data/forecast/zone_forecast_2022.csv) ; aucun appel au modèle de langage.",
    }
