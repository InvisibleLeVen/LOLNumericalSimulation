"""Validation for patch snapshots and champion data.

Fast, dependency-free checks that catch the failure modes the project cares
about: missing fields, wrong curve lengths, unknown effect types, absent
provenance and silently incomplete champions.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from ..adapters.json_data import PatchRepository
from ..champions.handlers import get_handler
from ..domain.models import COVERAGE_LEVELS, GROWTH_FORMULA, STAT_KEYS
from ..engine.damage import mitigation_multiplier
from ..engine.effect_handlers import SUPPORTED_EFFECTS

DAMAGE_TYPES = ("physical", "magic", "true")
RESOURCE_TYPES = ("mana", "energy", "fury", "health", "none")
TRIGGERS = ("on_hit", "on_battle_start", "on_ability_hit", "interval")


@dataclass
class ValidationIssue:
    severity: str  # error | warning | info
    code: str
    message: str
    champion: Optional[str] = None
    field: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
            "champion": self.champion,
            "field": self.field,
        }


@dataclass
class ValidationReport:
    patch: str
    errors: List[ValidationIssue] = field(default_factory=list)
    warnings: List[ValidationIssue] = field(default_factory=list)
    info: List[ValidationIssue] = field(default_factory=list)

    def error(self, code: str, message: str, champion: Optional[str] = None, field: Optional[str] = None) -> None:
        self.errors.append(ValidationIssue("error", code, message, champion, field))

    def warning(self, code: str, message: str, champion: Optional[str] = None, field: Optional[str] = None) -> None:
        self.warnings.append(ValidationIssue("warning", code, message, champion, field))

    def note(self, code: str, message: str, champion: Optional[str] = None, field: Optional[str] = None) -> None:
        self.info.append(ValidationIssue("info", code, message, champion, field))

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> Dict[str, Any]:
        return {
            "patch": self.patch,
            "ok": self.ok,
            "counts": {
                "errors": len(self.errors),
                "warnings": len(self.warnings),
                "info": len(self.info),
            },
            "errors": [issue.as_dict() for issue in self.errors],
            "warnings": [issue.as_dict() for issue in self.warnings],
            "info": [issue.as_dict() for issue in self.info],
        }


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_value_list(report: ValidationReport, values: Any, length: int, champion: str, field: str, allow_scalar: bool = True) -> None:
    if allow_scalar and _is_number(values):
        return
    if not isinstance(values, (list, tuple)):
        report.error("invalid_curve", "expected scalar or list", champion, field)
        return
    if len(values) < length:
        report.error(
            "short_curve",
            "curve length %d is shorter than max rank %d" % (len(values), length),
            champion,
            field,
        )
    for index, value in enumerate(values):
        if not _is_number(value):
            report.error("non_numeric_curve", "non-numeric curve value at index %d" % index, champion, field)


def _check_effect(report: ValidationReport, effect: Mapping[str, Any], champion: str, field: str, depth: int = 0) -> None:
    if depth > 4:
        report.error("effect_depth", "nested effects exceed depth limit", champion, field)
        return
    etype = effect.get("type")
    if etype not in SUPPORTED_EFFECTS:
        report.error("unknown_effect", "unsupported effect type %r" % (etype,), champion, field)
        return
    if etype in ("damage", "periodic_damage"):
        dtype = effect.get("damage_type", "physical")
        if dtype not in DAMAGE_TYPES:
            report.error("unknown_damage_type", "unknown damage type %r" % (dtype,), champion, field)
    if etype == "status" and not effect.get("status"):
        report.error("missing_status", "status effect has no status id", champion, field)
    if etype == "delayed":
        for index, nested in enumerate(effect.get("effects", ())):
            if not isinstance(nested, Mapping):
                report.error("bad_delayed_effect", "delayed effect %d is not an object" % index, champion, field)
                continue
            _check_effect(report, nested, champion, "%s.effects[%d]" % (field, index), depth + 1)
    dot = effect.get("dot")
    if dot is not None:
        if not isinstance(dot, Mapping):
            report.error("bad_dot", "dot payload must be an object", champion, field)
        else:
            dtype = dot.get("damage_type", "physical")
            if dtype not in DAMAGE_TYPES:
                report.error("unknown_dot_damage_type", "unknown dot damage type %r" % (dtype,), champion, field)
            interval = dot.get("tick_interval_ms", 1000)
            if not _is_number(interval) or float(interval) <= 0:
                report.error("bad_dot_interval", "dot tick_interval_ms must be positive", champion, field)
            if not (_is_number(dot.get("amount")) or isinstance(dot.get("amount"), (list, tuple))):
                report.error("bad_dot_amount", "dot amount must be scalar or rank list", champion, field)


def _validate_champion(report: ValidationReport, definition: Any, raw: Mapping[str, Any]) -> None:
    cid = definition.champion_id
    if definition.schema_version != 1:
        report.error("schema_version", "unsupported schema_version %r" % (definition.schema_version,), cid)
    if not definition.provenance:
        report.error("missing_provenance", "champion has no provenance records", cid)
    else:
        for index, record in enumerate(definition.provenance):
            if not record.get("source"):
                report.error("bad_provenance", "provenance %d has no source" % index, cid)
    for key in STAT_KEYS:
        if key not in definition.stats:
            report.error("missing_stat", "missing stat %r" % key, cid, "stats.%s" % key)
            continue
        growth = definition.stats[key]
        if growth.base < 0 or growth.growth < 0:
            report.error("negative_stat", "negative base/growth for %r" % key, cid, "stats.%s" % key)
        if growth.formula != GROWTH_FORMULA:
            report.error("unknown_growth_formula", "unknown growth formula %r" % growth.formula, cid, "stats.%s" % key)
    if definition.stats.get("health") and definition.stats["health"].base <= 0:
        report.error("zero_health", "base health must be positive", cid, "stats.health")
    if definition.resource_type not in RESOURCE_TYPES:
        report.error("unknown_resource", "unknown resource type %r" % (definition.resource_type,), cid)
    if definition.base_attack_speed <= 0:
        report.error("bad_attack_speed", "base attack speed must be positive", cid, "attack.base_attack_speed")
    if definition.coverage not in COVERAGE_LEVELS:
        report.error("unknown_coverage", "unknown coverage %r" % (definition.coverage,), cid)
    if definition.handler:
        try:
            get_handler(definition.handler)
        except KeyError as exc:
            report.error("missing_handler", str(exc), cid, "mechanics.handler")

    for key in ("Q", "W", "E", "R"):
        if key not in definition.abilities:
            report.warning("missing_ability", "no %s definition" % key, cid, "abilities.%s" % key)
            continue
        ability = definition.abilities[key]
        if ability.max_rank <= 0:
            report.error("bad_max_rank", "max_rank must be positive", cid, "abilities.%s" % key)
        if len(ability.unlock_levels) < ability.max_rank:
            report.error("short_unlocks", "unlock_levels shorter than max_rank", cid, "abilities.%s" % key)
        if len(ability.cooldown_ms) < ability.max_rank:
            report.error("short_cooldowns", "cooldown curve shorter than max_rank", cid, "abilities.%s" % key)
        if len(ability.cost) < ability.max_rank:
            report.error("short_costs", "cost curve shorter than max_rank", cid, "abilities.%s" % key)
        if any(cd <= 0 for cd in ability.cooldown_ms[: ability.max_rank]) and ability.active:
            report.error("zero_cooldown", "active ability has a non-positive cooldown", cid, "abilities.%s" % key)
        if ability.cast_time_ms <= 0 and ability.active:
            report.error("zero_cast_time", "active ability has a non-positive cast time", cid, "abilities.%s" % key)
        if ability.active and not ability.effects:
            report.warning(
                "active_without_effects",
                "active ability has no effects and will be skipped by the AI",
                cid,
                "abilities.%s" % key,
            )
        for index, effect in enumerate(ability.effects):
            if not isinstance(effect, Mapping):
                report.error("bad_effect", "effect %d is not an object" % index, cid, "abilities.%s.effects" % key)
                continue
            _check_effect(report, effect, cid, "abilities.%s.effects[%d]" % (key, index))

    passive = definition.passive or {}
    for index, effect in enumerate(passive.get("effects", ())):
        if not isinstance(effect, Mapping):
            report.error("bad_passive_effect", "passive effect %d is not an object" % index, cid)
            continue
        trigger = effect.get("trigger")
        if trigger not in TRIGGERS:
            report.error("unknown_trigger", "unknown passive trigger %r" % (trigger,), cid, "passive.effects[%d]" % index)
        _check_effect(report, effect, cid, "passive.effects[%d]" % index)
        rank_source = effect.get("rank_source")
        if rank_source and rank_source not in ("Q", "W", "E", "R"):
            report.error("bad_rank_source", "rank_source %r is not an ability key" % (rank_source,), cid)

    if definition.coverage == "stats_only":
        report.warning("stats_only", "no combat effects; excluded from official rankings", cid)
    elif definition.coverage in ("partial", "approximate"):
        report.note("approximate", "coverage is %s; see notes" % definition.coverage, cid)


def _recompute_data_hash(repo: PatchRepository) -> Optional[str]:
    champion_dir = repo.patch_dir / "champions"
    files = sorted(champion_dir.glob("*.json"))
    roster_path = repo.patch_dir / "top_roster.json"
    if not files or not roster_path.exists():
        return None
    hasher = hashlib.sha256()
    for path in files:
        hasher.update(str(path.relative_to(repo.patch_dir)).encode("utf-8"))
        hasher.update(path.read_bytes())
    hasher.update(b"top_roster.json")
    hasher.update(roster_path.read_bytes())
    return hasher.hexdigest()


def validate_patch(repo: PatchRepository, load_champions: bool = True) -> ValidationReport:
    report = ValidationReport(patch=repo.patch)
    manifest = repo.manifest
    for key in ("patch", "data_hash", "engine_version", "sources", "counts", "validation"):
        if key not in manifest:
            report.error("missing_manifest_field", "manifest lacks %r" % key, field="manifest.%s" % key)
    if manifest.get("patch") != repo.patch:
        report.error("manifest_patch", "manifest patch does not match repository", field="manifest.patch")
    if len(str(manifest.get("data_hash", ""))) != 64:
        report.error("bad_data_hash", "data_hash is not a sha256 hex digest", field="manifest.data_hash")

    recomputed = _recompute_data_hash(repo)
    if recomputed is None:
        report.error("missing_files", "champion files or roster file are missing")
    elif recomputed != manifest.get("data_hash"):
        report.error(
            "data_hash_mismatch",
            "recomputed data hash %s does not match manifest %s" % (recomputed[:16], str(manifest.get("data_hash"))[:16]),
            field="manifest.data_hash",
        )
    else:
        report.note("data_hash_ok", "manifest data hash matches the champion files and roster")

    for raw_entry in manifest.get("raw_files", ()):
        raw_path = repo.raw_file_path(str(raw_entry.get("path", "")))
        if not raw_path.exists():
            report.warning("raw_file_missing", "archived raw file is missing: %s" % raw_path)
            continue
        expected = str(raw_entry.get("sha256", ""))
        if expected:
            actual = hashlib.sha256(raw_path.read_bytes()).hexdigest()
            if actual != expected:
                report.error(
                    "raw_hash_mismatch",
                    "raw file hash for %s does not match the manifest" % raw_path,
                    field="manifest.raw_files",
                )
            else:
                report.note("raw_hash_ok", "raw archive hash matches the manifest")

    entries = repo.roster_entries("all")
    if not entries:
        report.error("empty_roster", "top_roster.json has no champions")
    ids = [entry.get("id") for entry in entries]
    if len(ids) != len(set(ids)):
        report.error("duplicate_roster", "duplicate champion ids in roster")
    coverage_counts = repo.coverage_summary()
    report.note("coverage_summary", "coverage counts: %s" % json.dumps(coverage_counts, sort_keys=True))
    for entry in entries:
        cid = entry.get("id")
        path = repo.patch_dir / "champions" / ("%s.json" % cid)
        if not path.exists():
            report.error("missing_champion_file", "no champion JSON for %r" % cid, champion=cid)
            continue
        if entry.get("tier") not in ("regular", "occasional"):
            report.error("bad_tier", "unknown roster tier %r" % (entry.get("tier"),), champion=cid)
        if entry.get("coverage") not in COVERAGE_LEVELS:
            report.error("bad_roster_coverage", "unknown coverage %r" % (entry.get("coverage"),), champion=cid)

    if load_champions:
        for cid in ids:
            if not cid:
                continue
            try:
                definition = repo.get_champion(cid)
                raw_path = repo.patch_dir / "champions" / ("%s.json" % cid)
                with raw_path.open("r", encoding="utf-8") as handle:
                    raw = json.load(handle)
                _validate_champion(report, definition, raw)
            except Exception as exc:  # noqa: BLE001 - validation must report, not crash
                report.error("load_error", "could not load champion: %s" % exc, champion=cid)

    if repo.coverage_summary().get("stats_only"):
        report.note(
            "stats_only_present",
            "%d roster champions are stats_only and will be excluded from official rankings"
            % repo.coverage_summary()["stats_only"],
        )
    return report
