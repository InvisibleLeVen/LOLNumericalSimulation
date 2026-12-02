"""Outcome comparison helpers used by search and reporting."""

from __future__ import annotations

from typing import Tuple

from ..domain.scoring import BattleOutcome


def compare_outcomes(a: BattleOutcome, b: BattleOutcome, side: str = "A") -> int:
    """Return -1 if ``a`` is worse, 0 if equal, 1 if better for ``side``."""
    score_a = a.score_for_side(side)
    score_b = b.score_for_side(side)
    if score_a > score_b:
        return 1
    if score_a < score_b:
        return -1
    return 0


def best_outcome(outcomes: Tuple[BattleOutcome, ...], side: str = "A") -> BattleOutcome:
    return max(outcomes, key=lambda outcome: outcome.score_for_side(side))
