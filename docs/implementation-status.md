# Implementation status

This maps the project plan's phases to what is implemented in this repository.

| Phase | Status | Notes |
|---|---|---|
| 1. Spec and roster | Done | `docs/simulation-rules.md`, `data/scenarios/standstill.json`, versioned 76-champion roster, level 19–20 policy documented. |
| 2. Data pipeline | Wiki-first for 26.23 | Revision-pinned Wiki importer (`tools/import_wiki.py`): `Module:ChampionData/data` for stats/rangetype and `Template:Data <Champion>/<Ability>` for values, cooldowns and cast times. The 15.24.1 Data Dragon snapshot remains for regression history. Complex/multi-part/conditional fields are flagged for manual review. |
| 3. Core battle engine | Done | Deterministic integer-ms event queue, growth, attacks, physical/magic/true damage, armour/MR, resources, cooldowns, cast times, shields, healing, CC, DoT, stat buffs, logs. |
| 4. Full top-lane mechanics | Partial (Wiki 26.23 first pass) | All 76 roster champions have Wiki-parsed level-1 stats and Q/W/E/R templates. Values/cooldowns/cast times come from revision-pinned Wiki pages; mechanical classification, passives, forms and conditional/multi-part effects are flagged `approximate` and still need hand review. The 15.24.1 hand-curated pilots remain as a legacy regression snapshot. |
| 5. Build and policy search | Done | All legal builds 1–20, heuristic shortlist with ability diversity, default policy evaluation, bounded best-response build/policy refinement, cache keys, search metadata. |
| 6. Validation and calibration | Done for pilot | Unit/integration/regression suites, data validator, coverage report, known-limitations documentation. Values are hand-curated approximations, not frame-audited. |
| 7. Result UI | Partial | Self-contained offline HTML report: overall/per-level leaderboards, W/L/D heatmap, win-rate-by-level chart, table view, matchup detail, light/dark themes. No HTTP API or multi-page server yet. |
| 8. Items, runes, patch updates | Not started | Data model and effect vocabulary are extensible; importer can add a new patch. Items/runes need new rule/effect modules and UI filters. |

## Acceptance-check mapping

- All roster champions can be simulated at level 1 and show coverage. The 63 champions
  with `approximate` coverage still need per-champion review before the ranking is final.
- Same patch, rules, build/policy and engine version reproduce the same result. Every result
  records hashes, budget, candidate counts and truncation. The application re-searches with
  sides swapped and flags `orientation_split` draws instead of hiding side-order bias.
- Full event logs are written for duels; batch results store summaries and can be re-run for
  a log.
- Build legality and 19–20 unspent points are tested.
- Rankings carry patch, data hash, rules, budget and coverage in JSON and the HTML report.
- Patch updates go through the importer + validator + regression suite.

## Recommended next steps

1. Review and correct the 63 `approximate` level-1 kits, then add level 2–20 data and
   champion-specific handlers where needed. Add handler tests per mechanic category.
2. Add an HTTP API and multi-page UI over the same application services; keep the static
   report as an offline export.
3. Add item/runes modules and include them in cache/result keys.
4. Add a patch-diff report (field-level changes and affected champions) to the importer.
5. Once a complete 26.x/current Data Dragon snapshot is available, import it, re-run
   regressions and compare coverage.
