# Interface: what was built (F1, main screen)

Built on branch `interface` from the proposal on branch `claude/interface-croquis-733a55` (`docs/interface.md` and
`docs/sketches/*.png` there, not merged). Adapted: the user is a business that draws its own water (golf, farm,
dairy), so "parcelles" became "sites"; the whole UI is in French; accent colour = deep blue (`--primary`,
`oklch(0.45 0.13 255)`), never red/orange/yellow; the white → red scale is data (forecast) only.

## Screens

| Route | What it is |
|---|---|
| `/` | redirects to `/connexion` |
| `/connexion` | "Se connecter en tant que…": the 3 fictitious demo profiles (golf and farm tagged "démo jury"), said fake. No real accounts. |
| `/map` (tab "Carte") | the main screen, below. Without a chosen profile it sends you to `/connexion`. |
| `/allocation`, `/feed` (tab "Fil"), `/benchmark` | kept, in French, and now read the profile and "today" from the top bar. |
| `/assistant` | owned by another builder: not touched, only linked to (see "For the Assistant page"). |

Top bar (every page): `nivo`, the tabs (Carte, Allocation, Fil, Assistant, Benchmark), the grey chip "DÉMO · données
de l'été 2022 rejouées", the profile switcher ("Profil : Golf du Clain (fictif)", last item "Changer de profil…") and the
"today" picker ("Aujourd'hui = 29/04/2022", 15 Jan .. 31 Dec 2022 so that today − 14 days stays in 2022). The demo
session (profile, today) is kept in the browser (`localStorage`, `web/lib/demo.tsx`). Deep links for the demo, a
WhatsApp link or screenshots: `/map?profil=golf-clain&aujourdhui=2022-04-29&h=14&zone=75_86_0031`.

### Main screen (`web/app/map/page.tsx`)

1. **The sentence** (28 px bold), from `GET /situation` (code, no model). Above it a small blue line names the moment
   ("Aujourd'hui · 29 avr. · prévision sur 3 semaines", "Prévision à +14 jours · 13 mai", "Passé · 23 avr."). Under it
   the grey line (date the sentence is about, 80 % range, what is in force today with the order number and date, data
   dates) and one line "Incertitude : …" (click to unfold).
2. **The map** (`web/components/zone-map.tsx`): the 27 zones fitted to the département, neighbouring départements
   named, the business's sites pinned and labelled. Fill = forecast only (`dryness` at h = 21 for today and the past
   part; at +7/+14/+21 the same formula on that horizon's P(>= level), `drynessAt` in `web/lib/dryness.ts`). In force =
   outline (width/dash) + label V/A/AR/C, with a white halo so a thick outline reads on dark red. The open zone gets a
   blue outline. Switch "Nappes (forages) / Rivières (pompages)" picks which type's level is outlined (default: the
   water source of most sites). Zoom +/−, a "back to the département" button, the two-block legend bottom left.
3. **Right panel** (360 px): "Mes sites (fictifs)" with each site's badge at the chosen moment (forecast: most likely
   level + probability, on the data colour; in force: outlined), "Aujourd'hui : …" under a forecast badge, the last
   two changes from `/feed`, a button "Demander : « Puis-je arroser les greens samedi ? »" that opens the Assistant
   with the question prefilled, and the sources line.
4. **Zone detail** (click a zone or a site; Esc or ✕ closes; `web/components/zone-detail.tsx`): title, code, which of my
   sites are in it; "En vigueur aujourd'hui" (solid black border: level per type, order number linked to its PDF,
   dates, "article : non fourni par VigiEau, à lire dans le PDF"); "Prévision Nivo (pas un arrêté)" (grey: +7/+14/+21,
   most likely level and its probability, 80 % range, P(>= alerte), P(crise) or "pas de seuil de crise"); the reference
   station curve (`web/components/station-chart.tsx`: 60 days measured, 90 % and 50 % forecast bands, median, the
   framework-order thresholds that apply on the chosen date as dashed lines, with cadre, article and page); "À +21 j, si
   le niveau le plus probable (…) s'applique, pour <site> (<use>)": the measure and its articles from `/allocation`;
   buttons "Poser une question" and "Alertes WhatsApp (Fil)".
5. **Timeline** (`web/components/timeline.tsx`): −14 days .. +21 days. "Ma zone" ribbon: past cells white with the
   in-force outline of the first site's zone and type, future = 3 blocks (1-7, 8-14, 15-21 days) in the forecast colour
   with "alerte · 51 %". Click/drag; the forecast side snaps to +7/+14/+21; ← / → move one notch. On a past day only
   the outlines/labels change (orders of that day, from `/zones?today=<that day>`); the fill stays the forecast made
   on "today".

Phone (< 768 px): same content stacked: top bar on two rows, sentence, map centred on the sites (département
cropped), legend behind a "Légende ▾" button, the four chips (Aujourd'hui, +7 j, +14 j, +21 j) with a thin 21-day
ribbon, the sites with their badges; the zone detail opens full screen. No horizontal scroll at 375 px.

## The sentence (`src/assistant/situation.py`)

Template in code, never the language model (same rules as the proposal):

- in force first: "Alerte renforcée en vigueur sur Le Pré de la Vonne et alerte sur Les Grands Champs depuis le 26 mai ;
  …"; the order number, its date and the article note go in the grey line (VigiEau does not store the article; it is
  never invented);
