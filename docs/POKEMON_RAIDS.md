# Pokémon, PokéNav, and raids

## Pokécord

The current build includes:

- Native /pokemon slash-command group with 23 subcommands.
- Autocomplete for Pokémon UIDs and items.
- Button-based collection paging and sorting.
- Mostly ephemeral personal-management commands.
- Interactive trade acceptance and battle-move buttons.
- Cached asynchronous PokéAPI access and official artwork.
- Offline-safe evolution-item shop with current-price enrichment.
- Autonomous spawning with retry and channel-resolution diagnostics.
- Catch Pokémon button with a private name-entry modal.
- Transactional catches and trades backed by PostgreSQL.

Configure pokecord.spawn_channel_id in config/config.json before relying on automatic spawns. Each community has independent spawns, collections, selections, Pokédex, inventory, badges, and odds. Twitch and Discord share a community's active spawn and capture lock.

## PokéNav setup

Run /pokenav setup create_missing:true to configure or create:

- #pokemon-pokenav
- #pokemon-battles
- #pokemon-gyms
- #pokemon-raids

PokéNav is the player interface for World, Poké Mart, Battle Center, League/Gyms, and Trainer features. Player navigation is private; configured battle and Gym logs are public.

## Community raids

Raids are shared between Discord and Twitch within one community.

Players can join with their currently selected healthy Pokémon and attack the shared boss. Discord players use PokéNav → Raids; Twitch chat supports:

- !raid or !raid status
- !raid join
- !raid attack

A community administrator starts or ends a raid with /raid-admin start species:<name> level:<5-100> duration_minutes:<5-180> and /raid-admin end.

One active raid is allowed per community. Boss HP, participants, actions, and rewards are persisted transactionally. The boss has four HP-based phases; later phases retaliate more strongly. Attacks use the participant Pokémon's persisted moves/stats and reduce its real battle HP. Fainted Pokémon cannot continue attacking; heal or select another Pokémon and rejoin. A short attack cooldown limits spam.

Each participant receives a one-time reward. A win grants Credits, World Materials, species mastery, raid-victory memory, Pokémon bond XP, and community Research/activity and raid count.

The authenticated Pokémon browser overlay can display raid artwork, boss name, phase, live HP, latest attack summary, and remaining time.
