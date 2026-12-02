# Demo profiles: rules-table coverage of their uses

Generated from `data/rules/rules_86.json` with the answer stage's own selection (`select_rows`: zone, level, use, user type, resource type SUP/SOU, period; Annexe 4 public-network rows excluded). Count = matching rows. 0 = gap: the assistant will answer "no rule found" for that case.

## EARL des Grands Champs (exploitation irrigante fictive) — Les Grands Champs (zone 75_86_0012, SOU, user type exploitation_agricole)

| use | season | vigilance | alerte | alerte_renforcee | crise |
|---|---|---|---|---|---|
| irrigation_agricole | printemps (2022-05-15) | 9 | 11 | 11 | 9 |
| irrigation_agricole | été (2022-07-15) | 9 | 11 | 11 | 9 |
| micro_irrigation | printemps (2022-05-15) | 9 | 11 | 11 | 9 |
| micro_irrigation | été (2022-07-15) | 9 | 11 | 11 | 9 |
| abreuvement | printemps (2022-05-15) | 7 | 7 | 8 | 6 |
| abreuvement | été (2022-07-15) | 7 | 7 | 8 | 6 |
| prelevement_agricole_autre | printemps (2022-05-15) | 7 | 6 | 7 | 5 |
| prelevement_agricole_autre | été (2022-07-15) | 7 | 6 | 7 | 5 |

## EARL des Grands Champs (exploitation irrigante fictive) — Le Pré de la Vonne (zone 75_86_0012, SUP, user type exploitation_agricole)

| use | season | vigilance | alerte | alerte_renforcee | crise |
|---|---|---|---|---|---|
| irrigation_agricole | printemps (2022-05-15) | 8 | 11 | 10 | 10 |
| irrigation_agricole | été (2022-07-15) | 8 | 11 | 10 | 10 |
| micro_irrigation | printemps (2022-05-15) | 8 | 11 | 10 | 10 |
| micro_irrigation | été (2022-07-15) | 8 | 11 | 10 | 10 |
| abreuvement | printemps (2022-05-15) | 5 | 7 | 7 | 6 |
| abreuvement | été (2022-07-15) | 5 | 7 | 7 | 6 |
| prelevement_agricole_autre | printemps (2022-05-15) | 5 | 6 | 6 | 5 |
| prelevement_agricole_autre | été (2022-07-15) | 5 | 6 | 6 | 5 |

## Golf du Clain (golf fictif) — Forage d'arrosage du parcours (greens et fairways) (zone 75_86_0031, SOU, user type entreprise)

| use | season | vigilance | alerte | alerte_renforcee | crise |
|---|---|---|---|---|---|
| golfs_terrains_sport | printemps (2022-05-15) | 7 | 7 | 8 | 6 |
| golfs_terrains_sport | été (2022-07-15) | 7 | 7 | 8 | 6 |
| arrosage_jardins_espaces_verts | printemps (2022-05-15) | 7 | 9 | 10 | 8 |
| arrosage_jardins_espaces_verts | été (2022-07-15) | 7 | 9 | 10 | 8 |

## Laiterie de la Boivre (site industriel fictif) — Prise d'eau en rivière (process et refroidissement) (zone 75_86_0013, SUP, user type entreprise)

| use | season | vigilance | alerte | alerte_renforcee | crise |
|---|---|---|---|---|---|
| industrie | printemps (2022-05-15) | 7 | 8 | 8 | 7 |
| industrie | été (2022-07-15) | 7 | 8 | 8 | 7 |

## Gaps (no matching row)

none

Note: the framework orders define no 'crise' level in spring (DDT 86), and some measures sit only in the scanned restriction orders, which are not read (OCR not decided).

## Specific rows vs general rows (summer 2022-07-15)

General rows = 'tous_prelevements' measures that apply to every withdrawal; specific rows name the use itself.

| site | use | level | specific | general |
|---|---|---|---|---|
| golf-forage | golfs_terrains_sport | vigilance | 0 | 7 |
| golf-forage | golfs_terrains_sport | alerte | 1 | 6 |
| golf-forage | golfs_terrains_sport | alerte_renforcee | 1 | 7 |
| golf-forage | golfs_terrains_sport | crise | 1 | 5 |
| usine-prise | industrie | vigilance | 2 | 5 |
| usine-prise | industrie | alerte | 2 | 6 |
| usine-prise | industrie | alerte_renforcee | 2 | 6 |
| usine-prise | industrie | crise | 2 | 5 |
| vonne-p1 | irrigation_agricole | vigilance | 1 | 8 |
| vonne-p1 | irrigation_agricole | alerte | 4 | 7 |
| vonne-p1 | irrigation_agricole | alerte_renforcee | 3 | 8 |
| vonne-p1 | irrigation_agricole | crise | 3 | 6 |
