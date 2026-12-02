# Département choice — comparison and recommendation

**Decided on 2026-12-02: Vienne (86).** Below is the comparison it was based on.

~~Status: proposal. The decision is yours~~ (CLAUDE.md scope: "one département: [TBD]").

Compared: Deux-Sèvres (79) and Vienne (86), as asked, plus **Charente-Maritime (17)**: same Poitou-Charentes groundwater
system, the largest irrigation volumes of the three, and it shares the Marais Poitevin with 79.

All numbers come from the collectors (`docs/sources.md`), computed by `python -m src.collecte.compare_departements 79 86 17`
(output also in `data/compare_departements.csv`). Run on 2026-12-02.

## Numbers

| | 79 Deux-Sèvres | 86 Vienne | 17 Charente-Maritime |
|---|---|---|---|
| Piezometers listed by Hub'Eau | 278 | 63 | 574 |
| … with metadata spanning 2010-2022 | 28 | 34 | 103 |
| **… continuous 2010-2022** (≥ 90 % of days, no gap > 60 d) | **21** | **32** | **62** |
| River-flow stations with > 300 days of data in 2022 | 19 | 32 | 15 |
| Rain stations with ≥ 90 % of days 2010-2022 | 20 | 22 | 19 |
| Irrigation withdrawals 2022 (hm³, BNPE) | 19.89 | 29.33 | 41.55 |
| Alert zones named in 2022 orders | 29 | 27 | 21 |
| Restriction orders touching 2022 (with zones) | 86 | 86 | 37 |
| **Zone-days at "alerte" or worse, May-Oct 2022** | 2,981 | **4,435** | 3,056 |
| **Zone-days at "crise", May-Oct 2022** | 1,947 | **2,830** | 1,094 |
| Zones reaching "crise" | 21 | 25 | 15 |
| **First day a zone reached "crise"** | 2022-06-20 | **2022-05-13** | 2022-07-27 |
| Level changes May-Oct 2022 (all zones) | 40 | 108 | 78 |
| Order / framework PDFs downloaded / refused (HTTP 403) | 155 / 19 | 172 / 0 | 67 / 5 |
| Restriction-order PDFs that are scans (no text) | 79 of 89 | 85 of 86 | not measured |
| Framework-order PDFs with text | 6 of 9 | 6 of 6 | not measured |

How the 2022 restriction numbers are computed: for each zone and each day from 1 May to 31 Oct 2022, the level comes from the
order in force that day (start ≤ day ≤ end; when orders overlap, the latest start wins). A "zone-day" is one zone on one day.
Zones of both types (surface SUP and groundwater SOU) are counted.

## What it means for the product
- **Forecast (1-3 weeks ahead) needs long, continuous groundwater and flow series.** 17 has the most piezometers, 86 the most
  flow stations and a good piezometer count; 79 is the thinnest on both.
- **The demo needs restrictions that move.** 86 has the earliest crisis (mid-May), the most crisis days and the most level
  changes (108): many feed events and threshold crossings to forecast and validate. 17's crisis starts late (end of July).
- **The assistant needs readable rules.** In 86 every framework order downloaded and has text. In 79 and 17 the
  **Marais Poitevin framework order is refused (HTTP 403)** — in 79 it covers the Sèvre Niortaise / Marais Poitevin zones
  (19 orders point to it). In all départements most restriction orders are scans and need OCR.
- **Pitch.** 79 has the strongest public story (irrigation reservoirs, "bassines", Sainte-Soline) and the most irrigators per
  zone tension; 17 has the largest irrigation volumes. 86 is less known but the data is the most complete.

## Recommendation (proposal)
**Vienne (86).** It has the most complete set for what we have to show in 6 hours: 32 continuous piezometers, 32 flow stations,
the most restriction activity in 2022 (crisis from 13 May, 108 level changes) and every order PDF available.

**Alternative: Deux-Sèvres (79)** if the pitch story matters more than data completeness. Then we need the Marais Poitevin
framework order from another source (prefecture website) and accept a thinner groundwater network.

## Open points for you
1. Pick the département (86 recommended, 79 alternative).
2. Pick the replay "today" date: with 86, a date in late April / early May 2022 shows the first crisis coming 1-3 weeks ahead.
3. Should the forecast work per alert zone (what users care about) or per piezometer (what the thresholds use)? The framework
   orders define thresholds per zone using named reference stations; reading them comes first tomorrow.
