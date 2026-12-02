"""Matchup-level build and policy search.

The search is deliberately bounded and explainable:

1. Enumerate legal final skill builds.
2. Order them with a static per-cast value heuristic and keep a shortlist.
3. Evaluate shortlisted build pairs with default priority policies.
4. Refine the best pairs with best-response coordinate descent over ability
   priority permutations.

This is not a game-theoretic equilibrium solver.  Every result records the
budget, candidate counts and whether candidates were dropped.

For user-facing matchups, call :func:`topduel.application.run_duel.run_duel`;
it searches both side assignments and reports a symmetric winner or a flagged
``orientation_split`` draw.  ``search_matchup`` itself returns one assignment.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ..domain.models import (
    Build,
    ChampionDefinition,
    DuelRequest,
    SearchBudget,
    SearchInfo,
    SimulationRules,
    get_budget,
)
from ..domain.scoring import BattleOutcome
from ..engine.simulator import create_battle
from .builds import build_pair_score, legal_builds, shortlist_builds
from .policies import (
    PriorityPolicy,
    default_policy,
    policies_for_build,
    policy_permutations,
)


@dataclass
class MatchupCandidate:
    outcome: BattleOutcome
    build_a: Build
    build_b: Build
    policy_a: PriorityPolicy
    policy_b: PriorityPolicy

    @property
    def score_a(self) -> Tuple[float, float, float]:
        return self.outcome.score_for_a()


@dataclass
class MatchupSearchResult:
    outcome: BattleOutcome
    build_a: Build
    build_b: Build
    policy_a: PriorityPolicy
    policy_b: PriorityPolicy
    search_info: SearchInfo

    def as_dict(self) -> Dict[str, Any]:
        return {
            "outcome": self.outcome.summary(),
            "build_a": self.build_a.as_dict(),
            "build_b": self.build_b.as_dict(),
            "upgrade_path_a": [list(x) for x in self.build_a.upgrade_path],
            "upgrade_path_b": [list(x) for x in self.build_b.upgrade_path],
            "unspent_points_a": self.build_a.unspent_points,
            "unspent_points_b": self.build_b.unspent_points,
            "policy_a": self.policy_a.as_dict(),
            "policy_b": self.policy_b.as_dict(),
            "search": self.search_info.as_dict(),
        }


class SimulationCache:
    """In-memory cache for repeated policy evaluations within one batch."""

    def __init__(self) -> None:
        self._data: Dict[Tuple[Any, ...], BattleOutcome] = {}
        self.hits = 0

    def get(self, key: Tuple[Any, ...]) -> Optional[BattleOutcome]:
        outcome = self._data.get(key)
        if outcome is not None:
            self.hits += 1
        return outcome

    def put(self, key: Tuple[Any, ...], outcome: BattleOutcome) -> None:
        self._data[key] = outcome

    def __len__(self) -> int:
        return len(self._data)


class MatchupSearcher:
    def __init__(
        self,
        definition_a: ChampionDefinition,
        definition_b: ChampionDefinition,
        level: int,
        budget: Any = "normal",
        rules: Optional[SimulationRules] = None,
        cache: Optional[SimulationCache] = None,
    ) -> None:
        self.definition_a = definition_a
        self.definition_b = definition_b
        self.level = level
        self.budget: SearchBudget = get_budget(budget)
        self.rules = rules or SimulationRules(level=level)
        if self.rules.level != level:
            raise ValueError("rules level and search level disagree")
        self.cache = cache or SimulationCache()
        self.request = DuelRequest(
            patch=definition_a.patch,
            champion_a=definition_a.champion_id,
            champion_b=definition_b.champion_id,
            rules=self.rules,
            budget=self.budget,
        )
        self.info = SearchInfo(budget=self.budget.as_dict())
        self._max_score: Optional[Tuple[float, float, float]] = None

    # ------------------------------------------------------------ simulation
    def _cache_key(
        self,
        build_a: Build,
        build_b: Build,
        policy_a: PriorityPolicy,
        policy_b: PriorityPolicy,
    ) -> Tuple[Any, ...]:
        return (
            self.request.patch,
            self.definition_a.champion_id,
            self.definition_b.champion_id,
            self.level,
            self.rules.content_hash(),
            build_a.key(),
            build_b.key(),
            policy_a.key(),
            policy_b.key(),
        )

    def simulate(
        self,
        build_a: Build,
        build_b: Build,
        policy_a: PriorityPolicy,
        policy_b: PriorityPolicy,
    ) -> BattleOutcome:
        key = self._cache_key(build_a, build_b, policy_a, policy_b)
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        battle = create_battle(
            self.request,
            self.definition_a,
            self.definition_b,
            build_a,
            build_b,
            log_level="none",
        )
        outcome = battle.run({"A": policy_a, "B": policy_b})
        self.info.simulations_run += 1
        self.cache.put(key, outcome)
        return outcome

    # --------------------------------------------------------------- search
    def run(self) -> MatchupSearchResult:
        builds_a_all = legal_builds(self.definition_a, self.level)
        builds_b_all = legal_builds(self.definition_b, self.level)
        diversify = self.budget.policy_iterations > 0
        builds_a = shortlist_builds(self.definition_a, self.level, self.budget.build_shortlist, diversify=diversify)
        builds_b = shortlist_builds(self.definition_b, self.level, self.budget.build_shortlist, diversify=diversify)
        self.info.build_candidates_a = len(builds_a_all)
        self.info.build_candidates_b = len(builds_b_all)
        dropped_builds = len(builds_a) < len(builds_a_all) or len(builds_b) < len(builds_b_all)

        pairs = [(ba, bb) for ba in builds_a for bb in builds_b]
        pairs.sort(
            key=lambda pair: (
                -build_pair_score(self.definition_a, pair[0], self.definition_b, pair[1], self.level),
                pair[0].key(),
                pair[1].key(),
            )
        )
        pair_cap = self.budget.max_build_pairs if self.budget.max_build_pairs > 0 else 0
        truncated_pairs = False
        if pair_cap and len(pairs) > pair_cap:
            pairs = pairs[:pair_cap]
            truncated_pairs = True

        default_a = {build.key(): default_policy(self.definition_a, build, self.level) for build in builds_a}
        default_b = {build.key(): default_policy(self.definition_b, build, self.level) for build in builds_b}

        base_candidates: List[MatchupCandidate] = []
        for build_a, build_b in pairs:
            pa = default_a[build_a.key()]
            pb = default_b[build_b.key()]
            outcome = self.simulate(build_a, build_b, pa, pb)
            base_candidates.append(MatchupCandidate(outcome, build_a, build_b, pa, pb))
            self.info.build_pairs_evaluated += 1

        if not base_candidates:
            raise RuntimeError("no legal build candidates for level %d" % self.level)

        # Start from the best static build pair, then let each side take turns
        # choosing its best build and policy response.  This is a bounded,
        # deterministic local search, not a claim of game-theoretic optimality.
        current = base_candidates[0]
        outer_iterations = 1 if self.budget.policy_iterations <= 0 else 2
        for _ in range(outer_iterations):
            before = (current.build_a.key(), current.build_b.key(), current.policy_a.key(), current.policy_b.key())
            current = self._build_best_responses(current)
            if self.budget.policy_iterations > 0:
                current = self._refine(current)
                self.info.policy_refinement_passes += 1
            after = (current.build_a.key(), current.build_b.key(), current.policy_a.key(), current.policy_b.key())
            if before == after:
                break

        # Report the best-response candidate, not the best A-perspective
        # outlier: both sides' last responses are included, so the result is
        # not simply the opponent's worst build.
        best = current

        self.info.truncated = bool(dropped_builds or truncated_pairs)
        self.info.cache_hits = self.cache.hits
        return MatchupSearchResult(
            outcome=best.outcome,
            build_a=best.build_a,
            build_b=best.build_b,
            policy_a=best.policy_a,
            policy_b=best.policy_b,
            search_info=self.info,
        )

    def _build_best_responses(self, candidate: MatchupCandidate) -> MatchupCandidate:
        builds_a = shortlist_builds(
            self.definition_a,
            self.level,
            self.budget.build_shortlist,
            diversify=self.budget.policy_iterations > 0,
        )
        builds_b = shortlist_builds(
            self.definition_b,
            self.level,
            self.budget.build_shortlist,
            diversify=self.budget.policy_iterations > 0,
        )

        # Side A best build against B's current build and policy.
        best_a: Optional[MatchupCandidate] = None
        best_a_score: Optional[Tuple[float, float, float]] = None
        for build_a in builds_a:
            policy_a = (
                candidate.policy_a
                if build_a.key() == candidate.build_a.key()
                else default_policy(self.definition_a, build_a, self.level)
            )
            outcome = self.simulate(build_a, candidate.build_b, policy_a, candidate.policy_b)
            score = outcome.score_for_a()
            if best_a_score is None or score > best_a_score:
                best_a_score = score
                best_a = MatchupCandidate(outcome, build_a, candidate.build_b, policy_a, candidate.policy_b)
        assert best_a is not None

        # Side B best build against A's new build and policy.
        best_b: Optional[MatchupCandidate] = None
        best_b_score: Optional[Tuple[float, float, float]] = None
        for build_b in builds_b:
            policy_b = (
                best_a.policy_b
                if build_b.key() == best_a.build_b.key()
                else default_policy(self.definition_b, build_b, self.level)
            )
            outcome = self.simulate(best_a.build_a, build_b, best_a.policy_a, policy_b)
            score = outcome.score_for_side("B")
            if best_b_score is None or score > best_b_score:
                best_b_score = score
                best_b = MatchupCandidate(outcome, best_a.build_a, build_b, best_a.policy_a, policy_b)
        assert best_b is not None
        return best_b

    def _refine(self, candidate: MatchupCandidate) -> MatchupCandidate:
        build_a, build_b = candidate.build_a, candidate.build_b
        policy_a = candidate.policy_a
        policy_b = candidate.policy_b
        policies_a = policies_for_build(self.definition_a, build_a, self.level)
        policies_b = policies_for_build(self.definition_b, build_b, self.level)

        for _ in range(self.budget.policy_iterations):
            changed = False

            best_for_a: Optional[PriorityPolicy] = None
            best_a_score: Optional[Tuple[float, float, float]] = None
            for pa in policies_a:
                outcome = self.simulate(build_a, build_b, pa, policy_b)
                score = outcome.score_for_a()
                if best_a_score is None or score > best_a_score:
                    best_a_score = score
                    best_for_a = pa
            assert best_for_a is not None
            if best_for_a.order != policy_a.order:
                changed = True
            policy_a = best_for_a

            best_for_b: Optional[PriorityPolicy] = None
            best_b_score: Optional[Tuple[float, float, float]] = None
            for pb in policies_b:
                outcome = self.simulate(build_a, build_b, policy_a, pb)
                score = outcome.score_for_side("B")
                if best_b_score is None or score > best_b_score:
                    best_b_score = score
                    best_for_b = pb
            assert best_for_b is not None
            if best_for_b.order != policy_b.order:
                changed = True
            policy_b = best_for_b

            if not changed:
                break
        final_outcome = self.simulate(build_a, build_b, policy_a, policy_b)
        return MatchupCandidate(final_outcome, build_a, build_b, policy_a, policy_b)


def search_matchup(
    definition_a: ChampionDefinition,
    definition_b: ChampionDefinition,
    level: int,
    budget: Any = "normal",
    rules: Optional[SimulationRules] = None,
    cache: Optional[SimulationCache] = None,
) -> MatchupSearchResult:
    return MatchupSearcher(
        definition_a,
        definition_b,
        level,
        budget=budget,
        rules=rules,
        cache=cache,
    ).run()
