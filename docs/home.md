# Home screen (G1): what was built

The home (`/`) is the product's main screen, in English, built from the person's mockup (home 1440 × 900, dark, and
the profile / settings dialog). Desktop only (≥ 1280 px wide, laid out for 1440 × 900); no phone layout. The earlier
French main screen stays at `/map`; the other pages keep their top bar.

Everything on it comes from the API. What is fake is said on screen: the header note ("Demo · summer 2022 replayed ·
fictitious farm on real RPG parcels") and the profile dialog (Info).

## The demo farm (and the golf)

- **Trois Chênes Farm (fictitious)** / Ferme des Trois Chênes (fictive), `profile_id` `ferme-vonne` (kept: tests and
  evals use it). Info: "Fictitious farm · 86600 Coulombiers, Vienne, France" (no street, on purpose), "Arable farm,
  irrigated maize".
- Its 3 parcels are **real 2022 RPG parcels** (IGN Registre parcellaire graphique, public and anonymous; never tied
  to a real farmer), all in the Vonne alert zone `75_86_0012`. Names and water sources are invented:

  | parcel_id | RPG id | crop | ha | commune | water | zone type |
  |---|---|---|---|---|---|---|
  | vonne-p1 Les Grands Champs | 1726215 | maïs grain (MIS) | 6.32 | Coulombiers | borehole (nappe) | SOU |
  | vonne-p2 Le Pré de la Vonne | 1517387 | maïs grain (MIS) | 13.88 | Cloué | river pumping (riviere) | SUP |
  | vonne-p3 La Pièce du Chêne | 4739344 | maïs ensilage (MIE) | 17.37 | Coulombiers | borehole (nappe) | SOU |

  Polygons: `web/public/demo/parcels-ferme.geojson` (from `data/rpg/rpg2022_zone_0012_bbox.geojson`). Each point was
  checked with `context.parcel_zones` (75_86_0012, right type); `tests/test_demo_clock.py` re-checks it.
- Why this zone: in 2022 the Vonne zone went vigilance (boreholes) on 13 May, alerte on 20 May, alerte renforcée
  (river) on 26 May, crise on 21 June. From the default start (5 May) the 3-week forecast already says "Reinforced
  alert likely within 3 weeks (66 %)".
- The golf (`golf-clain`) is unchanged; its site position is fictitious (said on the map).

## The screen

1. **Header**: an "N" mark and "nivo" (logo placeholder, as asked), the grey note on the right.
2. **Status pill + headline**: `GET /situation?lang=en` (code, never the model). In force first, then the most likely
   level at the horizon and its probability when worse. The pill names the worst level in force (else the forecast
   level, else "Stable conditions"), coloured on the wet → dry scale. Hover the headline: grey line (forecast date,
   80 % range, order in force, data dates) and the model's uncertainty. 44 px on one line; longer sentences shrink
   (34 / 28 px, two lines at most).
3. **Ask Nivo a question**: a `wa.me` link to `NEXT_PUBLIC_WHATSAPP_NUMBER` (the sandbox number) when set ("On
   WhatsApp"); otherwise a link to `/assistant` ("In the assistant").
4. **Map** (`components/home/parcel-map.tsx`): the existing basemap (Esri World Light Gray Canvas). Farm: the 3 real
   parcels; golf: its site. **Fill = the Nivo forecast for the selected day** (today: the 3-week outlook, as the
   headline; a future day: the 7/14/21-day horizon of that day), **outline + label V/A/AR/C = level in force today**
   for the parcel's water type; the alert zone outline as well. Top-left "Coulombiers · Vienne" and what the colours
   mean; bottom: Wet → Dry legend, attribution.
5. **Day strip** (`day-strip.tsx`): the forecast seen from today, not a calendar of past data. Card 0 = today (bar =
   level in force); days 1-7 use the 7-day forecast, 8-14 the 14-day one, 15-21 the 21-day one (bar = most likely
   level; hover: its probability and horizon). "2 weeks" = 14 cards; "Month" = 30 cards, days 22+ greyed "No forecast
   beyond 21 days". **Clicking a card only selects it to view** (headline, pill, map fill and rules switch to that
   day's forecast); the amber frame marks it. The date under the strip says which view it is.
6. **Demo time** (`advance-control.tsx`): "‹ Back" and "Advance 1 day ›" (the square buttons, captioned) and
   "Next alert »" (jumps to the next day with a new feed item: best for a live demo) call `POST /demo/advance`. The
   panel on the map lists the alerts this created, in English, with what WhatsApp did ("Sent on WhatsApp to the demo
   phone …" or "Would send on WhatsApp · Twilio not configured (…)").
7. **Activity feed** (`activity-feed.tsx`): "Your local situation" (IN FORCE: the latest change in force from `/feed`,
   or what is in force), "A trend to watch" (FORECAST: the 3-week outlook, its 80 % range and data date; hover: the
   uncertainty), "Your agent's briefing" (NIVO: on click only, it costs tokens: `POST /ask` asks the advisor for a
   3-week plan for the main site; loading state; a 503 says "The model is busy or not configured right now"; without a
   model the answer is the code's own deterministic one, said so).
8. **Today's rules** (`rules-panel.tsx`): from `/allocation`, for the main use (irrigation for the farm, golf watering
   for the golf), one line per water type the business draws from: Allowed (green check) / Restricted (amber) / Not
   allowed (red cross), the time slot when the order's text has one ("11:00–18:00"), the article(s) and page(s) and the
   order's own words in French (never paraphrased), and the restriction order in force. A selected future day shows
   what the framework order says **if** the most likely level applies (said: forecast, not an order). No rule found →
   said.
9. **My profile** → Settings dialog (`profile-dialog.tsx`): Account (Farm / Golf radio cards; switching changes the
   whole screen and is shared with the other pages) and Info (address, activity, the sites with RPG id, crop, area,
   commune, water source, and the "fictitious business on real public parcels" note). No data-protection page.

## API contracts (new)

`GET /situation?…&lang=en` (default `fr`, unchanged): same response plus `lang: "en"`, `profile_name_en`,
`sentence_fr` (the French sentence), `pill {level, kind: calm|in_force|forecast|missing|past, text, probability?}`;
`sentence`, `detail`, `uncertainty`, `moment.label` in English. The French response gains `pill` too.

`GET /demo/clock?profile_id=ferme-vonne` →
`{profile_id, today, start, storage, fictitious: true, profile: {profile_id, kind, kind_en, name, name_en, address,
activity, parcels_note, sites: [{parcel_id, name, rpg_id, crop, crop_en, code_cultu, surface_ha, commune,
water_source, activity, lon, lat}]}}`. 404 for an unknown profile.

`POST /demo/clock {profile_id, today?}` → sets the day (without `today`: back to the start day). Nothing is sent.

`POST /demo/advance {profile_id, to? | days? | next_alert?: true, from?}` (exactly one of `to`, `days`, `next_alert`;
`days` may be negative; `from` = the page's own day, trusted over the stored clock) →
`{profile_id, from, today, direction: forward|back|none, moved, days, alerts: [/feed items dated in (from, today],
oldest first], whatsapp: {status: sent|dry_run|error|nothing_new, configured, phones (masked), sent: [ids],
would_send: [ids], already_sent: [ids], messages: [{id, text (the French WhatsApp text)}], note}, note, storage,
rule}`. 400: outside 2022-01-02 .. 2022-12-31, or not exactly one of to/days/next_alert. 404: unknown profile.
"Next alert" with nothing in the next 120 days: `moved: false` and a note.

## Demo clock and WhatsApp

- Start days: farm 2022-05-05, golf 2022-04-29. The clock is kept **in memory**, mirrored to `data/demo_clock.json`
  (git-ignored). On Render the disk is ephemeral and a restart resets it, so the page sends its own day as `from`.
- Alerts = exactly the `/feed` items dated after the old day up to the new one (src/assistant/feed.py, code).
- Sending: `bot.whatsapp_bot.send_feed_alerts(profile_id, today=…, since=…)` computes the feed in process (no call back
  to the API), sends oldest first (same day: in force before forecast) to the profile's demo phone only (never another
  number), and never twice the same item (per-phone memory in `data/whatsapp_sent.json`). Going back sends nothing.
- When Twilio or the profile's demo phone is not set, nothing is sent: the alerts come back as "would send" with the
  reason. A Twilio error never breaks the advance (status `error`, alerts still shown).
- To send for real on the demo: in the API's `.env` (the person fills it): `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`,
  `TWILIO_WHATSAPP_FROM` (sandbox number, e.g. `whatsapp:+14155238886`), `DEMO_PHONE_FARM` (and `DEMO_PHONE_GOLF`),
  each phone having joined the sandbox. For the "Ask Nivo" link: `NEXT_PUBLIC_WHATSAPP_NUMBER` (the sandbox number) in
  the web app's environment.

## Run it

```
NIVO_DEV_CORS=1 NIVO_DATA_DIR=demo_data uvicorn api.main:app --port 8100
cd web && NEXT_PUBLIC_API_URL=http://localhost:8100 npm run dev -- -p 3100   # open http://localhost:3100/
```

Demo path: farm, 5 May → "Next alert" ×3 → 13 May (vigilance, boreholes), 20 May (alerte, boreholes), 26 May (alerte
renforcée, river pumping); the strip, headline, pill, map outlines and rules change at each step and the alerts show as
"would send" (or sent).

## Left as is / differences from the mockup

- Basemap: the existing light Esri map, not the mockup's dark vector map (no new tile provider). The map edges fade
  into the page, with dark scrims under the labels.
- Logo: an "N" mark next to "nivo". WhatsApp brand icon: a neutral speech-bubble icon.
- Added for the demo: "Next alert »" and the captions "Back" / "Advance 1 day" over the ‹ › buttons; the date line
  says which view it is; the map label says what the colours mean ("Colours = Nivo forecast …") instead of
  "Illustrative colours" (they are not illustrative).
- Real texts are longer than the mockup's placeholders: two-line feed subtitles, two rule lines (boreholes and river),
  so "Today's rules" starts lower; long headlines shrink.
