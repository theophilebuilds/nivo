# Update feed (`/feed`)

What changed for the sites of one demo profile (fictitious), up to the chosen "today" of the 2022 replay. Computed by
code in `src/assistant/feed.py`, never by a model. The same items feed the web Feed page and the WhatsApp alerts
(`bot/whatsapp_bot.py`: `send_feed_alerts` -> `format_feed_item`).

## Contract

`GET /feed?profile_id=…&today=YYYY-MM-DD&days=N`

| parameter | default | note |
|---|---|---|
| `profile_id` | first demo profile (`ferme-vonne`) | `ferme-vonne`, `golf-clain`, `usine-boivre`; unknown -> 404 |
| `today` | demo day `2022-04-29` | optional so the WhatsApp bot can call without it; outside 2022 -> 400 |
| `days` | 30 | window of past events: days d in (today - days, today]; 1..366, else 400 |

Response: `sample: false`, `profile_id`, `profile_name`, `fictitious: true`, `today`, `days`, `window {from, to}`,
`sites` (site -> zone and type), `notes` (zone matching notes, if any), `rule` (the rules below, in French), `items`.

Items, newest first (same day: in-force before forecast, then zone and type):

| field | restriction_change | forecast_change |
|---|---|---|
| `id` | `{zone}-{SUP/SOU}-restriction_change-{date}` | `{zone}-ZONE-forecast_change-{date}` |
| `kind`, `date`, `zone_id`, `zone_name`, `title` | yes | yes |
| `zone_type` | `SUP` or `SOU` | `null` (the forecast is per zone, both types) |
| `site`, `sites` | sites of the profile in that zone and type | sites of the profile in that zone |
| `in_force` | `{level, previous_level, direction, since, until}` | absent |
| `order` | `{numero, title, arrete_id, date_debut, date_fin, pdf, ended, article: null, article_note}` | absent |
| `forecast` | absent | `{level, previous_level, probability, p_ge_alerte, previous_p_ge_alerte, p_ge_crise, alerte_crossing, triggers, horizon_days: 21, issued_on, target_date, compares_to}` |
| `uncertainty` | absent | P(>= alerte), P(crise) when a crise threshold applies, and the 2022 band coverage from `data/forecast/metrics.json` |
| `uncertainty_short` | absent | same probabilities and the 2022 band coverage in one short sentence (used in the WhatsApp text) |
| `data_date` | `date_debut` of the order (or `date_fin` of the order that ended) | oldest latest measurement of the zone's reference stations on the day the forecast was made |
| `source` | VigiEau 2022 orders | Nivo forecast |

Ids depend only on the event, not on `today` or `days`: the bot remembers sent ids and never sends an event twice.
The bot sends new items oldest first, so the latest state is the last message on the phone; its text writes every
date as dd/mm/yyyy.

## Rules

**Restriction change (in force).** For each (zone, type) of the profile's sites and each day d of the window: the
level in force on d (`src.assistant.context.level_in_force`: VigiEau 2022 orders, latest `date_debut` wins, no order =
`aucune`) differs from the level on d-1. Rises and falls both count. The item cites the order that sets the new level
(numero, start date, PDF). A fall to `aucune` cites the order that ended (`ended: true`, its `date_fin`). The article is
not in the VigiEau data: `article` is `null` and `article_note` says to read the PDF; no article is ever invented.
A new order that keeps the same level gives no item.

**Forecast change (ours).** For each zone and each day d: the forecast made on d (h = 21 days,
`data/forecast/zone_forecast_2022.csv`, most likely level by `src.forecast.thresholds.most_likely_level` as the API
does) is compared with the forecast made on d-1. Trigger if the most likely level within 21 days changes, or if
P(>= alerte within 21 days) crosses 0.5 (up or down).

**Anti-spam.** At most one forecast item per zone per day: both triggers are merged into that item (`triggers` lists
them). The forecast is per zone, so two sites of a profile in the same zone (ferme-vonne) share one item. No forecast
item when either day has no forecast (before 11 March or outside the threshold periods). No smoothing over several
days: a forecast that flips back and forth near a boundary gives one item per flip (e.g. ferme-vonne, 21-25 April 2022).

**Window.** Days before 2022-01-02 are never compared (orders before 2022 are not loaded). Only what is known on
`today` is listed: an order starting after `today` is not.

## Counts, 2022-04-01 .. 2022-08-31 (today = 2022-08-31, days = 153)

| profile | items | in force | forecast |
|---|---|---|---|
| ferme-vonne | 19 | 10 | 9 |
| golf-clain | 18 | 9 | 9 |
| usine-boivre | 11 | 6 | 5 |

No change after mid-July: from 13 July the three zones stay in crise until the end of August (order
AP_2022_DDT_SEB_719_Clain), and the forecast stays at crise.

## Data

Read through the `NIVO_DATA_DIR`-aware paths (`src.collecte.common.DATA`, `data_file`): `vigieau/zone_levels_2022_86.csv`,
`forecast/zone_forecast_2022.csv(.gz)`, `forecast/metrics.json`, `forecast/station_values.csv(.gz)`,
`regles/seuils_86.csv`, the zone polygons. All are already exported to `demo_data/`; the feed needs no new file.

Tests: `tests/test_feed.py`.
