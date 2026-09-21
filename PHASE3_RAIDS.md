# SpryteAI Phase 3 — Cross-Platform Community Raids

Schema: `2026-09-20-clean-v9`

## Player flow

Discord:
1. Open PokéNav → **🔥 Raids**.
2. Join with the trainer's currently selected healthy Pokémon.
3. Press **Attack**. Attacks have a short cooldown and use one of that Pokémon's damaging moves.
4. The same persistent boss HP is visible to every Discord/Twitch participant.

Twitch:
- `!raid` or `!raid status`
- `!raid join`
- `!raid attack`

## Admin flow

- `/raid-admin start species:<name> level:<5-100> duration_minutes:<5-180>`
- `/raid-admin end`

PokéNav setup now creates/configures `#pokemon-raids` in addition to the PokéNav, PvP and Gym channels.

## Persistence

New tables:
- `community_raids`
- `community_raid_participants`
- `community_raid_actions`
- `community_raid_rewards`

Raid boss HP and every participant/action are written transactionally. One active raid is allowed per community.

## Battle behavior

- Boss has four phases based on remaining HP (>75%, 51-75%, 26-50%, <=25%).
- Later phases increase retaliation damage.
- Each attack uses one of the participant Pokémon's damaging moves and its persisted stats.
- The boss counterattack reduces that Pokémon's real `battle_hp`.
- Fainted Pokémon cannot keep attacking; heal/select another Pokémon and rejoin.
- Four-second attack cooldown prevents button/chat spam.

## Victory rewards

Every participant is rewarded once. Reward size includes a participation base plus a damage-share bonus.

A cleared raid grants:
- Credits
- World Materials
- species mastery `raid_win`
- Pokémon raid-victory memory
- Pokémon bond XP
- community Research/activity and raid count

## OBS

The existing authenticated Pokémon browser overlay now understands `raid` payloads. During a raid it can display:
- boss artwork
- boss name
- phase
- live HP/max HP
- latest attack summary
- remaining raid time

## Pre-release database behavior

This build is still intentionally destructive while SpryteAI has no production users. The authoritative schema is now `db/schema_v9_clean.sql`. A database marked with an older clean schema will be rebuilt automatically by `database.py` on startup.

Manual reset:

```bash
./scripts/apply_clean_v9.sh --yes-reset
```
