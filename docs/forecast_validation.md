# Prévision de franchissement des seuils — validation 2022 (Vienne, 86)

Généré par `python -m src.forecast.model 86` le 2026-12-02 (ne pas éditer à la main). Sorties : `data/forecast/`.
Le calcul est fait par notre code (LightGBM), jamais par le LLM ; le LLM ne fait que lire et expliquer ces chiffres.

## Verdict

- Minimum sur h jours (ce qui décide d'un franchissement), MAE normalisée : le modèle bat la persistance dans 6/6 cas (type × horizon) et la tendance dans 6/6.
- Valeur en t+h (trajectoire centrale affichée), MAE normalisée : le modèle bat la persistance dans 1/6 cas seulement et la tendance dans 6/6 ; là où il perd contre la persistance, la trajectoire centrale n'apporte rien de plus que « la valeur reste ».
- Franchissements par station (Brier, toutes lignes) : le modèle bat la persistance dans 6/6 cas et la tendance dans 6/6 ; nouveaux franchissements : 6/6 et 6/6. Rappel sur les nouveaux franchissements : 0.32 à 0.57 (la moitié environ des franchissements nouveaux sont manqués à P ≥ 0,5).
- Contre les arrêtés réels (zone, nouveaux passages) : le modèle bat la persistance en Brier dans 8/9 cas (horizon × niveau) et la tendance dans 9/9.
- Intervalle 90 % trop étroit en 2022 : couverture 0.74 à 0.86 (90 % attendu) ; 2022 est une année extrême, hors de ce que 2010-2021 a montré. Les probabilités sont donc trop sûres d'elles.

## Méthode

- **Stations** : les 39 stations de référence des arrêtés-cadres 2022 (rôle `reference`, code Hub'Eau connu ; cadre 30005 retiré, copie de 29791). Séries Hub'Eau : piézométrie `niveau_nappe_eau` (m NGF), hydrométrie QmnJ (l/s).
- **Modèle** : par horizon h ∈ {7, 14, 21} jours et par type (piézo, débit), régression quantile LightGBM (q05, q25, q50, q75, q95), entraînée sur toutes les stations du type (66 stations de la table + 4 hors 86). Cibles : variation jusqu'au **minimum sur (t, t+h]** (franchissement) et jusqu'à la **valeur en t+h** (trajectoire centrale). Normalisation par station : piézo en écarts-types 2010-2021 ; débit en log(1 + l/s). Variables : valeur normalisée, pentes 7/14/30 j, anomalie / climatologie 2010-2021, pluie 7/30/60 j, classe CDI (EDO), jour de l'année, ancienneté de la mesure, échelle de la station. Paramètres fixés a priori (300 arbres, taux 0,05, 31 feuilles), **aucun réglage sur 2022**. Quantiles triés par ligne (monotones).
- **Apprentissage / test** : apprentissage sur les dates dont la cible tombe au plus tard le 31/12/2021 ; test sur toutes les dates de prévision de 2022.
- **Probabilité de franchissement** dans h jours = P(minimum sur (t, t+h] < seuil), lue sur la fonction de répartition interpolée linéairement entre les quantiles prédits ; sous q05 → 0, au-dessus de q95 → 1, puis **bornée à [0,02 ; 0,98]** (le modèle ne dit jamais « impossible » ni « certain »).
- **Seuil retenu pour une fenêtre (t, t+h]** : le plus haut seuil du niveau applicable un jour quelconque de la fenêtre (conservateur au passage printemps → été) ; aucun seuil si aucune période ne couvre la fenêtre. Quand un niveau a deux seuils le même jour (DCR1/DCR2, DCR Riv/DCR Np), le plus haut (franchi en premier) est retenu.
- **Périodes** : printemps DDT 86 = 1er avril → 3e dimanche de juin inclus (19/06/2022) ; été = lendemain (20/06/2022) → 31 octobre ; « 1er avril au 31 octobre » tel quel ; Cogest'Eau : printemps 1er avril → 31 mai, étiage 1er juin → 31 octobre (résolution journalière : le 1er juin, majoritairement après 8 h, est compté en étiage) ; Vindelle alerte printemps 7 m3/s du 01/04 au 15/05 puis 4,5 m3/s du 16/05 au 31/05. Hors période : aucun seuil ne s'applique (pas de probabilité).
- **Unités** : débits convertis en l/s (m3/s × 1000, m3/h ÷ 3,6). Seuils piézométriques en profondeur (m, négatifs = −profondeur_nappe) convertis **en m NGF** : seuil NGF = offset + seuil, avec offset = médiane de (niveau_nappe_eau + profondeur_nappe) de la série Hub'Eau de la station (cote du repère). Doué-la-Fontaine est déjà en m NGF. L'API renvoie tout dans l'unité du seuil (m3/s ; m de profondeur négatifs ; m NGF).
- **Zone** : P(zone ≥ niveau dans h jours) = **max** sur ses stations de référence et sur les niveaux ≥ ce niveau de la probabilité de franchissement. Niveau le plus probable = argmax de P(exactement ce niveau). La règle de persistance des arrêtés (« pendant deux jours consécutifs », art. 5.1 ; Cogest'Eau : début de période hebdomadaire en étiage) est **ignorée** dans la probabilité : on prévoit le franchissement, pas la décision.
- **Bases de comparaison** : persistance (la valeur ne bouge pas) et tendance linéaire (valeur + pente 14 j × h ; minimum de la droite sur (t, t+h] ; débits ≥ 0). Elles donnent des probabilités 0/1.
- **Hypothèse de démo** : la mesure du jour t est supposée disponible le jour t (le délai de publication réel Hub'Eau de 1 à 2 jours est ignoré).

## Erreurs sur les valeurs (2022, toutes stations du type)

MAE normalisée : piézo en écarts-types de la station, débit en log(1 + l/s). MAE native : piézo en m, débit en m3/s (dominée par les grandes rivières). `coverage90` = part des valeurs réelles dans l'intervalle q05-q95 du modèle (90 % attendu). Lignes où les trois prévisions existent (la tendance demande une valeur 14 jours avant).

| kind | h | target | n | mae_norm_model | mae_norm_persistence | mae_norm_trend | mae_native_model | mae_native_persistence | mae_native_trend | coverage90 |
|---|---|---|---|---|---|---|---|---|---|---|
| piezo | 7 | value at t+h | 12383 | 0.0777 | 0.0815 | 0.0932 | 0.1807 | 0.191 | 0.2225 | 0.858 |
| piezo | 7 | min over (t, t+h] | 12466 | 0.0555 | 0.0693 | 0.067 | 0.1293 | 0.1522 | 0.1556 | 0.853 |
| piezo | 14 | value at t+h | 12133 | 0.1317 | 0.1261 | 0.1611 | 0.3093 | 0.2972 | 0.3938 | 0.821 |
| piezo | 14 | min over (t, t+h] | 12237 | 0.0876 | 0.1144 | 0.112 | 0.215 | 0.2516 | 0.2698 | 0.811 |
| piezo | 21 | value at t+h | 11889 | 0.1899 | 0.1629 | 0.2235 | 0.432 | 0.3793 | 0.5426 | 0.774 |
| piezo | 21 | min over (t, t+h] | 11998 | 0.1156 | 0.1551 | 0.1538 | 0.2916 | 0.341 | 0.376 | 0.782 |
| flow | 7 | value at t+h | 12528 | 0.3208 | 0.3191 | 0.6171 | 4.4538 | 4.5121 | 6.2143 | 0.809 |
| flow | 7 | min over (t, t+h] | 12530 | 0.1569 | 0.2324 | 0.4787 | 1.8877 | 3.5452 | 3.9716 | 0.829 |
| flow | 14 | value at t+h | 12283 | 0.4471 | 0.4029 | 1.1883 | 5.9807 | 5.292 | 8.9378 | 0.76 |
| flow | 14 | min over (t, t+h] | 12285 | 0.1983 | 0.3346 | 0.9946 | 1.8776 | 4.7097 | 5.2781 | 0.797 |
| flow | 21 | value at t+h | 12038 | 0.5027 | 0.4584 | 1.6495 | 7.1997 | 5.5518 | 10.7259 | 0.737 |
| flow | 21 | min over (t, t+h] | 12040 | 0.2266 | 0.4139 | 1.4305 | 1.9309 | 5.4657 | 5.9666 | 0.767 |

## Franchissement des seuils dans h jours (2022, stations de référence)

Chaque ligne = station × niveau × date × horizon avec un seuil applicable. `events` = franchissements réels. Alerte = P ≥ 0,5. Rappel = part des franchissements annoncés ; FAR (false-alarm ratio) = part des alertes qui ne se réalisent pas. `new` = seulement les cas où la valeur en t est encore au-dessus du seuil (le cas difficile : la persistance n'y annonce jamais rien).

| subset | kind | h | n | events | brier_model | brier_pers | brier_trend | recall_model | recall_pers | recall_trend | far_model | far_pers | far_trend |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all | piezo | 7 | 15053 | 5910 | 0.0183 | 0.027 | 0.0243 | 0.957 | 0.936 | 0.954 | 0.017 | 0.005 | 0.017 |
| all | piezo | 14 | 15586 | 6342 | 0.0271 | 0.0446 | 0.0423 | 0.935 | 0.894 | 0.931 | 0.024 | 0.004 | 0.036 |
| all | piezo | 21 | 16105 | 6732 | 0.0333 | 0.0594 | 0.0554 | 0.919 | 0.861 | 0.915 | 0.025 | 0.003 | 0.049 |
| all | flow | 7 | 15959 | 11010 | 0.0429 | 0.0842 | 0.1077 | 0.943 | 0.886 | 0.923 | 0.027 | 0.01 | 0.079 |
| all | flow | 14 | 16512 | 11979 | 0.0547 | 0.1272 | 0.148 | 0.92 | 0.829 | 0.891 | 0.026 | 0.005 | 0.097 |
| all | flow | 21 | 17065 | 12732 | 0.0605 | 0.1579 | 0.1648 | 0.911 | 0.791 | 0.876 | 0.024 | 0.003 | 0.099 |
| new (above threshold at t) | piezo | 7 | 9489 | 376 | 0.0261 | 0.0396 | 0.0354 | 0.319 | 0.0 | 0.285 | 0.368 | — | 0.385 |
| new (above threshold at t) | piezo | 14 | 9893 | 672 | 0.0405 | 0.0679 | 0.0644 | 0.388 | 0.0 | 0.345 | 0.32 | — | 0.459 |
| new (above threshold at t) | piezo | 21 | 10290 | 937 | 0.0502 | 0.0911 | 0.0848 | 0.422 | 0.0 | 0.388 | 0.262 | — | 0.452 |
| new (above threshold at t) | flow | 7 | 6105 | 1250 | 0.0972 | 0.2048 | 0.2627 | 0.494 | 0.0 | 0.346 | 0.238 | — | 0.645 |
| new (above threshold at t) | flow | 14 | 6526 | 2047 | 0.1293 | 0.3137 | 0.3629 | 0.529 | 0.0 | 0.378 | 0.183 | — | 0.586 |
| new (above threshold at t) | flow | 21 | 6964 | 2663 | 0.1426 | 0.3824 | 0.3957 | 0.572 | 0.0 | 0.416 | 0.145 | — | 0.52 |

## Avance sur les arrêtés réels (montées de zone à alerte ou plus, 2022)

Niveau réel d'une zone = max des niveaux eaux superficielles (SUP) et souterraines (SOU) en vigueur ; en cas de chevauchement, l'arrêté au `date_debut` le plus récent l'emporte. `lead_*_days` = nombre de jours consécutifs, jusqu'à la veille de l'arrêté, où P(zone ≥ niveau dans 21 j) ≥ 0,5 (0 = pas d'alerte la veille ; 21 = alerte tenue au moins 21 jours ; une alerte qui clignote ne compte que depuis son dernier allumage ; vide = aucun seuil de ce niveau applicable). `p_model_d-7` / `p_model_d-1` = probabilité du modèle 7 jours et 1 jour avant. `data_crossing` = début du franchissement en cours dans les données (une station de la zone sous le seuil du niveau ou pire) ; `order_lag_days` = jours entre ce franchissement et l'arrêté (négatif : l'arrêté précède le franchissement dans nos données ; vide : pas de franchissement à la date de l'arrêté ni dans les 14 jours après — l'arrêté repose alors sur autre chose : point nodal, autre indicateur, comité).

| zone_code | date_debut | from_level | level | lead_model_days | p_model_d-7 | p_model_d-1 | lead_trend_days | lead_persistence_days | data_crossing | order_lag_days | note |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 75_86_0001 | 2022-05-23 | aucune | alerte | 11 | 0.84 | 0.98 | 21 | 6 | 2022-05-17 | 6 |  |
| 75_86_0001 | 2022-06-21 | alerte | alerte_renforcee | 21 | 0.98 | 0.81 | 8 | 0 | — | — |  |
| 75_86_0001 | 2022-06-22 | alerte_renforcee | crise | 0 | 0.53 | 0.15 | 0 | 0 | — | — |  |
| 75_86_0001 | 2022-07-18 | vigilance | alerte | 21 | 0.98 | 0.98 | 12 | 10 | 2022-07-08 | 10 |  |
| 75_86_0001 | 2022-07-25 | alerte | alerte_renforcee | 21 | 0.98 | 0.98 | 19 | 12 | 2022-07-13 | 12 |  |
| 75_86_0001 | 2022-08-19 | alerte_renforcee | crise | 17 | 0.92 | 0.98 | 21 | 6 | 2022-08-13 | 6 |  |
| 75_86_0002 | 2022-04-01 | aucune | alerte | 0 | 0.02 | 0.02 | 5 | 0 | — | — | début de saison (1er avril) |
| 75_86_0002 | 2022-05-06 | vigilance | alerte | 0 | 0.02 | 0.22 | 3 | 0 | — | — |  |
| 75_86_0002 | 2022-07-28 | vigilance | alerte_renforcee | 0 | 0.46 | 0.44 | 0 | 0 | 2022-08-10 | -13 |  |
| 75_86_0002 | 2022-08-25 | alerte_renforcee | crise | 0 | 0.34 | 0.12 | 0 | 0 | — | — |  |
| 75_86_0003 | 2022-05-26 | aucune | crise | 0 | 0.02 | 0.02 | 1 | 0 | — | — |  |
| 75_86_0006 | 2022-05-30 | vigilance | alerte | 12 | 0.78 | 0.8 | 21 | 0 | 2022-05-30 | 0 |  |
| 75_86_0006 | 2022-06-21 | alerte | alerte_renforcee | 13 | 0.86 | 0.87 | 7 | 4 | — | — |  |
| 75_86_0006 | 2022-07-18 | vigilance | alerte_renforcee | 14 | 0.98 | 0.98 | 13 | 7 | 2022-07-11 | 7 |  |
| 75_86_0006 | 2022-07-25 | alerte_renforcee | crise | 14 | 0.98 | 0.68 | 20 | 0 | 2022-07-31 | -6 |  |
| 75_86_0008 | 2022-04-01 | aucune | alerte | 14 | 0.7 | 0.73 | 11 | 0 | 2022-04-05 | -4 | début de saison (1er avril) |
| 75_86_0008 | 2022-04-22 | alerte | alerte_renforcee | 2 | 0.39 | 0.88 | 7 | 1 | 2022-04-21 | 1 |  |
| 75_86_0008 | 2022-05-23 | alerte_renforcee | crise | — | — | — | — | — | — | — | aucun seuil crise applicable dans les 21 j avant (printemps : pas de crise) |
| 75_86_0009 | 2022-04-01 | aucune | alerte_renforcee | 21 | 0.98 | 0.98 | 8 | 8 | 2022-04-02 | -1 | début de saison (1er avril) |
| 75_86_0009 | 2022-04-22 | alerte | alerte_renforcee | 21 | 0.83 | 0.98 | 3 | 3 | 2022-04-19 | 3 |  |
| 75_86_0009 | 2022-06-03 | alerte_renforcee | crise | 4 | — | 0.98 | 4 | 4 | — | — |  |
| 75_86_0009 | 2022-07-07 | alerte_renforcee | crise | 21 | 0.98 | 0.98 | 21 | 21 | 2022-06-20 | 17 |  |
| 75_86_0010 | 2022-04-01 | aucune | alerte_renforcee | 21 | 0.98 | 0.98 | 14 | 14 | 2022-04-01 | 0 | début de saison (1er avril) |
| 75_86_0010 | 2022-04-22 | alerte | alerte_renforcee | 11 | 0.98 | 0.98 | 6 | 6 | 2022-04-16 | 6 |  |
| 75_86_0010 | 2022-06-21 | alerte_renforcee | crise | 21 | 0.98 | 0.98 | 21 | 11 | 2022-06-20 | 1 |  |
| 75_86_0010 | 2022-07-12 | alerte_renforcee | crise | 21 | 0.84 | 0.98 | 5 | 3 | 2022-07-09 | 3 |  |
| 75_86_0011 | 2022-04-01 | aucune | alerte_renforcee | 21 | 0.98 | 0.98 | 21 | 21 | 2022-04-01 | 0 | début de saison (1er avril) |
| 75_86_0011 | 2022-05-13 | alerte_renforcee | crise | — | — | — | — | — | — | — | aucun seuil crise applicable dans les 21 j avant (printemps : pas de crise) |
| 75_86_0012 | 2022-05-20 | vigilance | alerte | 21 | 0.98 | 0.98 | 21 | 18 | 2022-05-02 | 18 |  |
| 75_86_0012 | 2022-05-26 | alerte | alerte_renforcee | 21 | 0.98 | 0.94 | 0 | 0 | 2022-05-29 | -3 |  |
| 75_86_0012 | 2022-06-21 | alerte_renforcee | crise | 14 | 0.65 | 0.98 | 4 | 4 | 2022-06-20 | 1 |  |
| 75_86_0013 | 2022-04-01 | aucune | alerte | 21 | 0.98 | 0.98 | 15 | 15 | 2022-04-01 | 0 | début de saison (1er avril) |
| 75_86_0013 | 2022-05-06 | aucune | alerte_renforcee | 9 | 0.8 | 0.98 | 10 | 6 | 2022-04-30 | 6 |  |
| 75_86_0013 | 2022-05-20 | alerte_renforcee | crise | — | — | — | — | — | — | — | aucun seuil crise applicable dans les 21 j avant (printemps : pas de crise) |
| 75_86_0014 | 2022-05-06 | aucune | alerte | 0 | 0.02 | 0.02 | 0 | 0 | — | — |  |
| 75_86_0014 | 2022-05-13 | alerte | alerte_renforcee | 0 | 0.02 | 0.02 | 2 | 0 | — | — |  |
| 75_86_0014 | 2022-06-21 | alerte_renforcee | crise | 0 | 0.12 | 0.19 | 0 | 0 | — | — |  |
| 75_86_0014 | 2022-07-07 | alerte | alerte_renforcee | 11 | 0.83 | 0.98 | 10 | 7 | 2022-06-30 | 7 |  |
| 75_86_0014 | 2022-07-12 | alerte_renforcee | crise | 0 | 0.45 | 0.48 | 13 | 0 | — | — |  |
| 75_86_0018 | 2022-05-23 | aucune | alerte | 16 | 0.98 | 0.98 | 21 | 11 | 2022-05-12 | 11 |  |
| 75_86_0018 | 2022-06-21 | alerte | crise | 14 | 0.98 | 0.98 | 9 | 8 | 2022-06-20 | 1 |  |
| 75_86_0019 | 2022-06-06 | aucune | alerte | 17 | 0.98 | 0.76 | 0 | 0 | 2022-06-16 | -10 |  |
| 75_86_0019 | 2022-06-21 | alerte | alerte_renforcee | 0 | 0.54 | 0.43 | 2 | 0 | — | — |  |
| 75_86_0019 | 2022-08-12 | alerte_renforcee | crise | 9 | 0.88 | 0.98 | 13 | 6 | — | — |  |
| 75_86_0020 | 2022-05-09 | aucune | alerte | 8 | 0.8 | 0.98 | 12 | 3 | 2022-05-06 | 3 |  |
| 75_86_0020 | 2022-05-23 | alerte | alerte_renforcee | 7 | 0.62 | 0.98 | 21 | 6 | — | — |  |
| 75_86_0020 | 2022-06-21 | alerte | alerte_renforcee | 14 | 0.98 | 0.98 | 15 | 9 | — | — |  |
| 75_86_0020 | 2022-06-22 | alerte_renforcee | crise | 0 | 0.98 | 0.32 | 16 | 0 | — | — |  |
| 75_86_0020 | 2022-07-11 | vigilance | alerte_renforcee | 14 | 0.79 | 0.98 | 6 | 2 | 2022-07-09 | 2 |  |
| 75_86_0020 | 2022-07-22 | alerte_renforcee | crise | 13 | 0.98 | 0.98 | 17 | 8 | 2022-07-14 | 8 |  |
| 75_86_0021 | 2022-06-06 | aucune | alerte | 17 | 0.98 | 0.76 | 0 | 0 | 2022-06-16 | -10 |  |
| 75_86_0021 | 2022-06-21 | alerte | alerte_renforcee | 0 | 0.54 | 0.43 | 2 | 0 | — | — |  |
| 75_86_0021 | 2022-08-12 | alerte_renforcee | crise | 9 | 0.88 | 0.98 | 13 | 6 | — | — |  |
| 75_86_0022 | 2022-06-06 | aucune | alerte | 9 | 0.89 | 0.64 | 0 | 0 | 2022-06-15 | -9 |  |
| 75_86_0022 | 2022-06-21 | alerte | alerte_renforcee | 1 | 0.55 | 0.57 | 3 | 0 | — | — |  |
| 75_86_0022 | 2022-08-13 | alerte_renforcee | crise | 0 | 0.08 | 0.09 | 0 | 0 | — | — |  |
| 75_86_0023 | 2022-06-06 | aucune | alerte | 9 | 0.89 | 0.64 | 0 | 0 | 2022-06-15 | -9 |  |
| 75_86_0023 | 2022-06-21 | alerte | alerte_renforcee | 1 | 0.55 | 0.57 | 3 | 0 | — | — |  |
| 75_86_0024 | 2022-06-06 | aucune | alerte | 9 | 0.89 | 0.64 | 0 | 0 | 2022-06-15 | -9 |  |
| 75_86_0024 | 2022-06-21 | alerte | alerte_renforcee | 1 | 0.55 | 0.57 | 3 | 0 | — | — |  |
| 75_86_0030 | 2022-04-01 | aucune | alerte | 21 | 0.98 | 0.98 | 21 | 21 | 2022-04-01 | 0 | début de saison (1er avril) |
| 75_86_0030 | 2022-04-08 | alerte | alerte_renforcee | 18 | 0.87 | 0.58 | 0 | 0 | 2022-04-13 | -5 |  |
| 75_86_0030 | 2022-06-21 | alerte_renforcee | crise | 21 | 0.98 | 0.98 | 21 | 21 | 2022-06-20 | 1 |  |
| 75_86_0030 | 2022-07-04 | alerte_renforcee | crise | 21 | 0.98 | 0.98 | 21 | 21 | 2022-06-20 | 14 |  |
| 75_86_0031 | 2022-05-06 | aucune | alerte | 8 | 0.75 | 0.98 | 14 | 1 | 2022-05-05 | 1 |  |
| 75_86_0031 | 2022-05-13 | alerte | alerte_renforcee | 1 | 0.64 | 0.5 | 21 | 0 | 2022-05-20 | -7 |  |
| 75_86_0031 | 2022-06-21 | alerte_renforcee | crise | 3 | 0.16 | 0.59 | 4 | 0 | — | — |  |
| 75_86_0031 | 2022-07-07 | vigilance | alerte_renforcee | 9 | 0.8 | 0.98 | 0 | 0 | 2022-07-07 | 0 |  |
| 75_86_0031 | 2022-07-12 | alerte_renforcee | crise | 0 | 0.2 | 0.5 | 5 | 0 | — | — |  |

Résumé : 69 montées à alerte ou plus dans les 20 zones couvertes, dont 3 sans seuil applicable pour ce niveau (crise au printemps). Sur les 66 autres, la veille de l'arrêté le modèle donnait P ≥ 0,5 pour 51 (avance tenue médiane 11 j, ≥ 7 j pour 44), la tendance pour 52 (médiane 8 j), la persistance pour 34 (médiane 1 j). Délai entre le franchissement visible dans les données et l'arrêté (`order_lag_days`, quand il existe) : médiane 1 j ; une avance du modèle plus longue que ce délai est de l'anticipation, le reste est la lecture des seuils avant le comité.

## Contre les arrêtés réels, jour par jour (zones couvertes, 2022)

Pour chaque zone couverte et chaque date t : événement = le niveau réel de la zone atteint ≥ niveau un jour de (t, t+h] ; alerte = P(zone ≥ niveau dans h) ≥ 0,5. Persistance et tendance : la même règle de zone (max sur les stations) appliquée à leurs probabilités 0/1. `new` = la zone est sous ce niveau en t. Attention : les arrêtés suivent aussi les points nodaux, d'autres indicateurs et les comités, que le modèle ne voit pas.

| subset | h | level | n_zone_days | events | brier_model | recall_model | far_model | brier_pers | recall_pers | far_pers | brier_trend | recall_trend | far_trend |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 7 | alerte | 4400 | 3545 | 0.1464 | 0.806 | 0.044 | 0.2273 | 0.742 | 0.031 | 0.2309 | 0.793 | 0.091 |
| new (zone below the level at t) | 7 | alerte | 1033 | 185 | 0.1381 | 0.681 | 0.506 | 0.151 | 0.6 | 0.425 | 0.3204 | 0.73 | 0.675 |
| all | 7 | alerte_renforcee | 4400 | 3231 | 0.1847 | 0.719 | 0.042 | 0.25 | 0.674 | 0.022 | 0.2566 | 0.743 | 0.111 |
| new (zone below the level at t) | 7 | alerte_renforcee | 1346 | 182 | 0.0913 | 0.621 | 0.472 | 0.1048 | 0.489 | 0.35 | 0.2637 | 0.687 | 0.704 |
| all | 7 | crise | 2899 | 1874 | 0.1533 | 0.734 | 0.021 | 0.2066 | 0.687 | 0.009 | 0.2522 | 0.723 | 0.135 |
| new (zone below the level at t) | 7 | crise | 1151 | 139 | 0.0707 | 0.554 | 0.274 | 0.0704 | 0.496 | 0.138 | 0.2302 | 0.612 | 0.713 |
| all | 14 | alerte | 4540 | 3721 | 0.1258 | 0.832 | 0.034 | 0.2399 | 0.723 | 0.021 | 0.2156 | 0.81 | 0.083 |
| new (zone below the level at t) | 14 | alerte | 1173 | 360 | 0.1455 | 0.717 | 0.293 | 0.208 | 0.478 | 0.246 | 0.3078 | 0.75 | 0.501 |
| all | 14 | alerte_renforcee | 4540 | 3393 | 0.1741 | 0.726 | 0.038 | 0.267 | 0.652 | 0.014 | 0.267 | 0.758 | 0.132 |
| new (zone below the level at t) | 14 | alerte_renforcee | 1486 | 343 | 0.1204 | 0.574 | 0.328 | 0.1696 | 0.359 | 0.206 | 0.3419 | 0.659 | 0.634 |
| all | 14 | crise | 3039 | 2035 | 0.1475 | 0.735 | 0.015 | 0.2369 | 0.651 | 0.007 | 0.2682 | 0.736 | 0.157 |
| new (zone below the level at t) | 14 | crise | 1263 | 269 | 0.1055 | 0.498 | 0.141 | 0.1552 | 0.305 | 0.099 | 0.2961 | 0.636 | 0.617 |
| all | 21 | alerte | 4680 | 3878 | 0.1142 | 0.843 | 0.029 | 0.2547 | 0.705 | 0.017 | 0.2115 | 0.817 | 0.081 |
| new (zone below the level at t) | 21 | alerte | 1313 | 513 | 0.1651 | 0.655 | 0.222 | 0.2628 | 0.417 | 0.177 | 0.2993 | 0.776 | 0.411 |
| all | 21 | alerte_renforcee | 4680 | 3543 | 0.1601 | 0.737 | 0.028 | 0.2855 | 0.63 | 0.012 | 0.2603 | 0.769 | 0.128 |
| new (zone below the level at t) | 21 | alerte_renforcee | 1626 | 491 | 0.1192 | 0.609 | 0.198 | 0.23 | 0.291 | 0.154 | 0.3438 | 0.674 | 0.547 |
| all | 21 | crise | 3179 | 2173 | 0.1463 | 0.736 | 0.014 | 0.2586 | 0.626 | 0.007 | 0.2749 | 0.748 | 0.167 |
| new (zone below the level at t) | 21 | crise | 1379 | 382 | 0.1261 | 0.503 | 0.103 | 0.2125 | 0.254 | 0.076 | 0.3263 | 0.67 | 0.559 |

## Couverture

- Stations de référence : 39 codes Hub'Eau dans les arrêtés-cadres ; 39 avec données 2022 et seuils exploitables ; 27 rattachées à au moins une zone VigiEau.
- Zones : 20/27 zones avec seuils et stations (75_86_0001, 75_86_0002, 75_86_0003, 75_86_0006, 75_86_0008, 75_86_0009, 75_86_0010, 75_86_0011, 75_86_0012, 75_86_0013, 75_86_0014, 75_86_0018, 75_86_0019, 75_86_0020, 75_86_0021, 75_86_0022, 75_86_0023, 75_86_0024, 75_86_0030, 75_86_0031).
- Stations hors 86 construites avec `build_station` (pluie de la station Météo-France 86 la plus proche) : 04855X0077/PZ (Doué-en-Anjou, pluie à 34.81 km); L700061001 (La Vienne à Nouâtre, pluie à 26.36 km); L712301001 (La Veude à Lémeré [Moulin de Coutureau], pluie à 17.4 km); R222001003 (La Charente à Vindelle - Coursac, pluie à 48.94 km)
- Non couvert : les 7 secteurs de la Dive du Nord (non nommés dans l'arrêté-cadre, voir `docs/seuils_86.md`) ; les points nodaux SDAGE (DSA/DCR, `role = nodal`) ne sont pas utilisés ; Sarzec, source de La Douce, lavoir des Roches-Prémaries, Bréjeuille (pas de station Hub'Eau) ; Pouançay, Cuhon 1 et 2, Doué et les piézomètres de l'infra-Toarcien sont prévus mais sans zone VigiEau 2022.
- Repère piézométrique : l'offset Hub'Eau est supposé être le repère de l'arrêté (non garanti, voir `docs/seuils_86.md`).

| station_id | kind | name | display_unit | offset_m | zones | has_data_2022 | rain_distance_km | source |
|---|---|---|---|---|---|---|---|---|
| 04855X0077/PZ | piezo | Piézomètre de Doué�La�Fontaine (Cénomanien Libre) 04855X0077/PZ | m NGF | 57.83 |  | True | 34.81 | built with build_station (outside the département) |
| 05662X0005/S | piezo | Piézomètre de Puzé 1 à Champigny le sec | m | 97.85 | 75_86_0011 | True | 6.59 | feature table 86 |
| 05662X0024/S | piezo | Piézomètre de Cuhon 1 (Jurassique Moyen Captif) à Cuhon | m | 99.72 |  | True | 13.53 | feature table 86 |
| 05662X0073/S | piezo | Piézomètre de Cuhon 2 (Jurassique Supérieur Libre) à Cuhon | m | 99.72 |  | True | 13.48 | feature table 86 |
| 05664X0064/S6 | piezo | Piézomètre de Chabournay à Chabournay | m | 85.98 | 75_86_0011 | True | 3.61 | feature table 86 |
| 05666X0006/P | piezo | Piézomètre de Villiers à Villiers | m | 129.99 | 75_86_0009 | True | 6.01 | feature table 86 |
| 05668X0080/P | piezo | Piézomètre des Lourdines à Migné-Auxance | m | 103.75 | 75_86_0009 | True | 5.64 | feature table 86 |
| 05891X0044/F | piezo | Piézomètre de La Raudière | m | 146.09 |  | True | 5.81 | feature table 86 |
| 05892X0032/F | piezo | Piézomètre de La Preille | m | 145.79 |  | True | 1.72 | feature table 86 |
| 05896X0058/CAGNOC | piezo | Piézomètre de Cagnoche à Coulombiers | m | 153.56 | 75_86_0030 | True | 10.44 | feature table 86 |
| 05905X0047/F2 | piezo | Piézomètre de la Vallée Moreau aux Roches-Prémaries | m | 125.76 | 75_86_0030 | True | 13.16 | feature table 86 |
| 06121X0001/S | piezo | Piézomètre de Rouillé | m | 152.97 |  | True | 6.04 | feature table 86 |
| 06123X0044/S | piezo | Piézomètre de Choué | m | 111.08 |  | True | 6.7 | feature table 86 |
| 06124X0026/F | piezo | Piézomètre de Fontjoise | m | 98.95 |  | True | 13.0 | feature table 86 |
| 06131X0035/DAUFFA | piezo | Piézomètre du Petit chez Dauffard | m | 134.36 | 75_86_0010 | True | 3.86 | feature table 86 |
| 06135X0049/S | piezo | Piézomètre de La Charpraie | m | 125.54 | 75_86_0010 | True | 2.31 | feature table 86 |
| 06373X0113/P | piezo | Commune de SAINT-PIERRE-d'EXIDEUIL : Piézomètre de Bonnardelière | m | 118.0 |  | True | 4.22 | feature table 86 |
| 06381X0033/S | piezo | Piézomètre des Saizines | m | 151.28 |  | True | 8.62 | feature table 86 |
| 06381X0040/S | piezo | Piézomètre des Renardières à SAINT-ROMAIN | m | 137.55 | 75_86_0031 | True | 7.98 | feature table 86 |
| L140061001 | flow | Site hydrométrique de Lussac�Les�Châteaux sur la Vienne | m3/s | — | 75_86_0022;75_86_0023;75_86_0024 | True | 2.61 | feature table 86 |
| L210301001 | flow | Site hydrométrique de Voulon (Neuil) sur le Clain | m3/s | — | 75_86_0014 | True | 9.52 | feature table 86 |
| L220161002 | flow | Site hydrométrique de VOULON (Petit Allier) sur le Clain (Vivonne) | m3/s | — | 75_86_0031 | True | 11.03 | feature table 86 |
| L225301001 | flow | Site hydrométrique de Cloué | m3/s | — | 75_86_0012 | True | 3.38 | feature table 86 |
| L231301001 | flow | Site hydrométrique de Château�Larcher | m3/s | — | 75_86_0010 | True | 12.92 | feature table 86 |
| L234161002 | flow | Site hydrométrique de POITIERS sur le Clain | m3/s | — | 75_86_0030 | True | 3.33 | feature table 86 |
| L240403001 | flow | Site hydrométrique de Vouneuil�sous�Biard sur la Boivre | m3/s | — | 75_86_0013 | True | 3.48 | feature table 86 |
| L244301001 | flow | Site hydrométrique de Quinçay sur l'Auxance | m3/s | — | 75_86_0009 | True | 5.49 | feature table 86 |
| L252301001 | flow | Site hydrométrique de Saint Martin la Pallu | m3/s | — | 75_86_0011 | True | 8.05 | feature table 86 |
| L303301001 | flow | Site hydrométrique de Châtellerault sur l'Ozon | m3/s | — | 75_86_0020 | True | 4.43 | feature table 86 |
| L312301001 | flow | Site hydrométrique de Thuré sur l'Envigne | m3/s | — | 75_86_0018 | True | 6.23 | feature table 86 |
| L320062001 | flow | Site hydrométrique d’Ingrandes�sur�Vienne | m3/s | — | 75_86_0018;75_86_0019;75_86_0020;75_86_0021 | True | 7.08 | feature table 86 |
| L541181001 | flow | Site hydrométrique de Montmorillon sur la Gartempe | m3/s | — | 75_86_0006 | True | 2.5 | feature table 86 |
| L574192002 | flow | Site hydrométrique d'Angles�sur�l'Anglin sur l'Anglin | m3/s | — | 75_86_0001 | True | 15.5 | feature table 86 |
| L580181001 | flow | Site hydrométrique de Vicq sur Gartempe sur la Gartempe | m3/s | — | 75_86_0001;75_86_0006 | True | 14.64 | feature table 86 |
| L602071001 | flow | Site hydrométrique de Leugny sur la Creuse | m3/s | — | 75_86_0003 | True | 14.36 | feature table 86 |
| L700061001 | flow | Site hydrométrique de Nouâtre | m3/s | — |  | True | 26.36 | built with build_station (outside the département) |
| L712301001 | flow | Site hydrométrique de Léméré | m3/s | — | 75_86_0008 | True | 17.4 | built with build_station (outside the département) |
| L852301001 | flow | Site hydrométrique de Pouançay | m3/s | — |  | True | 15.79 | feature table 86 |
| R222001003 | flow | Station de VINDELLE | m3/s | — | 75_86_0002 | True | 48.94 | built with build_station (outside the département) |
