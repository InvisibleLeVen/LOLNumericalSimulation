# Mechanics coverage report

Current default snapshot: **Wiki-first 26.23** (`data/patches/26.23`).
Legacy snapshot: **Data Dragon 15.24.1** (`data/patches/15.24.1`).

## Wiki 26.23 first pass

All 76 roster champions have:

- base stats, resource and range type parsed from `Module:ChampionData/data`;
- Q/W/E/R values, cooldowns, cast times and damage types parsed from
  `Template:Data <Champion>/<Ability>`;
- commonly-patterned passives and on-hit effects parsed heuristically.

Every champion is currently `coverage: approximate` / `level1_complete: false`.
The following still need hand review:

- multi-part and conditional abilities (Aatrox Q, Riven Q, K'Sante forms, etc.);
- forms/transformations (Gnar, Jayce, K'Sante, Udyr);
- pets and summons (Yorick, Heimerdinger, etc.);
- passive state machines (Fiora vitals, Darius bleed details, Jax stacks, etc.);
- per-target cooldowns, charges and recast rules that are not in the simple fields;
- conditional CC/damage clauses ("if", "empowered", "outer edge", "at 2 stacks").

See `docs/wiki-data.md` for the importer and revision-pinning scheme.

## Legacy 15.24.1 hand-reviewed kits

The following table documents the older pilot/manual review. These values are not used by
the default 26.23 snapshot, but the snapshot remains for regression/history.

## Hand-reviewed level-1 kits (legacy 15.24.1)

| Champion | Coverage | Level-1 mechanics | Known approximations |
|---|---|---|---|
| Trundle | partial | Q empowered attack + AD swing, W attack speed, E pillar (no combat effect), passive heal-on-death (no minions) | Passive irrelevant in a 1v1; E slow has no standstill effect |
| Garen | partial | Q empowered silence, W shield, E 8-tick spin, R true damage (R locked at level 1) | Perseverance out-of-combat regen, tenacity, crit interactions |
| Malphite | partial | Granite Shield at start, Q damage/slow, W empowered damage, E attack-speed slow, R knock-up (R locked at level 1) | Shield recharge and W passive armour amplification |
| Darius | partial | Bleed stacks, Q damage/heal/bleed, W empowered slow, E armour penetration, Noxian Might on fifth stack | E pull; Noxian Might full-stack rider; bleed refresh ticks |
| Teemo | ranged | Passive on-hit poison, Q damage/blind, R (locked at level 1), W no combat effect | Stealth; traps treated as direct hits |
| Jax | partial | Passive AS stacks, Q damage/dash, W empowered magic, E dodge + delayed stun, R locked at level 1 | Dash movement abstracted by pre-combat rule |
| Renekton | partial | Fury, empowered Q/W/E, W stun, E dash, R locked at level 1 | Fury rates and empowered multipliers are simplified |
| Shen | partial | Ki Barrier, Q magic/max-HP damage, W dodge, E dash/taunt | R ally-only; empowered Q simplified |
| Rengar | partial | Q empowered attacks + AS, W damage, E damage/slow; Q/W/E cooldowns corrected to 6/16/10s | Ferocity empowerment and W grey-health healing not modelled |
| Vayne | ranged | Q empowered auto, W Silver Bolts every third hit (handler), E damage | Condemn wall stun (no terrain); passive MS |
| Yasuo | partial | Q damage, E dash with 5s per-target cooldown, W no combat effect | Flow shield and Wind Wall projectile blocking |
| Sejuani | partial | Q knock-up dash, W damage + Frost, E requires/consumes 4 Frost and stuns | Icebreaker frozen-mark damage; Frost Armor approximated |
| Rumble | partial | Q 12-tick flamethrower, W shield, E two-charge harpoon with recharge | Heat/Danger Zone/Overheat |

## Approximate first pass

The other **63** roster champions have an auto-generated level-1 overlay:

- rank-1 damage/heal/shield/CC/attack-speed values extracted from the structured
  Meraki/Wiki snapshot;
- common dashes auto-detected;
- complex passives and multi-hit mechanics marked in per-champion notes rather than guessed;
- `coverage: approximate`, `level1_complete: false`.

They participate in the all-roster level-1 pass but are shown as `approximate` in every
result and in the HTML report. They must be hand-reviewed before the level-1 ranking is
considered final.

## Melee-vs-ranged engagement rule

When exactly one side is classified ranged:

- the ranged champion gets three auto attacks and one learned ability before the melee
  champion reaches it;
- if the melee has a learned gap closer, it takes only one auto attack, then the gap
  closer resolves (damage/CC included) and goes on cooldown;
- the ranged ability goes on cooldown and its CC applies from the start of the fight;
- both ranged and melee continue normally after the engagement.

Classification uses `mechanics.combat_range_type` (derived from attack range when absent).
The pre-combat ability is the ranged champion's learned level-1 ability.

## Cross-cutting simplifications

- No items, runes, summoner spells, minions, towers, movement or positioning.
- Every ability hits; no projectiles, cast interruption or tenacity.
- No random crit/dodge/damage variance.
- Attack-speed ratio approximated as base attack speed.
- Skill-build enumeration uses standard 5/5/5/3 rank limits and unlock levels.
- DoT refresh extends duration but does not restart the tick count.
- Level 19–20 reuse the level-18 growth curve; unspent points are reported.
- Effect values are hand-curated or auto-extracted approximations, not frame-audited data.

## Expanding coverage

1. Add/repair the champion in `data/curated/15.24.1/level1_manual.json` (or the pilot
   overlay) with rank-1 Q/W/E effects and passives.
2. Put state machines that cannot be expressed with the effect vocabulary in
   `src/topduel/champions/custom/<champion>.py` and register the handler.
3. Set `coverage` and `level1_complete`, and list remaining simplifications in notes.
4. Add mechanics tests and a regression matchup.
5. Run `bin/topduel validate-data` and the full unittest suite.
