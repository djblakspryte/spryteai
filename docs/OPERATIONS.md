# Feature switches and runtime operations

## Startup manifest

features.py is the source of truth for active Discord extensions. Register new cogs there under the appropriate feature. Helpers in cogs/ do not need to be registered unless they expose an extension setup function.

The core feature always loads. Optional features are:

| Feature | Extensions | Dependency |
| --- | --- | --- |
| experience | ExperienceCommands, ExperienceListeners | — |
| pokemon | PokeCordCommands, PokeNavCommands, WorldCommands | — |
| raids | RaidCommands | pokemon |
| streaming | StreamCommands | — |
| twitch | TwitchCommands | — |
| isle | IsleCommands | — |

The optional switches are configured in bot.features in config/config.json. Each value must be a JSON boolean. Missing switches default to true. Unknown names or non-boolean values stop startup with a configuration error. Raids are skipped when Pokémon is disabled. Disabling Isle also prevents the embedded Steam/HUD API from starting. Community-level feature switches remain separate and continue to apply inside an enabled deployment feature.

## Owner operations panel

The bot application owner can open /operations. The private panel can load, unload, or reload registered extensions; start, stop, or restart the Steam/HUD API, Twitch integration, or Pokémon overlay; and sync Discord commands.

Extension operations respect the hard Pokémon dependencies:

- Loading PokeNav, Raids, or World loads PokéCord first.
- Unloading PokéCord unloads loaded dependents first.
- Reloading refreshes the needed Pokémon extensions and their loaded dependents.
- Twitch integrations are optional bridges and are not reloaded as Pokémon dependencies.
- The Operations extension cannot unload itself.

Changes made in the panel last only until the bot restarts. Startup feature switches decide what loads next time. Sync commands after changing loaded extensions so Discord's command registrations match the active cogs.

The panel can restart or stop the bot after a second confirmation. A stopped process must be started by its host or process supervisor. Database servers, tunnels, and game-server processes remain host-managed.

## Suggested validation

From the project root, run:

~~~bash
python -m unittest tests.test_features tests.test_operations -v
~~~

Use a development bot for live checks. Verify owner-only access, feature-switch behavior after restart, dependency order, service status changes, and command sync before using the panel on a deployment bot.
