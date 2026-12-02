"""Update feed, computed by code (no model call): what changed for the zones of a demo profile's sites, up to a day.

Two kinds of items, never mixed (docs/feed.md):
- "restriction_change" (IN FORCE): the level in force for (zone, zone type) on day d differs from day d-1 (rise or
  fall). Level = src.assistant.context.level_in_force (VigiEau 2022 orders, latest date_debut wins). The item cites the
  order that sets the new level (numero, date_debut, pdf); when the level falls to "aucune", it cites the order that
  ended. The article is not in the VigiEau data: the item says so, it never invents one.
- "forecast_change" (FORECAST, ours): on day d, compared with day d-1, the most likely level within 21 days changes, or
  P(>= alerte within 21 days) crosses 0.5 (up or down). Read from data/forecast/zone_forecast_2022.csv with
  src.forecast.thresholds.most_likely_level, as the API does. Carries the probability, the horizon, the day the
  forecast was made, the date of the measurements and its uncertainty (data/forecast/metrics.json).

Anti-spam: at most one forecast item per zone per day (both triggers are merged into that one item); the forecast is
per zone, so two sites in the same zone share it. No item when either day has no forecast (e.g. before the threshold
period starts). Restriction items: one per (zone, type) and day, only when the level differs.

Days compared: d in (today - days, today], and never before 2022-01-02 (the orders before 2022 are not loaded, so a
change on 1 January cannot be told). Only what is known on `today` is listed: an order starting after `today` is not.
"""

from datetime import date, timedelta

from src.assistant import context as C
from src.forecast import thresholds as T

KINDS = ("restriction_change", "forecast_change")
HORIZON = C.HEADLINE_HORIZON  # 21 days, the headline horizon of the map and /ask
CROSS = 0.5  # P(>= alerte within 21 d) crossing this value triggers a forecast item
FIRST_DAY = date(2022, 1, 2)  # first day that can be compared with the day before (2022 orders only)
DEFAULT_DAYS = 30
ARTICLE_NOTE = "L'article de l'arrêté n'est pas dans les données VigiEau : il faut le lire dans le PDF de l'arrêté."
RESTRICTION_SOURCE = "VigiEau, arrêtés de restriction 2022 (data/vigieau/zone_levels_2022_86.csv)"
FORECAST_SOURCE = ("Prévision Nivo (modèle LightGBM sur Hub'Eau, Météo-France, EDO), calculée par notre code, jamais "
                   "par le modèle de langage (data/forecast/zone_forecast_2022.csv).")
RULE = ("Restriction : un élément quand le niveau en vigueur d'une zone (et d'un type d'eau) change d'un jour à "
        "l'autre, avec l'arrêté qui le fixe. Prévision : au plus un élément par zone et par jour, quand le niveau le plus "
        f"probable d'ici {HORIZON} jours change ou que P(au moins alerte d'ici {HORIZON} jours) franchit "
        f"{int(CROSS * 100)} % ; aucun élément si l'un des deux jours n'a pas de prévision.")


def _fr(d):
    return d.strftime("%d/%m/%Y") if isinstance(d, date) else date.fromisoformat(d).strftime("%d/%m/%Y")


def _pct(p):
    return "n.d." if p is None else f"{round(p * 100)} %"


def _label(level):
    return C.LEVEL_LABEL.get(level, level)


def _order_block(order, ended=False):
    return {"numero": order["numero"], "title": order["title"], "arrete_id": order["arrete_id"],
            "date_debut": order["date_debut"], "date_fin": order["date_fin"], "pdf": order["pdf"],
            "ended": ended, "article": None, "article_note": ARTICLE_NOTE}


def profile_sites(profile_id=None):
    """(profile, restriction keys {(zone, type): {name, sites}}, forecast keys {zone: {name, sites}}, notes)."""
    prof, _ = C.get_parcel(profile_id)  # LookupError for an unknown profile
    by_type, by_zone, notes = {}, {}, []
    for par in prof["parcels"]:
        pz = C.parcel_zones(par)
        if pz["note"]:
            notes.append(f"{par['parcel_id']} : {pz['note']}")
        site = {"parcel_id": par["parcel_id"], "name": par["name"], "water_source": par.get("water_source")}
        for z in pz["zones"]:
            by_type.setdefault((z["code"], z["type"]), {"name": z["name"], "sites": []})["sites"].append(site)
            sites = by_zone.setdefault(z["code"], {"name": z["name"], "sites": []})["sites"]
            if site not in sites:
                sites.append(site)
    return prof, by_type, by_zone, notes


