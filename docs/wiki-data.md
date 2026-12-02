# Wiki-first data snapshot

The current default snapshot is built from the League of Legends Wiki, pinned by MediaWiki
revision ID and timestamp.

## Sources

| Data | Wiki page | Notes |
|---|---|---|
| Base stats, resource, range type, skill names | `Module:ChampionData/data` | revision-pinned; `changes` field records the patch label (e.g. `V26.23`) |
| Ability values, cooldown, cast time, damage type | `Template:Data <Champion>/<Ability>` | one template per ability; redirects resolved by the MediaWiki API |
| Passives | `Template:Data <Champion>/<Passive>` | parsed where possible; complex state machines flagged |

The raw API responses and exact revision IDs are stored under `data/raw/wiki/26.23/`.
`data/patches/26.23/manifest.json` records the module revision, every ability-template
revision, source URLs and file hashes.

Example: Gnar Q (`Template:Data Gnar/Boomerang Throw`) currently specifies:

```
Physical Damage: 5 / 45 / 85 / 125 / 165 (+ 135% AD)
Cooldown: 16 / 14.5 / 13 / 11.5 / 10
Cast time: 0.25
Slow: 15 / 20 / 25 / 30 / 35% for 2 seconds
```

The snapshot therefore uses `5 + 135% AD` at rank 1 (not the stale Meraki `125% AD`).

## Parser

`tools/import_wiki.py` parses the common Wiki template grammar:

- `{{ap|5 to 165}}` -> rank list `5, 45, 85, 125, 165`;
- `{{ap|16 to 10}}` -> cooldown seconds list, converted to milliseconds;
- `{{fd|0.25}}` -> cast time;
- `{{as|(+ 135% AD)}}` -> scaling entries (`attack_damage`, `bonus_attack_damage`,
  `ability_power`, target max/current/missing health, self health, armour, etc.);
- `{{st|Label|value|Label2|value2}}` -> leveling groups;
- descriptions -> damage type, hard CC, dashes and active/passive classification.

Anything it cannot resolve (for example `{{#var:...}}` formulas, multi-part abilities,
forms, conditional bonuses) is recorded in the champion's `mechanics.notes` and remains
`coverage: approximate`. It is not guessed.

## Version labels

The Wiki data module labels Gnar's current data as `V26.23`. Data Dragon's public API and
CommunityDragon may expose a different version string for the same client patch; the
snapshot records both the Wiki revision and the patch label rather than assuming they are
interchangeable.

## Reproduce

```bash
PYTHONPATH=src python3 tools/import_wiki.py \
  --patch 26.23 \
  --roster data/roster/top_roster_source_26.23.json \
  --raw-dir data/raw/wiki/26.23 \
  --out data/patches/26.23
```

Then validate and simulate:

```bash
bin/topduel validate-data --patch 26.23
bin/topduel matchups --patch 26.23 --level 1 --pool all --budget fast
```

## Limits

- Wiki is community-maintained. Revision pinning makes a run reproducible, but a hand
  review is still required before calling a mechanic exact.
- Ability descriptions are not a formal grammar; the parser covers common patterns and
  flags the rest.
- Forms, transformations, pets and conditional/multi-cast behaviour need champion-specific
  handlers and are intentionally left out of the first pass.
- Passive auto-parsing is deliberately conservative. Only clearly patterned passives are
  applied (for example Jax stacks, Malphite shield, Darius bleed, Sejuani Frost); most
  passives remain empty and must be hand-reviewed. A level-1 board built from this snapshot
  is therefore a first pass and can be biased toward champions whose passive parsed.
- The existing 15.24.1 snapshot is kept for regression/history; the Wiki 26.23 snapshot is
  the new default.
