"""The top sentence of the main screen and the sites summary, computed by CODE (a template, no model call).

For one demo profile (FICTITIOUS), a demo "today" (2022) and a moment `h` chosen on the timeline:
- h < 0 (from -14 to -1): a past day; only what was IN FORCE that day (VigiEau orders), no forecast;
- h = 0: today; the forecast part looks at the next 21 days (headline horizon, as on the map);
- h = 7, 14 or 21: the forecast made on `today`, P(zone >= level within h days) (src/forecast, read, never computed).

Rules (docs/interface.md, "The top sentence"; docs/interface_impl.md):
1. One sentence about the business's sites, never about zone codes.
2. In force first: a restriction in force today on a site opens the sentence (level, sites, since when); the order
   number, its date and the article note go in the grey line (VigiEau does not store the article: never invented).
3. A forecast is always marked as one: "probable" if P >= 60 %, "possible" if 30-60 %, not in the sentence below 30 %,
   with its probability in words ("7 chances sur 10"). Only levels worse than the one in force on the site count.
4. Nothing to say: say it plainly ("Rien à signaler ..."). Missing forecast: say it and why.
5. The grey line gives the date the sentence is about, the 80 % range of levels, what is in force today and the date of
   each source. The uncertainty of the model (too confident in 2022) is always returned.
"""

from datetime import date, timedelta

from src.assistant import context as C
from src.forecast import thresholds as T

PAST_DAYS = 14
HORIZONS = C.HORIZONS  # 7, 14, 21: the only horizons the forecast computes
HEADLINE = C.HEADLINE_HORIZON  # 21
PROBABLE, POSSIBLE = 0.6, 0.3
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
RULE = ("Phrase écrite par un modèle de texte fixe (code), jamais par le modèle de langage : en vigueur d'abord, "
        "puis la prévision, « probable » si P ≥ 60 %, « possible » si 30-60 %, rien en dessous ; seuls les niveaux "
        "plus sévères que celui en vigueur sur le site comptent.")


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
    return "n.d." if p is None else f"{round(p * 100)} %"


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


def _in_force(zone, day, level_fn):
    r = level_fn(zone["code"], zone["type"], day)
    return {"date": day.isoformat(), "level": r["level"], "label": label(r["level"]), "order": _order(r["order"]),
            "since": r["order"]["date_debut"] if r["order"] else None, "source": r["source"]}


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

def _events(states, H):
    """Forecast events at horizon H: per site, the worst level above the one in force with P >= 30 %."""
    probable, possible = [], []
    for s in states:
        x = next((x for x in s["forecast"]["horizons"] if x["horizon_days"] == H and x["available"]), None)
        if x is None:
            continue
        floor = T.LEVEL_RANK[s["in_force_today"]["level"]]
        best_prob = best_poss = None
        for lvl in T.LEVELS:
            p = x["p_ge"].get(lvl)
            if p is None or T.LEVEL_RANK[lvl] <= floor:
                continue
            if p >= PROBABLE:
                best_prob = (lvl, p)
            elif p >= POSSIBLE:
                best_poss = (lvl, p)
        if best_prob:
            probable.append({"site": s, "level": best_prob[0], "p": best_prob[1], "range": x["range_80"]})
        if best_poss and (not best_prob or T.LEVEL_RANK[best_poss[0]] > T.LEVEL_RANK[best_prob[0]]):
            possible.append({"site": s, "level": best_poss[0], "p": best_poss[1], "range": x["range_80"]})
    return probable, possible


def _worst_group(events):
    """The most severe event (then the most probable), and every site sharing its level and its words."""
    if not events:
        return None
    top = max(events, key=lambda e: (T.LEVEL_RANK[e["level"]], e["p"]))
    same = [e for e in events if e["level"] == top["level"] and chances(e["p"]) == chances(top["p"])]
    return {"level": top["level"], "p": top["p"], "range": top["range"], "sites": [e["site"] for e in same]}


def _names(states, n):
    return join_fr([s["ref"] for s in states]) if len(states) < n or n == 1 else (
        "vos deux sites" if n == 2 else f"vos {n} sites")


