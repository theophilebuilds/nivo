# Nivo — pitch & slides (EN, bullets)

Rule for every number: only what is in this file's "Sources" or in our own validation. `[check]` = verify before saying it.

## Slide 1 — Hook (your photo)
- Photo of you + one line: why water / farms matter to you (see storytelling prompt below)
- "Summer 2022: France's drought cost **€5.6 billion**" (minister's estimate, direct + indirect)
- "EU + UK: **~€9 billion/year** of drought losses today, up to €65 bn/year by 2100 without adaptation" (JRC)

## Slide 2 — The problem
- Drought restrictions = legal orders (arrêtés), different per département, zone, level, use, time slot
- They arrive at short notice `[check: signature → start delay in Vienne 2022]`
- Thresholds + water-table data are public — nobody combines them day to day
- A farmer / golf / factory learns the rule when it already applies

## Slide 3 — Evidence (images)
- Press headlines summer 2022 (screenshots of articles: euronews "absolute emergency", French regional press) `[add images]`
- Vienne 2022 (our data, VigiEau): **86 restriction orders**, **25 of 27 alert zones reached "crise"**, first crisis **13 May**, **108 level changes** May–Oct
- **85 of 86** orders = scanned PDFs → not machine-readable

## Slide 4 — Cost of the problem (who loses)
- Irrigating farms: a restriction mid-cycle = lost yield, no time to adapt the water plan
- Golf courses, industrial sites, car washes: same orders, same surprise
- Vienne 2022, withdrawals in the BNPE: **1,127 irrigation points, 29 million m³**; 27 industrial points, 2 million m³
- Time: reading a 59-page order + a scanned PDF to answer one question
- France losses 2022: farm sector asked **€2–4 bn**, government aid **€1.5 bn** (euronews)

## Slide 5 — Solution (home screen)
- One screen: one sentence ("Nothing to report this week"), my parcels on a map, a day strip of the forecast
- Fill = forecast; outline = restriction in force — never mixed
- WhatsApp: ask in your own words, get the rule + the article + a plan
- Alerts when a restriction or the forecast changes

## Slide 6 — Demo (live, ~2 min)
- Fictitious farm on **real 2022 parcels** (RPG, maize, Coulombiers/Cloué, Vienne — Vonne alert zone)
- 05/05/2022: nothing in force, Nivo already shows the coming restriction
- "Next alert" → 20/05 alerte → 26/05 **alerte renforcée: announced 21 days before**; naive trend: **0 days**
- WhatsApp: "Can I run the irrigation reel tomorrow morning?" → asks "borehole or river?" → answer with article + 3-step plan
- Why this design: the user looks once a day, wants one sentence; details only on demand

## Slide 7 — What the open model does (Nebius) — core slide
- Models only where a script cannot do it; all numbers (forecast, %, hours, volumes) computed by code
- **Reads the orders**: DeepSeek V4.1 Flash extracted **645 rules** from 5 framework orders, each checked word-for-word against the PDF
- **Reads scanned orders**: Gemma 3 27B (vision) on page images — the real rules in force (e.g. irrigation banned 11:00–18:00)
- **Understands the user**: new wording — model **83 %** vs keyword script+ **67 %**; asks a follow-up on **5/5** ambiguous questions
- **Reasons**: verdict + plan, every claim cites a rule; right article cited **97 %** vs script **37 %**
- Code verifies every citation and every number before sending

## Slide 8 — Why open-weight on Nebius
- Sovereignty: farm and business water data stay in the EU (Token Factory EU regions); open weights can be self-hosted by a co-op or water agency
- Cost: Gemma vision **$0.10 / $0.30 per M tokens**; DeepSeek Flash `[fill price from console]` → cents per farm per month `[compute]`
- Control: temperature 0, JSON outputs, deterministic checks, one retry, fallback
- Adaptability: one rule layer per country, read in its own language — fine-tune / swap models without lock-in
- Measured vs baseline: `[Claude comparison pending]`

## Slide 9 — Forecast that really predicts (proof)
- Trained 2010–2021, tested on 2022 (never seen)
- Median **11 days** warning before real orders (naive trend: 8, persistence: 1)
- Fewer false alarms than the trend (flows, 21 days: 15 % vs 52 %)
- Honest limits: probabilities over-confident in an extreme year; ~half of new crossings missed

## Slide 10 — Before / after
- Before: learn the rule the day it applies; read a scanned PDF; guess
- After: 1–3 weeks warning; the exact article in one WhatsApp answer; a plan per water use

## Slide 11 — Why me
- `[your story: link to farming / water / Vienne / a business that suffered in 2022]`
- Built in 6 hours: real data, real forecast, real orders, real model use, validated on 2022

## Slide 12 — Business
- Customer: businesses that depend on water and draw it themselves (farms, golf, industry, car washes)
- Model: subscription per site `[hypothesis: €X/site/month — to test]`; co-op / irrigation association plans; water agencies (B2G)
- Market: `[check: number of irrigating farms in France; number of golf courses]`
- Scale: data layer is European (Copernicus EDO already in) + one rule layer per country, read by the model
- Next: all French départements (VigiEau is national), then EU

## Storytelling prompt (paste into your assistant)
"Help me write a 30-second personal opening for a hackathon pitch about Nivo, an assistant that warns water-dependent businesses (farms, golf courses) 1–3 weeks before drought restrictions and explains the official rule in WhatsApp. My personal link: [where you grew up / a farmer you know / summer 2022 / a business you saw lose a crop]. Constraints: true facts only, one concrete image (a field, a pump, a closed golf green), one emotion, end with the question 'what if they had known three weeks earlier?'. Give 3 versions: calm, punchy, funny. Under 70 words each."

## Q&A prep (short answers)
- **Isn't this just a script?** Calculations are scripts. The model does what a script can't: read scanned orders, understand free text, reason over conflicting rules — and code checks every number.
- **What if the model is wrong?** Every citation and number is verified against the rules table; otherwise retry, then a code-written answer. It never computes the forecast.
- **How accurate is the forecast?** 2022 test year: median 11 days before real orders; limits stated (over-confident in extreme years).
- **Why not GPT/Claude?** Cost per farm, EU data residency, open weights we can host or fine-tune; comparison `[pending]`.
- **Data privacy?** Fictitious farm on public anonymous parcels; no personal data; keys server-side only.
- **Who pays?** The site owner (subscription); co-ops and water agencies for many members.
- **Scale beyond Vienne?** VigiEau is national; Hub'Eau national; EDO European; rules read by the model per prefecture.
- **What's real today?** Forecast, rules, allocation, feed, assistant on real 2022 data; WhatsApp in Twilio sandbox; accounts are demo.

## Sources
- €5.6 bn (2022, France): https://www.insurancejournal.com/news/international/2026/08/12/881232.htm
- €2–4 bn asked / €1.5 bn aid: https://www.euronews.com/2022/08/25/absolute-emergency-billions-needed-to-compensate-drought-losses-in-france
- €9 bn/year EU+UK, €65 bn at 4 °C: https://joint-research-centre.ec.europa.eu/projects-and-activities/peseta-climate-change-projects/jrc-peseta-iv/droughts_en and https://www.carbonbrief.org/increasing-droughts-will-drive-billions-in-economic-losses-in-europe
- Our numbers: docs/departement.md, docs/forecast_validation.md, docs/sources.md, docs/rules_86.md, docs/understanding_results.md, docs/eval_results_advisor.md, eval/prices.json
