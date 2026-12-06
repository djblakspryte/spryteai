# SpryteAI

SpryteAI is a Discord bot with community-scoped Pokémon features, Twitch integration, an OBS overlay, The Isle player telemetry, and owner runtime controls.

## Current status

The database code currently targets schema 2026-09-20-clean-v9. SpryteAI is still marked pre-release in the database bootstrap. Read the database warning in [Architecture and data](docs/ARCHITECTURE.md) before pointing it at any database that contains data you need.

## Run a development instance

1. Use Python 3.13 and create/activate a virtual environment.
2. Install dependencies with `pip install -r requirements.txt`.
3. Create your local config from config/config.example.json and set your Discord token, database connection, guild IDs, and any integrations you intend to test.
4. Keep credentials in local, ignored configuration and environment files. Never commit secrets.
5. Use a dedicated development database. The current schema bootstrap can drop and recreate the public schema when its schema marker or required relations are wrong.
6. Start the bot from the project root with `./startup.sh` on macOS/Linux, or `python main.py` from an activated environment.

The bot uses setup commands to create community-specific Discord channels and roles. Review [Operations](docs/OPERATIONS.md), [Pokémon and raids](docs/POKEMON_RAIDS.md), and [Twitch setup](docs/TWITCH_SETUP.md) before enabling those features.

## Documentation

- [Architecture and data model](docs/ARCHITECTURE.md)
- [Feature switches and runtime operations](docs/OPERATIONS.md)
- [Pokémon, PokéNav, and raids](docs/POKEMON_RAIDS.md)
- [Twitch integration setup](docs/TWITCH_SETUP.md)
- [Historical migration notes](docs/LEGACY_MIGRATIONS.md)
- [Changelog](CHANGELOG.md)

The source of truth for which extensions load at startup is features.py. The docs in the root that retain older filenames are short pointers to the consolidated guides.