def build_sentence(states, today, h, n_sites):
    """(sentence, kind, focus) for the moment h. `focus` = the sites and forecast the grey line talks about."""
    if h < 0:
        day = today + timedelta(days=h)
        hit = [s for s in states if s["at_moment"]["level"] != "aucune"]
        when = f"Le {fr_short(day)} (il y a {-h} jour{'s' if -h > 1 else ''})"
        if not hit:
            return (f"{when}, aucune restriction n'était en vigueur sur {_names(states, n_sites)}.", "past", None)
        worst = max(hit, key=lambda s: T.LEVEL_RANK[s["at_moment"]["level"]])["at_moment"]["level"]
        grp = [s for s in hit if s["at_moment"]["level"] == worst]
        return (f"{when}, {label(worst)} en vigueur sur {_names(grp, n_sites)}.", "past", None)

    H = HEADLINE if h == 0 else h
    parts, kind = [], "calm"
    in_force = [s for s in states if s["in_force_today"]["level"] != "aucune"]
    if in_force:
        kind = "in_force"
        levels = sorted({s["in_force_today"]["level"] for s in in_force}, key=lambda l: -T.LEVEL_RANK[l])
        groups = [[s for s in in_force if s["in_force_today"]["level"] == l] for l in levels]
        since = {s["in_force_today"]["since"] for s in in_force}
        clause = cap(label(levels[0])) + " en vigueur sur " + _names(groups[0], n_sites)
        for l, g in zip(levels[1:], groups[1:]):
            clause += f" et {label(l)} sur {_names(g, n_sites)}"
        if len(since) == 1:
            clause += f" depuis le {fr_short(since.pop())}"
        parts.append(clause)

    probable, possible = _events(states, H)
    top, poss = _worst_group(probable), _worst_group(possible)
    if poss and top and T.LEVEL_RANK[poss["level"]] <= T.LEVEL_RANK[top["level"]]:
        poss = None
    focus = top or poss
    if top:
        kind = kind if kind == "in_force" else "forecast_risk"
        who = "" if (in_force and len(top["sites"]) == n_sites and n_sites == 1) else f" sur {_names(top['sites'], n_sites)}"
        c = f"{label(top['level'])} probable{who} {within(H)} ({chances(top['p'])})"
        if poss:
            c += f", {label(poss['level'])} possible ({chances(poss['p'])})"
        parts.append(c)
    elif poss:
        kind = kind if kind == "in_force" else "forecast_risk"
        who = "" if (in_force and n_sites == 1) else f" sur {_names(poss['sites'], n_sites)}"
        parts.append(f"{label(poss['level'])} possible{who} {within(H)} ({chances(poss['p'])})")

    missing = [s for s in states if not s["forecast"]["available"]]
    with_fc = [s for s in states if s["forecast"]["available"]]
    if in_force and not focus and with_fc:
        parts.append(f"pas d'aggravation probable {within(H)}")
    if missing:
        parts.append(f"prévision indisponible pour {_names(missing, n_sites)}")
        if not in_force and not focus:
            kind = "missing"

    if not parts or (not in_force and not focus and not missing):
        return (f"Rien à signaler sur {_names(states, n_sites)} pour {period_words(H)}.", "calm",
                {"sites": with_fc, "range": None})
    s = " ; ".join(parts)
    return cap(s) + ".", kind, focus


def _grey_line(states, today, h, focus, data_dates):
    bits = []
    if h < 0:
        day = today + timedelta(days=h)
        bits.append(f"Arrêtés en vigueur le {fr_full(day)} (VigiEau)")
        bits.append(f"la couleur de la carte reste la prévision faite le {fr_full(today)}")
    else:
        H = HEADLINE if h == 0 else h
        target = today + timedelta(days=H)
        bits.append(f"Prévision Nivo pour la période jusqu'au {fr_full(target)} (+{H} j), émise le {fr_full(today)}")
        ref = (focus or {}).get("range") or next(
            (x["range_80"] for s in states for x in s["forecast"]["horizons"] if x["horizon_days"] == H
             and x["available"]), None)
        if ref:
            bits.append(f"fourchette à 80 % : {ref['text']}")
        inf = [s for s in states if s["in_force_today"]["level"] != "aucune"]
        if not inf:
            bits.append(f"aujourd'hui ({fr_full(today)}) : aucun arrêté sur vos sites")
        else:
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


def situation(profile_id, today, h=0, *, zones_fn=None, level_fn=None, forecast_fn=None, uncertainty_fn=None):
    """The top sentence, its grey line and the per-site summary for one profile, `today` and moment `h`.
    ValueError for a bad h or a day outside 2022; LookupError for an unknown profile. `zones_fn`, `level_fn`,
    `forecast_fn`, `uncertainty_fn` replace the data files (tests)."""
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
    sentence, kind, focus = build_sentence(states, today, h, len(states))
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
    return {
        "sample": False, "profile_id": prof["profile_id"], "profile_name": prof["name"],
        "fictitious": True, "fictitious_note": FICTITIOUS_NOTE,
        "today": today.isoformat(), "h": h, "moment": moment,
        "sentence": sentence, "sentence_kind": kind,
        "detail": _grey_line(states, today, h, focus, data_dates),
        "uncertainty": ("Probabilités du modèle Nivo (plafonnées entre 2 % et 98 %), par zone. " + uncertainty_fn()),
        "data_dates": data_dates,
        "sites": states, "ribbon": ribbons, "notes": notes,
        "rule": RULE,
        "source": "Code (src/assistant/situation.py) sur les arrêtés VigiEau 2022 et la prévision Nivo "
                  "(data/forecast/zone_forecast_2022.csv) ; aucun appel au modèle de langage.",
    }
