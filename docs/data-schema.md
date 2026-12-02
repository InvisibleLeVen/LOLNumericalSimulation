# Data schema and provenance

The simulator only reads audited files under `data/patches/<patch>/`. Raw downloads are
archived under `data/raw/<patch>/` and are never loaded at battle time.

## Snapshot directory

```text
data/patches/<patch>/
├── manifest.json
├── top_roster.json
├── items.json              # reserved; empty in v1
└── champions/<champion-id>.json
```

- `manifest.json` records patch, source URLs, raw file hashes/sizes, generated timestamp,
  engine compatibility, counts, validation status, the aggregate `data_hash` and notes.
- `top_roster.json` records the versioned regular/occasional roster with per-champion
  coverage and an `implemented` flag.
- `champions/<id>.json` is the normalized champion definition.

The aggregate `data_hash` is SHA-256 over sorted `(relative champion path, file bytes)` plus
`top_roster.json`. It is the data component of every result cache key.

## Champion document

```json
{
  "patch": "15.24.1",
  "champion_id": "Garen",
  "display_name": "Garen",
  "title": "The Might of Demacia",
  "schema_version": 1,
  "stats": {
    "health": {"base": 690, "growth": 98, "growth_formula": "lol_nonlinear_v1"},
    "mana": {"base": 0, "growth": 0, "growth_formula": "lol_nonlinear_v1"},
    "armor": {"base": 38, "growth": 4.2, "growth_formula": "lol_nonlinear_v1"},
    "magic_resist": {"base": 32, "growth": 1.55, "growth_formula": "lol_nonlinear_v1"},
    "attack_damage": {"base": 69, "growth": 4.5, "growth_formula": "lol_nonlinear_v1"}
  },
  "resource": {
    "type": "none",
    "hp_regen_5s": {"base": 8, "growth": 0.5},
    "resource_regen_5s": {"base": 0, "growth": 0}
  },
  "attack": {
    "range": 175,
    "base_attack_speed": 0.625,
    "attack_speed_growth_pct": 3.65
  },
  "passive": {"name": "...", "description": "...", "effects": []},
  "abilities": {
    "Q": {
      "key": "Q",
      "ability_id": "GarenQ",
      "name": "Decisive Strike",
      "description": "...",
      "max_rank": 5,
      "unlock_levels": [1, 3, 5, 7, 9],
      "cast_time_ms": 250,
      "cooldown_ms": [8000, 8000, 8000, 8000, 8000],
      "cost": [0, 0, 0, 0, 0],
      "effects": [],
      "ai": {},
      "tags": [],
      "active": true,
      "per_target_cooldown_ms": 0,
      "requires_target_status": null,
      "requires_target_stacks": 0,
      "consumes_target_stacks": false,
      "max_charges": 1,
      "charge_recharge_ms": 0
    }
  },
  "mechanics": {
    "handler": null,
    "coverage": "partial",
    "level1_complete": false,
    "combat_range_type": "melee",
    "gap_closer_abilities": ["Q"],
    "notes": [],
    "unmodelled": []
  },
  "provenance": [
    {
      "field": "stats",
      "source": "Data Dragon 15.24.1 championFull.json",
      "verified": true,
      "notes": "..."
    }
  ]
}
```

### Units and conventions

- All times are milliseconds.
- Cooldowns, costs and effect amount lists are indexed by **ability rank** (1-based).
- `unlock_levels[n-1]` is the champion level required for rank `n`.
- `growth_formula` is `lol_nonlinear_v1`.
- Effects that target the caster by default: `heal`, `shield`, `empower_attack`,
  `stat_buff`, `resource`, `cooldown_reset`. Damage, status and periodic-damage effects
  default to the enemy. An explicit `"target": "self" | "enemy"` overrides this.
- Rank-varying scalars may be lists (for example `duration_ms`, `params.pct`,
  `mods.flat`, scaling `ratio`).
