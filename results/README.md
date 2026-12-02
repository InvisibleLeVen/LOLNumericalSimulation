# Sample results

Wiki-first **26.23** level-1 pass (76 champions, 2,850 matchups, `fast` budget):

- `wiki26_level1_summary.txt` — compact human-readable leaderboard.
- `wiki26_level1_all.json` — full batch with per-champion coverage and symmetry metadata.
- `wiki26_level1_report.html` — self-contained HTML report.

Data source: League Wiki `Module:ChampionData/data` and `Template:Data <Champion>/<Ability>`
pages, revision-pinned in `data/raw/wiki/26.23/` and `data/patches/26.23/manifest.json`.

Every champion is currently `coverage: approximate`: stats, cooldowns, cast times and many
ability values are parsed from Wiki, but passives, forms, conditional/multi-part mechanics
and stack-gated abilities still need hand review. Only four passives were auto-applied in
this pass (Jax, Sejuani, Malphite, Darius), so the board is biased toward champions whose
passive happened to parse. It is a first pass, not a final mechanics-complete ranking.

Current first-pass top 10: **Jax, Renekton, Teemo, Trundle, Malphite, Olaf, Urgot,
Cho'Gath, Darius, Garen** (all `approximate`).

Regenerate with:

```bash
PYTHONPATH=src python3 tools/import_wiki.py \
  --patch 26.23 \
  --roster data/roster/top_roster_source_26.23.json \
  --raw-dir data/raw/wiki/26.23 \
  --out data/patches/26.23

bin/topduel matchups --patch 26.23 --level 1 --pool all --budget fast \
  --out results/wiki26_level1_all.json --html results/wiki26_level1_report.html
```

Event logs and the SQLite result store are generated at runtime and ignored by git.
