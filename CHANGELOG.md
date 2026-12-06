# Changelog

## 2026-12-06 — Feature controls and documentation

- Added an explicit feature manifest for startup extension loading.
- Added deployment-level feature switches and dependency-aware feature ordering.
- Added the owner-only Operations panel for extensions, services, command sync, and bot restart/stop controls.
- Added feature-manifest and operations unit tests.
- Consolidated current project documentation under docs/ and removed superseded root documents and obsolete HUD patch artifacts.

## 2026-09-20 — Clean-v8.1 wallet schema hotfix

- Fixed schema ordering that attempted to analyze player_wallets before it was created.
- Bumped the authoritative pre-release schema marker to 2026-09-20-clean-v8.1 at that point in the project history.
- Added validation for critical relations instead of trusting only the schema marker.
- Made a missing critical relation trigger the pre-release schema rebuild.

The current schema has since advanced to clean-v9. See [Architecture and data](docs/ARCHITECTURE.md) for the current behavior and its destructive-reset warning.

## 2026-09 — Modernization

### Runtime and architecture

- Migrated active slash commands to cog-native discord.app_commands.
- Moved extension loading and command sync into setup_hook().
- Removed active-cog imports from main.py and introduced services.py for shared services.
- Added clean database shutdown and rotating application logs.

### Database

- Replaced class-global lazy pool behavior with a single managed asyncpg pool.
- Added schema bootstrap for botconfig, serverconfig, and users.
- Added parameterized database helpers and transactional multi-step writes.
- Preserved legacy duplicate rows instead of destructively migrating them; rank and leaderboard reads deduplicate them logically.

### Credits

- Fixed sender transfers writing to LastReceived and TimesReceived.
- Fixed transfer-window counter reset behavior.
- Made sender/receiver balance updates part of one transaction with row locks.
- Made daily claims transactional.

### Experience

- Fixed cooldown arithmetic that previously wrapped at 60 seconds.
- Made the cooldown check and XP award one PostgreSQL update.
- Updated Pillow usage and removed shared temporary rank-card files.
- Avatar downloads now use Discord.py's asynchronous asset API.

### Commands and moderation

- Added missing responses and error handling to several general commands.
- Added division-by-zero handling to /calc.
- Restricted /say and /repeat and disabled mass mentions from their payloads.
- Hardened promote/demote/kick/ban/mute workflows around role hierarchy and permissions.
- Removed expensive Muted-role creation from the message listener.

### Security and deployment

- Removed credentials from distributed config, source, and SQL data.
- Added .env.example and .gitignore.
- Replaced hard-coded startup directory with a portable script.
- Updated dependency pins in requirements.txt.

## 2026-09-12 — Multi-community support

- Added PostgreSQL community_id tenancy and Discord guild bindings.
- Added per-community JSONB config overrides, feature flags, and config history.
- Added platform-neutral community players and Discord/Twitch identity linking.
- Added per-community Twitch broadcaster OAuth/EventSub with one shared SpryteAI bot identity.
- Added Twitch Pokécord commands: !catch, !pokemon, !list, and !dex.
- Added one independent wild Pokémon scheduler and capture lock per community.
- Scoped Pokémon ownership, selection, and indexes by community.
- Added /community config-show, config-set, config-reset, and feature.
- Made /community setup persist generated role/channel/category IDs to that community's database override.
- Made persistent self-role component IDs guild-specific.
- Added official artwork links to Twitch spawn announcements for chat viewers.

Earlier rebrand and clean-v8 notes are retained in [Historical migration notes](docs/LEGACY_MIGRATIONS.md).
