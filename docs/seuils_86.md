# Seuils des arrêtés-cadres 2022 — Vienne (86)

Généré par `python -m src.regles.seuils 86` (ne pas éditer à la main). Table complète : `data/regles/seuils_86.csv` (614 lignes, une par zone × station × niveau × période).

## Ce que contient la table

- Chaque seuil est recopié tel qu'écrit (`threshold_text`), avec l'arrêté-cadre, l'annexe/article, la page du PDF et un extrait (`source_excerpt`). Le test `tests/test_seuils.py` vérifie que chaque `threshold_text` et chaque extrait figurent dans le texte de leur page.
- Quatre PDF sur cinq (Ghostscript) n'ont pas de couche texte exploitable (polices sans table Unicode). Le texte est reconstruit sans OCR : chaque glyphe embarqué est comparé, contour par contour, à la police Arial installée ; un contour identique donne la lettre, sinon le caractère reste `�` (jamais deviné). Les seuils ont été relus sur les pages rendues (exemples : Dive du Nord p. 23, Clain p. 46). Le PDF Cogest'Eau (29822) a une vraie couche texte.
- `role` : `reference` = point de référence d'une zone ; `nodal` = point nodal SDAGE, dont le franchissement (DSA, DCR) s'applique à tout le bassin (art. 4.5 des arrêtés DDT 86).
- Les niveaux suivent VigiEau : vigilance, alerte, alerte_renforcee, crise. DCR1/DCR2 (et « DCR Riv » / « DCR Np ») sont tous `crise` ; `level_label_in_text` garde le libellé exact.

### Unités

- `m` : 271 seuils
- `m3/s` : 231 seuils
- `m NGF` : 18 seuils
- `m3/h` : 8 seuils
- `l/s` : 8 seuils

Piézomètres : les arrêtés DDT 86 donnent presque tous des **profondeurs en mètres, écrites en négatif** (« -17,60 m »). Elles se comparent à `-profondeur_nappe` de Hub'Eau (ordres de grandeur cohérents : Cuhon 1, profondeur 15,54 m le 1/08/2022, seuils -15,60 à -20 m). Deux points sont en **m NGF**, à comparer à `niveau_nappe_eau` : Doué-la-Fontaine (Dive du Nord) et la seconde colonne de Sarzec (Clain), où le texte donne la cote du repère (81,85 m) : 81,85 − 16,40 = 65,45. Le repère de l'arrêté et celui de Hub'Eau ne sont pas garantis identiques : à vérifier station par station avant de tracer la ligne de seuil.

### Saisons

Oui, les seuils changent avec la saison. Arrêtés DDT 86 (art. 3) : gestion de printemps « du 1er avril au 3eme dimanche de juin inclus (minuit) », gestion d'été « du 3eme dimanche de juin (minuit) au 31 octobre inclus » ; quelques points n'ont qu'un jeu de seuils du 1er avril au 31 octobre (Nouâtre, Leugny, Doué-la-Fontaine, source de La Douce, lavoir des Roches-Prémaries). Au printemps il n'y a pas de niveau crise : l'alerte renforcée de printemps interdit déjà les prélèvements. Cogest'Eau (art. 2) : printemps du 1er avril au 1er juin à 8H00, étiage ensuite ; l'Alerte Printemps de Vindelle a deux valeurs selon la quinzaine. Les seuils SDAGE des points nodaux (DSA, DCR) n'ont pas de période (`period` vide).

### Persistance

Arrêtés DDT 86, art. 5.1 : franchissement constaté « pendant deux jours consécutifs » (moyenne journalière). Cogest'Eau, Annexe 2 § 3 : « pendant au moins deux (2) jours consécutifs » au printemps et pour la crise ; en étiage, alerte et alerte renforcée s'appliquent « au commencement d'une nouvelle période hebdomadaire » si la moyenne journalière est passée sous le seuil.

## Couverture des 27 zones 2022

- **20/27** zones ont au moins un seuil `alerte` et un seuil `crise` sur une station dont le code Hub'Eau est trouvé ; **20/27** en ne comptant que les points de référence (hors points nodaux).
- Zones sans seuil : 7 — 75_86_0016 (secteur de La Grimaudière), 75_86_0017 (secteur du Prepson), 75_86_0025 (secteur de la Petite Maine), 75_86_0026 (secteur de  la Dive canalisée), 75_86_0027 (secteur des sources de la Dive), 75_86_0028 (secteur de la Briande), 75_86_0029 (secteur du Marais de la Dive). Raison : l'arrêté-cadre de la Dive du Nord ne nomme pas ces secteurs (voir plus bas).

