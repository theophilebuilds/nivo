# Advisor (`/ask` and WhatsApp)

`src/assistant/advisor.py`. The open model (Nebius Token Factory, `NEBIUS_MODEL`) does the two jobs a script cannot:
understanding a business owner's own words, and reasoning over several rules, the forecast and the site's constraints.
Code does every computation (zone, level in force, forecast, % cuts, hours, volumes) and checks the model's output.

```
message ──► (a) UNDERSTAND (model, JSON) ──► clarification question? ──► reply, pending state saved
                                │ no
                                ▼
            (b) FACTS (code only): zone, level in force + order, forecast 7/14/21 d, rule rows per side
                                │
                no rule row ──► deterministic answer (no model call)
                                ▼
            (c) REASON (model, JSON): verdict, answer, plan, cites
                                ▼
            VERIFY (code): cites ⊂ rows given, numbers ⊂ facts, articles ⊂ rows, ≤ 900 chars, forecast + uncertainty
                 fail ──► one retry with the errors ──► still failing ──► deterministic summary (fallback)
```

## (a) Understanding — model

Input: the message, the business profile (sites, resource of each site, crop or activity, default user type), the
conversation's last turns, and the pending clarification when there is one. Output (JSON only, temperature 0):
`site_id`, `water_use` (schema `WaterUse`), `user_type` (`UserType`), `resource` `SUP|SOU|null`, `other_source`
(public network, rain water, treated waste water), `day` (resolves "demain", "mardi", "la semaine prochaine" against the
conversation's day; default 2022-04-29), `intent` `can_i|plan|what_changes|other`, `confidence`,
`needs_clarification`, `clarification_question`.

Code validates every field (`validate_understanding`): an unknown enum value, an unknown site or a day outside 2022
means a clarification question (code writes one if the model did not). A named resource picks the only site with that
resource. **At most one follow-up per question**: the pending state is kept per `conversation_id`
(`src/assistant/conversation.py`, one JSON file per conversation under `data/conversations/`, git-ignored, file name =
hash of the id, so a WhatsApp number never appears in a file name); the next message is read as the answer to it and
can never trigger a second question.

## (b) Facts — code only

`gather_facts`: zone(s) of the site for its resource (`context.zones_at` / `parcel_zones`), level in force today and
the order (numero, date_debut, PDF; VigiEau 2022), the level on the asked day when it is known (past, or tomorrow with
the order already published), our forecast at 7/14/21 days (level, probability, P(≥ alerte), P(crise), uncertainty
from `data/forecast/metrics.json` via `context.uncertainty_note`), and the rule rows on each side (today, asked day,
each forecast date) selected by `answer.select_rows` (zone, level, use + general rows, user type, resource, Annexe 4
public-network rows out) with the season resolved by `allocation.row_period` (spring / summer of the framework orders,
2022-06-19 / 2022-06-20 in Vienne). Each row given to the model: `rule_id`, order, type, article, page, scope
(general "tous prélèvements" vs use-specific), measure, measure text, % cut, allowed / forbidden time slots, days rule,
exceptions, season, `lu_par_vision` and a short excerpt.

Rules come from `data/rules/rules_restriction_86.json` when it exists (restriction orders read on scans by a vision
model, E2; listed first, the answer says they were read by a vision model) and from the framework-order table
`data/rules/rules_86.json` (`answer.load_rules`).

Measuring points (`split_by_indicator`): many Annexe 2 rows of the framework orders are tied to one measuring point
(their `zone_text` names a piezometer or a gauging station) but are stored as applying to all zones of the order, so
`answer.zone_matches` lets them through. Code keeps such a row only when its point is one of the zone's own reference
points in `data/regles/seuils_86.csv`; the others never reach the model, the conflicts or the verdict, and are listed in
the response as `excluded_rules` (reason: another zone's reference point or the basin's nodal point; or "autre
indicateur, ne vise pas ce site" when the point is not in the threshold table). Example: for zone 75_86_0012 (Vonne,
only reference point: the Cloué gauging station) the infra-Toarcien piezometers (Bréjeuille infra, Choué: no VigiEau
2022 zone) and the Poitiers nodal point are excluded, so the Les Grands Champs well gets art. 4.1.1 (-30 % at alerte,
-50 % at alerte renforcée). Excluding the Poitiers nodal point (whose plan the order applies to the whole Clain basin,
art. 4.5, when that point crosses its own thresholds) is a choice to confirm: the level in force for the zone comes from
VigiEau, not from the Poitiers flow.

## (c) Reasoning — model

Input: the question, the intent and the facts. Output (JSON only): `verdict_today` `oui|non|sous_conditions|inconnu`,
`answer` (French, WhatsApp-short, "En vigueur aujourd'hui" then "Prévision"), `plan` (2-4 steps
`{when, action, why, cites}` whenever a restriction is in force or forecast), `conflicts`, `cites`. Conflicts between
rows of the same day for the same site: default rule, pending the person's decision ("the strictest wins" or "cannot
decide"): the model says which rule applies only when the order itself says so; otherwise it says it cannot decide,
names both rules and points to the DDT. It also says what it cannot tell, and never computes or writes a number that is
not in the facts.

## Verification — code

`verify` (every check gives a reason for the one retry, with the list of errors sent back to the model):
- citations: every cited `rule_id` must be among the rows given (others dropped, `citations_ok=false`); a plan step left
  without a valid cite is removed; a step "aujourd'hui" may cite only rows in force today (or the forecast);
- numbers: every number in the answer and plan (percentages, hours, dates, bare numbers) must be in the facts or the
  question (`check_numbers`; order numbers and article numbers are ignored); ISO dates are rewritten JJ/MM/AAAA;
- articles: every article named must be the article of a row given;
- structure (`check_structure`): "En vigueur aujourd'hui" names today's level and order; when the asked day's order is
  already published it has its own part "Le JJ/MM (arrêté déjà publié) : <niveau> (arrêté …)", separate from today and
  from the forecast;
- conflicts (`find_conflicts` in the facts, `check_conflicts`): rows of the same day covering the same withdrawals (same
  measuring point or a general rule, compatible resources) that give different volume cuts or forbidden time slots are
  flagged by code; the answer must say which applies (value and why) or that it cannot decide;
- product rule (`anticipatory_drawdown`; a negated clause is not a match, "n'attendez pas pour …" is): neither the
  answer nor the plan recommends drawing more water, or earlier, to beat a coming restriction (after the retry, such
  plan steps and answer sentences are removed by code); it says what is allowed today and recommends sobriety and preparation (dérogation, scheduling within the
  rules, following the orders). Default pending the person's decision;
- "vous" (no "tu"), ≤ 900 characters (the prompt asks for 700), plan of 2 to 4 steps or a `plan_note` saying why.

After the retry: citations-in-text, numbers or articles still wrong → deterministic summary (`fallback_answer`,
`allowed = inconnu`, no model text shown). Otherwise code repairs and says so in `problems`: today's level and order
(and the published asked day) prepended; an unresolved conflict gets a note naming both rules and saying it cannot tell;
drawdown steps removed. The forecast part is always present and always carries its uncertainty (added by code when
missing); a plan step citing the forecast carries the uncertainty note. `verification` in the response:
`citations_ok`, `numbers_ok`, `articles_ok`, `structure_ok`, `conflicts_ok`, `plan_rule_ok`, `retries`, `path`
(`model|fallback|deterministic|clarification`), `problems`, `first_attempt_problems`.

Deterministic paths (no reasoning call): out of scope (step (a) intent `hors_sujet`, e.g. the weather: fixed reply),
site still not identified after the one follow-up (answer `inconnu` naming the sites), use not understood, no zone, no
order in force and nothing forecast, no rule row at all for the use ("je ne peux pas dire", order cited).

## API

`POST /ask` `{question, profile_id, day, conversation_id, model}`. Response keeps `question, answer, allowed,
in_force_today, forecast, citations, model, latency_ms` and adds `understanding, clarification_question, plan,
verification, conversation_id`, plus `in_force_asked_day`, `zone`, `site`, `status`, `tokens`
(understanding / reasoning / total). Provider overloaded (e.g. Nebius 529): HTTP 503 with a French message. Model not
configured or over budget: the earlier keyword pipeline (`answer.py`) still serves its deterministic answers, flagged
`verification.path = keyword_pipeline_without_model`.

WhatsApp (`bot/whatsapp_bot.py`, webhook): `conversation_id` = the sender's WhatsApp address; the bot sends the
clarification question alone; a deterministic reply (out of scope, site not identified) alone; or the answer + plan +
the in-force / forecast footer within 1,500 characters: the footer (level, order, article, data date, forecast and its
uncertainty) is never cut, the model text and the plan are.

Web: `web/app/assistant/page.tsx` (profile selector, replayed "today", conversation thread, understanding chips,
"En vigueur" and "Prévision Nivo" in separate boxes, plan with its cites, sources, verification line).

## Measurement

- Step (a): `python eval/understanding.py` → `docs/understanding_results.md`, against the keyword script
  (`answer.detect_use`) and a "script+" given the same vocabulary as the prompt, on `eval/understanding.jsonl` (the 40
  questions of `eval/questions.jsonl` + 12 new ones, builder-written, DRAFT labels: not independent, see the warning at
  the top of the results) and on `eval/understanding_heldout.jsonl` (questions written by the person, reported
  separately; empty until the person writes them).
- Steps (b)+(c): `python eval/run.py --pipeline advisor` → `docs/eval_results_advisor.md`: the 40 questions of
  `eval/questions.jsonl` with their own site and day, against the script baseline (keywords + `fallback_answer` +
  verdict of the strictest row, `script_answer`) and the same deterministic summary on the model's understanding.
- Claude comparison: later.

## Tests

`tests/test_advisor.py` (model scripted, never called): understanding validation and the clarification turn, facts and
seasons on both sides of 2022-06-19/20, cite / number / article checks with retry and fallback, the no-rule path without
model call, forecast always with uncertainty, answer length retry, plan whatever the intent, provider errors, and the
webhook passing `conversation_id`.
