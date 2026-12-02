# Web UI

Version 1 ships a **static, self-contained HTML report** rather than a server UI.
The generator lives in `src/topduel/web/report.py` and the application service is exposed as:

```bash
bin/topduel matchups ... --html results/report.html
# or, from an existing batch JSON:
bin/topduel report --input results/pilot_1_20.json --out results/report.html
```

The report includes:

- overall and per-level leaderboards;
- a W/L/D matchup heatmap (row champion's perspective, top 12 champions);
- a win-rate-by-level line chart with hover, legend, keyboard focus and a table view;
- a matchup detail panel with builds, policies, search budget, coverage and notes;
- light/dark/auto themes, print styles and no external assets or network requests.

A future multi-page web client should call the same `application` services and the same
`optimizer`/`engine`, not reimplement damage or search logic. The static report is the
offline export path and remains useful after the server UI is added.
