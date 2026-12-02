"""Timeline helpers used by result serialisation and debugging."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List

from ..domain.events import PHASE_NAMES, Event


def describe_event(event: Event) -> Dict[str, Any]:
    data = event.describe()
    data["phase_name"] = PHASE_NAMES.get(event.phase, str(event.phase))
    return data


def describe_timeline(events: Iterable[Event]) -> List[Dict[str, Any]]:
    return [describe_event(event) for event in events]


def compact_log(log: Iterable[Dict[str, Any]], kinds: Iterable[str] = ("cast_start", "cast_complete", "battle_end")) -> List[Dict[str, Any]]:
    allowed = set(kinds)
    return [entry for entry in log if entry.get("event") in allowed]
