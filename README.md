# SpryteAI

SpryteAI is a multi-community Discord + Twitch bot with a shared Pokémon RPG, PokéNav UI, community automation, Twitch integration, OBS Pokémon overlay support, persistent battles, Gym challenges, world progression, facilities, outbreaks, and a shared Discord/Twitch player identity model.

## This is the full current source tree

This package is intended to replace the partial patches used during development. It includes every active cog needed by the current build, including PokéNav, Pokécord, Twitch, World administration, Community setup, Invite tracking, Stream commands, moderation/admin utilities, and listeners.

The retired `BankCommands.py` and `TrainerCommands.py` cogs are intentionally not included. PokéNav is now the player-facing surface for those systems.

## Configuration

The archive intentionally does **not** contain your live `config/config.json`, `.env`, Twitch token store, or other secrets.

If you are replacing an existing SpryteAI folder, keep your current:

```text
config/config.json
.env
```

For a fresh install:

```bash
cp config/config.example.json config/config.json
```

Then fill in the required Discord, PostgreSQL, Twitch, and deployment values.

## Database

This build uses the clean pre-release schema:

```text
2026-09-20-clean-v8.1
```

`database.py` will automatically rebuild an unmarked or incompatible pre-release schema to clean-v8 at startup. You can also reset manually with:

```bash
./scripts/apply_clean_v8.sh --yes-reset
```

The script reads PostgreSQL host, port, database, user, and password from `config/config.json`. It does **not** create a backup. If the target database does not exist, it attempts to create it using the configured PostgreSQL role.

## Start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

Then initialize the Discord UI with:

```text
/pokenav setup create_missing:true
```

PokéNav can create/use separate channels for the persistent UI, PvP battle logs, and Gym battle logs.

## Primary player experience

```text
🛰️ PokéNav
├── 🌍 World
├── 🛒 Poké Mart
├── ⚔️ Battle Center
├── 🏆 Pokémon League
└── 🎒 Trainer
```

PvP and Gym choices are made through personal/ephemeral controls while battle progress is logged publicly to the configured battle and Gym channels.

## Twitch / OBS

See `TWITCH_SETUP.md`. The Pokémon OBS overlay server is provided by `utils/overlay.py` and supports community-specific authenticated overlay URLs.

## Active cogs

See `ACTIVE_COGS.md` for the exact active cog set included in this package.
