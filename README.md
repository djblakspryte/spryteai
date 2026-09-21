# SpryteAI — Current Pre-Release Build

This is the complete SpryteAI bot with PokéNav, cross-platform Pokémon play, progressive Gym battles, World/Facility systems, Poké Mart, Twitch integration, OBS overlay support, and **Phase 3 Community Raids**.

## Schema

`2026-09-20-clean-v9`

SpryteAI is still pre-release. The bot automatically rebuilds an older/unmarked development schema to the authoritative `db/schema_v9_clean.sql` definition.

## PokéNav channels

`/pokenav setup create_missing:true` configures/creates:
- `#pokemon-pokenav`
- `#pokemon-battles`
- `#pokemon-gyms`
- `#pokemon-raids`

## Phase 3

See `PHASE3_RAIDS.md`.

## Important

The distribution intentionally excludes `config/config.json` and `.env`. Keep your existing credentials/config when replacing your project directory.
