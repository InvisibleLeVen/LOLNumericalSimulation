"""Deterministic event queue primitives.

All times are integer milliseconds.  Events sort by ``(time, phase, seq)``;
the monotonically increasing sequence number is the final tie breaker, so
Python container iteration order never influences battle outcomes.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

#: Processing order for events sharing a timestamp.
PHASE_DECISION_MARKER = 5
PHASE_STATUS_EXPIRE = 10
PHASE_COOLDOWN_READY = 15
PHASE_STATUS_TICK = 20
PHASE_REGEN = 30
PHASE_ATTACK = 40
PHASE_CAST_COMPLETE = 50
PHASE_DELAYED = 60
PHASE_SHIELD_EXPIRE = 70

PHASE_NAMES = {
    PHASE_DECISION_MARKER: "decision_marker",
    PHASE_STATUS_EXPIRE: "status_expire",
    PHASE_COOLDOWN_READY: "cooldown_ready",
    PHASE_STATUS_TICK: "status_tick",
    PHASE_REGEN: "regen",
    PHASE_ATTACK: "attack",
    PHASE_CAST_COMPLETE: "cast_complete",
    PHASE_DELAYED: "delayed",
    PHASE_SHIELD_EXPIRE: "shield_expire",
}


@dataclass(order=True)
class Event:
    time_ms: int
    phase: int
    seq: int
    kind: str = field(compare=False)
    actor: str = field(compare=False, default="")
    payload: Dict[str, Any] = field(compare=False, default_factory=dict)

    def describe(self) -> Dict[str, Any]:
        return {
            "time_ms": self.time_ms,
            "phase": PHASE_NAMES.get(self.phase, str(self.phase)),
            "seq": self.seq,
            "kind": self.kind,
            "actor": self.actor,
            "payload": self.payload,
        }


class EventQueue:
    def __init__(self) -> None:
        self._heap: List[Event] = []
        self._seq = 0

    @property
    def next_seq(self) -> int:
        return self._seq

    def push(self, time_ms: int, phase: int, kind: str, actor: str = "", **payload: Any) -> Event:
        event = Event(int(time_ms), int(phase), self._seq, kind, actor, dict(payload))
        self._seq += 1
        heapq.heappush(self._heap, event)
        return event

    def peek_time(self) -> Optional[int]:
        if not self._heap:
            return None
        return self._heap[0].time_ms

    def pop_through(self, time_ms: int) -> List[Event]:
        """Pop every event with ``event.time_ms <= time_ms`` in sorted order."""
        out: List[Event] = []
        while self._heap and self._heap[0].time_ms <= time_ms:
            out.append(heapq.heappop(self._heap))
        return out

    def pop_next_batch(self) -> List[Event]:
        if not self._heap:
            return []
        t = self._heap[0].time_ms
        return self.pop_through(t)

    def __len__(self) -> int:
        return len(self._heap)

    def empty(self) -> bool:
        return not self._heap
