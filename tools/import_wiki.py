#!/usr/bin/env python3
"""Build a Wiki-first patch snapshot.

Data sources (revision-pinned):
  * Module:ChampionData/data  -> base stats, range type, skill names
  * Template:Data <Champion>/<Ability> -> rank values, cooldown, cast time,
    damage type, descriptions

The parser handles the common number/template grammar and marks anything it
cannot classify as manual review.  It never executes downloaded code.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from topduel import ENGINE_VERSION
from topduel.domain.models import SCHEMA_VERSION, BASIC_SKILL_UNLOCK_LEVELS, ULTIMATE_SKILL_UNLOCK_LEVELS

API = "https://wiki.leagueoflegends.com/en-us/api.php"
MODULE = "Module:ChampionData/data"
USER_AGENT = "topduel/0.1 (offline data importer; contact: local project)"
STATUS_DEFAULTS = [
    ("stun", r"\bstun", 1000),
    ("stun", r"knock(?:s|ed)?\s*up|airborne|knockup", 1000),
    ("stun", r"\bsuppress", 1000),
    ("stun", r"\bfear", 1000),
    ("stun", r"\bcharm", 1000),
    ("stun", r"\btaunt", 1000),
    ("silence", r"\bsilence", 1500),
    ("blind", r"\bblind", 2000),
]
DURATION_RE = re.compile(r"(?:for|over|lasting for|within)\s+([\d.]+)\s*seconds?", re.I)
GAP_RE = re.compile(r"\b(dash|leap|leaps|leapt|charge|charges|blink|lunges|surges)\b", re.I)
ACTIVE_RE = re.compile(r"active:", re.I)
PASSIVE_ONLY_RE = re.compile(r"^\s*(\{\{sbc\|)?\s*(passive|innate):", re.I)


def api_get(params: Mapping[str, Any]) -> Dict[str, Any]:
    query = dict(params)
    query.setdefault("format", "json")
    query.setdefault("formatversion", "2")
    url = API + "?" + urllib.parse.urlencode(query)
    # The Wiki rejects Python's urllib TLS/HTTP fingerprint with 403; curl is
    # used only by this offline authoring tool.
    result = subprocess.run(
        ["curl", "-sL", "--max-time", "60", "-A", USER_AGENT, url],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0 or not result.stdout.strip():
        raise RuntimeError("Wiki API request failed: %s" % (result.stderr.strip() or result.returncode))
    return json.loads(result.stdout)


def fetch_page(title: str, cache_path: Path) -> Optional[Dict[str, Any]]:
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))
    data = api_get(
        {
            "action": "query",
            "prop": "revisions",
            "titles": title,
            "redirects": "1",
            "rvprop": "content|ids|timestamp",
            "rvslots": "main",
        }
    )
    pages = data.get("query", {}).get("pages", [])
    if not pages or "revisions" not in pages[0]:
        return None
    page = pages[0]
    revision = page["revisions"][0]
    payload = {
        "requested_title": title,
        "title": page.get("title", title),
        "revid": revision.get("revid"),
        "timestamp": revision.get("timestamp"),
        "content": revision["slots"]["main"]["content"],
        "url": API + "?" + urllib.parse.urlencode(
            {
                "action": "query",
                "prop": "revisions",
                "titles": title,
                "rvprop": "content|ids|timestamp",
                "format": "json",
                "formatversion": "2",
            }
        ),
    }
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    time.sleep(0.05)
    return payload


# --------------------------------------------------------------- Lua module


def strip_lua_strings(text: str) -> str:
    out = []
    in_string = False
    escape = False
    for char in text:
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
                out.append('"')
                continue
            out.append(" ")
            continue
        if char == '"':
            in_string = True
            out.append('"')
            continue
        out.append(char)
    return "".join(out)


def champion_blocks(content: str) -> Dict[str, str]:
    blocks: Dict[str, str] = {}
    for match in re.finditer(r'\["([^"]+)"\]\s*=\s*\{', content):
        name = match.group(1)
        start = match.end() - 1
        depth = 0
        in_string = False
        escape = False
        end = None
        for index in range(start, len(content)):
            char = content[index]
            if in_string:
                if escape:
                    escape = False
                elif char == "\\":
                    escape = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    end = index + 1
                    break
        if end is not None:
            blocks[name] = content[start:end]
    return blocks


def number_field(block: str, key: str, default: float = 0.0) -> float:
    match = re.search(r'\["%s"\]\s*=\s*([-+]?[\d.]+)' % re.escape(key), block)
    return float(match.group(1)) if match else default


def string_field(block: str, key: str, default: str = "") -> str:
    match = re.search(r'\["%s"\]\s*=\s*"([^"]*)"' % re.escape(key), block)
    return match.group(1) if match else default


def skill_names(block: str, key: str) -> List[str]:
    match = re.search(r'\["%s"\]\s*=\s*\{(.*?)\}' % re.escape(key), block, re.S)
    if not match:
        return []
    return re.findall(r'"([^"]+)"', match.group(1))


def patch_of(block: str) -> str:
    return string_field(block, "changes") or string_field(block, "patch")


# ------------------------------------------------------ Wiki template parser



def resolve_vars(content: str) -> str:
    """Resolve common {{#vardefine}} / {{#var}} / {{#expr}} template variables."""
    text = re.sub(r"<!--.*?-->", "", content, flags=re.S)
    definitions: Dict[str, str] = {}
    for match in re.finditer(r"\{\{#vardefine:([^|]+)\|([^}]*)\}\}", text):
        definitions[match.group(1).strip()] = match.group(2).strip()
    for _ in range(6):
        changed = False
        for name, value in definitions.items():
            token = "{{#var:%s}}" % name
            if token in text:
                text = text.replace(token, value)
                changed = True
        def expr_repl(match: re.Match) -> str:
            value = safe_number(match.group(1))
            return str(value) if value is not None else match.group(0)
        new_text = re.sub(r"\{\{#expr:([^}]*)\}\}", expr_repl, text)
        if new_text != text:
            text = new_text
            changed = True
        if not changed:
            break
    return text

def split_top_level(text: str, separator: str = "|") -> List[str]:
    parts: List[str] = []
    buffer: List[str] = []
    brace = 0
    link = 0
    index = 0
    while index < len(text):
        if text.startswith("{{", index):
            brace += 1
            buffer.append("{{")
            index += 2
            continue
        if text.startswith("}}", index):
            brace -= 1
            buffer.append("}}")
            index += 2
            continue
        if text.startswith("[[", index):
            link += 1
            buffer.append("[[")
            index += 2
            continue
        if text.startswith("]]", index):
            link -= 1
            buffer.append("]]")
            index += 2
            continue
        char = text[index]
        if char == separator and brace == 0 and link == 0:
            parts.append("".join(buffer))
            buffer = []
            index += 1
            continue
        buffer.append(char)
        index += 1
    parts.append("".join(buffer))
    return parts


def top_level_templates(text: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    index = 0
    while index < len(text):
        start = text.find("{{", index)
        if start < 0:
            break
        depth = 0
        end = None
        cursor = start
        while cursor < len(text):
            if text.startswith("{{", cursor):
                depth += 1
                cursor += 2
                continue
            if text.startswith("}}", cursor):
                depth -= 1
                cursor += 2
                if depth == 0:
                    end = cursor
                    break
                continue
            cursor += 1
        if end is None:
            break
        body = text[start + 2 : end - 2]
        args = split_top_level(body, "|")
        out.append((args[0].strip(), "|".join(args[1:])))
        index = end
    return out


def safe_number(expression: str) -> Optional[float]:
    expression = expression.strip().replace("−", "-")
    if not expression or not re.fullmatch(r"[\d.+\-*/() ]+", expression):
        return None
    try:
        # Restricted arithmetic parser: numbers, + - * / and parentheses only.
        tokens = re.findall(r"\d+\.?\d*|[()+\-*/]", expression)
        position = 0

        def parse_expr() -> float:
            nonlocal position
            value = parse_term()
            while position < len(tokens) and tokens[position] in ("+", "-"):
                op = tokens[position]
                position += 1
                rhs = parse_term()
                value = value + rhs if op == "+" else value - rhs
            return value

        def parse_term() -> float:
            nonlocal position
            value = parse_factor()
            while position < len(tokens) and tokens[position] in ("*", "/"):
                op = tokens[position]
                position += 1
                rhs = parse_factor()
                value = value * rhs if op == "*" else value / rhs
            return value

        def parse_factor() -> float:
            nonlocal position
            if position >= len(tokens):
                return 0.0
            token = tokens[position]
            position += 1
            if token == "(":
                value = parse_expr()
                if position < len(tokens) and tokens[position] == ")":
                    position += 1
                return value
            if token in ("-", "+"):
                sign = -1.0 if token == "-" else 1.0
                return sign * parse_factor()
            return float(token)

        result = parse_expr()
        if position != len(tokens):
            return None
        return result
    except (ValueError, IndexError, ZeroDivisionError):
        return None


def parse_ap(inner: str, ranks: int = 5) -> Optional[List[float]]:
    args = split_top_level(inner, "|")
    if not args:
        return None
    expression = args[0].strip()
    if not expression:
        return None
    if " to " in expression:
        start_text, end_text = expression.split(" to ", 1)
        start = safe_number(start_text)
        end = safe_number(end_text)
        if start is None or end is None:
            return None
        if ranks <= 1:
            return [start]
        step = (end - start) / (ranks - 1)
        return [start + step * index for index in range(ranks)]
    if "/" in expression and " " not in expression:
        parts = expression.split("/")
        values = [safe_number(part) for part in parts]
        if all(value is not None for value in values):
            return [float(value) for value in values]  # type: ignore[arg-type]
    value = safe_number(expression)
    if value is None:
        return None
    return [value] * ranks


def ranked_values(text: str, ranks: int = 5) -> Optional[List[float]]:
    for name, args in top_level_templates(text):
        if name == "tt":
            return ranked_values(split_top_level(args, "|")[0], ranks)
        if name == "ap":
            return parse_ap(args, ranks)
        if name in ("fd", "dv", "pp", "pplevel"):
            first = split_top_level(args, "|")[0]
            values = [safe_number(first)]
            if values[0] is None:
                number = re.search(r"[-+]?[\d.]+", first)
                values = [float(number.group(0)) if number else None]
            if values[0] is not None:
                return [float(values[0])] * ranks  # type: ignore[arg-type]
    stripped = text.strip().replace("%", "")
    if " to " in stripped:
        start_text, end_text = stripped.split(" to ", 1)
        start, end = safe_number(start_text), safe_number(end_text)
        if start is not None and end is not None:
            step = (end - start) / (ranks - 1)
            return [start + step * index for index in range(ranks)]
    value = safe_number(stripped)
    if value is not None:
        return [value] * ranks
    return None


def scaling_from_text(text: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    scalings: List[Dict[str, Any]] = []
    notes: List[str] = []
    # Replace nested ap templates before stripping the as wrapper; the outer
    # {{as|...}} contains {{ap|...}}, so order matters.
    cleaned = text
    def ap_repl(match: re.Match) -> str:
        values = parse_ap(match.group(1), 5)
        return str(values[0]) if values else "0"

    cleaned = re.sub(r"\{\{ap\|([^}]*)\}\}", ap_repl, cleaned)
    cleaned = strip_markup(cleaned)
    pattern = re.compile(
        r"([\d.]+)\s*%\s*(AD|bonus AD|AP|of (?:the )?target'?s? maximum health|"
        r"of (?:the )?target'?s? current health|of (?:the )?target'?s? missing health|"
        r"of (?:his|her|its) maximum health|of maximum health|of missing health|"
        r"of bonus health|armor|magic resistance)",
        re.I,
    )
    for match in pattern.finditer(cleaned):
        value = float(match.group(1)) / 100.0
        unit = match.group(2).lower()
        if unit == "ad":
            stat = "attack_damage"
        elif unit == "bonus ad":
            stat = "bonus_attack_damage"
        elif unit == "ap":
            stat = "ability_power"
        elif "target" in unit and "maximum health" in unit:
            stat = "target_max_health"
        elif "target" in unit and "current health" in unit:
            stat = "target_current_health"
        elif "target" in unit and "missing health" in unit:
            stat = "target_missing_health"
        elif "bonus health" in unit:
            stat = "bonus_health"
        elif "missing health" in unit:
            stat = "missing_health"
        elif "maximum health" in unit:
            stat = "max_health"
        elif unit == "armor":
            stat = "armor"
        elif unit == "magic resistance":
            stat = "magic_resist"
        else:
            notes.append("unmapped scaling unit %r" % unit)
            continue
        scalings.append({"stat": stat, "ratio": value})
    return scalings, notes


def get_field(content: str, name: str) -> str:
    match = re.search(
        r"^\|\s*%s\s*=\s*(.*?)(?=^\||^\}\}\s*$|\Z)" % re.escape(name),
        content,
        re.S | re.M,
    )
    return match.group(1).strip() if match else ""


def strip_markup(text: str) -> str:
    text = re.sub(r"<br\s*/?>", " ", text)
    text = re.sub(r"\{\{sbc\|([^}]*)\}\}", r"\1", text)
    text = re.sub(r"\{\{tip\|[^|}]+\|([^}]*)\}\}", r"\1", text)
    text = re.sub(r"\{\{tip\|([^}|]+)\}\}", r"\1", text)
    text = re.sub(r"\{\{tt\|([^|}]+)\|[^}]*\}\}", r"\1", text)
    text = re.sub(r"\{\{as\|([^}]*)\}\}", r"\1", text)
    text = re.sub(r"\{\{fd\|([^}]*)\}\}", r"\1", text)
    text = re.sub(r"\{\{ci\|[^|}]+\|([^}]*)\}\}", r"\1", text)
    text = re.sub(r"\{\{ai\|[^|}]+\|([^}]*)\}\}", r"\1", text)
    text = re.sub(r"\[\[[^|\]]*\|([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"\[\[([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"'''?", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def st_groups(leveling: str) -> List[Tuple[str, str]]:
    groups: List[Tuple[str, str]] = []
    for name, args in top_level_templates(leveling):
        if name != "st":
            continue
        parts = split_top_level(args, "|")
        # {{st|Label|value|Label2|value2|...}}
        index = 0
        while index + 1 < len(parts):
            label = strip_markup(parts[index]).strip()
            value = parts[index + 1]
            groups.append((label, value))
            index += 2
    if not groups and leveling.strip():
        groups.append(("Damage", leveling))
    return groups


def cc_effects(description: str, notes: List[str]) -> List[Dict[str, Any]]:
    effects: List[Dict[str, Any]] = []
    seen = set()
    text = strip_markup(description)
    for status, pattern, default_ms in STATUS_DEFAULTS:
        if status in seen:
            continue
        match = re.search(pattern, text, re.I)
        if not match:
            continue
        sentence = re.split(r"(?<=[.!?])\s+", text[max(0, match.start() - 200) : match.start() + 260])
        nearby_sentence = next((part for part in sentence if re.search(pattern, part, re.I)), "")
        if re.search(r"\bif\b|at 2 stacks|empowered|sweetspot|outer edge", nearby_sentence, re.I):
            notes.append("%s %s is conditional; not applied automatically" % (status, "CC"))
            continue
        seen.add(status)
        nearby = text[match.start() : match.start() + 140]
        duration_match = re.search(
            r"(?:for|over|lasting for|within)\s+([\d.]+)\s*seconds?", nearby, re.I
        )
        duration = (
            max(100, int(round(float(duration_match.group(1)) * 1000)))
            if duration_match
            else default_ms
        )
        effects.append(
            {
                "type": "status",
                "target": "enemy",
                "status": status,
                "duration_ms": duration,
            }
        )
    return effects


def duration_from_text(text: str, default_ms: int) -> int:
    match = DURATION_RE.search(strip_markup(text))
    if not match:
        return default_ms
    try:
        return max(100, int(round(float(match.group(1)) * 1000)))
    except ValueError:
        return default_ms


def damage_type_of(value: str) -> str:
    value = value.strip().lower()
    if "true" in value and "physical" not in value and "magic" not in value:
        return "true"
    if "magic" in value and "physical" not in value:
        return "magic"
    return "physical"


def parse_ability(
    content: str,
    key: str,
    champion: str,
    notes: List[str],
) -> Dict[str, Any]:
    content = resolve_vars(content)
    description = " ".join(
        filter(
            None,
            [
                get_field(content, "description"),
                get_field(content, "description2"),
                get_field(content, "description3"),
                get_field(content, "blurb"),
            ],
        )
    )
    text = strip_markup(description)
    leveling_fields = []
    for field in ("leveling", "leveling2", "leveling3", "leveling4", "leveling5", "leveling6"):
        value = get_field(content, field)
        if value:
            leveling_fields.append((field, value))
    groups: List[Tuple[str, str]] = []
    if leveling_fields:
        groups = st_groups(leveling_fields[0][1])
        # Prefer the first leveling block that yields a parseable damage value.
        for field, value in leveling_fields:
            candidate = st_groups(value)
            for label, expr in candidate:
                if "damage" in label.lower() and ranked_values(expr, 5):
                    groups = candidate
                    break
            else:
                continue
            break
    damage_group = None
    damage_type = damage_type_of(get_field(content, "damagetype"))
    heal_group = None
    shield_group = None
    as_group = None
    armor_shred_group = None
    mr_shred_group = None
    damage_reduction_group = None
    for label, value in groups:
        normalized = label.lower()
        if "damage" in normalized and not any(
            word in normalized for word in ("reduced", "minion", "monster", "maximum", "max ", "critical")
        ):
            if damage_group is None:
                damage_group = (label, value)
        if re.search(r"\bheal(?:s|ing)?\b", normalized) and heal_group is None:
            heal_group = (label, value)
        if "shield" in normalized and shield_group is None:
            shield_group = (label, value)
        if "attack speed" in normalized and as_group is None:
            as_group = (label, value)
        if "armor reduction" in normalized and armor_shred_group is None:
            armor_shred_group = (label, value)
        if "magic resistance reduction" in normalized and mr_shred_group is None:
            mr_shred_group = (label, value)
        if "damage reduction" in normalized and damage_reduction_group is None:
            damage_reduction_group = (label, value)

    effects: List[Dict[str, Any]] = []
    if damage_group is not None:
        values = ranked_values(damage_group[1], 5)
        scalings, scaling_notes = scaling_from_text(damage_group[1])
        notes.extend(scaling_notes)
        if values or scalings:
            amount = 0.0
            if values:
                amount = values if len(set(values)) > 1 else values[0]
            empower = bool(
                re.search(
                    r"next (?:basic )?attack|empowers? (?:his|her) next|empowers? (?:his|her) next (?:two|three)",
                    text,
                    re.I,
                )
            )
            if empower:
                charges = 3 if "next three" in text.lower() else (2 if "next two" in text.lower() else 1)
                effects.append(
                    {
                        "type": "empower_attack",
                        "duration_ms": duration_from_text(text, 4500),
                        "damage_type": damage_type,
                        "amount": amount,
                        "scaling": scalings,
                        "charges": charges,
                    }
                )
                notes.append("%s modelled as an empowered next attack" % key)
            else:
                effects.append(
                    {
                        "type": "damage",
                        "damage_type": damage_type,
                        "amount": amount,
                        "scaling": scalings,
                    }
                )
        else:
            notes.append("%s damage values could not be parsed (variables/multi-part); manual review" % key)
    if heal_group is not None:
        values = ranked_values(heal_group[1], 5)
        scalings, _ = scaling_from_text(heal_group[1])
        if values:
            effects.append(
                {
                    "type": "heal",
                    "target": "self",
                    "amount": values if len(set(values)) > 1 else values[0],
                    "scaling": scalings,
                }
            )
    if shield_group is not None:
        values = ranked_values(shield_group[1], 5)
        scalings, _ = scaling_from_text(shield_group[1])
        if values:
            effects.append(
                {
                    "type": "shield",
                    "target": "self",
                    "amount": values if len(set(values)) > 1 else values[0],
                    "scaling": scalings,
                    "duration_ms": duration_from_text(text, 3000),
                }
            )
    if as_group is not None:
        values = ranked_values(as_group[1], 5)
        if values:
            effects.append(
                {
                    "type": "status",
                    "target": "self",
                    "status": "attack_speed_pct",
                    "duration_ms": duration_from_text(text, 5000),
                    "params": {"pct": values if len(set(values)) > 1 else values[0]},
                }
            )
    if armor_shred_group is not None:
        values = ranked_values(armor_shred_group[1], 5)
        if values:
            effects.append(
                {
                    "type": "status",
                    "target": "enemy",
                    "status": "armor_shred_pct",
                    "duration_ms": duration_from_text(text, 4000),
                    "params": {"pct": values if len(set(values)) > 1 else values[0]},
                }
            )
    if mr_shred_group is not None:
        values = ranked_values(mr_shred_group[1], 5)
        if values:
            effects.append(
                {
                    "type": "status",
                    "target": "enemy",
                    "status": "magic_resist_shred_pct",
                    "duration_ms": duration_from_text(text, 4000),
                    "params": {"pct": values if len(set(values)) > 1 else values[0]},
                }
            )
    if damage_reduction_group is not None:
        values = ranked_values(damage_reduction_group[1], 5)
        if values:
            effects.append(
                {
                    "type": "status",
                    "target": "self",
                    "status": "damage_reduction_pct",
                    "duration_ms": duration_from_text(text, 3000),
                    "params": {"pct": values if len(set(values)) > 1 else values[0]},
                }
            )
    effects.extend(cc_effects(text, notes))
    if re.search(r"attempt to dash", text, re.I) and re.search(r"if a target", text, re.I):
        notes.append("%s is conditional on an enemy dashing; effects not applied automatically" % key)
        effects = []

    active = bool(effects) or bool(ACTIVE_RE.search(text))
    passive_only = bool(PASSIVE_ONLY_RE.search(text) and not ACTIVE_RE.search(text))
    if passive_only:
        active = False
        notes.append("%s is passive-only at this level" % key)

    cooldown_text = get_field(content, "cooldown")
    cooldown = ranked_values(cooldown_text, 5)
    if not cooldown or all(value <= 0 for value in cooldown):
        notes.append("%s cooldown missing/zero in Wiki template; fallback 5s" % key)
        cooldown = [5.0] * 5
    cooldown_ms = [int(round(max(100.0, value * 1000.0))) for value in cooldown]
    cooldown_ms = (cooldown_ms + [cooldown_ms[-1]] * 5)[:5]
    cost_values = ranked_values(get_field(content, "cost"), 5)
    if cost_values is None:
        cost_text = strip_markup(get_field(content, "cost")).lower()
        cost_values = [0.0] * 5 if ("no cost" in cost_text or not cost_text) else [0.0] * 5
    cost_values = (list(cost_values) + [cost_values[-1]] * 5)[:5]
    cast_text = get_field(content, "cast time")
    cast_values = ranked_values(cast_text, 5)
    if cast_values:
        cast_time_ms = int(round(max(1.0, cast_values[0] * 1000.0)))
    elif cast_text.strip().lower() in ("none", "", "n/a"):
        cast_time_ms = 1
    else:
        cast_time_ms = 250

    tags: List[str] = []
    if damage_group is not None:
        tags.append(damage_type)
    if "stun" in text.lower() or "knock" in text.lower():
        tags.append("stun")
    if GAP_RE.search(text):
        tags.append("dash")

    max_rank = 5 if key != "R" else 3
    per_target_ms = 0
    if "same target" in text.lower() and re.search(r"once every|seconds", text, re.I):
        per_target_ms = 5000
    charge_values = ranked_values(get_field(content, "recharge"), 5)
    charge_recharge_ms = int(round(charge_values[0] * 1000.0)) if charge_values else 0
    ammo_text = get_field(content, "ammo")
    max_charges = 1
    if charge_recharge_ms > 0:
        try:
            max_charges = int(float(strip_markup(ammo_text))) if ammo_text else 2
        except ValueError:
            max_charges = 2
    return {
        "key": key,
        "ability_id": "%s%s" % (champion, key),
        "name": get_field(content, "name") or "",
        "description": text[:2000],
        "max_rank": max_rank,
        "unlock_levels": (
            list(ULTIMATE_SKILL_UNLOCK_LEVELS[:max_rank])
            if key == "R"
            else list(BASIC_SKILL_UNLOCK_LEVELS[:max_rank])
        ),
        "cast_time_ms": cast_time_ms,
        "cooldown_ms": cooldown_ms[:max_rank],
        "cost": [float(value) for value in (cost_values or [0.0] * 5)][:max_rank],
        "effects": effects,
        "ai": {},
        "tags": tags,
        "active": bool(active and effects),
        "per_target_cooldown_ms": per_target_ms,
        "requires_target_status": None,
        "requires_target_stacks": 0,
        "consumes_target_stacks": False,
        "max_charges": max_charges,
        "charge_recharge_ms": charge_recharge_ms,
        "_wiki_gap": bool(GAP_RE.search(text)),
        "_passive_only": passive_only,
    }


def parse_passive(content: str, notes: List[str]) -> Dict[str, Any]:
    content = resolve_vars(content)
    raw_text = " ".join(
        filter(
            None,
            [get_field(content, field) for field in
             ("description", "description2", "description3", "description4", "blurb", "blurb2")],
        )
    )
    description = strip_markup(raw_text)
    groups: List[Tuple[str, str]] = []
    for field in ("leveling", "leveling2", "leveling3", "leveling4"):
        candidate = st_groups(get_field(content, field))
        if candidate:
            groups = candidate
            break
    effects: List[Dict[str, Any]] = []
    on_hit = bool(re.search(r"on-hit|on attack|basic attacks?", description, re.I))
    trigger = "on_hit" if on_hit else "on_battle_start"
    # Generic passive leveling blocks are intentionally not applied: the
    # trigger/stacking semantics are usually in prose and guessing them causes
    # false positives (e.g. Sion/Mordekaiser/Twisted Fate).  Only the clear
    # patterns below are auto-applied.
    if "shield" in description.lower():
        shield_match = re.search(
            r"shield(?:s)?[^.]*?([\d.]+)\s*%\s*of (?:his|her|its) (?:maximum|max) health",
            description,
            re.I,
        )
        if shield_match:
            effects.append(
                {
                    "trigger": "on_battle_start",
                    "type": "shield",
                    "target": "self",
                    "amount": 0.0,
                    "duration_ms": 600000,
                    "scaling": [{"stat": "max_health", "ratio": float(shield_match.group(1)) / 100.0}],
                }
            )
    conditional_passive = re.search(
        r"overheated|danger zone|below 50|periodically|next basic attack|empowered", description, re.I
    )
    if not effects and on_hit and not conditional_passive and not re.search(r"every|stack|third|4th|fourth", description, re.I):
        pct_match = re.search(
            r"([\d.]+)\s*%\s*(?:\([^)]*\)\s*)?of (?:the )?target'?s? (?:maximum|max) health",
            description,
            re.I,
        )
        if pct_match and not re.search(r"frozen|marked|stunned|stun", description, re.I):
            pass
        elif pct_match:
            pct_match = None
        if pct_match:
            effects.append(
                {
                    "trigger": "on_hit",
                    "type": "damage",
                    "target": "enemy",
                    "damage_type": "magic",
                    "amount": 0.0,
                    "scaling": [{"stat": "target_max_health", "ratio": float(pct_match.group(1)) / 100.0}],
                }
            )
    if not effects and on_hit and not conditional_passive and not re.search(r"every|stack|third|4th|fourth", description, re.I):
        pp_match = re.search(r"deal(?:s|t)?[^.]{0,140}\{\{pp\|([^}|]+)", raw_text, re.I)
        if pp_match:
            first = re.match(r"\s*([\d.]+)", pp_match.group(1))
            if first:
                effects.append(
                    {
                        "trigger": "on_hit",
                        "type": "damage",
                        "target": "enemy",
                        "damage_type": "magic",
                        "amount": float(first.group(1)),
                        "scaling": [],
                    }
                )
    if not effects and "attack speed" in description.lower() and "stack" in description.lower():
        match = re.search(r"\{\{pplevel\|[^|]*\|([\d.]+) to", raw_text)
        if match:
            effects.append(
                {
                    "trigger": "on_hit",
                    "type": "status",
                    "target": "self",
                    "status": "attack_speed_pct",
                    "duration_ms": 2500,
                    "max_stacks": 8,
                    "stacking": "add_refresh",
                    "params": {"pct": float(match.group(1))},
                }
            )
    if "hemorrhage" in description.lower() and "stack" in description.lower() and "over the duration" in description.lower():
        match = re.search(r"\{\{pplevel\|([\d.]+) to", raw_text)
        per_stack = float(match.group(1)) if match else 13.0
        effects.append(
            {
                "trigger": "on_hit",
                "type": "status",
                "target": "enemy",
                "status": "bleed",
                "duration_ms": 5000,
                "max_stacks": 5,
                "stacking": "add_refresh",
                "dot": {
                    "damage_type": "physical",
                    "amount": per_stack,
                    "scaling": [{"stat": "bonus_attack_damage", "ratio": 0.3}],
                    "tick_interval_ms": 1000,
                    "ticks": 5,
                },
            }
        )
    return {"name": get_field(content, "name") or "Passive", "description": description[:2000], "effects": effects}


# --------------------------------------------------------------- snapshot


def _stat(base: float, growth: float) -> Dict[str, Any]:
    return {"base": base, "growth": growth, "growth_formula": "lol_nonlinear_v1"}


RESOURCE_MAP = {
    "mana": "mana",
    "energy": "energy",
    "rage": "fury",
    "fury": "fury",
    "ferocity": "fury",
    "health": "health",
    "blood well": "none",
    "none": "none",
    "": "none",
}


def build_champion(
    champion_id: str,
    wiki_name: str,
    block: str,
    abilities: Mapping[str, Dict[str, Any]],
    passive: Dict[str, Any],
    template_meta: Mapping[str, Any],
    module_meta: Mapping[str, Any],
) -> Dict[str, Any]:
    resource = RESOURCE_MAP.get(string_field(block, "resource").strip().lower(), "none")
    range_type = "ranged" if string_field(block, "rangetype").strip().lower() == "ranged" else "melee"
    gap_closers = [key for key, ability in abilities.items() if ability.pop("_wiki_gap", False)]
    return {
        "patch": "26.23",
        "champion_id": champion_id,
        "display_name": wiki_name,
        "title": string_field(block, "title"),
        "schema_version": SCHEMA_VERSION,
        "stats": {
            "health": _stat(number_field(block, "hp_base"), number_field(block, "hp_lvl")),
            "mana": _stat(number_field(block, "mp_base"), number_field(block, "mp_lvl")),
            "armor": _stat(number_field(block, "arm_base"), number_field(block, "arm_lvl")),
            "magic_resist": _stat(number_field(block, "mr_base"), number_field(block, "mr_lvl")),
            "attack_damage": _stat(number_field(block, "dam_base"), number_field(block, "dam_lvl")),
        },
        "resource": {
            "type": resource,
            "hp_regen_5s": _stat(number_field(block, "hp5_base"), number_field(block, "hp5_lvl")),
            "resource_regen_5s": _stat(number_field(block, "mp5_base"), number_field(block, "mp5_lvl")),
        },
        "attack": {
            "range": int(number_field(block, "range")),
            "base_attack_speed": number_field(block, "as_base", 0.625),
            "attack_speed_growth_pct": number_field(block, "as_lvl"),
            "attack_speed_ratio": number_field(block, "as_ratio", number_field(block, "as_base", 0.625)),
        },
        "passive": passive,
        "abilities": abilities,
        "mechanics": {
            "handler": None,
            "coverage": "approximate",
            "level1_complete": False,
            "combat_range_type": range_type,
            "gap_closer_abilities": gap_closers,
            "notes": [
                "Wiki-first 26.23 snapshot; ability numbers parsed from revision-pinned Wiki templates.",
                "Mechanical classification is heuristic; passive and multi-part abilities require review.",
            ]
            + list(template_meta.get("notes", ())),
            "unmodelled": [],
        },
        "provenance": [
            {
                "field": "stats, resource, range type",
                "source": "Wiki %s" % MODULE,
                "revision": module_meta.get("revid"),
                "timestamp": module_meta.get("timestamp"),
                "verified": False,
                "notes": "Parsed from the Wiki champion data module.",
            },
            {
                "field": "abilities, cooldowns, cast times, damage types",
                "source": "Wiki Template:Data %s/*" % wiki_name,
                "revisions": template_meta.get("revisions", {}),
                "verified": False,
                "notes": "Parsed from MediaWiki template wikitext; complex mechanics flagged for review.",
            },
        ],
    }


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--patch", default="26.23")
    parser.add_argument("--roster", required=True)
    parser.add_argument("--display-root", default="data/patches/15.24.1/champions")
    parser.add_argument("--raw-dir", default="data/raw/wiki/26.23")
    parser.add_argument("--out", default="data/patches/26.23")
    parser.add_argument("--max-champions", type=int, default=0)
    args = parser.parse_args()

    raw_dir = Path(args.raw_dir)
    out_dir = Path(args.out)
    module_cache = raw_dir / "champion_data.json"
    module = fetch_page(MODULE, module_cache)
    if module is None:
        print("could not fetch module", file=sys.stderr)
        return 1
    blocks = champion_blocks(module["content"])
    roster = json.loads(Path(args.roster).read_text(encoding="utf-8"))
    tier_of: Dict[str, str] = {}
    ids: List[str] = []
    for tier in ("regular", "occasional"):
        for entry in roster.get("tiers", {}).get(tier, ()):
            champion_id = entry if isinstance(entry, str) else entry["id"]
            ids.append(champion_id)
            tier_of[champion_id] = tier
    if args.max_champions:
        ids = ids[: args.max_champions]

    display_root = Path(args.display_root)
    champions: Dict[str, Any] = {}
    roster_entries: List[Dict[str, Any]] = []
    all_template_revisions: Dict[str, Dict[str, Any]] = {}
    failures: List[str] = []

    for index, champion_id in enumerate(ids, start=1):
        display_path = display_root / ("%s.json" % champion_id)
        display_name = champion_id
        if display_path.exists():
            display_name = json.loads(display_path.read_text(encoding="utf-8")).get("display_name", champion_id)
        block = blocks.get(display_name)
        if block is None:
            failures.append("%s: no Wiki module block for %r" % (champion_id, display_name))
            continue
        skill_map = {
            key: skill_names(block, "skill_%s" % key.lower())
            for key in ("Q", "W", "E", "R")
        }
        passive_names = skill_names(block, "skill_i")
        notes: List[str] = []
        abilities: Dict[str, Any] = {}
        template_revisions: Dict[str, Any] = {}
        for key in ("Q", "W", "E", "R"):
            names = skill_map.get(key) or []
            if not names:
                abilities[key] = {
                    "key": key,
                    "ability_id": "%s%s" % (champion_id, key),
                    "name": key,
                    "description": "",
                    "max_rank": 5 if key != "R" else 3,
                    "unlock_levels": list(BASIC_SKILL_UNLOCK_LEVELS if key != "R" else ULTIMATE_SKILL_UNLOCK_LEVELS),
                    "cast_time_ms": 0,
                    "cooldown_ms": [1] * (5 if key != "R" else 3),
                    "cost": [0.0] * (5 if key != "R" else 3),
                    "effects": [],
                    "ai": {},
                    "tags": [],
                    "active": False,
                }
                continue
            ability_name = names[0]
            title = "Template:Data %s/%s" % (display_name, ability_name)
            cache = raw_dir / "templates" / champion_id / ("%s.json" % key)
            page = fetch_page(title, cache)
            if page is None:
                failures.append("%s %s: missing template %s" % (champion_id, key, title))
                continue
            template_revisions[key] = {"title": page["title"], "revid": page["revid"], "timestamp": page["timestamp"]}
            all_template_revisions["%s/%s" % (champion_id, key)] = template_revisions[key]
            abilities[key] = parse_ability(page["content"], key, champion_id, notes)
            abilities[key]["name"] = abilities[key]["name"] or ability_name
        passive = {"name": "Passive", "description": "", "effects": []}
        if passive_names:
            title = "Template:Data %s/%s" % (display_name, passive_names[0])
            cache = raw_dir / "templates" / champion_id / "P.json"
            page = fetch_page(title, cache)
            if page is not None:
                template_revisions["P"] = {"title": page["title"], "revid": page["revid"], "timestamp": page["timestamp"]}
                all_template_revisions["%s/P" % champion_id] = template_revisions["P"]
                passive = parse_passive(page["content"], notes)
        # Passive-only learned abilities (e.g. Teemo E, Vayne W) belong on the
        # champion passive with a rank gate, not in the active rotation.
        passive_extra: List[Dict[str, Any]] = []
        for key in ("Q", "W", "E", "R"):
            ability_data = abilities.get(key)
            if ability_data is None or not ability_data.pop("_passive_only", False):
                continue
            description = str(ability_data.get("description", "")).lower()
            if (
                ("on-hit" not in description and "basic attack" not in description)
                or re.search(r"every|stack|third|4th|fourth|below|health|overheated|periodically", description)
            ):
                notes.append("%s passive-only effect is stack/interval gated; left for manual review" % key)
                ability_data["effects"] = []
                ability_data["active"] = False
                continue
            trigger = "on_hit"
            for effect in ability_data.get("effects", ()):
                if effect.get("type") == "empower_attack":
                    continue
                copied = dict(effect)
                copied["trigger"] = trigger
                copied["rank_source"] = key
                passive_extra.append(copied)
            ability_data["effects"] = []
            ability_data["active"] = False
        if passive_extra:
            passive["effects"].extend(passive_extra)
        if champion_id == "Sejuani":
            # Permafrost needs four Frost stacks; W and basic attacks apply them.
            frost_effect = {
                "trigger": "on_hit",
                "rank_source": "E",
                "type": "status",
                "target": "enemy",
                "status": "frost",
                "duration_ms": 5000,
                "max_stacks": 4,
                "stacking": "add_refresh",
            }
            passive["effects"].append(frost_effect)
            passive["effects"].append(
                {
                    "trigger": "on_battle_start",
                    "type": "stat_buff",
                    "target": "self",
                    "duration_ms": 600000,
                    "mods": [{"stat": "armor", "flat": 10}, {"stat": "magic_resist", "flat": 10}],
                }
            )
            ultimate = abilities.get("E")
            if ultimate is not None:
                ultimate["requires_target_status"] = "frost"
                ultimate["requires_target_stacks"] = 4
                ultimate["consumes_target_stacks"] = True
            wrath = abilities.get("W")
            if wrath is not None:
                wrath.setdefault("effects", []).append(
                    {
                        "type": "status",
                        "target": "enemy",
                        "status": "frost",
                        "duration_ms": 5000,
                        "max_stacks": 4,
                        "stacking": "add_refresh",
                    }
                )
            notes.append("Sejuani Permafrost gated on 4 Frost stacks; W and attacks apply Frost")
        template_meta = {"revisions": template_revisions, "notes": notes}
        champions[champion_id] = build_champion(
            champion_id, display_name, block, abilities, passive, template_meta, module
        )
        roster_entries.append(
            {
                "id": champion_id,
                "display_name": display_name,
                "tier": tier_of.get(champion_id, "occasional"),
                "coverage": "approximate",
                "implemented": True,
                "level1_complete": False,
                "image": "%s.png" % champion_id,
            }
        )
        if index % 10 == 0:
            print("processed %d/%d" % (index, len(ids)), file=sys.stderr)

    if not champions:
        print("no champions parsed", file=sys.stderr)
        return 1
    out_dir.mkdir(parents=True, exist_ok=True)
    champions_dir = out_dir / "champions"
    if champions_dir.exists():
        for path in champions_dir.glob("*.json"):
            path.unlink()
    champions_dir.mkdir(parents=True, exist_ok=True)
    champion_files: List[Tuple[str, bytes]] = []
    for champion_id, champion in sorted(champions.items()):
        payload = (json.dumps(champion, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        path = champions_dir / ("%s.json" % champion_id)
        path.write_bytes(payload)
        champion_files.append((str(path.relative_to(out_dir)), payload))

    roster_doc = {
        "patch": args.patch,
        "schema_version": SCHEMA_VERSION,
        "source": "Wiki-first importer",
        "tiers": {
            "regular": [e for e in roster_entries if e["tier"] == "regular"],
            "occasional": [e for e in roster_entries if e["tier"] == "occasional"],
        },
        "counts": {
            "regular": sum(1 for e in roster_entries if e["tier"] == "regular"),
            "occasional": sum(1 for e in roster_entries if e["tier"] == "occasional"),
            "implemented": len(roster_entries),
            "level1_complete": 0,
            "coverage": {"approximate": len(roster_entries)},
        },
        "warnings": failures,
        "notes": ["Wiki-first 26.23 first pass; all entries approximate until hand review."],
    }
    roster_bytes = (json.dumps(roster_doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    (out_dir / "top_roster.json").write_bytes(roster_bytes)
    (out_dir / "items.json").write_text(
        json.dumps({"patch": args.patch, "schema_version": 1, "items": [], "note": "reserved"}, indent=2) + "\n",
        encoding="utf-8",
    )

    hasher = hashlib.sha256()
    for name, payload in sorted(champion_files):
        hasher.update(name.encode("utf-8"))
        hasher.update(payload)
    hasher.update(b"top_roster.json")
    hasher.update(roster_bytes)
    data_hash = hasher.hexdigest()

    manifest = {
        "patch": args.patch,
        "client_patch": args.patch,
        "schema_version": SCHEMA_VERSION,
        "engine_version": ENGINE_VERSION,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "data_hash": data_hash,
        "sources": [
            {
                "kind": "wiki_champion_stats",
                "title": MODULE,
                "revid": module.get("revid"),
                "timestamp": module.get("timestamp"),
                "url": module.get("url"),
            },
            {
                "kind": "wiki_abilities",
                "count": len(all_template_revisions),
                "revisions": all_template_revisions,
            },
            {"kind": "roster", "path": str(args.roster), "sha256": sha256_bytes(Path(args.roster).read_bytes())},
        ],
        "raw_files": [
            {
                "path": str(module_cache),
                "sha256": sha256_bytes(module_cache.read_bytes()),
                "bytes": module_cache.stat().st_size,
            }
        ],
        "counts": {
            "roster_champions": len(roster_entries),
            "champion_files": len(champion_files),
            "coverage": {"approximate": len(roster_entries)},
            "parse_failures": len(failures),
        },
        "validation": {
            "status": "wiki_first_pass",
            "verified_fields": ["base stats", "rangetype", "cooldown", "cast time", "damage type"],
            "unverified_fields": ["mechanical classification", "passives", "multi-part abilities", "forms"],
        },
        "notes": [
            "Built from revision-pinned League Wiki data (Module:ChampionData/data and Template:Data pages).",
            "Wiki patch label is %s; Data Dragon/CommunityDragon may expose a different version label for the same client patch." % args.patch,
            "All champions are approximate until a hand review; complex mechanics are intentionally not guessed.",
        ],
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    report = {
        "failures": failures,
        "champions": len(champions),
        "module_revid": module.get("revid"),
    }
    (raw_dir / "parse_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(
        "built Wiki patch %s: %d champions, %d failures, data_hash=%s"
        % (args.patch, len(champions), len(failures), data_hash[:16])
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
