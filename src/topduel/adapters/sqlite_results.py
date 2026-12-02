"""SQLite result store and JSONL export helpers."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS duel_results (
    cache_key TEXT PRIMARY KEY,
    request_key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    patch TEXT NOT NULL,
    data_hash TEXT NOT NULL,
    engine_version TEXT NOT NULL,
    level INTEGER NOT NULL,
    champion_a TEXT NOT NULL,
    champion_b TEXT NOT NULL,
    winner TEXT NOT NULL,
    winner_champion TEXT,
    duration_ms INTEGER NOT NULL,
    hp_a REAL NOT NULL,
    hp_b REAL NOT NULL,
    build_a TEXT NOT NULL,
    build_b TEXT NOT NULL,
    coverage_a TEXT NOT NULL,
    coverage_b TEXT NOT NULL,
    log_path TEXT,
    result_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_duel_request ON duel_results(request_key);
CREATE INDEX IF NOT EXISTS idx_duel_patch_level ON duel_results(patch, level);
CREATE INDEX IF NOT EXISTS idx_duel_champions ON duel_results(champion_a, champion_b);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class SqliteResultStore:
    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path is not None else Path("results/results.sqlite")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(str(self.path))
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript(SCHEMA)
        self.connection.commit()

    def close(self) -> None:
        self.connection.close()

    def find_by_request(self, request_key: str) -> Optional[Dict[str, Any]]:
        row = self.connection.execute(
            "SELECT result_json FROM duel_results WHERE request_key = ? ORDER BY created_at DESC LIMIT 1",
            (request_key,),
        ).fetchone()
        if row is None:
            return None
        return json.loads(row["result_json"])

    def save(self, result: Dict[str, Any]) -> None:
        outcome = result["outcome"]
        self.connection.execute(
            """
            INSERT OR REPLACE INTO duel_results (
                cache_key, request_key, created_at, patch, data_hash, engine_version,
                level, champion_a, champion_b, winner, winner_champion, duration_ms,
                hp_a, hp_b, build_a, build_b, coverage_a, coverage_b, log_path, result_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                result["cache_key"],
                result["request_key"],
                result.get("created_at") or utc_now(),
                result["patch"],
                result["data_hash"],
                result["engine_version"],
                int(result["level"]),
                result["champion_a"]["id"],
                result["champion_b"]["id"],
                outcome["winner"],
                result.get("winner_champion"),
                int(outcome["duration_ms"]),
                float(outcome["hp_a"]),
                float(outcome["hp_b"]),
                json.dumps(result["build_a"], sort_keys=True),
                json.dumps(result["build_b"], sort_keys=True),
                result["champion_a"].get("coverage", ""),
                result["champion_b"].get("coverage", ""),
                result.get("log_path"),
                json.dumps(result, sort_keys=True),
            ),
        )
        self.connection.commit()

    def count(self) -> int:
        row = self.connection.execute("SELECT COUNT(*) AS n FROM duel_results").fetchone()
        return int(row["n"])

    def fetch(self, patch: Optional[str] = None, level: Optional[int] = None) -> List[Dict[str, Any]]:
        query = "SELECT result_json FROM duel_results WHERE 1=1"
        params: List[Any] = []
        if patch is not None:
            query += " AND patch = ?"
            params.append(patch)
        if level is not None:
            query += " AND level = ?"
            params.append(int(level))
        query += " ORDER BY level, champion_a, champion_b"
        rows = self.connection.execute(query, params).fetchall()
        return [json.loads(row["result_json"]) for row in rows]


def write_jsonl(path: Path, records: Iterable[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, sort_keys=True, ensure_ascii=False))
            handle.write("\n")


def write_event_log(path: Path, meta: Dict[str, Any], events: Iterable[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        handle.write(json.dumps({"type": "meta", **meta}, ensure_ascii=False, sort_keys=True))
        handle.write("\n")
        for event in events:
            handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True))
            handle.write("\n")
