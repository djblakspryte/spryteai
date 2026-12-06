# Architecture and data

## Runtime

One SpryteAI process can serve multiple Discord communities and their linked Twitch broadcasters. Community data is separated by community_id. See [Operations](OPERATIONS.md) for startup feature switches and the active extension manifest.

## Community and player identity

Each Discord guild is bound to a community. A Twitch broadcaster can be linked to that community; the deployment shares one SpryteAI Twitch bot identity.

Players are platform-neutral and scoped to a community:

- Discord user IDs remain positive player IDs to preserve ownership.
- Twitch-only viewers receive negative internal player IDs.
- A community-bound /twitch link code merges a Twitch player into the Discord player in that same community.
- The merge preserves Pokémon, Pokédex entries, inventory, Gym badges, and the UID allocator.
- A link code issued in one community cannot be consumed in another.

Pokémon queries use the community/player boundary. Each community has independent spawn state and scheduler, capture lock, Pokémon collection, selected Pokémon, Pokédex, inventory, Gym badges, rarity weights, spawn channel/timing, and contributor storage role.

## Configuration

config/config.json provides deployment defaults. Community-specific JSONB overrides are stored in communities.config and deep-merged over those defaults at runtime. The community setup flow saves generated IDs to that community's override rather than rewriting deployment configuration.

Community administrators can change safe settings through /community config-show, /community config-set, /community config-reset, and /community feature. Editable paths are limited to:

- community.*
- streaming.*
- pokecord.*
- twitch.chat.*
- twitch.discord.*

Secrets, tokens, passwords, Client IDs, and OAuth redirect settings remain deployment-controlled. Configuration changes are recorded in community_config_history.

Community feature switches include pokecord, twitch, and streaming. Disabling Pokécord stops that community's spawn scheduler; disabling Twitch disconnects that community's EventSub sockets without affecting other communities.

## Database schema and deployment warning

The current authoritative schema is 2026-09-20-clean-v9 in db/schema_v9_clean.sql. The database bootstrap in database.py is explicitly pre-release and destructive: if the schema marker is missing or differs, or a required relation is missing, startup drops and recreates the public schema.

That behavior deletes all data in the selected public schema. The clean-v9 installer also performs a destructive schema reset. Do not point this build at a database containing data you need. Use a dedicated development database, take a verified backup before schema work, and establish a data-preserving migration plan before any production database is used. The historical clean-v8 reset instructions are obsolete; see [Historical migration notes](LEGACY_MIGRATIONS.md).

The schema design enforces community boundaries for Pokémon, inventory, Pokédex, badges, mastery, wallets, and World Materials. Discord and Twitch identities are account identifiers; game state is owned by a community-scoped player.