def _days(today, days):
    start = max(today - timedelta(days=days - 1), FIRST_DAY)
    return [start + timedelta(days=i) for i in range((today - start).days + 1)]


def restriction_changes(zone, ztype, zone_name, sites, days, rows=None):
    """restriction_change items for one (zone, type) over `days`: level on d differs from level on d-1."""
    out = []
    for d in days:
        prev, cur = C.level_in_force(zone, ztype, d - timedelta(days=1), rows), C.level_in_force(zone, ztype, d, rows)
        if prev["level"] == cur["level"]:
            continue
        up = T.LEVEL_RANK[cur["level"]] > T.LEVEL_RANK[prev["level"]]
        tlabel = C.TYPE_LABEL.get(ztype, ztype)
        if cur["order"]:
            order = _order_block(cur["order"])
            verb = "hausse" if up else "baisse"
            title = (f"{zone_name} ({tlabel}) : {verb} de « {_label(prev['level'])} » à « {_label(cur['level'])} » "
                     f"le {_fr(d)} (arrêté {order['numero']}).")
            data_date = order["date_debut"]
        else:  # level falls to "aucune": cite the order that ended
            order = _order_block(prev["order"], ended=True)
            title = (f"{zone_name} ({tlabel}) : fin des restrictions le {_fr(d)} (l'arrêté {order['numero']} "
                     f"a pris fin le {_fr(order['date_fin'])} ; aucun autre arrêté VigiEau 2022 en vigueur).")
            data_date = order["date_fin"]
        out.append({
            "id": f"{zone}-{ztype}-restriction_change-{d.isoformat()}",
            "kind": "restriction_change", "date": d.isoformat(),
            "zone_id": zone, "zone_type": ztype, "zone_type_label": tlabel, "zone_name": zone_name,
            "site": sites[0], "sites": sites, "title": title,
            "in_force": {"level": cur["level"], "previous_level": prev["level"], "direction": "up" if up else "down",
                         "since": d.isoformat(), "until": cur["order"]["date_fin"] if cur["order"] else None},
            "order": order, "data_date": data_date, "source": RESTRICTION_SOURCE})
    return out


def _h21(zone, d, table):
    """(most likely level, P(level), P(>= alerte), P(>= crise)) at 21 days for the forecast made on d; None if none."""
    r = table.get((zone, d.isoformat(), HORIZON))
    if r is None:
        return None
    p_ge = {l: C._num(r.get(f"p_model_ge_{l}")) for l in T.LEVELS}
    if all(v is None for v in p_ge.values()):
        return None
    lvl, exact = T.most_likely_level(p_ge)
    return {"level": lvl, "probability": C._num(exact[lvl]), "p_ge_alerte": p_ge["alerte"],
            "p_ge_crise": p_ge["crise"]}


