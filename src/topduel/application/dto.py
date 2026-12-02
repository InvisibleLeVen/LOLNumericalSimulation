"""Application request/result DTO helpers."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional

from .. import ENGINE_VERSION
from ..domain.models import ChampionDefinition, DuelRequest, SimulationRules

DEFAULT_EXCLUDED = (
    "items",
    "runes",
    "summoner_spells",
    "minions",
    "turrets",
    "movement_and_positioning",
    "random_crit_and_dodge_rolls",
)


def champion_view(definition: ChampionDefinition) -> Dict[str, Any]:
    mechanics = definition.mechanics or {}
    return {
        "id": definition.champion_id,
        "display_name": definition.display_name,
        "coverage": definition.coverage,
        "handler": definition.handler,
        "notes": list(mechanics.get("notes", ())),
    }


def request_key(request: DuelRequest, data_hash: str) -> str:
    payload = {
        "patch": request.patch,
        "data_hash": data_hash,
        "engine_version": ENGINE_VERSION,
        "rules": request.rules.as_dict(),
        "budget": request.budget.as_dict(),
        "champion_a": request.champion_a,
        "champion_b": request.champion_b,
        "level": request.rules.level,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def result_key(
    request: DuelRequest,
    data_hash: str,
    build_a: Mapping[str, int],
    build_b: Mapping[str, int],
    policy_a: Mapping[str, Any],
    policy_b: Mapping[str, Any],
) -> str:
    payload = {
        "request": request_key(request, data_hash),
        "engine_version": ENGINE_VERSION,
        "build_a": dict(build_a),
        "build_b": dict(build_b),
        "policy_a": policy_a,
        "policy_b": policy_b,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def base_notes(definition: ChampionDefinition, level: int) -> list:
    notes = []
    if definition.coverage != "complete":
        notes.append(
            "%s coverage is %s; see champion notes and search truncation flags."
            % (definition.champion_id, definition.coverage)
        )
    if level >= 19:
        notes.append(
            "Level %d is extrapolated from the level-18 growth curve; patch role-quest bonuses are not yet in the snapshot."
            % level
        )
    return notes
