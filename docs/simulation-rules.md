# Simulation rules

This document describes the exact standstill duel used by the engine. The scenario file is
`data/scenarios/standstill.json`.

## Scenario

- Both side are the same champion level, 1–20.
- Both start at full health and full resource.
- Both stand still, always inside auto-attack range and ability range.
- Every ability cast is assumed to hit the enemy.
- Auto attacks continue automatically; casts pause the auto-attack timer.
- **Melee vs ranged engagement**: if exactly one side is ranged, the melee champion takes
  three auto attacks and one learned ability from the ranged champion before the fight
  starts. If the melee has a learned gap closer, it takes only one auto attack, then the
  gap closer resolves (including its damage/CC) and goes on cooldown. The ranged ability
  also goes on cooldown, pays its cost, and applies its CC from the start of the fight.
  This abstracts the approach without a movement model.
- No items, runes, summoner spells, minions, towers, movement, crits, random dodge rolls
  or damage variance.
- A battle ends when one side dies or the configured maximum duration elapses.
- On timeout, the higher remaining health fraction wins; exact equality is a draw.
- Damage at the same timestamp is resolved before deaths are finalised, so a mutual kill
  is a draw rather than a side-order win.

## Time

- All internal times are integer milliseconds.
- Events sort by `(time, phase, sequence number)`.
- The sequence number is monotonic and is the final tie breaker. Python container order
  never affects results.
- Same-timestamp phases:

| Phase | Event |
|---|---|
| 5 | decision marker |
| 10 | status expiry |
| 15 | cooldown ready |
| 20 | damage-over-time tick |
| 30 | health/resource regeneration |
| 40 | auto attack |
| 50 | cast completion |
| 60 | delayed/periodic effect |
| 70 | shield expiry |

Damage effects at the same timestamp all resolve before the death check. This makes
simultaneous kills draws and removes the arbitrary "side A always resolves first"
advantage at the lethal millisecond.

## Stats

Champion growth uses the non-linear League curve:

```
factor(level) = (level - 1) * (0.7025 + 0.0175 * (level - 1))
stat(level)  = base + growth * factor(level)
```

For example, Garen has 690 + 98 × 17 = 2356 health at level 18. Attack speed is:

```
AS = base_AS * (1 + (AS_growth_pct / 100) * factor(level) + status_bonus_pct / 100)
```

The game's attack-speed ratio is approximated as the champion's base attack speed because the
Data Dragon snapshot does not expose a separate ratio. For the pilot champions this is the
usual case; champions with a distinct ratio would need a future data field.

Levels 19–20 continue the same curve. The snapshot has no separate role-quest stat
bonuses, so results are marked extrapolated and report unspent skill points.

## Basic attacks

- The first attack is scheduled at t = 0.
- Attack interval = `round(1000 / attack_speed)` ms.
- If an attack is due while the attacker is casting or stunned, it is retried immediately
  after the cast or crowd-control effect ends.
- An attack is dodged if the attacker is blinded or the defender has `dodge_autos`.
  A miss deals no damage and applies no on-hit effect.
- On-hit passives, empowered attacks and their attached statuses resolve after the base
  attack damage.
- Empowered-attack abilities (Garen Q, Darius W, Jax W, Malphite W, Renekton W) reset the
  auto-attack timer and schedule an immediate follow-up attack, subject to CC.
- Hits always land otherwise; there is no range or projectile travel model.

## Damage

- Physical damage is reduced by armour, magic damage by magic resist:

```
if resistance >= 0: multiplier = 100 / (100 + resistance)
else:              multiplier = 2 - 100 / (100 - resistance)
```

- True damage ignores resistances.
- Armour shred is a debuff on the defender; flat/% penetration belongs to the attacker
  (Darius E passive is the pilot example).
- Shields absorb damage before health, earliest-expiring shield first.
- Healing is capped at maximum health; overkill is recorded as actual health lost.
- Lifesteal, omnivamp, spell vamp and item effects are not modelled.

## Abilities

- Rank must be learned, unlocked at the champion's current level, off cooldown, and
  affordable.
- Cooldown starts at cast start. Resource is paid at cast start.
- Some abilities have a per-target cooldown (for example Yasuo E), target-status
  requirements (Sejuani E needs four Frost stacks and consumes them), or ammo charges with
  a recharge time (Rumble E, Teemo R at higher levels).
