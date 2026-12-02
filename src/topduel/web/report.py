"""Static, self-contained HTML report for matchup batches.

The report embeds the batch summary as JSON and renders it with vanilla JS.  It
has no external assets, so it works offline and can be opened directly from
``results/report.html``.
"""

from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

MAX_CHART_SERIES = 8

SERIES_LIGHT = [
    "#2a78d6",
    "#eb6834",
    "#1baf7a",
    "#eda100",
    "#e87ba4",
    "#008300",
    "#6250d6",
    "#e34948",
]
SERIES_DARK = [
    "#3987e5",
    "#d95926",
    "#199e70",
    "#c98500",
    "#d55181",
    "#008300",
    "#9085e9",
    "#e66767",
]


def _series_css() -> str:
    lines = []
    for index, (light, dark) in enumerate(zip(SERIES_LIGHT, SERIES_DARK), start=1):
        lines.append("  --series-%d: %s;" % (index, light))
    return "\n".join(lines)


def _series_css_dark() -> str:
    return "\n".join("    --series-%d: %s;" % (index, color) for index, color in enumerate(SERIES_DARK, start=1))


def _compact_result(result: Mapping[str, Any]) -> Dict[str, Any]:
    outcome = result.get("outcome", {})
    return {
        "level": int(result.get("level", 0)),
        "a": result["champion_a"]["id"],
        "b": result["champion_b"]["id"],
        "winner": outcome.get("winner", "draw"),
        "duration_ms": outcome.get("duration_ms", 0),
        "hp_a": outcome.get("hp_a", 0.0),
        "hp_b": outcome.get("hp_b", 0.0),
        "max_hp_a": outcome.get("max_hp_a", 0.0),
        "max_hp_b": outcome.get("max_hp_b", 0.0),
        "hp_fraction_a": outcome.get("hp_fraction_a", 0.0),
        "hp_fraction_b": outcome.get("hp_fraction_b", 0.0),
        "reason": outcome.get("reason", ""),
        "build_a": result.get("build_a", {}),
        "build_b": result.get("build_b", {}),
        "policy_a": result.get("policy_a", {}),
        "policy_b": result.get("policy_b", {}),
        "search": result.get("search", {}),
        "notes": result.get("notes", []),
        "log_path": result.get("log_path"),
        "coverage_a": result.get("champion_a", {}).get("coverage", ""),
        "coverage_b": result.get("champion_b", {}).get("coverage", ""),
    }


def _payload(batch: Mapping[str, Any]) -> Dict[str, Any]:
    rankings = batch.get("rankings_by_level", {})
    overall = batch.get("overall_ranking", [])
    champion_ids = list(batch.get("champions", []))
    entries = {entry["champion_id"]: entry for entry in overall}
    series_slots = {
        row["champion_id"]: index + 1
        for index, row in enumerate(overall[:MAX_CHART_SERIES])
    }
    champions = []
    ordered_ids = [row["champion_id"] for row in overall] if overall else champion_ids
    for champion_id in ordered_ids:
        entry = entries.get(champion_id, {})
        champions.append(
            {
                "id": champion_id,
                "display_name": entry.get("display_name", champion_id),
                "coverage": entry.get("coverage", "unknown"),
                "tier": entry.get("tier", "unknown"),
                "overall_rank": entry.get("rank"),
                "win_rate": entry.get("win_rate"),
                "avg_hp_fraction": entry.get("avg_hp_fraction"),
                "series": series_slots.get(champion_id),
            }
        )
    compact_levels = {
        str(level): [
            {
                "id": row["champion_id"],
                "display_name": row.get("display_name", row["champion_id"]),
                "coverage": row.get("coverage", "unknown"),
                "rank": row.get("rank"),
                "games": row.get("games", 0),
                "wins": row.get("wins", 0),
                "losses": row.get("losses", 0),
                "draws": row.get("draws", 0),
                "win_rate": row.get("win_rate", 0.0),
                "avg_hp_fraction": row.get("avg_hp_fraction", 0.0),
            }
            for row in rows
        ]
        for level, rows in rankings.items()
    }
    first_result = (batch.get("results") or [{}])[0]
    return {
        "patch": batch.get("patch", ""),
        "data_hash": batch.get("data_hash", ""),
        "engine_version": batch.get("engine_version", ""),
        "pool": batch.get("pool", ""),
        "levels": batch.get("levels", []),
        "budget": batch.get("budget", {}),
        "coverage": batch.get("coverage", {}),
        "rules": first_result.get("rules", {}),
        "champions": champions,
        "overall": [
            {
                "rank": row.get("rank"),
                "id": row["champion_id"],
                "display_name": row.get("display_name", row["champion_id"]),
                "coverage": row.get("coverage", "unknown"),
                "tier": row.get("tier", "unknown"),
                "games": row.get("games", 0),
                "wins": row.get("wins", 0),
                "losses": row.get("losses", 0),
                "draws": row.get("draws", 0),
                "win_rate": row.get("win_rate", 0.0),
                "avg_hp_fraction": row.get("avg_hp_fraction", 0.0),
                "series": series_slots.get(row["champion_id"]),
            }
            for index, row in enumerate(overall)
        ],
        "rankings_by_level": compact_levels,
        "results": [_compact_result(result) for result in batch.get("results", [])],
        "notes": batch.get("notes", []),
        "excluded_champions": batch.get("excluded_champions", []),
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    }


