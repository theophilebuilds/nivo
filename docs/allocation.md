# Water allocation view (`GET /allocation`, page `/allocation`)

For each alert zone of Vienne (27 zones, each with a surface-water SUP and a groundwater SOU part = 54 entries) and
each water use of the rules table, the view shows what is allowed **in force today** and what will be allowed **at the
forecast date**, kept apart, with the article of every rule, plus the 2022 BNPE withdrawal volume per use.
Computed by code only (`src/assistant/allocation.py`); no model call.

```
GET /allocation?today=2022-04-29&h=21      # today required (422 if missing), 2022 only (400), h in 7/14/21 (400)
```

## Today vs forecast

| | In force today | Forecast |
|---|---|---|
| Level | VigiEau order in force on `today` for the zone **and type** (`context.level_in_force`, latest start wins; `aucune` if no order) | Most likely level of our model at `today + h` (`thresholds.most_likely_level` on `data/forecast/zone_forecast_2022.csv`, as `/zones`), with its probability. One level per zone code, shared by SUP and SOU |
| Orders read | the order in force and its framework order (`context.governing_docs`) | the zone's framework order (the `arrete_cadre_id` of its 2022 orders: fixed in advance, no future level used) + today's order if its published end date covers the forecast date |
| Date of the rows | `today` | the forecast date (the season can switch: DDT 86 summer starts the day after the 3rd Sunday of June, 2022-06-20) |

No order today -> "aucune restriction". No forecast (the 7 Dive du Nord zones 75_86_0016/17/25-29: cadre 29769 ties
no threshold to them, `docs/seuils_86.md`) -> "pas de prévision", change "pas de prévision", volume not assessed.
The uncertainty sentence comes from `data/forecast/metrics.json`: in 2022 the 90 % band held the real value only 74-86 %
of the time; the probabilities are overconfident. The forecast level is not a prefect's decision.

## Rows per use

- Every use present in the rules table is listed (`prelevement_agricole_autre` has no row: not shown, listed in gaps).
- Non-network uses: `answer.select_rows` as it is, with the zone type as `resource_type`. It filters on ONE user type,
  so each use is mapped to the user type it concerns:

  | use | user type |
  |---|---|
  | irrigation_agricole, micro_irrigation, abreuvement, prelevement_agricole_autre | exploitation_agricole |
  | golfs_terrains_sport, industrie, lavage_vehicules | entreprise |
  | arrosage_jardins_espaces_verts, remplissage_piscines | particulier |
  | fontaines, nettoyage_voiries_facades | collectivite |
  | tous_prelevements, eau_potable, autre, reseau_public_aep | every type is tried, rows merged; the types that matched are returned in `user_types` |

  `select_rows` also brings the general `tous_prelevements` rows (and, for irrigation, the micro-irrigation rows).