- Cast time delays effect resolution; a cast that is already in progress is not
  interrupted by crowd control (a documented simplification).
- The decision policy chooses a priority order over the caster's active abilities.
  At each decision point it casts the first legal ability that satisfies its hold
  conditions, or waits.
- Ability effects are a fixed data vocabulary: `damage`, `heal`, `shield`, `status`,
  `empower_attack`, `periodic_damage`, `delayed`, `stat_buff`, `resource`,
  `cooldown_reset`.
- Data files cannot execute code; there is no `eval` or expression language.

## Statuses and crowd control

- `stun` / `knockup`: cannot attack or cast.
- `silence`: cannot cast; auto attacks continue.
- `blind`: auto attacks miss.
- `dodge_autos`: incoming auto attacks miss.
- `attack_speed_pct`: modifies attack speed; negative values are slows.
- `*_shred_pct`: reduces the target's armour or magic resist.
- `stat_buff:*`: flat/percentage stat modifiers for a duration.
- `damage_reduction_pct`: reduces all incoming damage by the given percentage.
- `bleed`, `poison`, `frost`, etc.: damage-over-time or stack payloads with level/rank-
  derived per-stack values.
- `add_refresh` stacking adds one stack and refreshes duration; `refresh` extends one
  instance.
- Refreshing a DoT extends its duration but does not currently restart its tick count.
  This is a known simplification.
- Stat buffs that grant maximum health also grant the same amount of current health; on
  expiry health is clamped to the reduced maximum.

## Resources

- Mana and energy abilities check and pay their cost. DDragon regeneration is per 5s;
  the engine restores one fifth per second.
- Fury champions (Renekton pilot) use handler-managed Fury: +5 per attack/ability,
  +20 on Dominus, and 50 Fury empowers the next basic ability.
- Garen, Aatrox, etc. with no resource simply pay zero.

## Death and battle end

- Health reaches zero → dead. If both sides are at zero after a timestamp batch → draw.
- The killing timestamp is recorded as the battle duration.
- If no death occurs by `max_duration_ms` (default 60s), the higher remaining health
  fraction wins; exact equality is a draw.
- The outcome records reason (`A_died`, `B_died`, `both_died`, timeout reasons), event
  count, health, resource and the full event log location.

## Search

- All legal final skill-rank vectors are enumerated: total points `min(level, 18)`, basic
  ranks ≤5 unlocked at levels 1/3/5/7/9, R ranks ≤3 unlocked at 6/11/16.
- The static heuristic shortlists builds; a diversity rule always retains each ability's
  highest-rank variant so a long-cooldown R is not pruned.
- Build pairs are evaluated with default priority policies.
- Each side then takes turns choosing its best build and policy response against the
  other side (coordinate descent/best-response), followed by policy permutation passes.
- Budgets:
  - `fast`: 3 builds/side, default policies, one build-response pass.
  - `normal`: 5 builds/side plus diversity, policy passes.
  - `thorough`: all builds (capped at 64 pairs), three policy passes.
- This is a bounded local search. It reports candidate counts, simulations, cache hits and
  truncation; it does **not** claim a mathematically optimal equilibrium.
- To remove a "last mover" side bias, every duel is searched twice: once with the requested
  A/B assignment and once with the sides swapped.
  - If both assignments agree on the winning champion, the more contested simulation (the
    one where the winner has less health left) is reported.
  - If they disagree, the result is a draw with reason `orientation_split` and the
    disagreement is recorded in `search.symmetry`. No single event log is produced for a
    split result.
  - This makes results invariant to side labels; it is a bounded-search fairness rule, not a
    proof that the matchup is a true draw.
- Result scoring orders by win, then remaining health fraction, then kill time. The same
  order is used by the search and the leaderboard.

## Explicit simplifications

- No movement, spacing, kiting, projectiles, cast interruption, CC chains beyond status
  durations, tenacity, shields from items, lifesteal, or cooldown acceleration.
- No ambient damage, minion aggro, tower shots or role-quest bonuses.
- No crit/dodge random rolls; Jax Counter Strike and Teemo blind are deterministic
  statuses.
- Ability values are curated approximations. Coverage and notes are part of every result.