| zone | nom VigiEau | arrêté-cadre | stations (codes) | niveaux trouvés | rattachement |
|---|---|---|---|---|---|
| 75_86_0001 | Bassin de la Gartempe - sous bassin de l'Anglin | 29800 | L574192002, L580181001 | vigilance, alerte, alerte_renforcee, crise | nom identique |
| 75_86_0002 | Bassin de la Charente - secteur Charente Amont | 29822 | R222001003 | alerte, alerte_renforcee, crise | nom identique |
| 75_86_0003 | Bassin de la Creuse | 29800 | L602071001 | vigilance, alerte, alerte_renforcee, crise | nom identique |
| 75_86_0006 | Bassin de la Gartempe | 29800 | L541181001, L580181001 | vigilance, alerte, alerte_renforcee, crise | nom identique |
| 75_86_0008 | Bassin de la Vienne Tourangelle - sous bassin de la Veude et du Négron | 29800 | L700061001, L712301001 | vigilance, alerte, alerte_renforcee, crise | nom identique |
| 75_86_0009 | Bassin du Clain - sous bassin de l'Auxance | 29791 | 05666X0006/P, 05668X0080/P, L244301001 | vigilance, alerte, alerte_renforcee, crise | nom identique |
| 75_86_0010 | Bassin du Clain - sous bassin de la Clouère | 29791 | 06131X0035/DAUFFA, 06135X0049/S, L231301001, — | vigilance, alerte, alerte_renforcee, crise | nom identique |
| 75_86_0011 | Bassin du Clain - sous bassin de la Pallu | 29791 | 05662X0005/S, 05664X0064/S6, L252301001 | vigilance, alerte, alerte_renforcee, crise | nom identique |
| 75_86_0012 | Bassin du Clain - sous bassin de la Vonne | 29791 | L225301001 | vigilance, alerte, alerte_renforcee, crise | nom identique |
| 75_86_0013 | Bassin du Clain - sous bassin de la Boivre | 29791 | L240403001 | vigilance, alerte, alerte_renforcee, crise | nom identique |
| 75_86_0014 | Bassin du Clain - sous bassin de la Dive du Sud et de la Bouleure | 29791 | L210301001, — | vigilance, alerte, alerte_renforcee, crise | nom approchant (mots communs: bouleure, dive) — à confirmer |
| 75_86_0016 | Bassin de la Dive du Nord - secteur de La Grimaudière | 29769 | — | — | non nommée dans l'arrêté-cadre |
| 75_86_0017 | Bassin de la Dive du Nord - secteur du Prepson | 29769 | — | — | non nommée dans l'arrêté-cadre |
| 75_86_0018 | Bassin de la Vienne - sous-bassin de l'Envigne | 29799 | L312301001, L320062001 | vigilance, alerte, alerte_renforcee, crise | nom identique |
| 75_86_0019 | Bassin de la Vienne - sous-bassin Clain - Creuse | 29799 | L320062001 | vigilance, alerte, alerte_renforcee, crise | nom identique |
| 75_86_0020 | Bassin de la Vienne - sous-bassin de l'Ozon | 29799 | L303301001, L320062001 | vigilance, alerte, alerte_renforcee, crise | nom identique |
| 75_86_0021 | Bassin de la Vienne - sous-bassin Talbat - Clain | 29799 | L320062001 | vigilance, alerte, alerte_renforcee, crise | nom identique |
| 75_86_0022 | Bassin de la Vienne - sous-bassin Blourde-Talbat | 29799 | L140061001 | vigilance, alerte, alerte_renforcee, crise | nom identique |
| 75_86_0023 | Bassin de la Vienne - sous-bassin Issoire - Blourde | 29799 | L140061001 | vigilance, alerte, alerte_renforcee, crise | nom identique |
| 75_86_0024 | Bassin de la Vienne - sous-bassin des Blourdes | 29799 | L140061001 | vigilance, alerte, alerte_renforcee, crise | nom identique |
| 75_86_0025 | Bassin de la Dive du Nord - secteur de la Petite Maine | 29769 | — | — | non nommée dans l'arrêté-cadre |
| 75_86_0026 | Bassin de la Dive du Nord - secteur de  la Dive canalisée | 29769 | — | — | non nommée dans l'arrêté-cadre |
| 75_86_0027 | Bassin de la Dive du Nord - secteur des sources de la Dive | 29769 | — | — | non nommée dans l'arrêté-cadre |
| 75_86_0028 | Bassin de la Dive du Nord - secteur de la Briande | 29769 | — | — | non nommée dans l'arrêté-cadre |
| 75_86_0029 | Bassin de la Dive du Nord - secteur du Marais de la Dive | 29769 | — | — | non nommée dans l'arrêté-cadre |
| 75_86_0030 | Bassin du Clain - sous bassin du Clain Aval | 29791 | 05896X0058/CAGNOC, 05905X0047/F2, L234161002, — | vigilance, alerte, alerte_renforcee, crise | nom identique |
| 75_86_0031 | Bassin du Clain - sous bassin du Clain Amont | 29791 | 06381X0040/S, L220161002 | vigilance, alerte, alerte_renforcee, crise | nom identique |

## Stations hors Vienne (séries à télécharger)

- Tht du bassin du Thouet à Montreuil Bellay — `non trouvé` (none) — plusieurs stations possibles: L840211001 Le Thouet à Montreuil-Bellay - Pont Napoléon (49), L840211002 Le Thouet à Montreuil-Bellay - Montreuil St Eloi (49)
- Piézomètre de Doué�La�Fontaine (Cénomanien Libre) 04855X0077/PZ — `04855X0077/PZ` (code_in_text) — Hub'Eau: Doué - Cénomanien (Doué-en-Anjou)
- Piézomètre de Bréjeuille supra à Rom (79) — `non trouvé` (none) — aucune station Hub'Eau piézométrie trouvée
- Vn1 du bassin de la Vienne à Nouâtre (37) sur la Vienne — `L700061001` (name) — Hub'Eau: La Vienne à Nouâtre (37)
- Site hydrométrique de Nouâtre — `L700061001` (name) — Hub'Eau: La Vienne à Nouâtre (37)
- Vn1 du bassin Veude�Négron à Nouâtre (37) sur la Vienne — `L700061001` (name) — Hub'Eau: La Vienne à Nouâtre (37)
- Site hydrométrique de Léméré — `L712301001` (name) — Hub'Eau: La Veude à Lémeré [Moulin de Coutureau] (37)
- Station de VINDELLE — `R222001003` (name) — seule station en service parmi R222001001, R222001003 ; Hub'Eau: La Charente à Vindelle - Coursac (16)

## Tables par arrêté-cadre

### Bassin_Dive_Du_Nord_DDT86-79-49_ACI n°163_2022 (cadre_29769.pdf)