def _checklist(items: Iterable[str]) -> str:
    return "".join("<li>%s</li>" % html.escape(str(item)) for item in items)


def render_report(batch: Mapping[str, Any], title: Optional[str] = None) -> str:
    payload = _payload(batch)
    data_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    page_title = title or "topduel report — patch %s" % payload.get("patch", "")
    budget = payload.get("budget", {})
    coverage = payload.get("coverage", {})
    levels = payload.get("levels", [])
    if not levels:
        level_label = "—"
    elif len(levels) <= 3:
        level_label = ", ".join(str(level) for level in levels)
    else:
        level_label = "%s–%s" % (min(levels), max(levels))
    excluded = payload.get("excluded_champions", [])
    notes = payload.get("notes", [])
    return """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
:root {{
  color-scheme: light;
  --surface-1: #fcfcfb;
  --page: #f9f9f7;
  --text-primary: #0b0b0b;
  --text-secondary: #52514e;
  --muted: #898781;
  --grid: #e1e0d9;
  --axis: #c3c2b7;
  --border: rgba(11, 11, 11, 0.10);
  --surface-2: #f0efec;
  --heat-win: #256abf;
  --heat-win-text: #ffffff;
  --heat-loss: #a83232;
  --heat-loss-text: #ffffff;
  --heat-draw: #e1e0d9;
  --heat-draw-text: #0b0b0b;
  --accent: #2a78d6;
{series_light}
}}
@media (prefers-color-scheme: dark) {{
  :root:where(:not([data-theme="light"])) {{
    color-scheme: dark;
    --surface-1: #1a1a19;
    --page: #0d0d0d;
    --text-primary: #f0efec;
    --text-secondary: #c3c2b7;
    --muted: #898781;
    --grid: #2c2c2a;
    --axis: #383835;
    --border: rgba(255, 255, 255, 0.10);
    --surface-2: #262624;
    --heat-win: #2a78d6;
    --heat-win-text: #ffffff;
    --heat-loss: #b83a3a;
    --heat-loss-text: #ffffff;
    --heat-draw: #383835;
    --heat-draw-text: #f0efec;
    --accent: #3987e5;
{series_dark}
  }}
}}
:root[data-theme="dark"] {{
  color-scheme: dark;
  --surface-1: #1a1a19;
  --page: #0d0d0d;
  --text-primary: #f0efec;
  --text-secondary: #c3c2b7;
  --muted: #898781;
  --grid: #2c2c2a;
  --axis: #383835;
  --border: rgba(255, 255, 255, 0.10);
  --surface-2: #262624;
  --heat-win: #2a78d6;
  --heat-win-text: #ffffff;
  --heat-loss: #b83a3a;
  --heat-loss-text: #ffffff;
  --heat-draw: #383835;
  --heat-draw-text: #f0efec;
  --accent: #3987e5;
{series_dark}
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  background: var(--page);
  color: var(--text-primary);
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 15px;
  line-height: 1.5;
}}
.wrap {{ max-width: 1180px; margin: 0 auto; padding: 28px 20px 64px; }}
header.top {{
  display: flex; align-items: flex-start; justify-content: space-between; gap: 20px;
  padding: 8px 0 22px;
}}
h1 {{ font-size: 27px; line-height: 1.2; margin: 0 0 6px; letter-spacing: -0.02em; }}
h2 {{ font-size: 18px; margin: 0 0 4px; letter-spacing: -0.01em; }}
h3 {{ font-size: 15px; margin: 18px 0 6px; }}
p {{ margin: 4px 0; }}
.sub {{ color: var(--text-secondary); max-width: 760px; }}
.muted {{ color: var(--muted); }}
.small {{ font-size: 13px; }}
.mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }}
button, select {{
  font: inherit; color: inherit; background: var(--surface-1);
  border: 1px solid var(--border); border-radius: 8px; padding: 7px 10px;
}}
button {{ cursor: pointer; }}
button:hover {{ background: var(--surface-2); }}
button:focus-visible, select:focus-visible, .cell:focus-visible {{
  outline: 2px solid var(--accent); outline-offset: 2px;
}}
.panel {{
  background: var(--surface-1);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 18px;
  margin: 16px 0;
}}
.panel-head {{ display: flex; align-items: baseline; justify-content: space-between; gap: 16px; flex-wrap: wrap; }}
.cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin: 6px 0 4px; }}
.tile {{ background: var(--surface-1); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; }}
.tile .label {{ color: var(--muted); font-size: 12px; text-transform: uppercase; letter-spacing: .04em; }}
.tile .value {{ font-size: 21px; font-weight: 650; margin-top: 2px; overflow-wrap: anywhere; }}
table {{ border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }}
th, td {{ text-align: left; padding: 8px 9px; border-bottom: 1px solid var(--grid); white-space: nowrap; }}
th {{ color: var(--muted); font-size: 12px; font-weight: 600; text-transform: uppercase; letter-spacing: .04em; }}
tr:last-child td {{ border-bottom: none; }}
td.num, th.num {{ text-align: right; }}
.champ {{ font-weight: 600; }}
.badge {{
  display: inline-block; font-size: 11px; border: 1px solid var(--border);
  border-radius: 999px; padding: 1px 7px; color: var(--text-secondary);
}}
.filters {{ display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin: 4px 0 14px; }}
.filters label {{ color: var(--text-secondary); font-size: 13px; }}
.section-grid {{ display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 18px; }}
@media (max-width: 860px) {{ .section-grid {{ grid-template-columns: 1fr; }} }}
.heatmap-wrap {{ overflow-x: auto; padding-bottom: 4px; }}
.heatmap {{ display: grid; gap: 3px; min-width: 540px; }}
.hm-label {{ display: flex; align-items: center; justify-content: flex-end; padding-right: 5px; font-size: 12px; color: var(--text-secondary); white-space: nowrap; }}
.hm-col {{
  writing-mode: vertical-rl; transform: rotate(180deg); text-align: left;
  font-size: 12px; color: var(--text-secondary); padding: 2px 0; white-space: nowrap;
}}
.cell {{
  border: 0; border-radius: 4px; min-height: 42px; padding: 3px;
  display: flex; flex-direction: column; align-items: center; justify-content: center;
  font-size: 12px; font-weight: 650; line-height: 1.15; cursor: pointer;
}}
.cell .sub2 {{ font-size: 10px; font-weight: 500; opacity: .85; }}
.cell.win {{ background: var(--heat-win); color: var(--heat-win-text); }}
.cell.loss {{ background: var(--heat-loss); color: var(--heat-loss-text); }}
.cell.draw {{ background: var(--heat-draw); color: var(--heat-draw-text); }}
.cell.self {{ background: var(--surface-2); color: var(--muted); cursor: default; }}
.cell:hover:not(.self) {{ filter: brightness(1.07); }}
.legend {{ display: flex; flex-wrap: wrap; gap: 8px 16px; margin: 8px 0 0; padding: 0; list-style: none; }}
.legend li {{ display: inline-flex; align-items: center; gap: 6px; font-size: 13px; color: var(--text-secondary); }}
.swatch {{ width: 16px; height: 3px; border-radius: 2px; background: var(--sw); display: inline-block; }}
.chart-wrap {{ position: relative; margin-top: 10px; }}
svg.chart {{ width: 100%; height: auto; display: block; overflow: visible; }}
.axis-text {{ fill: var(--muted); font-size: 11px; }}
.grid-line {{ stroke: var(--grid); stroke-width: 1; }}
.axis-line {{ stroke: var(--axis); stroke-width: 1; }}
.series-line {{ fill: none; stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }}
.series-dot {{ stroke: var(--surface-1); stroke-width: 2; }}
.crosshair {{ stroke: var(--axis); stroke-width: 1; stroke-dasharray: 3 3; }}
.tooltip {{
  position: absolute; pointer-events: none; z-index: 3; background: var(--surface-1);
  border: 1px solid var(--border); border-radius: 10px; padding: 9px 11px;
  box-shadow: 0 8px 24px rgba(0,0,0,.14); font-size: 12px; min-width: 170px;
  color: var(--text-primary);
}}
.tooltip .row {{ display: flex; justify-content: space-between; gap: 12px; }}
.tooltip .k {{ display: inline-flex; align-items: center; gap: 6px; }}
.dotkey {{ width: 8px; height: 8px; border-radius: 50%; background: var(--sw); display: inline-block; }}
.detail {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 16px; }}
.detail .box {{ background: var(--surface-2); border-radius: 10px; padding: 12px; }}
.detail .box h3 {{ margin-top: 0; }}
.kv {{ display: grid; grid-template-columns: auto 1fr; gap: 3px 12px; font-size: 13px; }}
.kv dt {{ color: var(--muted); }}
.kv dd {{ margin: 0; overflow-wrap: anywhere; }}
details {{ margin-top: 10px; }}
summary {{ cursor: pointer; color: var(--text-secondary); }}
.table-scroll {{ overflow-x: auto; }}
footer {{ color: var(--muted); font-size: 12px; margin-top: 26px; }}
@media print {{
  body {{ background: #fff; }}
  .panel {{ break-inside: avoid; }}
  button#theme-toggle, .filters {{ display: none; }}
}}
</style>
</head>
<body>
<div class="wrap viz-root">
  <header class="top">
    <div>
      <h1>Top-lane standstill duel report</h1>
      <p class="sub">Deterministic theoretical comparison — not a ranked win rate. Both champions stand still, every cast hits, no items, runes, summoner spells, minions or towers.</p>
      <p class="small muted">
        Patch <strong>{patch}</strong> · data <span class="mono">{data_hash_short}</span> · engine {engine_version} ·
        levels {level_label} · budget {budget_name} · pool {pool}
      </p>
      <p class="small muted" id="coverage-note"></p>
    </div>
    <button id="theme-toggle" type="button" aria-label="Toggle color theme">Theme: auto</button>
  </header>

  <section class="cards" aria-label="Report summary">
    <div class="tile"><div class="label">Roster champions</div><div class="value" id="stat-champions">—</div></div>
    <div class="tile"><div class="label">Levels</div><div class="value" id="stat-levels">—</div></div>
    <div class="tile"><div class="label">Matchups</div><div class="value" id="stat-matchups">—</div></div>
    <div class="tile"><div class="label">Budget</div><div class="value" id="stat-budget">—</div></div>
    <div class="tile"><div class="label">Top champion</div><div class="value" id="stat-top">—</div></div>
  </section>

  <section class="panel" aria-labelledby="overall-title">
    <div class="panel-head">
      <div>
        <h2 id="overall-title">Overall leaderboard</h2>
        <p class="sub small">Win rate counts a draw as half a win; ties break by average remaining health fraction. Search budget and coverage are shown with the result.</p>
      </div>
      <span class="badge" id="coverage-badge">coverage</span>
    </div>
    <div class="table-scroll"><table id="overall-table"></table></div>
  </section>

  <section class="panel" aria-labelledby="level-title">
    <div class="panel-head">
      <div>
        <h2 id="level-title">Level explorer</h2>
        <p class="sub small">Pick a level to view its leaderboard and head-to-head heatmap. The row champion's result is shown; W/L/D is text, not color alone.</p>
      </div>
    </div>
    <div class="filters">
      <label for="level-select">Level</label>
      <select id="level-select"></select>
      <span class="small muted" id="level-note"></span>
    </div>
    <div class="section-grid">
      <div>
        <h3>Leaderboard</h3>
        <div class="table-scroll"><table id="level-table"></table></div>
      </div>
      <div>
        <h3>Matchup heatmap</h3>
        <div class="heatmap-wrap"><div class="heatmap" id="heatmap"></div></div>
      </div>
    </div>
  </section>

  <section class="panel" aria-labelledby="chart-title">
    <div class="panel-head">
      <div>
        <h2 id="chart-title">Win rate by level</h2>
        <p class="sub small">Click a level on the chart to inspect it. Hover for the full champion breakdown; the table view carries the same values.</p>
      </div>
      <span class="badge">standstill theory</span>
    </div>
    <div class="chart-wrap" id="chart-wrap">
      <svg class="chart" id="line-chart" viewBox="0 0 920 380" role="img" aria-labelledby="chart-title chart-desc"></svg>
      <div class="tooltip" id="chart-tooltip" hidden></div>
    </div>
    <ul class="legend" id="chart-legend"></ul>
    <details>
      <summary>Table view (win rate by level)</summary>
      <div class="table-scroll"><table id="chart-table"></table></div>
    </details>
  </section>

  <section class="panel" id="detail-panel" aria-labelledby="detail-title">
    <div class="panel-head">
      <div>
        <h2 id="detail-title">Matchup detail</h2>
        <p class="sub small">Select a heatmap cell to inspect the build, policy and search budget. Batch results do not store event logs; run <span class="mono">topduel duel</span> for a full timeline.</p>
      </div>
    </div>
    <div id="detail-body" class="detail"><p class="muted">No matchup selected yet.</p></div>
  </section>

  <footer>
    <p>Generated {generated_at} · topduel {engine_version} · patch data hash <span class="mono">{data_hash}</span>.</p>
    <p>This report describes one simplified standstill ruleset. It is not a ranked win rate and does not model laning, spacing, wave management, items, runes or jungle pressure.</p>
  </footer>
</div>
<script id="report-data" type="application/json">{data_json}</script>
<script>
(function () {{
  "use strict";
  const DATA = JSON.parse(document.getElementById("report-data").textContent);
  const fmtPct = (v) => `${{(100 * (v || 0)).toFixed(1)}}%`;
  const fmtHp = (v) => Math.round(v || 0).toLocaleString();
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[c]));
  const seriesColor = (slot) => `var(--series-${{slot}})`;

  // ---------------- theme ----------------
  const root = document.documentElement;
  const toggle = document.getElementById("theme-toggle");
  const stored = localStorage.getItem("topduel-theme");
  if (stored === "light" || stored === "dark") root.dataset.theme = stored;
  function themeLabel() {{
    toggle.textContent = "Theme: " + (root.dataset.theme || "auto");
  }}
  themeLabel();
  toggle.addEventListener("click", () => {{
    const current = root.dataset.theme;
    const next = current === "dark" ? "light" : current === "light" ? "auto" : "dark";
    if (next === "auto") {{
      delete root.dataset.theme;
      localStorage.removeItem("topduel-theme");
    }} else {{
      root.dataset.theme = next;
      localStorage.setItem("topduel-theme", next);
    }}
    themeLabel();
  }});

  // ---------------- summary ----------------
  document.getElementById("stat-champions").textContent = DATA.champions.length;
  document.getElementById("stat-levels").textContent = DATA.levels.length
    ? (DATA.levels.length <= 3 ? DATA.levels.join(", ") : `${{DATA.levels[0]}}–${{DATA.levels[DATA.levels.length - 1]}}`)
    : "—";
  document.getElementById("stat-matchups").textContent = DATA.results.length.toLocaleString();
  document.getElementById("stat-budget").textContent = DATA.budget.name || "—";
  document.getElementById("stat-top").textContent = DATA.overall[0] ? DATA.overall[0].display_name : "—";
  const coverageText = Object.entries(DATA.coverage || {{}}).map(([k, v]) => `${{k}}: ${{v}}`).join(" · ");
  document.getElementById("coverage-badge").textContent = coverageText || "coverage unknown";
  const selectedCoverage = {{}};
  for (const row of DATA.overall) selectedCoverage[row.coverage] = (selectedCoverage[row.coverage] || 0) + 1;
  const selectedCoverageText = Object.entries(selectedCoverage).map(([k, v]) => `${{v}} ${{k}}`).join(" · ");
  document.getElementById("coverage-note").textContent =
    `Selected pool coverage: ${{selectedCoverageText || "unknown"}}` +
    (DATA.excluded_champions.length ? ` · ${{DATA.excluded_champions.length}} roster champions excluded as stats_only` : "");

  const rankingTable = (rows, title) => {{
    let html = `<thead><tr><th class="num">Rank</th><th>Champion</th><th>Coverage</th><th class="num">Games</th><th class="num">W–L–D</th><th class="num">Score</th><th class="num">Avg HP</th></tr></thead><tbody>`;
    for (const row of rows) {{
      html += `<tr><td class="num">${{row.rank}}</td><td class="champ">${{esc(row.display_name)}}</td><td><span class="badge">${{esc(row.coverage)}}</span></td><td class="num">${{row.games}}</td><td class="num">${{row.wins}}–${{row.losses}}–${{row.draws}}</td><td class="num">${{fmtPct(row.win_rate)}}</td><td class="num">${{fmtPct(row.avg_hp_fraction)}}</td></tr>`;
    }}
    return html + "</tbody>";
  }};
  document.getElementById("overall-table").innerHTML = rankingTable(DATA.overall, "Overall");

  // ---------------- level explorer ----------------
  const levelSelect = document.getElementById("level-select");
  for (const level of DATA.levels) {{
    const option = document.createElement("option");
    option.value = String(level);
    option.textContent = "Level " + level;
    levelSelect.appendChild(option);
  }}
  if (DATA.levels.length) levelSelect.value = String(DATA.levels[DATA.levels.length - 1]);
  const resultMap = new Map();
  for (const result of DATA.results) {{
    resultMap.set(`${{result.level}}:${{result.a}}:${{result.b}}`, result);
    resultMap.set(`${{result.level}}:${{result.b}}:${{result.a}}`, result);
  }}
  const findResult = (level, a, b) => resultMap.get(`${{level}}:${{a}}:${{b}}`);

  function outcomeFor(result, championId) {{
    if (!result) return null;
    if (result.winner === "draw") return {{ letter: "D", cls: "draw", hp: 0.5, side: null }};
    const side = result.a === championId ? "A" : "B";
    const win = (result.winner === side);
    return {{
      letter: win ? "W" : "L",
      cls: win ? "win" : "loss",
      hp: side === "A" ? result.hp_fraction_a : result.hp_fraction_b,
      side: side,
    }};
  }}

  function renderHeatmap(level) {{
    const allChamps = DATA.overall.slice();
    const champs = allChamps.slice(0, 12);
    const n = champs.length;
    const grid = document.getElementById("heatmap");
    grid.style.gridTemplateColumns = `minmax(84px, 110px) repeat(${{n}}, minmax(42px, 1fr))`;
    let html = `<div></div>`;
    for (const champ of champs) html += `<div class="hm-col" title="${{esc(champ.display_name)}}">${{esc(champ.display_name)}}</div>`;
    for (const row of champs) {{
      html += `<div class="hm-label" title="${{esc(row.display_name)}}">${{esc(row.display_name)}}</div>`;
      for (const col of champs) {{
        if (row.id === col.id) {{
          html += `<div class="cell self" aria-label="mirror">—</div>`;
          continue;
        }}
        const result = findResult(level, row.id, col.id);
        const o = outcomeFor(result, row.id);
        if (!o) {{
          html += `<div class="cell self" aria-label="no data">·</div>`;
          continue;
        }}
        html += `<button type="button" class="cell ${{o.cls}}" data-level="${{level}}" data-a="${{esc(row.id)}}" data-b="${{esc(col.id)}}" title="${{esc(row.display_name)}} vs ${{esc(col.display_name)}} — ${{o.letter}}">${{o.letter}}<span class="sub2">${{fmtPct(o.hp)}}</span></button>`;
      }}
    }}
    grid.innerHTML = html;
    grid.querySelectorAll("button.cell").forEach((button) => {{
      button.addEventListener("click", () => showDetail(Number(button.dataset.level), button.dataset.a, button.dataset.b));
    }});
  }}

  function renderLevel(level) {{
    const rows = DATA.rankings_by_level[String(level)] || [];
    document.getElementById("level-table").innerHTML = rankingTable(rows, "Level " + level);
    const totalChampions = DATA.overall.length;
    const heatmapChampions = Math.min(12, totalChampions);
    document.getElementById("level-note").textContent =
      rows.length
        ? `${{rows.length}} champions, ${{rows[0].games}} games each` + (totalChampions > heatmapChampions ? ` · heatmap shows top ${{heatmapChampions}}` : "")
        : "no results";
    renderHeatmap(level);
  }}
  levelSelect.addEventListener("change", () => renderLevel(Number(levelSelect.value)));

  // ---------------- matchup detail ----------------
  const detailBody = document.getElementById("detail-body");
  function showDetail(level, a, b) {{
    const result = findResult(level, a, b);
    if (!result) {{
      detailBody.innerHTML = `<p class="muted">No stored result for this cell.</p>`;
      return;
    }}
    const aWin = result.winner === "A";
    const bWin = result.winner === "B";
    const winnerName = result.winner === "draw" ? "Draw" : (aWin ? result.a : result.b);
    const build = (obj) => Object.entries(obj || {{}}).map(([k, v]) => `${{k}}${{v}}`).join(" ");
    const order = (obj) => (obj && obj.order ? obj.order.join(" → ") : "—");
    const search = result.search || {{}};
    const symmetry = search.symmetry || {{}};
    detailBody.innerHTML = `
      <div class="box">
        <h3>${{esc(result.a)}} vs ${{esc(result.b)}}</h3>
        <dl class="kv">
          <dt>Level</dt><dd>${{level}}</dd>
          <dt>Winner</dt><dd>${{esc(winnerName)}} (${{esc(result.reason)}})</dd>
          <dt>Duration</dt><dd>${{(result.duration_ms / 1000).toFixed(2)}}s</dd>
          <dt>HP left</dt><dd>${{esc(result.a)}} ${{fmtHp(result.hp_a)}} / ${{fmtHp(result.max_hp_a)}} (${{fmtPct(result.hp_fraction_a)}})<br>${{esc(result.b)}} ${{fmtHp(result.hp_b)}} / ${{fmtHp(result.max_hp_b)}} (${{fmtPct(result.hp_fraction_b)}})</dd>
        </dl>
      </div>
      <div class="box">
        <h3>Builds & policies</h3>
        <dl class="kv">
          <dt>${{esc(result.a)}}</dt><dd class="mono">${{esc(build(result.build_a))}}</dd>
          <dt>Order</dt><dd class="mono">${{esc(order(result.policy_a))}}</dd>
          <dt>${{esc(result.b)}}</dt><dd class="mono">${{esc(build(result.build_b))}}</dd>
          <dt>Order</dt><dd class="mono">${{esc(order(result.policy_b))}}</dd>
        </dl>
      </div>
      <div class="box">
        <h3>Search & coverage</h3>
        <dl class="kv">
          <dt>Budget</dt><dd>${{esc((search.budget || {{}}).name || DATA.budget.name || "—")}}</dd>
          <dt>Simulations</dt><dd>${{search.simulations_run != null ? search.simulations_run : "—"}}</dd>
          <dt>Total (both sides)</dt><dd>${{symmetry.simulations_run_total != null ? symmetry.simulations_run_total : "—"}}</dd>
          <dt>Orientation</dt><dd>${{esc(symmetry.orientation || "forward")}}</dd>
          <dt>Build pairs</dt><dd>${{search.build_pairs_evaluated != null ? search.build_pairs_evaluated : "—"}}</dd>
          <dt>Truncated</dt><dd>${{search.truncated ? "yes" : "no"}}</dd>
          <dt>Coverage</dt><dd>${{esc(result.coverage_a)}} / ${{esc(result.coverage_b)}}</dd>
          <dt>Event log</dt><dd>${{result.log_path ? esc(result.log_path) : "not captured for batch results"}}</dd>
        </dl>
      </div>
      <div class="box" style="grid-column: 1 / -1">
        <h3>Notes</h3>
        <ul>${{(result.notes || []).map((n) => `<li>${{esc(n)}}</li>`).join("") || "<li class='muted'>No extra notes.</li>"}}</ul>
        <p class="small muted">Reproduce with: <span class="mono">topduel duel --patch ${{esc(DATA.patch)}} --a ${{esc(result.a)}} --b ${{esc(result.b)}} --level ${{level}} --budget ${{esc(DATA.budget.name || "normal")}}</span></p>
      </div>`;
    document.getElementById("detail-panel").scrollIntoView({{ behavior: "smooth", block: "nearest" }});
  }}

  // ---------------- line chart ----------------
  const series = DATA.champions.filter((c) => c.series != null && DATA.levels.length);
  const chart = document.getElementById("line-chart");
  const tooltip = document.getElementById("chart-tooltip");
  const legend = document.getElementById("chart-legend");
  legend.innerHTML = series.map((c) => `<li><span class="swatch" style="--sw:${{seriesColor(c.series)}}"></span>${{esc(c.display_name)}}</li>`).join("");
  if (DATA.overall.length > series.length) {{
    const note = document.createElement("li");
    note.className = "muted";
    note.textContent = `Top ${{series.length}} of ${{DATA.overall.length}} champions shown`;
    legend.appendChild(note);
  }}

  function levelRate(level, championId) {{
    const rows = DATA.rankings_by_level[String(level)] || [];
    const row = rows.find((r) => r.id === championId);
    return row ? row.win_rate : null;
  }}

  const M = {{ left: 52, right: 96, top: 22, bottom: 40 }};
  const W = 920, H = 380;
  const plotW = W - M.left - M.right;
  const plotH = H - M.top - M.bottom;
  const xFor = (index) => DATA.levels.length <= 1 ? M.left + plotW / 2 : M.left + (index / (DATA.levels.length - 1)) * plotW;
  const yFor = (value) => M.top + (1 - Math.max(0, Math.min(1, value))) * plotH;

  function svgEl(name, attrs) {{
    const el = document.createElementNS("http://www.w3.org/2000/svg", name);
    for (const [k, v] of Object.entries(attrs || {{}})) el.setAttribute(k, String(v));
    return el;
  }}
  function buildChart() {{
    chart.innerHTML = "";
    const desc = svgEl("desc", {{ id: "chart-desc" }});
    desc.textContent = "Win rate by champion level for selected champions.";
    chart.appendChild(desc);
    // gridlines and y labels at 0,25,50,75,100
    for (const pct of [0, 25, 50, 75, 100]) {{
      const y = yFor(pct / 100);
      chart.appendChild(svgEl("line", {{ x1: M.left, x2: W - M.right, y1: y, y2: y, class: "grid-line" }}));
      const label = svgEl("text", {{ x: M.left - 8, y: y + 4, "text-anchor": "end", class: "axis-text" }});
      label.textContent = `${{pct}}%`;
      chart.appendChild(label);
    }}
    chart.appendChild(svgEl("line", {{ x1: M.left, x2: W - M.right, y1: yFor(0), y2: yFor(0), class: "axis-line" }}));
    // x labels: first, last, and every other level
    DATA.levels.forEach((level, index) => {{
      if (index !== 0 && index !== DATA.levels.length - 1 && index % 3 !== 0) return;
      const text = svgEl("text", {{ x: xFor(index), y: H - 14, "text-anchor": "middle", class: "axis-text" }});
      text.textContent = String(level);
      chart.appendChild(text);
    }});
    const xTitle = svgEl("text", {{ x: M.left + plotW / 2, y: H - 1, "text-anchor": "middle", class: "axis-text" }});
    xTitle.textContent = "Champion level";
    chart.appendChild(xTitle);

    // Build a lookup for hover.
    const rates = new Map();
    for (const c of series) {{
      rates.set(c.id, DATA.levels.map((level) => levelRate(level, c.id)));
    }}

    // lines
    for (const c of series) {{
      const values = rates.get(c.id);
      let d = "";
      let started = false;
      values.forEach((value, index) => {{
        if (value == null) {{ started = false; return; }}
        d += (started ? " L" : " M") + xFor(index).toFixed(2) + " " + yFor(value).toFixed(2);
        started = true;
      }});
      chart.appendChild(svgEl("path", {{ d: d, class: "series-line", style: "stroke:" + seriesColor(c.series) }}));
      // end dot + selective direct label for the top three overall ranks.
      const lastIndex = values.length - 1;
      if (values[lastIndex] != null) {{
        chart.appendChild(svgEl("circle", {{
          cx: xFor(lastIndex), cy: yFor(values[lastIndex]), r: 4,
          class: "series-dot", style: "fill:" + seriesColor(c.series)
        }}));
        if ((c.overall_rank || 99) <= 3) {{
          const label = svgEl("text", {{
            x: xFor(lastIndex) + 9, y: yFor(values[lastIndex]) + 4,
            class: "axis-text", style: "fill: var(--text-secondary); font-weight: 600"
          }});
          label.textContent = c.display_name;
          chart.appendChild(label);
        }}
      }}
    }}

    // hover overlay
    const hover = svgEl("g", {{ class: "hover-layer" }});
    const crosshair = svgEl("line", {{ class: "crosshair", y1: M.top, y2: M.top + plotH, x1: -99, x2: -99 }});
    hover.appendChild(crosshair);
    const dots = series.map((c) => {{
      const dot = svgEl("circle", {{ r: 5, class: "series-dot", visibility: "hidden", style: "fill:" + seriesColor(c.series) }});
      hover.appendChild(dot);
      return [c, dot];
    }});
    chart.appendChild(hover);

    const hit = svgEl("rect", {{ x: M.left, y: M.top, width: plotW, height: plotH, fill: "transparent", tabindex: "0", "aria-label": "Win rate chart; use the table view for exact values" }});
    chart.appendChild(hit);
    function nearestIndex(clientX) {{
      const rect = chart.getBoundingClientRect();
      const x = ((clientX - rect.left) / rect.width) * W;
      if (DATA.levels.length <= 1) return 0;
      const raw = ((x - M.left) / plotW) * (DATA.levels.length - 1);
      return Math.max(0, Math.min(DATA.levels.length - 1, Math.round(raw)));
    }}
    function showAt(index) {{
      const x = xFor(index);
      crosshair.setAttribute("x1", x);
      crosshair.setAttribute("x2", x);
      crosshair.setAttribute("visibility", "visible");
      const entries = [];
      for (const [c, dot] of dots) {{
        const value = rates.get(c.id)[index];
        if (value == null) {{ dot.setAttribute("visibility", "hidden"); continue; }}
        dot.setAttribute("cx", x);
        dot.setAttribute("cy", yFor(value));
        dot.setAttribute("visibility", "visible");
        entries.push({{ c, value }});
      }}
      entries.sort((a, b) => b.value - a.value);
      const level = DATA.levels[index];
      tooltip.innerHTML = `<strong>Level ${{level}}</strong>` + entries.map((e) =>
        `<div class="row"><span class="k"><span class="dotkey" style="--sw:${{seriesColor(e.c.series)}}"></span>${{esc(e.c.display_name)}}</span><span>${{fmtPct(e.value)}}</span></div>`
      ).join("");
      tooltip.hidden = false;
      const wrapRect = document.getElementById("chart-wrap").getBoundingClientRect();
      const xPx = (x / W) * wrapRect.width;
      const left = Math.min(wrapRect.width - 190, Math.max(0, xPx + 12));
      tooltip.style.left = left + "px";
      tooltip.style.top = "8px";
    }}
    hit.addEventListener("pointermove", (event) => showAt(nearestIndex(event.clientX)));
    hit.addEventListener("pointerleave", () => {{
      tooltip.hidden = true;
      crosshair.setAttribute("visibility", "hidden");
      for (const [, dot] of dots) dot.setAttribute("visibility", "hidden");
    }});
    hit.addEventListener("focus", () => showAt(DATA.levels.length - 1));
    hit.addEventListener("blur", () => {{ tooltip.hidden = true; crosshair.setAttribute("visibility", "hidden"); for (const [, dot] of dots) dot.setAttribute("visibility", "hidden"); }});
    hit.addEventListener("click", (event) => {{
      const level = DATA.levels[nearestIndex(event.clientX)];
      levelSelect.value = String(level);
      renderLevel(level);
    }});
  }}

  // table view for the chart
  const chartTable = document.getElementById("chart-table");
  let thtml = `<thead><tr><th>Champion</th>${{DATA.levels.map((l) => `<th class="num">L${{l}}</th>`).join("")}}</tr></thead><tbody>`;
  for (const c of series) {{
    thtml += `<tr><td class="champ">${{esc(c.display_name)}}</td>` + DATA.levels.map((level) => {{
      const value = levelRate(level, c.id);
      return `<td class="num">${{value == null ? "—" : fmtPct(value)}}</td>`;
    }}).join("") + "</tr>";
  }}
  chartTable.innerHTML = thtml + "</tbody>";

  if (DATA.levels.length) {{
    buildChart();
    renderLevel(DATA.levels[DATA.levels.length - 1]);
  }}
}})();
</script>
</body>
</html>
""".format(
        title=html.escape(page_title),
        patch=html.escape(str(payload.get("patch", ""))),
        data_hash=html.escape(str(payload.get("data_hash", ""))),
        data_hash_short=html.escape(str(payload.get("data_hash", ""))[:16]),
        engine_version=html.escape(str(payload.get("engine_version", ""))),
        level_label=html.escape(str(level_label)),
        budget_name=html.escape(str(budget.get("name", ""))),
        pool=html.escape(str(payload.get("pool", ""))),
        series_light=_series_css(),
        series_dark=_series_css_dark(),
        data_json=data_json,
        generated_at=html.escape(payload["generated_at"]),
    )
