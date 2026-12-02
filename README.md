# topduel

Deterministic, patch-versioned League of Legends **top-lane standstill duel simulator**.
Both champions stand still at the same level, at full health and resource, always in
auto-attack range. Every ability is assumed to hit. The simulator searches legal skill
builds and ability priority policies, then reports the winner, kill time, remaining
health, build, policy, event log and per-level leaderboards.

> This is a theoretical kit/stat comparison under one explicitly simplified scenario.
> It is **not** a ranked win rate, a lane matchup chart, or a claim of optimal play.

## Status

This repository implements the first working vertical slice of the project plan:

- **Wiki-first 26.23 snapshot** for 76 top-lane roster champions, revision-pinned; the
  previous 15.24.1 Data Dragon snapshot is kept for regression/history.
- Full event-driven combat engine: stat growth, auto attacks, armour/MR/true damage,
  shields, healing, resources, cooldowns, cast times, crowd control, blinds, dodges,
  damage-over-time, stacks, stat buffs, delayed and periodic effects.
- Seven hand-curated pilot champions with abilities and passives:
  **Darius, Garen, Jax, Malphite, Renekton, Shen, Teemo**.
- **All 76 roster champions have Wiki-parsed level-1 data**: base stats, range type,
  cooldowns, cast times and ability values come from revision-pinned Wiki templates. Every
  champion is currently marked `approximate` because mechanical classification, passives,
  forms and conditional formulas still need hand review.
- **Melee-vs-ranged engagement rule**: the ranged champion gets three auto attacks and one
  learned ability before a melee champion reaches it; a melee with a learned gap closer
  takes one auto, then the gap closer resolves and goes on cooldown.
- Level-1 ranking (26.23 Wiki-first, `fast` budget, all 76): see
  `results/wiki26_level1_summary.txt`. The board is a first pass; parser-flagged mechanics
  (`coverage: approximate`) are not yet safe for final ranking.
- Legal skill-build enumeration for levels 1–20, ability-priority search, bounded
  best-response build/policy refinement, result caching, SQLite storage, JSONL logs and
  per-level leaderboards.
- Validation, unit/integration/regression tests and documentation.

The default snapshot is built from the League of Legends Wiki at **26.23** (MediaWiki
revision IDs are recorded in the manifest). Data Dragon's public API may label the same
client patch differently and currently zeroes AD growth; Wiki ability data is therefore the
authoritative source for this snapshot. The 15.24.1 Data Dragon snapshot remains for
regression history.

## Quick start

No third-party dependencies are required. Run from a checkout:

```bash
# Patch summary and coverage
bin/topduel info --patch 26.23

# Validate the snapshot
bin/topduel validate-data --patch 26.23

# One duel
bin/topduel duel --patch 26.23 --a Garen --b Darius --level 6 --budget normal

# One level round robin (level-1 complete pilot champions)
bin/topduel matchups --patch 26.23 --level 6 --pool all --budget fast

# Level-1 all-roster pass (verified + approximate), saved to JSON and HTML
bin/topduel matchups --patch 26.23 --level 1 --pool all --budget fast \
  --out results/wiki26_level1_all.json --html results/wiki26_level1_report.html

# Self-contained local HTML report (also available via matchups --html)
bin/topduel report --input results/pilot_1_20.json --out results/report.html
```

Equivalent module invocation:

```bash
PYTHONPATH=src python3 -m topduel duel --patch 26.23 --a Garen --b Darius --level 6
```

Optional editable install:

```bash
python3 -m pip install -e .
topduel duel --a Garen --b Darius --level 6
```

The runtime resolves patch data relative to the source checkout. If you move the package
without copying `data/`, set `TOP_DUEL_ROOT` to the directory that contains `data/`.

## Commands

| Command | Purpose |
|---|---|
| `duel` | One matchup, full search, summary and event log |
| `matchups` | Round robin across levels and a roster pool, with leaderboards |
| `validate-data` | Manifest hash, schema, curves, effects, provenance and coverage |
| `rank` | Re-aggregate rankings from the SQLite result store |
| `info` | Patch, data hash and coverage summary |
| `report` | Render a self-contained HTML report from a batch JSON |
| `import-data` | Offline Data Dragon import / snapshot generation |

Useful flags:

- `--budget fast|normal|thorough` — search width and policy refinement.
- `--pool pilot|top|regular|occasional|all` — roster pool.
- `--allow-incomplete` — include `stats_only` champions (clearly marked in results).
- `--json`, `--out`, `--jsonl` — machine-readable output.
- `--log-level full|summary|none` — per-duel event log.
- `--no-cache` — ignore a stored result for the same request.

Results are written to `results/results.sqlite`; event logs go to `results/logs/*.jsonl`.

### HTML report

`bin/topduel report --input results/level1_all.json --out results/level1_report.html` renders a
single offline HTML file with:

- an overall and per-level leaderboard;
- a W/L/D matchup heatmap (text + colour, top 12 champions for large pools);
- a win-rate-by-level line chart with hover crosshair, legend, keyboard focus and a table
  view;
- a matchup detail panel with builds, policies, search budget, coverage and notes;
- light/dark/auto themes and print styles.

It has no external assets or network requests.

## Data and reproducibility

Every result records:

