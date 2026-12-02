"""Battle outcome and ordering rules.

Search maximises side A's score.  The score first looks at the winner, then at
remaining health fractions, then at how quickly a kill happened.  The same
ordering is used by the leaderboard, so the search and the ranking cannot
silently disagree.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class BattleOutcome:
    winner: str  # "A", "B" or "draw"
    duration_ms: int
    hp_a: float
    hp_b: float
    max_hp_a: float
    max_hp_b: float
    resource_a: float
    resource_b: float
    reason: str
    events: int = 0
    ended_by_timeout: bool = False
    log: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def hp_fraction_a(self) -> float:
        return self.hp_a / self.max_hp_a if self.max_hp_a else 0.0

    @property
    def hp_fraction_b(self) -> float:
        return self.hp_b / self.max_hp_b if self.max_hp_b else 0.0

    def winner_from_side(self, side: str) -> str:
        if self.winner == "draw":
            return "draw"
        return "win" if self.winner == side else "loss"

    def score_for_a(self) -> Tuple[float, float, float]:
        """Lexicographic score for side A (higher is better)."""
        if self.winner == "A":
            return (2.0, self.hp_fraction_a - self.hp_fraction_b, -float(self.duration_ms))
        if self.winner == "B":
            return (0.0, self.hp_fraction_a - self.hp_fraction_b, -float(self.duration_ms))
        return (1.0, self.hp_fraction_a - self.hp_fraction_b, 0.0)

    def score_for_side(self, side: str) -> Tuple[float, float, float]:
        if side == "A":
            return self.score_for_a()
        s = self.score_for_a()
        # Invert the win bucket without changing the health tie-break direction
        # for the other side.
        if s[0] == 2.0:
            head = 0.0
        elif s[0] == 0.0:
            head = 2.0
        else:
            head = 1.0
        return (head, -s[1], s[2])

    def summary(self) -> Dict[str, Any]:
        return {
            "winner": self.winner,
            "winner_champion": None,
            "duration_ms": self.duration_ms,
            "ended_by_timeout": self.ended_by_timeout,
            "reason": self.reason,
            "hp_a": round(self.hp_a, 3),
            "hp_b": round(self.hp_b, 3),
            "max_hp_a": round(self.max_hp_a, 3),
            "max_hp_b": round(self.max_hp_b, 3),
            "hp_fraction_a": round(self.hp_fraction_a, 5),
            "hp_fraction_b": round(self.hp_fraction_b, 5),
            "resource_a": round(self.resource_a, 3),
            "resource_b": round(self.resource_b, 3),
            "events": self.events,
        }


def winner_label(outcome: BattleOutcome, champion_a: str, champion_b: str) -> str:
    if outcome.winner == "A":
        return champion_a
    if outcome.winner == "B":
        return champion_b
    return "draw"


def outcome_from_timeout(
    a_hp: float,
    b_hp: float,
    a_max_hp: float,
    b_max_hp: float,
    a_resource: float,
    b_resource: float,
    duration_ms: int,
    events: int,
    tie_rule: str = "higher_remaining_hp_fraction_then_draw",
) -> BattleOutcome:
    frac_a = a_hp / a_max_hp if a_max_hp else 0.0
    frac_b = b_hp / b_max_hp if b_max_hp else 0.0
    if tie_rule.startswith("higher_remaining_hp_fraction"):
        if abs(frac_a - frac_b) < 1e-9:
            winner = "draw"
            reason = "timeout_draw_equal_hp_fraction"
        elif frac_a > frac_b:
            winner = "A"
            reason = "timeout_higher_hp_fraction"
        else:
            winner = "B"
            reason = "timeout_higher_hp_fraction"
    else:
        winner = "draw"
        reason = "timeout_draw"
    return BattleOutcome(
        winner=winner,
        duration_ms=duration_ms,
        hp_a=a_hp,
        hp_b=b_hp,
        max_hp_a=a_max_hp,
        max_hp_b=b_max_hp,
        resource_a=a_resource,
        resource_b=b_resource,
        reason=reason,
        events=events,
        ended_by_timeout=True,
    )