- Les 7 zones VigiEau 2022 de la Dive du Nord (secteurs Briande, Grimaudière, Dive canalisée, Marais de la Dive, Petite Maine, sources de la Dive, Prepson) ne sont pas nommées dans l'arrêté-cadre : l'Annexe 2 rattache les prélèvements aux indicateurs (Pouançay ; Cuhon 1 et 2 ; Doué-la-Fontaine) par listes de communes (p. 22). Aucun `zone_code` n'est donc rempli pour ce bassin. Un rattachement par commune (communes de l'Annexe 2 × géométrie des zones VigiEau) reste possible mais n'est pas fait ici.
- Point nodal « Tht du bassin du Thouet à Montreuil Bellay » (49) : deux stations Hub'Eau en service à Montreuil-Bellay (L840211001 Pont Napoléon, L840211002 Montreuil St Eloi) ; l'arrêté ne dit pas laquelle.
- Cuhon 1 et 2 : seuils en m négatifs (profondeur) ; Doué-la-Fontaine : seuils en m NGF (en-tête « NIVEAU en m NGF », p. 24).
- Pouançay : deux seuils de crise d'été, « DCR Riv » 0,45 m³/s (prélèvements en cours d'eau) et « DCR Np » 0,36 m³/s (prélèvements en nappe), p. 23.

| zone(s) | rôle | station (texte) | code | période | Vigilance | Alerte | Alerte renforcée | Crise | p. |
|---|---|---|---|---|---|---|---|---|---|
| — | nodal | Tht du bassin du Thouet à Montreuil Bellay | — | (sans période) | — | DSA 0,6 m³/s | — | Débit de crise DCR 0,2 m3/s | 22 |
| — | reference | Site hydrométrique de Pouançay | L852301001 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSVP 2,6 m³/s | DSAP 1,8 m³/s | DSARP 1 m³/s | — | 23 |
| — | reference | Site hydrométrique de Pouançay | L852301001 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSV 1,40 m³/s | DSA 1,10 m³/s | DSAR 0,8 m³/s | DCR Riv 0,45 m³/s ; DCR Np 0,36 m³/s | 23 |
| — | reference | Piézomètre de Cuhon 1 (Jurassique Moyen Captif) à Cuhon | 05662X0024/S | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | PSVP -15,60 m | PSAP -17,60 m | PSAR P -19,60 m | — | 23 |
| — | reference | Piézomètre de Cuhon 1 (Jurassique Moyen Captif) à Cuhon | 05662X0024/S | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | PSV -17,6m | PSA -17,8 m | PSAR -18 m | PCR -20 m | 23 |
| — | reference | Piézomètre de Cuhon 2 (Jurassique Supérieur Libre) à Cuhon | 05662X0073/S | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | PSVP - 4,72 m | PSAP - 5,72 m | PSARP - 6,72 m | — | 24 |
| — | reference | Piézomètre de Cuhon 2 (Jurassique Supérieur Libre) à Cuhon | 05662X0073/S | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | PSV -6,48 m | PSA - 6,60 m | PSAR - 6,72 m | PCR -7,72m | 24 |
| — | reference | Piézomètre de Doué�La�Fontaine (Cénomanien Libre) 04855X0077/PZ | 04855X0077/PZ | du 1er avril au 31 octobre | PSV 54,00m NGF | PSA 53,57m NGF | PSAR 53,14m NGF | PCR 53,03m NGF | 24 |

### Bassin_CLAIN_DDT86-16-79_ACI n°156_2022 (cadre_29791.pdf, identique à cadre_30005.pdf)

- cadre_29791.pdf et cadre_30005.pdf sont identiques octet pour octet (même md5) : les lignes de 30005 sont une copie de celles de 29791 (mêmes pages).
- « DIVE DE COUHE ‒ BOULEURE » (p. 27) est rattaché à la zone VigiEau « Dive du Sud et de la Bouleure » (75_86_0014) sur deux mots communs : rapprochement à confirmer.
- « nappes captives de l'INFRA-TOARCIEN » (p. 48-52, piézomètres Bréjeuille infra, Choué, Fontjoise, La Preille, La Raudière, Rouillé, Saizines) n'a pas de zone VigiEau 2022 du même nom : `zone_code` vide.
- Piézomètre du Bé de Sommières (Clain amont, p. 26) : pas de seuils par niveau ; le texte prévoit seulement des « mesures particulières » quand le niveau atteint « ‒ 7,64 mètres ». Non repris dans la table.
- Source de La Douce (Clouère, p. 31) : seuils en m3/h, sans station Hub'Eau ; la ligne « Débit réservé 36 m3/h » n'est pas un niveau de restriction et n'est pas reprise.
- Lavoir des Roches-Prémaries (Clain aval, p. 47) : seuils en l/s, sans station Hub'Eau ; DSA et DSAR valent tous deux 15 l/s dans le texte.
- Sarzec (Clain aval, p. 46) : chaque niveau est donné deux fois, en profondeur (m) et en m NGF (« Cote NGF du repère : 81,85m ») ; les deux valeurs sont dans la table. Pas de station Sarzec dans Hub'Eau (à Montamisé, Hub'Eau n'a que 05901X0046/P « MORTIER », dernière mesure en 2001, et 05901X0017/P, dernière mesure en 1995).
- Bréjeuille supra « à Rom (79) » et Bréjeuille infra : absents des stations Hub'Eau piézométrie (79 et 86).
- Renardières (Saint-Romain) et Vallée Moreau (Roches-Prémarie-Andillé) : code BSS trouvé par commune (STROMAIN, VAMOREAU), pas par nom : à confirmer.
- Coquille du texte : au point de Poitiers (p. 23 et 45), le seuil de vigilance d'été est écrit « DSVP » (3,4 m³/s) ; il est classé en été d'après sa place dans le tableau.
- Point nodal de Poitiers : seuils SDAGE (DSA 3 m3/s, débit de crise 1,9 m3/s, p. 22) et plan complet (p. 23) qui s'appliquent à tout le bassin du Clain (art. 4.5) ; `zone_code` vide, `role` = nodal.

