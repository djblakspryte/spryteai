# SpryteAI Clean Pre-Release Architecture v8

This build intentionally drops backward compatibility. SpryteAI is not in public use yet, so v8 replaces the historical migration chain with one authoritative schema and treats PokéNav as the primary player interface.

## What changed

- `database.py` no longer runs the v1-v7 migration chain.
- `db/schema_v8_clean.sql` is the single authoritative database definition.
- Existing non-v8 schemas are rejected at startup instead of silently migrated.
- `db/reset_pre_release_v8.sql` performs the destructive pre-release reset.
- Pokémon UID allocation is keyed by `(community_id, player_id)` rather than globally by Discord/player ID.
- Pokédex, inventory, and Gym badges now use explicit `community_id` + `player_id` columns instead of legacy `ServerID` / `UserID` names.
- Legacy serialized `users.pokedex` and `users.pokecord_items` columns are not retained.
- The duplicate-user archive/migration-only tables are not retained.
- Community/player foreign keys now protect Pokémon, inventory, Pokédex, badges, mastery, wallets, and World Materials from crossing tenant boundaries.
- Pokémon Credits now live in `player_wallets`, so Discord and linked Twitch identities share one economy. Gym rewards, PvP transfers, releases, Poké Mart purchases, and future slots use this wallet.
- PokéNav remains the unified player-facing UI for World, Mart, Battle Center, League/Gyms, and Trainer data.
- `TrainerCommands.py` is removed because the Trainer portion of PokéNav replaces it.
- `BankCommands.py` is removed so Pokémon/slots do not split currency between two wallet systems.
- `WorldCommands.py` is reduced to `/world-admin` and only retains world administration/event controls.

## Canonical identity model

```text
Community
  ├── Discord guild binding(s)
  ├── Twitch broadcaster binding
  └── Players
       ├── Discord identity
       └── Twitch identity

Player
  ├── Pokémon collection
  ├── Pokédex
  ├── Inventory
  ├── Gym badges
  ├── species mastery
  ├── Credits wallet
  └── World Materials
```

Discord and Twitch IDs are account identities. Pokémon systems use the community/player boundary.

## Clean install / reset

Stop SpryteAI first.

From the project root:

```bash
./scripts/apply_clean_v8.sh --yes-reset spryteai_data
```

The script first creates a PostgreSQL custom-format backup, then resets the public schema using `db/reset_pre_release_v8.sql`.

If your PostgreSQL connection is a DSN, pass it as the second argument instead of `spryteai_data`.

Manual equivalent:

```bash
pg_dump -Fc spryteai_data > spryteai-pre-clean-v8.dump
psql -d spryteai_data -v ON_ERROR_STOP=1 -f db/reset_pre_release_v8.sql
rm -f cogs/commands/TrainerCommands.py cogs/commands/BankCommands.py
```

Then restart SpryteAI and run your command sync. Configure the UI with:

```text
/pokenav setup create_missing:true
```

## Important

`reset_pre_release_v8.sql` drops the entire `public` schema of the selected database. Only run it against the dedicated SpryteAI development database.

The bot will refuse to start against the old v1-v7 schema. This is deliberate: while the project is pre-release, schema mistakes should fail loudly rather than accumulate more compatibility layers.

## Current UI policy

PokéNav is the normal user path:

```text
🛰️ PokéNav
├── 🌍 World
├── 🛒 Poké Mart
├── ⚔️ Battle Center  → public configured battle-log channel
├── 🏆 Pokémon League → public configured Gym-log channel
└── 🎒 Trainer
```

The public PokéNav panel is shared. Individual navigation and choices remain ephemeral. Battle and Gym sessions are routed to their configured public channels.


## Pre-release automatic schema reset

This build treats clean-v8 as authoritative. On startup, if the configured database has no `schema_meta` marker or reports a different schema version, `database.py` automatically drops and recreates the `public` schema using `db/schema_v8_clean.sql`. This is intentionally destructive and is appropriate only while SpryteAI has no production users. The reset script also verifies the marker after applying SQL.
