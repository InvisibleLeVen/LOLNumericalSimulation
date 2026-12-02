# ADR 0003: Bounded best-response search instead of exhaustive equilibria

## Status

Accepted.

## Context

Abilities come off cooldown multiple times, resource/health thresholds matter, and both
sides' choices interact. A full simultaneous-action game tree is intractable, and even
enumerating all Q/W/E orderings once does not capture repeated casts. Claiming a global
optimum would be misleading.

## Decision

- Enumerate all legal final skill builds for the level.
- Shortlist builds with a static per-cast value heuristic, but always retain each ability's
  highest-rank variant.
- Evaluate build pairs with default priority policies.
- Let each side take turns choosing its best build and policy response against the other
  side, then run policy permutation passes at the resulting pair.
- Record candidate counts, simulations, cache hits and truncation in every result.
- Present the output as "best strategy found within this budget", not a Nash equilibrium or
  mathematical optimum.

Budgets (`fast`, `normal`, `thorough`) scale shortlist width, policy passes and pair caps.
The scoring order (win, then remaining health fraction, then kill time) is shared by search
and leaderboard.

## Consequences

- Practical runtimes for a round robin.
- Honest reporting of truncation and search effort.
- Results are deterministic and reproducible for a fixed budget.
- Better builds/policies may be found later; regression fixtures pin current behaviour and
  must be intentionally updated when the search changes.