- `combat_range_type` is `melee` or `ranged`; `gap_closer_abilities` lists learned
  abilities that count for the pre-combat engagement rule.
- `per_target_cooldown_ms`, `requires_target_status`/`requires_target_stacks`,
  `consumes_target_stacks`, `max_charges` and `charge_recharge_ms` express multi-cast,
  stack-gated and ammo abilities.
- No field is ever evaluated as code.

## Effect vocabulary

| Type | Important fields | Notes |
|---|---|---|
| `damage` | `damage_type`, `amount`, `scaling`, `target` | physical/magic/true |
| `heal` | `amount`, `scaling` | capped at max health |
| `shield` | `amount`, `duration_ms`, `scaling` | absorbs before health |
| `status` | `status`, `duration_ms`, `params`, `max_stacks`, `stacking`, `dot` | fixed status ids |
| `empower_attack` | `amount`, `damage_type`, `scaling`, `on_hit_status`, `on_hit_effects` | consumed by next auto |
| `periodic_damage` | `amount`, `damage_type`, `interval_ms`, `ticks` | fixed scheduled ticks |
| `delayed` | `delay_ms`, `effects` | nested effects |
| `stat_buff` | `mods`, `duration_ms` | `{stat, flat, percent}` |
| `resource` | `amount` | restores mana/energy/fury |
| `cooldown_reset` | `ability` | resets a cooldown |

Status ids include hard CC (`stun`, `knockup`), `silence`, `blind`, `dodge_autos`,
`attack_speed_pct`, `armor_shred_pct`, `damage_reduction_pct`, `stat_buff:*` and
damage-over-time/stack ids such as `bleed`, `poison` and `frost`.

Scaling stat names include `attack_damage`, `bonus_attack_damage`, `ability_power`,
`max_health`, `current_health`, `missing_health`, `missing_health_fraction`,
`target_max_health`, `target_missing_health`, `target_missing_health_fraction`,
`target_status_stacks`, `armor`, `magic_resist` and `level`. A scaling entry may use
`"mode": "add"` (default) or `"mode": "multiply"` (for per-stack execute bonuses).

Damage-over-time payloads use:

```json
{
  "damage_type": "physical",
  "amount": 12,
  "scaling": [{"stat": "level", "ratio": 1.0}],
  "tick_interval_ms": 1000,
  "ticks": 5
}
```

The amount is the **total per stack** over the listed ticks; the engine divides it across
ticks.

## Provenance and verification

Each champion has field-group provenance records. A snapshot also records source files and
hashes in `manifest.json`. Provenance covers:

- verified: display metadata, base stats, growth, cooldowns, costs, ranks;
- hand-reviewed: seven pilot champions and six additional level-1 kits
  (`coverage: partial`);
- auto-extracted first pass: 63 champions (`coverage: approximate`) built from the Meraki
  structured snapshot, pending 15.24.1 diff review;
- ability/passive effects are data, not code.

The validator checks required fields, positive stats, rank curves, unlock lengths, known
effect types, damage types, DoT intervals, handlers, coverage values, provenance presence,
the manifest hash and per-roster champion files. Missing data is an error; `stats_only`
coverage is a warning and excludes the champion from official rankings.

## Result fields

Duel results add `reported_orientation` (`forward`, `reverse` or `split`) and
`search.symmetry`, which records the winner found under each side assignment. A `split`
result is reported as a draw with reason `orientation_split`; the underlying forward and
reverse summaries remain available for audit.

## Import flow

1. Archive `championFull.json` for a pinned Data Dragon version under `data/raw/<patch>/`.
2. Update the roster source and curated mechanics overlay.
3. Run `bin/topduel import-data`; it normalizes stats/metadata, merges curated effects,
   writes champion files, roster and manifest, and computes `data_hash`.
4. Run `bin/topduel validate-data`; only then run simulations.

Data Dragon 15.24.1 is used because 16.x currently reports zero attack-damage growth for
all champions. The importer refuses to silently generate such a snapshot unless the raw
data is complete.