| zone(s) | rôle | station (texte) | code | période | Vigilance | Alerte | Alerte renforcée | Crise | p. |
|---|---|---|---|---|---|---|---|---|---|
| — | nodal | Cl du bassin du Clain à Poitiers | L234161002 | (sans période) | — | DSA 3 m3/s | — | Débit de crise 1,9 m3/s | 22 |
| — | nodal | Site hydrométrique de POITIERS sur le Clain | L234161002 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSVP 6 m³/s | DSAP 5 m³/s | DSARP 4 m3/s | — | 23 |
| — | nodal | Site hydrométrique de POITIERS sur le Clain | L234161002 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSVP 3,4 m³/s | DSA 3,3 m3/s | DSAR 3,2 m3/s | DCR1 2 m3 /s ; DCR2 1,9 m3 /s | 23 |
| 75_86_0031 | reference | Site hydrométrique de VOULON (Petit Allier) sur le Clain (Vivonne) | L220161002 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSVP 2,7 m3/s | DSAP 2,1 m3/s | DSARP 1,5 m3/s | — | 24 |
| 75_86_0031 | reference | Site hydrométrique de VOULON (Petit Allier) sur le Clain (Vivonne) | L220161002 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSVP 1,9 m3/s | DSA 1,7 m3/s | DSAR 1,5 m3/s | DCR 0,82 m3 /s | 25 |
| 75_86_0031 | reference | Piézomètre des Renardières à SAINT-ROMAIN | 06381X0040/S | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | PSV -15,70m | PSAP -17,20 m | PSARP -18,70m | — | 26 |
| 75_86_0031 | reference | Piézomètre des Renardières à SAINT-ROMAIN | 06381X0040/S | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | PSV -17,20m | PSA -17,35 m | PSAR -17,50 m | PCR -19 m | 26 |
| 75_86_0014 | reference | Site hydrométrique de Voulon (Neuil) sur le Clain | L210301001 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSVP 0,44 m3/s | DSAP 0,34 m3/s | DSARP 0,24 m3/s | — | 27, 28 |
| 75_86_0014 | reference | Site hydrométrique de Voulon (Neuil) sur le Clain | L210301001 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSV 0,36 m3/s | DSA 0,30 m3/s | DSAR 0,24 m3/s | DCR 0,14 m3/s | 28 |
| 75_86_0014 | reference | Piézomètre de Bréjeuille supra à Rom (79) | — | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | PSVP -2,00 m | PSAP -2,50 m | PSARP -3 m | — | 29 |
| 75_86_0014 | reference | Piézomètre de Bréjeuille supra à Rom (79) | — | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | PSV -2,50 m | PSA -2,75 m | PSAR -3 m | PCR -5 m | 29 |
| 75_86_0010 | reference | Site hydrométrique de Château�Larcher | L231301001 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSVP 1,8 m3/s | DSAP 1,5 m3/s | DSARP 1,2 m3/s | — | 31 |
| 75_86_0010 | reference | Site hydrométrique de Château�Larcher | L231301001 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSV 1,2 m3/s | DSA 1 m3/s | DSAR 0,8 m3/s | DCR 0,5 m3/s | 31 |
| 75_86_0010 | reference | Station débitmétrique du rejet de la source de La Douce | — | du 1er avril au 31 octobre | Vigilance 120 m3/h | Alerte 100 m3/h | Alerte Renforcée 90 m3/h | Crise 70 m3/h | 31 |
| 75_86_0010 | reference | Piézomètre du Petit chez Dauffard | 06131X0035/DAUFFA | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | PSVP -18,35 m | PSAP -19,95 m | PSARP -21,55 m | — | 32 |
| 75_86_0010 | reference | Piézomètre du Petit chez Dauffard | 06131X0035/DAUFFA | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | PSV -19,93 m | PSA -20,10 m | PSAR -20,27 m | PCR -21,87 m | 32 |
| 75_86_0010 | reference | Piézomètre de La Charpraie | 06135X0049/S | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | PSVP -11,78 m | PSAP -12,04 m | PSARP -12,30 m | — | 32 |
| 75_86_0010 | reference | Piézomètre de La Charpraie | 06135X0049/S | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | PSV -12,20 m | PSA -12,25 m | PSAR -12,30 m | PCR -12,45 m | 32 |
| 75_86_0012 | reference | Site hydrométrique de Cloué | L225301001 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSVP 0,78 m3/s | DSAP 0,60 m3/s | DSARP 0,42 m3/s | — | 35 |
| 75_86_0012 | reference | Site hydrométrique de Cloué | L225301001 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSV 0,58 m3/s | DSA 0,50 m3/s | DSAR 0,42 m3/s | DCR 0,24 m3/s | 35 |
| 75_86_0013 | reference | Site hydrométrique de Vouneuil�sous�Biard sur la Boivre | L240403001 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSVP 0,38 m3/s | DSAP 0,29 m3/s | DSARP 0,20 m3/s | — | 37 |
| 75_86_0013 | reference | Site hydrométrique de Vouneuil�sous�Biard sur la Boivre | L240403001 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSV 0,30 m3/s | DSA 0,25 m3/s | DSAR 0,20 m3/s | DCR 0,12 m3/s | 37 |
| 75_86_0009 | reference | Site hydrométrique de Quinçay sur l'Auxance | L244301001 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSVP 0,86 m3/s | DSAP 0,66 m3/s | DSARP 0,46 m3/s | — | 39 |
| 75_86_0009 | reference | Site hydrométrique de Quinçay sur l'Auxance | L244301001 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSV 0,54 m3/s | DSA 0,50 m3/s | DSAR 0,46 m3/s | DCR 0,26 m3/ | 39 |
| 75_86_0009 | reference | Piézomètre de Villiers à Villiers | 05666X0006/P | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | PSVP -25,60 m | PSAP -27,60 m | PSARP -29,60 m | — | 39 |
| 75_86_0009 | reference | Piézomètre de Villiers à Villiers | 05666X0006/P | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | PSV -27,60 m | PSA -27,80 m | PSAR -28 m | PCR -30 m | 39 |
| 75_86_0009 | reference | Piézomètre des Lourdines à Migné-Auxance | 05668X0080/P | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | PSVP -31,60 m | PSAP -33,60 m | PSARP -35,60 m | — | 40 |
| 75_86_0009 | reference | Piézomètre des Lourdines à Migné-Auxance | 05668X0080/P | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | PSV -33,60 m | PSA -33,80 m | PSAR -34 m | PCR -36 m | 40 |
| 75_86_0011 | reference | Piézomètre de Puzé 1 à Champigny le sec | 05662X0005/S | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | PSVP -5,84 m | PSAP -6,64 m | PSARP -7,44 m | — | 42 |
| 75_86_0011 | reference | Piézomètre de Puzé 1 à Champigny le sec | 05662X0005/S | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | PSV -6,60 m | PSA -6,70 m | PSAR -6,80 m | PCR -7,60 m | 42 |
| 75_86_0011 | reference | Piézomètre de Chabournay à Chabournay | 05664X0064/S6 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | PSVP -7,44 m | PSAP -7,74 m | PSARP -8,04 m | — | 42 |
| 75_86_0011 | reference | Piézomètre de Chabournay à Chabournay | 05664X0064/S6 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | PSV -7,74 m | PSA -7,77 m | PSAR -7,80 m | PCR -8,10 m | 42 |
| 75_86_0011 | reference | Site hydrométrique de Saint Martin la Pallu | L252301001 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSVP 0,35 m³/s | DSAP 0,25 m³/s | DSARP 0,15 m³/s | — | 43 |
| 75_86_0011 | reference | Site hydrométrique de Saint Martin la Pallu | L252301001 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSV 0,21 m³/s | DSA 0,18 m³/s | DSAR 0,15 m³/s | DCR 0,05 m³/s | 43 |
| 75_86_0030 | reference | Site hydrométrique de POITIERS sur le Clain | L234161002 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSVP 6 m³/s | DSAP 5 m³/s | DSARP 4 m3/s | — | 45 |
| 75_86_0030 | reference | Site hydrométrique de POITIERS sur le Clain | L234161002 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSVP 3,4 m³/s | DSA 3,3 m3/s | DSAR 3,2 m3/s | DCR1 2 m3 /s ; DCR2 1,9 m3 /s | 45 |
| 75_86_0030 | reference | Piézomètre de Cagnoche à Coulombiers | 05896X0058/CAGNOC | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | PSVP -12,70 m | PSAP -13,70 m | PSARP -14,70 m | — | 45 |
| 75_86_0030 | reference | Piézomètre de Cagnoche à Coulombiers | 05896X0058/CAGNOC | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | PSV -13,70 m | PSA -13,80 m | PSAR -13,90 m | PCR -14,90m | 45 |
| 75_86_0030 | reference | Piézomètre de Sarzec à Montamisé | — | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | PSVP -16,40 m ; PSVP 65,45 m NGF | PSAP -16,90 m ; PSAP 64,95 m NGF | PSARP -17,40 m ; PSARP 64,45 m NGF | — | 46 |
| 75_86_0030 | reference | Piézomètre de Sarzec à Montamisé | — | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | PSV -16,90 m ; PSV 64,95 m NGF | PSA -16,95 m ; PSA 64,90 m NGF | PSAR -17 m ; PSAR 64,85 m NGF | PCR -17,50 m ; PCR 64,35 m NGF | 46 |
| 75_86_0030 | reference | Piézomètre de la Vallée Moreau aux Roches-Prémaries | 05905X0047/F2 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | PSVP -23,30 m | PSAP -24,30 m | PSARP -25,30 m | — | 46 |
| 75_86_0030 | reference | Piézomètre de la Vallée Moreau aux Roches-Prémaries | 05905X0047/F2 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | PSV -24,30 m | PSA -24,40 m | PSAR -24,50 m | PCR -25,50 m | 46 |
| 75_86_0030 | reference | débit du lavoir des Roches Prémaries donnant naissance au ruisseau des Dames | — | du 1er avril au 31 octobre | DSV 20 l/s | DSA 15 l/s | DSAR 15 l/s | DCR 10 l/s | 47 |
| — | reference | Piézomètre de Bréjeuille infra | — | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | PSVP -18,82 m | PSAP -21,82 m | PSARP -24,82 m | — | 49 |
| — | reference | Piézomètre de Bréjeuille infra | — | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | PSV -21,80 m | PSA - 21,90 m | PSAR -22 m | PCR -25 m | 49 |
| — | reference | Piézomètre de Choué | 06123X0044/S | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | PSVP -24,96 m | PSAP -27,96 m | PSARP -30,96 m | — | 49 |
| — | reference | Piézomètre de Choué | 06123X0044/S | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | PSV -27,96 m | PSA -27,98 m | PSAR -28 m | PCR -31 m | 49 |
| — | reference | Piézomètre de Fontjoise | 06124X0026/F | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | PSVP -17,52 m | PSAP -19,52 m | PSARP -21,52 m | — | 50 |
| — | reference | Piézomètre de Fontjoise | 06124X0026/F | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | PSV -19,80 m | PSA -19,90 m | PSAR -20 m | PCR -22 m | 50 |
| — | reference | Piézomètre de La Preille | 05892X0032/F | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | PSVP -46,70 m | PSAP -49,70 m | PSARP -52,70 m | — | 50 |
| — | reference | Piézomètre de La Preille | 05892X0032/F | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | PSV -49,80 m | PSA -49,90 m | PSAR -50 m | PCR -53 m | 50 |
| — | reference | Piézomètre de La Raudière | 05891X0044/F | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | PSVP -24,83 m | PSAP -27,83 m | PSARP -30,83 m | — | 51 |
| — | reference | Piézomètre de La Raudière | 05891X0044/F | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | PSV -27,80 m | PSA -27,90 m | PSAR -28 m | PCR -31 m | 51 |
| — | reference | Piézomètre de Rouillé | 06121X0001/S | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | PSVP -50,20 m | PSAP -53,20 m | PSARP -56,20 m | — | 51 |
| — | reference | Piézomètre de Rouillé | 06121X0001/S | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | PSV -53,80 m | PSA -53,90 m | PSAR -54 m | PCR -57 m | 51 |
| — | reference | Piézomètre des Saizines | 06381X0033/S | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | PSVP -44,77 m | PSAP -49,77 m | PSARP -54,77 m | — | 52 |
| — | reference | Piézomètre des Saizines | 06381X0033/S | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | PSV -49,80 m | PSA -49,90 m | PSAR -50 m | PCR -55 m | 52 |