- then the forecast at the horizon (h = 0 → 21 days): per site, only levels worse than the one in force; "probable" if
  P(>= level within h days) ≥ 60 %, "possible" if 30-60 %, nothing below; probability in words ("8 chances sur 10",
  "plus de 9 chances sur 10" since the model clips at 98 %); a worse "possible" level is appended to a "probable" one;
- nothing: "Rien à signaler sur votre forage pour les 3 prochaines semaines."; in force and nothing worse: "… ; pas
  d'aggravation probable d'ici 3 semaines."; missing forecast: "Prévision indisponible pour votre forage." with the
  reason in the grey line;
- past day: "Le 23 avr. (il y a 6 jours), aucune restriction n'était en vigueur sur vos deux sites." (in force only);
- a single-site profile says "votre forage" / "votre pompage en rivière" (from the site's water source); several sites
  are named.
- 80 % range of levels: from the level reached with P ≥ 0.9 to the level reached with P ≥ 0.1 (same rule in
  `web/lib/levels.ts levelRange` for the zone detail).

Tests: `tests/test_situation.py` (fakes, no data needed; one real-data test runs with `NIVO_DATA_DIR=demo_data`).

## API contracts (new, `api/main.py`)

`GET /profiles` → `{fictitious: true, note, profiles: [{profile_id, name, display_name, kind, user_type, fictitious,
center {lon, lat}, sites: [{parcel_id, name, short_name, crop, activity, water_source, source_label, lon, lat, use,
zones: [{code, type: "SUP"|"SOU", name}], zone_note}]}]}`. `use` maps the profile kind to a use of the rules table
(golf → `golfs_terrains_sport`, exploitation_irrigante → `irrigation_agricole`, industrie → `industrie`).

`GET /situation?profile_id=golf-clain&today=2022-04-29&h=14` (defaults: first profile, 2022-04-29, h = 0; h in −14..0
or 7/14/21, else 400; today outside 2022 → 400; unknown profile → 404) →
`{sample: false, profile_id, profile_name, fictitious, fictitious_note, today, h, moment {kind: past|today|forecast,
date, horizon_days, label}, sentence, sentence_kind (calm|forecast_risk|in_force|missing|past), detail (grey line),
uncertainty, data_dates {orders, measurements {zone: date}}, sites: [{parcel_id, name, short_name, water_source,
source_label, zone_code, zone_type, zone_name, in_force_today {date, level, label, order {numero, date_debut, date_fin,
pdf, article: null, article_note} | null, since, source}, forecast {available, issued_on, horizons: [{horizon_days,
available, date, level, label, probability, p_ge, range_80 {from, to, text}}], data_date, reason, scope, source},
at_moment {kind: in_force|forecast, date, level, label, probability, ...}}], ribbon {parcel_id: [{offset, date, level}]
(−14..0)}, notes, rule, source}`. In force and forecast are separate objects; nothing in `in_force_today` carries a
probability, nothing in `forecast` carries an order.

Dev CORS: any `http://localhost:<port>` / `http://127.0.0.1:<port>` is allowed (several dev servers side by side).

## Left out, and why

- **"Calm, neighbour restricted" sentence** ("…la zone voisine est en vigilance") and **"restriction ending / lifted"
  sentences**: need a neighbour rule and a "lifting" forecast the model does not compute (it forecasts threshold
  crossings, not the end of an order). Not invented.
- **Rivers/groundwater switch**: changes the in-force outlines only; the fill stays the zone forecast (the forecast is
  per zone, both types).
- **The rule that would apply "if alerte renforcée arrives"**: the zone detail shows what `/allocation` gives at the
  horizon's *most likely* level, labelled as such, not a chosen level.
- **WhatsApp button**: links to the Fil page; the UI never sends a message (sending is the bot's job, demo phone only).
- **"▶ rejouer" button**, bottom tabs on the phone (the top nav fits at 375 px instead), Benchmark results on the page
  (still produced by `eval/run.py` in `docs/eval_results.md`).
- **Basemap**: Esri World Light Gray Canvas (no key); CARTO light tiles now ask for a key.
- The badge on a site at +h shows the *most likely* level and its probability (as `/zones`, `/feed` and `/allocation`
  do), while the sentence reads P(>= level within h days). They can differ: at +14 days for the golf on 29 April the
  badge says "Alerte · 51 %" and the sentence "vigilance probable (plus de 9 chances sur 10), alerte possible (5 chances
  sur 10)". Both are the same forecast read two ways.

## For the Assistant page (other builder)

Links to `/assistant?q=<question>&profile_id=<id>&day=<YYYY-MM-DD>[&parcel_id=<id>]`. The page should read these query
parameters to prefill the question, the profile and the day (and can also read the signed-in profile and "today" from
`useDemo()` in `web/lib/demo.tsx`). It is still in English today.

## Worktree note

`web/next.config.ts` sets `turbopack.root` to the common folder of the project and the real `node_modules` (a worktree
whose `node_modules` is a symlink); in a normal checkout it is the project folder (no change). `devIndicators: false`
hides the Next dev badge during the demo.
