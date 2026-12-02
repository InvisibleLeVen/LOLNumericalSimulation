"""Data Dragon importer.

Downloads (optionally) a pinned Data Dragon championFull.json snapshot, merges
the hand-curated pilot mechanics overlay and writes a runnable patch snapshot.

Run as::

    python -m topduel.adapters.importers.datadragon \
        --patch 15.24.1 \
        --raw data/raw/15.24.1/championFull.json \
        --roster data/roster/top_roster_source.json \
        --curated data/curated/15.24.1/pilot_champions.json \
        --out data/patches/15.24.1

No network access happens at simulation time; the raw file is archived and
hashed in the manifest.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from ... import ENGINE_VERSION
from ...domain.models import BASIC_SKILL_UNLOCK_LEVELS, SCHEMA_VERSION, ULTIMATE_SKILL_UNLOCK_LEVELS

DDRAGON_URL = "https://ddragon.leagueoflegends.com/cdn/{patch}/data/en_US/championFull.json"

RESOURCE_TYPE_MAP = {
    "mana": "mana",
    "energy": "energy",
    "fury": "fury",
    "rage": "fury",
    "ferocity": "fury",
    "none": "none",
    "": "none",
    "flow": "none",
    "shield": "none",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def download_raw(patch: str, destination: Path) -> None:
    url = DDRAGON_URL.format(patch=patch)
    destination.parent.mkdir(parents=True, exist_ok=True)
    print("downloading %s -> %s" % (url, destination))
    with urllib.request.urlopen(url, timeout=60) as response:  # nosec - explicit user import command
        data = response.read()
    destination.write_bytes(data)


def _stat(base: float, growth: float) -> Dict[str, Any]:
    return {"base": base, "growth": growth, "growth_formula": "lol_nonlinear_v1"}


def _pad(values: Iterable[Any], length: int, filler: Any) -> List[Any]:
    out = list(values)
    if not out:
        out = [filler] * length
    while len(out) < length:
        out.append(out[-1])
    return out[:length]


def _cooldown_ms(values: Iterable[Any], max_rank: int) -> List[int]:
    padded = _pad([float(v) * 1000.0 for v in values], max_rank, 1000.0)
    return [int(round(max(1.0, v))) for v in padded]


def _cost(values: Iterable[Any], max_rank: int) -> List[float]:
    padded = _pad([float(v) for v in values], max_rank, 0.0)
    return [float(v) for v in padded]


def _unlock_levels(key: str, max_rank: int) -> List[int]:
    if key == "R":
        base = list(ULTIMATE_SKILL_UNLOCK_LEVELS)
        while len(base) < max_rank:
            base.append(base[-1])
        return base[:max_rank]
    base = list(BASIC_SKILL_UNLOCK_LEVELS)
    while len(base) < max_rank:
        base.append(base[-1] + 2)
    return base[:max_rank]


def _ability_from_spell(
    key: str,
    spell: Mapping[str, Any],
    overlay: Mapping[str, Any],
) -> Dict[str, Any]:
    max_rank = int(overlay.get("max_rank", spell.get("maxrank", 5)) or 5)
    if "cooldown_ms" in overlay:
        cooldown = [int(round(max(1.0, float(v)))) for v in _pad(overlay.get("cooldown_ms", ()), max_rank, 1000.0)]
    else:
        cooldown = _cooldown_ms(spell.get("cooldown", ()), max_rank)
    cost_source = overlay.get("cost", spell.get("cost", ()))
    effects = list(overlay.get("effects", ()))
    active = bool(overlay.get("active", bool(effects)))
    default_cast = 350 if key == "R" else 250
    return {
        "key": key,
        "ability_id": spell.get("id", "unknown"),
        "name": overlay.get("name", spell.get("name", key)),
        "description": overlay.get("description", spell.get("description", "")),
        "max_rank": max_rank,
        "unlock_levels": _unlock_levels(key, max_rank),
        "cast_time_ms": int(overlay.get("cast_time_ms", 0 if not active else default_cast)),
        "cooldown_ms": cooldown,
        "cost": _cost(cost_source, max_rank),
        "effects": effects,
        "ai": dict(overlay.get("ai", {})),
        "tags": list(overlay.get("tags", ())),
        "active": active,
        "per_target_cooldown_ms": int(overlay.get("per_target_cooldown_ms", 0)),
        "requires_target_status": overlay.get("requires_target_status"),
        "requires_target_stacks": int(overlay.get("requires_target_stacks", 0)),
        "consumes_target_stacks": bool(overlay.get("consumes_target_stacks", False)),
        "max_charges": int(overlay.get("max_charges", 1)),
        "charge_recharge_ms": int(overlay.get("charge_recharge_ms", 0)),
    }


def normalize_champion(
    patch: str,
    champion_id: str,
    ddragon_champion: Mapping[str, Any],
    overlay: Optional[Mapping[str, Any]],
    raw_source: str,
) -> Dict[str, Any]:
    stats = ddragon_champion["stats"]
    partype = str(ddragon_champion.get("partype") or "").strip().lower()
    resource_type = RESOURCE_TYPE_MAP.get(partype, "none")
    spells = list(ddragon_champion.get("spells", ()))
    overlay = overlay or {}
    overlay_abilities = overlay.get("abilities", {})
    abilities: Dict[str, Any] = {}
    for index, key in enumerate(("Q", "W", "E", "R")):
        if index >= len(spells):
            continue
        ability_overlay = overlay_abilities.get(key, {})
        abilities[key] = _ability_from_spell(key, spells[index], ability_overlay)

    passive_overlay = overlay.get("passive", {})
    passive = {
        "name": passive_overlay.get("name", ddragon_champion.get("passive", {}).get("name", "")),
        "description": passive_overlay.get(
            "description", ddragon_champion.get("passive", {}).get("description", "")
        ),
        "effects": list(passive_overlay.get("effects", ())),
    }
    coverage = str(overlay.get("coverage", "stats_only"))
    attack_range = int(stats.get("attackrange", 0))
    combat_range_type = str(
        overlay.get("combat_range_type")
        or ("ranged" if attack_range > 300 else "melee")
    )
    if combat_range_type not in ("melee", "ranged"):
        raise ValueError("invalid combat_range_type %r for %s" % (combat_range_type, champion_id))
    mechanics = {
        "handler": overlay.get("handler"),
        "coverage": coverage,
        "level1_complete": bool(overlay.get("level1_complete", False)),
        "combat_range_type": combat_range_type,
        "gap_closer_abilities": list(overlay.get("gap_closer_abilities", ())),
        "notes": list(overlay.get("notes", ())),
        "unmodelled": list(overlay.get("unmodelled", ())),
    }

    provenance = [
        {
            "field": "display, stats, resource, attack, cooldown, cost, ranks",
            "source": raw_source,
            "verified": True,
            "notes": "Imported from pinned Data Dragon championFull.json and cross-checked against the file version.",
        },
        {
            "field": "ability effects, passives, mechanic coverage",
            "source": "League of Legends Wiki / in-client tooltips, patch %s" % patch,
            "verified": False,
            "notes": "Pilot hand-curated approximation; see mechanics.notes. Effects are unverified data, not executable code.",
        },
    ]
    return {
        "patch": patch,
        "champion_id": champion_id,
        "display_name": ddragon_champion.get("name", champion_id),
        "title": ddragon_champion.get("title", ""),
        "schema_version": SCHEMA_VERSION,
        "stats": {
            "health": _stat(stats.get("hp", 0), stats.get("hpperlevel", 0)),
            "mana": _stat(stats.get("mp", 0), stats.get("mpperlevel", 0)),
            "armor": _stat(stats.get("armor", 0), stats.get("armorperlevel", 0)),
            "magic_resist": _stat(stats.get("spellblock", 0), stats.get("spellblockperlevel", 0)),
            "attack_damage": _stat(stats.get("attackdamage", 0), stats.get("attackdamageperlevel", 0)),
        },
        "resource": {
            "type": resource_type,
            "hp_regen_5s": _stat(stats.get("hpregen", 0), stats.get("hpregenperlevel", 0)),
            "resource_regen_5s": _stat(stats.get("mpregen", 0), stats.get("mpregenperlevel", 0)),
        },
        "attack": {
            "range": attack_range,
            "base_attack_speed": float(stats.get("attackspeed", 0.625)),
            "attack_speed_growth_pct": float(stats.get("attackspeedperlevel", 0.0)),
            "attack_speed_ratio": float(stats.get("attackspeed", 0.625)),
        },
        "passive": passive,
        "abilities": abilities,
        "mechanics": mechanics,
        "provenance": provenance,
    }


def _load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _dump_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False, sort_keys=False)
        handle.write("\n")


def _roster_entries(
    roster_source: Mapping[str, Any],
    ddragon: Mapping[str, Any],
    curated: Mapping[str, Mapping[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[str]]:
    curated_ids = set(curated)
    entries: List[Dict[str, Any]] = []
    missing: List[str] = []
    seen = set()
    for tier in ("regular", "occasional"):
        for champion_id in roster_source.get("tiers", {}).get(tier, ()):
            if champion_id in seen:
                continue
            seen.add(champion_id)
            champion = ddragon.get(champion_id)
            if champion is None:
                missing.append(champion_id)
                continue
            implemented = champion_id in curated
            overlay = curated.get(champion_id, {})
            entries.append(
                {
                    "id": champion_id,
                    "display_name": champion.get("name", champion_id),
                    "tier": tier,
                    "coverage": str(overlay.get("coverage", "stats_only")) if implemented else "stats_only",
                    "implemented": implemented,
                    "level1_complete": bool(overlay.get("level1_complete", False)),
                    "image": "%s.png" % champion_id,
                }
            )
    return entries, missing


def build_patch(
    patch: str,
    raw_path: Path,
    roster_path: Path,
    curated_paths: Optional[Sequence[Path]],
    out_dir: Path,
) -> Dict[str, Any]:
    raw = _load_json(raw_path)
    data_version = str(raw.get("version", ""))
    if data_version and data_version != patch:
        raise ValueError("raw Data Dragon version %r does not match patch %r" % (data_version, patch))
    ddragon = raw.get("data", {})
    if not ddragon:
        raise ValueError("championFull.json has no data map")

    zero_ad = [cid for cid, champ in ddragon.items() if float(champ.get("stats", {}).get("attackdamageperlevel", 0)) == 0]
    if len(zero_ad) > len(ddragon) * 0.9:
        raise ValueError(
            "Data Dragon %s reports zero attack-damage growth for %d/%d champions; "
            "pin a complete patch instead (15.24.1 is the pilot snapshot)." % (patch, len(zero_ad), len(ddragon))
        )

    roster_source = _load_json(roster_path)
    if str(roster_source.get("patch")) != patch:
        raise ValueError("roster source patch does not match %r" % patch)
    curated_paths = list(curated_paths or ())
    curated_champions: Dict[str, Any] = {}
    curated_notes: List[str] = []
    for curated_path in curated_paths:
        curated = _load_json(curated_path)
        if curated_champions and str(curated.get("patch")) != patch:
            raise ValueError("curated overlay patch does not match %r" % patch)
        if str(curated.get("patch")) != patch:
            raise ValueError("curated overlay patch does not match %r" % patch)
        for champion_id, overlay in curated.get("champions", {}).items():
            existing = curated_champions.get(champion_id)
            if existing is None:
                curated_champions[champion_id] = dict(overlay)
            else:
                merged = dict(existing)
                merged.update({k: v for k, v in overlay.items() if k != "abilities"})
                abilities = dict(existing.get("abilities", {}))
                abilities.update(overlay.get("abilities", {}))
                merged["abilities"] = abilities
                curated_champions[champion_id] = merged
        curated_notes.extend(str(x) for x in curated.get("notes", ()))

    for champion_id in curated_champions:
        if champion_id not in ddragon:
            raise ValueError("curated champion %r not present in Data Dragon %s" % (champion_id, patch))
        if champion_id not in set(roster_source.get("tiers", {}).get("regular", ())) | set(
            roster_source.get("tiers", {}).get("occasional", ())
        ):
            raise ValueError("curated champion %r is absent from the roster" % champion_id)

    entries, missing = _roster_entries(roster_source, ddragon, curated_champions)
    if not entries:
        raise ValueError("roster is empty after intersection with Data Dragon")

    out_dir.mkdir(parents=True, exist_ok=True)
    champions_dir = out_dir / "champions"
    if champions_dir.exists():
        shutil.rmtree(champions_dir)
    champions_dir.mkdir(parents=True)

    raw_source = "Data Dragon %s championFull.json" % patch
    champion_files: List[Tuple[str, bytes]] = []
    coverage_counts: Dict[str, int] = {}
    for entry in entries:
        champion_id = entry["id"]
        overlay = curated_champions.get(champion_id)
        normalized = normalize_champion(patch, champion_id, ddragon[champion_id], overlay, raw_source)
        payload = json.dumps(normalized, indent=2, ensure_ascii=False).encode("utf-8") + b"\n"
        path = champions_dir / ("%s.json" % champion_id)
        path.write_bytes(payload)
        champion_files.append((str(path.relative_to(out_dir)), payload))
        coverage = normalized["mechanics"]["coverage"]
        coverage_counts[coverage] = coverage_counts.get(coverage, 0) + 1

    roster_doc = {
        "patch": patch,
        "schema_version": SCHEMA_VERSION,
        "source": str(roster_path),
        "tiers": {
            "regular": [e for e in entries if e["tier"] == "regular"],
            "occasional": [e for e in entries if e["tier"] == "occasional"],
        },
        "counts": {
            "regular": sum(1 for e in entries if e["tier"] == "regular"),
            "occasional": sum(1 for e in entries if e["tier"] == "occasional"),
            "implemented": sum(1 for e in entries if e["implemented"]),
            "level1_complete": sum(1 for e in entries if e["level1_complete"]),
            "coverage": coverage_counts,
        },
        "warnings": ["missing from Data Dragon: %s" % cid for cid in missing],
        "notes": [
            "stats_only champions have base stats and ability metadata but no combat effects; they are excluded from official rankings.",
            "Coverage is per champion and must be displayed with every result.",
        ],
    }
    roster_bytes = (json.dumps(roster_doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    (out_dir / "top_roster.json").write_bytes(roster_bytes)

    data_hasher = hashlib.sha256()
    for name, payload in sorted(champion_files):
        data_hasher.update(name.encode("utf-8"))
        data_hasher.update(payload)
    data_hasher.update(b"top_roster.json")
    data_hasher.update(roster_bytes)
    data_hash = data_hasher.hexdigest()

    manifest = {
        "patch": patch,
        "client_patch": patch,
        "schema_version": SCHEMA_VERSION,
        "engine_version": ENGINE_VERSION,
        "generated_at": _utc_now(),
        "data_hash": data_hash,
        "sources": [
            {
                "kind": "raw_game_data",
                "name": "Riot Data Dragon championFull",
                "version": patch,
                "url": DDRAGON_URL.format(patch=patch),
            },
            {
                "kind": "roster",
                "path": str(roster_path),
                "sha256": sha256_file(roster_path),
            },
            {
                "kind": "curated_mechanics",
                "paths": [str(path) for path in curated_paths],
                "sha256": {str(path): sha256_file(path) for path in curated_paths},
            },
        ],
        "raw_files": [
            {
                "path": str(raw_path),
                "sha256": sha256_file(raw_path),
                "bytes": raw_path.stat().st_size,
                "archived_at": datetime.fromtimestamp(
                    raw_path.stat().st_mtime, timezone.utc
                ).replace(microsecond=0).isoformat(),
            }
        ],
        "counts": {
            "roster_champions": len(entries),
            "champion_files": len(champion_files),
            "coverage": coverage_counts,
        },
        "validation": {
            "status": "pilot",
            "verified_fields": ["display metadata", "base stats", "growth", "cooldowns", "costs", "ranks"],
            "unverified_fields": ["ability effects", "passive effects", "mechanic coverage notes"],
        },
        "notes": [
            "Pinned snapshot; simulation never reads live endpoints.",
            "Data Dragon 16.x currently reports zero attack-damage growth for all champions, so the pilot snapshot is pinned to 15.24.1.",
            "Client patch 26.1 is not available in the public Data Dragon feed yet; add it later through this importer.",
            "Effects are data-driven and hand-reviewed for seven pilot champions; other roster champions are stats_only.",
        ],
    }
    _dump_json(out_dir / "manifest.json", manifest)
    return manifest


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Import a pinned Data Dragon snapshot into a runnable patch directory.")
    parser.add_argument("--patch", required=True, help="Data Dragon / client patch, e.g. 15.24.1")
    parser.add_argument("--raw", required=True, help="path to championFull.json")
    parser.add_argument("--roster", required=True, help="roster source JSON")
    parser.add_argument("--curated", action="append", default=None, help="curated mechanics overlay JSON (can be repeated)")
    parser.add_argument("--out", required=True, help="output patch directory, e.g. data/patches/15.24.1")
    parser.add_argument("--download", action="store_true", help="download the raw file if it is missing")
    args = parser.parse_args(argv)

    raw_path = Path(args.raw)
    if args.download and not raw_path.exists():
        download_raw(args.patch, raw_path)
    if not raw_path.exists():
        parser.error("raw file not found: %s (use --download)" % raw_path)

    manifest = build_patch(
        patch=args.patch,
        raw_path=raw_path,
        roster_path=Path(args.roster),
        curated_paths=[Path(path) for path in (args.curated or [])],
        out_dir=Path(args.out),
    )
    print(
        "imported patch %s: %d roster champions, coverage=%s, data_hash=%s"
        % (
            manifest["patch"],
            manifest["counts"]["roster_champions"],
            manifest["counts"]["coverage"],
            manifest["data_hash"][:16],
        )
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