### Bassin_Vienne_Aval_DDT86-16_ACI_n°155_2022 (cadre_29799.pdf)

- « 1 ‒ Axe Vienne » (rivière Vienne, indicateurs Lussac-les-Châteaux, Ingrandes-sur-Vienne, Nouâtre) n'a pas de zone VigiEau 2022 du même nom en Vienne : `zone_code` vide.
- La section « 2 ‒ Sous-bassins Blourde, Blourde Talbat, Issoire Blourde, Vienne Amont » couvre trois zones VigiEau (0022, 0023, 0024) ; « 3 ‒ Clain Creuse ‒ Talbat Clain » en couvre deux (0019, 0021). Ces zones n'ont pas de station propre : leurs seuils sont ceux de Lussac-les-Châteaux ou d'Ingrandes-sur-Vienne.
- Le seuil de vigilance de printemps est écrit « DSV » (au lieu de « DSVP ») pour Ingrandes (p. 29, 30, 33) et Thuré (p. 31) ; il est classé au printemps d'après sa place dans le tableau.
- Nouâtre (37) : un seul jeu de seuils « du 1er avril au 31 octobre » (p. 25).

| zone(s) | rôle | station (texte) | code | période | Vigilance | Alerte | Alerte renforcée | Crise | p. |
|---|---|---|---|---|---|---|---|---|---|
| — | nodal | Vn3 du bassin de la Vienne à Lussac-Les-Châteaux | L140061001 | (sans période) | — | DSA 14 m3/s | — | DCR 10 m3/s | 23 |
| — | reference | Site hydrométrique de Lussac�Les�Châteaux sur la Vienne | L140061001 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSVP 23 m³/s | DSAP 18 m3/s | DSARP 13 m3/s | — | 23 |
| — | reference | Site hydrométrique de Lussac�Les�Châteaux sur la Vienne | L140061001 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSV 15,5 m³/s | DSA 14 m³/s | DSAR 12,5 m³/s | DCR1 11 m³/s ; DCR2 10 m³/s | 23 |
| — | nodal | Vn2 du bassin de la Vienne à Ingrandes-sur-Vienne | L320062001 | (sans période) | — | DSA 21 m3/s | — | DCR 16 m3/s | 24 |
| — | reference | Site hydrométrique d’Ingrandes�sur�Vienne | L320062001 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSVP 40 m3/s | DSAP 30 m3/s | DSARP 20 m3/s | — | 24 |
| — | reference | Site hydrométrique d’Ingrandes�sur�Vienne | L320062001 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSV 23 m³ /s | DSA 21 m³ /s | DSAR 19 m³ /s | DCR1 17 m3/s ; DCR2 16 m3/s | 24 |
| — | nodal | Vn1 du bassin de la Vienne à Nouâtre (37) sur la Vienne | L700061001 | (sans période) | — | DSA 30 m3/s | — | DCR 24 m3/s | 25 |
| — | reference | Site hydrométrique de Nouâtre | L700061001 | du 1er avril au 31 octobre | DSV 32 m³ /s | DSA 30 m³ /s | DSAR 28 m³ /s | DCR 24 m3/s | 25 |
| 75_86_0022, 75_86_0023, 75_86_0024 | nodal | Vn3 du bassin de la Vienne à Lussac-Les-Châteaux | L140061001 | (sans période) | — | DSA 14 m3/s | — | DCR 10 m3/s | 27 |
| 75_86_0022, 75_86_0023, 75_86_0024 | reference | Site hydrométrique de Lussac�Les�Châteaux sur la Vienne | L140061001 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSVP 23 m³/s | DSAP 18 m3/s | DSARP 13 m3/s | — | 27 |
| 75_86_0022, 75_86_0023, 75_86_0024 | reference | Site hydrométrique de Lussac�Les�Châteaux sur la Vienne | L140061001 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSV 15,5 m³/s | DSA 14 m³/s | DSAR 12,5 m³/s | DCR1 11 m³/s ; DCR2 10 m³/s | 27 |
| 75_86_0019, 75_86_0021 | nodal | Vn2 du bassin de la Vienne à Ingrandes-sur-Vienne | L320062001 | (sans période) | — | DSA 21 m3/s | — | DCR 16 m3/s | 28 |
| 75_86_0019, 75_86_0021 | reference | Site hydrométrique d’Ingrandes�sur�Vienne | L320062001 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSV 40 m3/s | DSAP 30 m3/s | DSARP 20 m3/s | — | 29 |
| 75_86_0019, 75_86_0021 | reference | Site hydrométrique d’Ingrandes�sur�Vienne | L320062001 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSV 23 m3/s | DSA 21 m³ /s | DSAR 19 m³ /s | DCR1 17 m3/s ; DCR2 16 m3/s | 29 |
| 75_86_0018 | nodal | Vn2 du bassin de la Vienne à Ingrandes-sur-Vienne | L320062001 | (sans période) | — | DSA 21 m3/s | — | DCR 16 m3/s | 30 |
| 75_86_0018 | reference | Site hydrométrique d’Ingrandes�sur�Vienne | L320062001 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSV 40 m3/s | DSAP 30 m3/s | DSARP 20 m3/s | — | 30 |
| 75_86_0018 | reference | Site hydrométrique d’Ingrandes�sur�Vienne | L320062001 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSV 23 m3/s | DSA 21 m³ /s | DSAR 19 m³ /s | DCR1 17 m3/s ; DCR2 16 m3/s | 30, 31 |
| 75_86_0018 | reference | Site hydrométrique de Thuré sur l'Envigne | L312301001 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSV 0,12 m3/s | DSAP 0,08 m3/s | DSARP 0,04 m3/s | — | 31 |
| 75_86_0018 | reference | Site hydrométrique de Thuré sur l'Envigne | L312301001 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSV 0,09 m3/s | DSA 0,07 m3/s | DSAR 0,05 m3/s | DCR 0,03 m3/s | 31 |
| 75_86_0020 | nodal | Vn2 du bassin de la Vienne à Ingrandes-sur-Vienne | L320062001 | (sans période) | — | DSA 21 m3/s | — | DCR 16 m3/s | 32 |
| 75_86_0020 | reference | Site hydrométrique d’Ingrandes�sur�Vienne | L320062001 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSV 40 m3/s | DSAP 30 m3/s | DSARP 20 m3/s | — | 33 |
| 75_86_0020 | reference | Site hydrométrique d’Ingrandes�sur�Vienne | L320062001 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSV 23 m3/s | DSA 21 m³ /s | DSAR 19 m³ /s | DCR1 17 m3/s ; DCR2 16 m3/s | 33 |
| 75_86_0020 | reference | Site hydrométrique de Châtellerault sur l'Ozon | L303301001 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSVP 0,20 m3/s | DSAP 0,15 m3/s | DSARP 0,10 m3/s | — | 33 |
| 75_86_0020 | reference | Site hydrométrique de Châtellerault sur l'Ozon | L303301001 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSV 0,14 m3/s | DSA 0,12 m3/s | DSAR 0,10 m3/s | DCR 0,08 m3 /s | 33 |