- client patch, snapshot `data_hash`, engine version;
- full simulation rules and their hash;
- search budget, candidate counts, simulations run, cache hits and truncation flag;
- `reported_orientation` and `search.symmetry` (forward/reverse winners and the split rule);
- both final builds, upgrade paths, unspent points and priority policies;
- per-champion mechanics coverage and notes;
- a cache key derived from **patch data hash + engine version + rules + champion pair +
  level + builds + policies**.

Changing data, rules or engine invalidates the key, so stale results are not reused.

### Snapshot layout

```text
data/
├── raw/wiki/26.23/                    # revision-pinned Wiki API responses + templates
│   ├── champion_data.json
│   └── templates/<champion>/<key>.json
├── raw/15.24.1/championFull.json      # legacy Data Dragon archive
├── roster/top_roster_source_26.23.json
├── curated/15.24.1/                   # legacy pilot/manual overlays
├── scenarios/standstill.json
└── patches/
    ├── 26.23/                         # default Wiki-first snapshot
    │   ├── manifest.json              # Wiki revision IDs, sources, hashes
    │   ├── top_roster.json
    │   ├── items.json
    │   └── champions/<id>.json
    └── 15.24.1/                       # legacy Data Dragon snapshot
```

The simulator never reads a live endpoint at runtime. Import is an offline, audited step:

```bash
# Wiki-first 26.23 (default)
PYTHONPATH=src python3 tools/import_wiki.py \
  --patch 26.23 \
  --roster data/roster/top_roster_source_26.23.json \
  --raw-dir data/raw/wiki/26.23 \
  --out data/patches/26.23

# Legacy Data Dragon 15.24.1 snapshot
bin/topduel import-data \
  --patch 15.24.1 \
  --raw data/raw/15.24.1/championFull.json \
  --roster data/roster/top_roster_source.json \
  --curated data/curated/15.24.1/pilot_champions.json \
  --curated data/curated/15.24.1/level1_auto.json \
  --curated data/curated/15.24.1/level1_manual.json \
  --out data/patches/15.24.1 \
  --download
```

## Mechanics coverage

Coverage is per champion and displayed with every result:

- `partial` — mechanics implemented with documented simplifications.
- `approximate` — Wiki-parsed first pass; mechanical classification/passives still need review.
- `stats_only` — base stats and ability metadata only; basic attacks work, abilities do not.
- `complete` — reserved for fully verified champions.
- `not_implemented` — reserved.

Pilot simplifications include:

- no items, runes, summoner spells, minions, towers or movement;
- no random crits, dodge rolls or damage variance;
- every cast hits;
- all champions use the same non-linear stat growth curve through level 20;
- attack-speed ratio is approximated as base attack speed (Data Dragon does not expose a
  separate ratio);
- skill-build enumeration assumes the standard 5/5/5/3 rank limits and 1/3/5/7/9 and
  6/11/16 unlock levels; champion-specific skill rules and transformation kits are not yet
  modelled;
- level 19–20 reuse the level-18 curve and report unspent points because patch-specific
  role-quest data is not yet in the snapshot;
- several champion mechanics are approximated (out-of-combat regen, trap placement,
  dashes, ally-only ultimates, etc.). See each champion's `mechanics.notes`.

## Architecture

```text
CLI / batch  ->  application services  ->  bounded matchup search  ->  event engine
                                    \->  patch snapshot repository  ->  data/patches
                                    \->  SQLite result store / JSONL logs
```

- `domain/` — immutable patch definitions, runtime combatant state, effects, events,
  scoring.
- `engine/` — deterministic event loop, stats, damage, attacks, resources, effect
  executor.
- `champions/` — catalog, generic handlers and pilot custom mechanics.
- `optimizer/` — legal builds, policies, best-response search, evaluation.
- `application/` — duel, matchup batch, ranking and DTOs.
- `adapters/` — local JSON snapshots, SQLite/JSONL, Data Dragon importer.
- `validation/` — snapshot/schema/effect checks.
- `data/`, `docs/`, `tests/`, `web/`.

See `docs/simulation-rules.md`, `docs/data-schema.md`, `docs/coverage.md`,
`docs/implementation-status.md` and `docs/adr/` for details.

## Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -t . -v
```

The suite covers stat growth, mitigation, build legality, damage/shield/dodge/DoT
behaviour, determinism, side symmetry, coverage gating, snapshot validation and a
fixed-patch regression baseline.

## Known limitations

- All 76 roster champions are Wiki-parsed, but every champion is still marked
  `approximate`: passive state machines, forms, conditional/multi-part abilities and
  stack-gated effects need hand review before the ranking is final.
- Wiki numbers are revision-pinned but community-maintained; the parser flags what it
  cannot classify instead of guessing.
- Level 2–20 ability values are parsed from the same Wiki templates, but only level-1
  mechanics have been exercised so far.
- Search is a bounded local best-response procedure, not a game-theoretic equilibrium
  solver. Every duel is re-searched with the sides swapped; if the two assignments
  disagree, the result is a flagged `orientation_split` draw. Results report truncation
  and simulation counts.
- The leaderboard is a standstill theory board. Do not present it as ranked win rates.
- Results and logs are local files; there is no server or multi-user API yet.

## Adding a patch or champion

1. Archive the pinned `championFull.json` under `data/raw/<patch>/`.
2. Update `data/roster/top_roster_source.json` for the patch.
3. Add or update `data/curated/<patch>/<name>.json` with ability effects and coverage
   notes.
4. Run the importer, then `validate-data`.
5. Add regression fixtures for new mechanics and update the coverage report.