def forecast_changes(zone, zone_name, sites, days, table=None, data_date_fn=None):
    """forecast_change items for one zone over `days`: at most one per day (level change and/or 0.5 crossing)."""
    table = C._forecast_table() if table is None else table
    data_date_fn = C.forecast_data_date if data_date_fn is None else data_date_fn
    out = []
    for d in days:
        prev, cur = _h21(zone, d - timedelta(days=1), table), _h21(zone, d, table)
        if prev is None or cur is None:
            continue
        triggers = []
        if cur["level"] != prev["level"]:
            triggers.append("level_change")
        pa, ca = prev["p_ge_alerte"], cur["p_ge_alerte"]
        crossing = None
        if pa is not None and ca is not None and (pa >= CROSS) != (ca >= CROSS):
            crossing = "up" if ca >= CROSS else "down"
            triggers.append("alerte_crossing")
        if not triggers:
            continue
        if "level_change" in triggers:
            title = (f"Prévision Nivo pour {zone_name} : niveau le plus probable d'ici {HORIZON} jours "
                     f"« {_label(cur['level'])} » ({_pct(cur['probability'])}), contre « {_label(prev['level'])} » "
                     f"la veille.")
        else:
            title = (f"Prévision Nivo pour {zone_name} : la probabilité d'être au moins en alerte d'ici {HORIZON} "
                     f"jours {'passe au-dessus de' if crossing == 'up' else 'repasse sous les'} 50 % "
                     f"({_pct(pa)} → {_pct(ca)}).")
        unc = (f"P(au moins alerte d'ici {HORIZON} j) = {_pct(ca)} ; "
               + (f"P(crise d'ici {HORIZON} j) = {_pct(cur['p_ge_crise'])}. " if cur["p_ge_crise"] is not None
                  else "aucun seuil de crise applicable dans cette période. ")
               + C.uncertainty_note())
        lo, hi = C._coverage()
        unc_short = (f"P(au moins alerte d'ici {HORIZON} j) = {_pct(ca)}"
                     + (f", P(crise d'ici {HORIZON} j) = {_pct(cur['p_ge_crise'])}" if cur["p_ge_crise"] is not None else "")
                     + f". Prévision trop sûre d'elle en 2022 (intervalle 90 % tenu {round(lo * 100)}-"
                     f"{round(hi * 100)} % du temps).")
        out.append({
            "id": f"{zone}-ZONE-forecast_change-{d.isoformat()}",
            "kind": "forecast_change", "date": d.isoformat(),
            "zone_id": zone, "zone_type": None, "zone_type_label": "toute la zone (eaux superficielles et souterraines)",
            "zone_name": zone_name, "site": sites[0], "sites": sites, "title": title,
            "forecast": {"level": cur["level"], "previous_level": prev["level"], "probability": cur["probability"],
                         "p_ge_alerte": ca, "previous_p_ge_alerte": pa, "p_ge_crise": cur["p_ge_crise"],
                         "alerte_crossing": crossing, "triggers": triggers, "horizon_days": HORIZON,
                         "issued_on": d.isoformat(), "target_date": (d + timedelta(days=HORIZON)).isoformat(),
                         "compares_to": "niveau de la zone = le plus haut des niveaux SUP et SOU"},
            "uncertainty": unc, "uncertainty_short": unc_short, "data_date": data_date_fn(zone, d),
            "source": FORECAST_SOURCE})
    return out


def build_feed(profile_id=None, today=None, days=DEFAULT_DAYS, rows=None, table=None, data_date_fn=None):
    """The feed of one demo profile: items newest first. LookupError for an unknown profile, ValueError for a day
    outside 2022 or a bad window. `rows`, `table`, `data_date_fn` replace the data files (tests)."""
    today = today or C.DEMO_TODAY
    if today.year != 2022:
        raise ValueError(f"today={today} is outside 2022: the demo replays 2022 only (orders and forecasts exist for "
                         "2022-01-01 .. 2022-12-31).")
    if not 1 <= days <= 366:
        raise ValueError(f"days={days}: must be between 1 and 366.")
    prof, by_type, by_zone, notes = profile_sites(profile_id)
    window = _days(today, days)
    items = []
    for (zone, ztype), v in sorted(by_type.items()):
        items += restriction_changes(zone, ztype, v["name"], v["sites"], window, rows)
    for zone, v in sorted(by_zone.items()):
        items += forecast_changes(zone, v["name"], v["sites"], window, table, data_date_fn)
    # newest first; same day: in-force before forecast, then zone and type (stable order)
    items.sort(key=lambda it: (KINDS.index(it["kind"]), it["zone_id"], it["zone_type"] or ""))
    items.sort(key=lambda it: it["date"], reverse=True)  # stable: keeps the same-day order above
    return {
        "sample": False, "profile_id": prof["profile_id"], "profile_name": prof["name"], "fictitious": True,
        "fictitious_note": "Profils de démonstration fictifs (entreprises et sites inventés).",
        "today": today.isoformat(), "days": days,
        "window": {"from": window[0].isoformat() if window else None, "to": today.isoformat()},
        "sites": [{"parcel_id": s["parcel_id"], "name": s["name"], "zone_id": z, "zone_type": t, "zone_name": v["name"]}
                  for (z, t), v in sorted(by_type.items()) for s in v["sites"]],
        "notes": notes, "rule": RULE, "items": items,
    }