### Bassin CreuseGartempeAnglinVeudeNegron_AC_159_2022 (cadre_29800.pdf)

- « Bassin de la GARTEMPE et de l'ANGLIN » couvre deux zones VigiEau : Montmorillon (« bassin de la Gartempe ») → 75_86_0006, Angles-sur-l'Anglin (« bassin de l'Anglin ») → 75_86_0001, Vicq-sur-Gartempe (point nodal et plan complet, « bassins de la Gartempe et de l'Anglin ») → les deux.
- Veude-Négron : la station de référence Léméré et le point nodal Nouâtre sont en Indre-et-Loire (37).
- Leugny : un seul jeu de seuils « du 1er avril au 31 octobre » (p. 26).

| zone(s) | rôle | station (texte) | code | période | Vigilance | Alerte | Alerte renforcée | Crise | p. |
|---|---|---|---|---|---|---|---|---|---|
| 75_86_0008 | nodal | Vn1 du bassin Veude�Négron à Nouâtre (37) sur la Vienne | L700061001 | (sans période) | — | DSA 30 m3/s | — | Débit de crise 24 m3/s | 21 |
| 75_86_0008 | reference | Site hydrométrique de Léméré | L712301001 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSVP 0,57 m3/s | DSAP 0,45 m3/s | DSARP 0,33 m3/s | — | 22 |
| 75_86_0008 | reference | Site hydrométrique de Léméré | L712301001 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSV 0,35 m3/s | DSA 0,34 m3/s | DSAR 0,33 m3/s | DCR 0,15 m3 /s | 22 |
| 75_86_0001, 75_86_0006 | nodal | Gr du bassin de la Gartempe à Vicq sur Gartempe | L580181001 | (sans période) | — | DSA 4,2 m³/s | — | Débit de crise DCR 3,5 m3/s | 23 |
| 75_86_0001, 75_86_0006 | reference | Site hydrométrique de Vicq sur Gartempe sur la Gartempe | L580181001 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSVP 10 m3/s | DSAP 7 m3/s | DSARP 4 m3/s | — | 24 |
| 75_86_0001, 75_86_0006 | reference | Site hydrométrique de Vicq sur Gartempe sur la Gartempe | L580181001 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSV 4,5 m3/s | DSA 4,2 m³/s | DSAR 3,9 m³/s | DCR1 3,6 m3/s ; DCR2 3,5 m3/s | 24 |
| 75_86_0006 | reference | Site hydrométrique de Montmorillon sur la Gartempe | L541181001 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSVP 6,7 m³/s | DSAP 5 m3/s | DSARP 3,3 m3/s | — | 25 |
| 75_86_0006 | reference | Site hydrométrique de Montmorillon sur la Gartempe | L541181001 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSV 4,2 m³/s | DSA 3,75 m³/s | DSAR 3,3 m3/s | DCR 2,2 m3/s | 25 |
| 75_86_0001 | reference | Site hydrométrique d'Angles�sur�l'Anglin sur l'Anglin | L574192002 | printemps : du 1er avril au 3eme dimanche de juin inclus (minuit) | DSVP 2,5 m3/s | DSAP 1,9 m3/s | DSARP 1,3 m3/s | — | 25 |
| 75_86_0001 | reference | Site hydrométrique d'Angles�sur�l'Anglin sur l'Anglin | L574192002 | été : du 3eme dimanche de juin (minuit) au 31 octobre inclus | DSV 2,00 m3/s | DSA 1,65 m³/s | DSAR 1,3 m3/s | DCR 0,81 m3/s | 25 |
| 75_86_0003 | nodal | Cr1 du bassin de la Creuse à Leugny sur la Creuse | L602071001 | (sans période) | — | DSA 10 m3/s | — | Débit de crise DCR 6 m3/s | 26 |
| 75_86_0003 | reference | Site hydrométrique de Leugny sur la Creuse | L602071001 | du 1er avril au 31 octobre | DSV 12 m3/s | DSA 10 m3/s | DSAR 8 m3/s | DCR 6 m3/s | 26 |