- **Public network (AEP)** `reseau_public_aep`: `select_rows` always leaves out Annexe 4 of the DDT 86 framework orders
  (measures on water taken from the public drinking-water network, `answer.is_network_supply`). Those rows are selected
  here with the same zone / level / resource / period logic (`zone_matches`, `row_period`) and appear **only** under
  this use. It is a mixed group (each tap-water use has its own measure), so its `measure` is `selon_usage`, never one
  strictest badge (a strictest "interdit" would read as "tap water banned" while the supply itself is allowed);
  `by_measure` lists the uses under each measure, `strictest_measure` and `supply_measure` (the measure of "alimentation
  en eau potable des populations") are given apart.
- Season. `answer.period_status` resolves none of the rules' period texts ("Gestion d'été du 3ème dimanche de juin au
  31 octobre", "Prélèvement de printemps", "Période d'étiage"…): all come back "unresolved". `row_period` keeps
  `period_status` and, for an unresolved text, uses the season of the same framework order as its threshold table
  writes it (`data/regles/seuils_86.csv`, resolved by `thresholds.period_bounds`): DDT 86 cadres printemps = 1 April ..
  3rd Sunday of June, été = next day .. 31 October, both / "1er avril au 31 octobre" = 1 April .. 31 October; cadre
  29822 printemps = 1 April .. 31 May, étiage = 1 June .. 31 October. A text naming no season ("période d'alerte et de
  crise", 1 row) stays unresolved: the row is kept and flagged `period_to_check`.

## Summary of one side

Several rows -> the strictest measure is summarised (interdit > restreint > sensibilisation > autorise; a full ban beats
a ban on time slots; a bigger volume cut beats a smaller one), and **all** articles are kept (`articles`, `rule_ids`;
`strictest_rule_ids`). The summary uses only the rows' structured fields: "interdit", "interdit 11h-18h",
"-30 % du volume hebdomadaire", else the measure text as written. Within the strictest measure, rows of the season
that matches the date come first and are labelled; a different cut from an article with no period (or a period to
check) is named apart, e.g. "-50 % du volume hebdomadaire (printemps) ; -30 % (article sans période)". With no
seasonal row, different cuts read "-30 % à -50 % … selon l'article". `strictest_from` says whether the strictest measure comes from a rule of
the use itself or only from a general "tous prélèvements" rule (those often carry exceptions: check the article).
No row at that level -> "pas de règle trouvée" (never guessed). `change` compares the two sides: plus strict /
identique / moins strict / pas de règle / pas de prévision.

## Volumes (BNPE)

`python -m src.collecte.bnpe_zones 86` -> `data/allocation/bnpe_volumes_86.json` (22 KB, exported to `demo_data/`).

- Volumes: `data/hubeau/prelevements/chroniques_86.csv`, year 2022 (latest cached). Water-body type: BNPE ouvrages
  referential, fetched once into `data/hubeau/prelevements/ouvrages_86.json` from
  `https://hubeau.eaufrance.fr/api/v1/prelevements/referentiel/ouvrages` (the URL without `referentiel/` returns 404),
  joined on `code_ouvrage`: `code_type_milieu` CONT (surface) -> SUP zones, SOUT (groundwater) -> SOU zones.
- Point-in-polygon in the VigiEau 2022 zone polygons of the same type. 167 points have only the commune centroid as
  coordinates (`coordinate_precision`): kept as is.
- Usage mapping: IRRIGATION -> irrigation_agricole; INDUSTRIE et ACTIVITES ECONOMIQUES (hors irrigation, hors énergie)
  -> industrie (also other economic activities: golf courses, car washes are not separated in BNPE); EAU POTABLE ->
  reseau_public_aep. Excluded: ENERGIE (27.4 million m3) and EAU TURBINEE (barrage) (5.8 billion m3): hydropower water
  is not restricted like a consumptive use and would swamp every other volume.
- 2022 totals: irrigation 29.33 million m3 (29.09 assigned, 0.24 outside every zone of its type), industry 2.10
  (2.02 assigned, 0.08 outside), drinking water 33.43 (all assigned).

**Volume affected by the forecast restriction** (`volume_affected_by_forecast_m3`) = the 2022 **annual** volume of
the zone / type / use when the forecast measure is interdit or restreint, else 0; null when it cannot be told (no
forecast, no rule at that level, use not in BNPE). It is the volume of withdrawals **subject to** the measure, **not a
volume saved**: we do not multiply by the reduction % or prorate by days, because (1) a restriction lasts an unknown
part of the season (its end is not forecast), (2) cuts apply to reference volumes (weekly authorised volume, VHR), not
to the annual declared volume, and (3) exemptions (dérogations, reserves filled in winter, art. 4.1.3) are not in BNPE.
Any such number would be invented.

Public network: the BNPE "EAU POTABLE" volume is the supply to the network. Annex 4 restricts some uses of tap water
(gardens, pools, washing…) but not "alimentation en eau potable des populations" ("pas de limitation sauf arrêté
spécifique"). So the volume counts as affected only if that supply row itself is interdit / restreint; 0 if no network
row restricts anything; otherwise null with a note (the share used for the restricted uses is not known).

Totals per use: `volume_affected_by_forecast_m3` sums the assessed zones only (`volume_assessed_m3`) and is null when
no zone could be assessed (never a 0 that means "not quantified"); `volume_not_assessed_m3` is given alongside.

## Gaps (returned in `gaps`, demo day 2022-04-29, h = 21)

- 75_86_0002 SOU is in vigilance today (Charente order, cadre 29822): cadre 29822 has no row at vigilance -> "pas de
  règle trouvée" for every use.
- Public network at vigilance (75_86_0020, forecast): Annexe 4 of cadre 29799 has no vigilance row.
- 7 zones without forecast (Dive du Nord).
- Uses absent from BNPE: every use except irrigation, industry and drinking water.
- `prelevement_agricole_autre`: no row in the rules table.
