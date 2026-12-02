"""Runtime effect value objects: statuses and shields.

Statuses are deliberately schema-bound (no executable expressions).  A status
may carry a damage-over-time payload whose per-stack values are computed when
the status is first applied.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass
class StatusEffect:
    status_id: str
    source_side: str
    applied_at_ms: int
    expires_at_ms: int
    stacks: int = 1
    max_stacks: int = 1
    #: ``refresh`` keeps one instance; ``add_refresh`` adds a stack and
    #: refreshes; ``independent`` creates a separate instance per application.
    stacking: str = "refresh"
    params: Dict[str, Any] = field(default_factory=dict)
    #: Optional damage-over-time payload.  Keys:
    #: damage_type, per_stack_amount, tick_interval_ms, ticks.
    dot: Optional[Dict[str, Any]] = None
    tick_interval_ms: int = 0
    next_tick_at_ms: int = 0
    seq: int = 0

    def active_at(self, now_ms: int) -> bool:
        return now_ms < self.expires_at_ms and self.stacks > 0

    def expired_at(self, now_ms: int) -> bool:
        return now_ms >= self.expires_at_ms or self.stacks <= 0

    def describe(self, now_ms: int) -> Dict[str, Any]:
        data = {
            "status": self.status_id,
            "source": self.source_side,
            "stacks": self.stacks,
            "expires_in_ms": max(0, self.expires_at_ms - now_ms),
        }
        if self.dot:
            data["dot"] = {
                "damage_type": self.dot.get("damage_type"),
                "per_stack_amount": self.dot.get("per_stack_amount"),
                "tick_interval_ms": self.tick_interval_ms,
            }
        return data


@dataclass
class Shield:
    shield_id: str
    amount: float
    expires_at_ms: int
    source_side: str

    def active_at(self, now_ms: int) -> bool:
        return self.amount > 0.0 and now_ms < self.expires_at_ms


@dataclass
class DamageResult:
    requested: float
    absorbed_by_shields: float = 0.0
    dealt_to_health: float = 0.0
    mitigated: float = 0.0
    damage_type: str = "physical"
    hit: bool = True
    source: str = ""

    @property
    def total_prevented(self) -> float:
        return self.absorbed_by_shields + self.mitigated