### DDT86-ACi-Cogesteau-AiP-162022031600006 (cadre_29822.pdf)

- Arrêté-cadre Cogest'Eau (bassin de la Charente, 14 zones) : seules les zones qui listent des communes de la Vienne sont reprises : Charente-Amont (station de Vindelle, 16) et Nappe de la Bonnardelière (piézomètre, 86). Les seuils viennent des tableaux par zone de l'Annexe 3 (p. 20, 22) ; ils sont aussi résumés dans l'Annexe 2 § 2 (p. 14).
- Pas de seuil de vigilance dans cet arrêté : 2 niveaux au printemps (Alerte Printemps, Alerte Renforcée Printemps), 3 en étiage (Alerte, Alerte Renforcée, Crise).
- Incohérence du texte : l'Alerte Printemps de Vindelle vaut 7 m3/s du 01/04 au 15/05, puis 4,5 m3/s « du 16/05 au 01/06 » dans l'Annexe 3 (p. 20) mais « du 16/05 au 18/06 » dans l'Annexe 2 (p. 14). La table garde l'Annexe 3. L'article 2 (p. 4) fixe le printemps « du 1er avril au 1er juin à 8H00 ».
- Vindelle : deux stations Hub'Eau (R222001001 « La Côte », hors service ; R222001003 « Coursac », en service) ; la station en service est retenue, à confirmer.
- Nappe de la Bonnardelière : aucune zone VigiEau 2022 de ce nom en Vienne (la seule zone Cogest'Eau en 86 est 75_86_0002 « Charente Amont ») ; `zone_code` vide. Le texte place le piézomètre à Saint-Pierre-d'Exideuil, Hub'Eau à Blanzay (même libellé BONNARDELIERE).
- Point nodal de Vindelle (DOE 3 m3/s, DCR 2,5 m³/s, p. 19) : non repris (le DCR SDAGE n'est pas un niveau de l'arrêté ; le seuil « Crise » de la zone est 2,7 m3/s).

| zone(s) | rôle | station (texte) | code | période | Vigilance | Alerte | Alerte renforcée | Crise | p. |
|---|---|---|---|---|---|---|---|---|---|
| 75_86_0002 | reference | Station de VINDELLE | R222001003 | du 01/04 au 15/05 | — | Alerte Printemps 7 m3/s | — | — | 20 |
| 75_86_0002 | reference | Station de VINDELLE | R222001003 | du 16/05 au 01/06 | — | Alerte Printemps 4,5 m3/s | — | — | 20 |
| 75_86_0002 | reference | Station de VINDELLE | R222001003 | printemps : du 1er avril au 1er juin à 8H00 | — | — | Alerte Renforcée Printemps 3,3 m3/s | — | 20 |
| 75_86_0002 | reference | Station de VINDELLE | R222001003 | étiage : du 1er juin à 8H00 au 31 octobre à 24H00 | — | Alerte 3,3 m3/s | Alerte Renforcée 3 m3/s | Crise 2,7 m3/s | 20 |
| — | reference | Commune de SAINT-PIERRE-d'EXIDEUIL : Piézomètre de Bonnardelière | 06373X0113/P | printemps : du 1er avril au 1er juin à 8H00 | — | Alerte Printemps - 10 m | Alerte Renforcée Printemps - 11 m | — | 22 |
| — | reference | Commune de SAINT-PIERRE-d'EXIDEUIL : Piézomètre de Bonnardelière | 06373X0113/P | étiage : du 1er juin à 8H00 au 31 octobre à 24H00 | — | Alerte - 11,50 m | Alerte Renforcée - 11,80 m | Crise - 12,50 m | 22 |

## Lacunes de rattachement des stations

- Tht du bassin du Thouet à Montreuil Bellay : none — plusieurs stations possibles: L840211001 Le Thouet à Montreuil-Bellay - Pont Napoléon (49), L840211002 Le Thouet à Montreuil-Bellay - Montreuil St Eloi (49)
- Piézomètre des Renardières à SAINT-ROMAIN : commune — seule station Hub'Eau restante sur la commune Saint-Romain (libellé STROMAIN) — à confirmer
- Piézomètre de Bréjeuille supra à Rom (79) : none — aucune station Hub'Eau piézométrie trouvée
- Station débitmétrique du rejet de la source de La Douce : none — aucune station Hub'Eau hydrométrie trouvée
- Piézomètre de Sarzec à Montamisé : none — plusieurs stations possibles sur la commune: 05901X0046/P, 05901X0017/P
- Piézomètre de la Vallée Moreau aux Roches-Prémaries : commune — seule station Hub'Eau restante sur la commune Roches-Prémarie-Andillé (libellé VAMOREAU) — à confirmer
- débit du lavoir des Roches Prémaries donnant naissance au ruisseau des Dames : none — aucune station Hub'Eau hydrométrie trouvée
- Piézomètre de Bréjeuille infra : none — aucune station Hub'Eau piézométrie trouvée

