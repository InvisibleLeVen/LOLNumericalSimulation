"""Local, read-only patch snapshot repository."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from ..domain.models import Build, ChampionDefinition, SimulationRules

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def project_root() -> Path:
    return Path(os.environ.get("TOP_DUEL_ROOT", str(PROJECT_ROOT)))


class PatchRepository:
    """Reads audited JSON snapshots; never touches the network."""

    def __init__(self, patch: str, root: Optional[Path] = None) -> None:
        self.root = Path(root) if root is not None else project_root()
        self.patch = str(patch)
        self.patch_dir = self.root / "data" / "patches" / self.patch
        if not self.patch_dir.exists():
            raise FileNotFoundError("patch directory not found: %s" % self.patch_dir)
        self.manifest = self._load_json(self.patch_dir / "manifest.json")
        self._roster = self._load_json(self.patch_dir / "top_roster.json")
        self._champions: Dict[str, ChampionDefinition] = {}

    @staticmethod
    def _load_json(path: Path) -> Any:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    @classmethod
    def latest_patch(cls, root: Optional[Path] = None) -> str:
        base = (Path(root) if root is not None else project_root()) / "data" / "patches"
        patches = sorted(
            (path.name for path in base.iterdir() if path.is_dir() and (path / "manifest.json").exists()),
            reverse=True,
        )
        if not patches:
            raise FileNotFoundError("no patch snapshots under %s" % base)
        return patches[0]

    @property
    def data_hash(self) -> str:
        return str(self.manifest.get("data_hash", ""))

    @property
    def engine_version(self) -> str:
        return str(self.manifest.get("engine_version", ""))

    def champion_ids(self, tier: str = "all") -> List[str]:
        return [entry["id"] for entry in self.roster_entries(tier=tier)]

    def roster_entries(self, tier: str = "all") -> List[Dict[str, Any]]:
        tiers = self._roster.get("tiers", {})
        if tier in ("all", None):
            entries = list(tiers.get("regular", ())) + list(tiers.get("occasional", ()))
        elif tier == "top":
            entries = list(tiers.get("regular", ()))
        elif tier == "pilot":
            entries = [
                e
                for e in tiers.get("regular", ()) + tiers.get("occasional", ())
                if e.get("level1_complete")
            ]
        elif tier in ("regular", "occasional"):
            entries = list(tiers.get(tier, ()))
        else:
            raise ValueError("unknown roster tier %r" % (tier,))
        return [dict(entry) for entry in entries]

    def coverage_summary(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for entry in self.roster_entries("all"):
            key = str(entry.get("coverage", "not_implemented"))
            counts[key] = counts.get(key, 0) + 1
        return counts

    def get_champion(self, champion_id: str) -> ChampionDefinition:
        if champion_id in self._champions:
            return self._champions[champion_id]
        path = self.patch_dir / "champions" / ("%s.json" % champion_id)
        if not path.exists():
            raise KeyError("champion %r is not in patch %s" % (champion_id, self.patch))
        definition = ChampionDefinition.from_dict(self._load_json(path))
        if definition.patch != self.patch:
            raise ValueError(
                "champion %r has patch %r but repository is %r"
                % (champion_id, definition.patch, self.patch)
            )
        self._champions[champion_id] = definition
        return definition

    def get_roster_entry(self, champion_id: str) -> Optional[Dict[str, Any]]:
        for entry in self.roster_entries("all"):
            if entry["id"] == champion_id:
                return entry
        return None

    def rules_for_level(self, level: int, scenario: str = "standstill") -> SimulationRules:
        scenario_path = self.root / "data" / "scenarios" / ("%s.json" % scenario)
        with scenario_path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        rules = dict(data.get("rules", {}))
        rules["level"] = int(level)
        rules["excluded_systems"] = tuple(rules.get("excluded_systems", ()))
        return SimulationRules(**rules)

    def load_scenario(self, scenario: str = "standstill") -> Dict[str, Any]:
        path = self.root / "data" / "scenarios" / ("%s.json" % scenario)
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    def raw_file_path(self, relative: str) -> Path:
        return self.root / relative
