# Active SpryteAI cogs

## Commands

- `AdminCommands.py`
- `BlaklistCommands.py`
- `CommunityCommands.py`
- `ConfigCommands.py`
- `ExperienceCommands.py`
- `GeneralCommands.py`
- `InviteCommands.py`
- `IsleCommands.py`
- `OperationsCommands.py`
- `PokeCordCommands.py`
- `PokeNavCommands.py`
- `StreamCommands.py`
- `TwitchCommands.py`
- `WorldCommands.py`

## Listeners

- `AdminListeners.py`
- `ExperienceListeners.py`

`BankCommands.py` and `TrainerCommands.py` were intentionally retired by the clean-v8/PokéNav redesign.

- `cogs/commands/RaidCommands.py` — Phase 3 Discord/Twitch shared community raid backend.

## Deployment feature switches

The extension list in `features.py` is the startup manifest. Register new cogs
there under their feature. Python helpers inside `cogs/` are free to use normal
filenames and are only imported by the features that use them.

Set `bot.features` in `config/config.json` to disable optional features at
deployment scope. Missing switches default to enabled. The optional switches
are `experience`, `pokemon`, `raids`, `streaming`, `twitch`, and `isle`.
Turning off Pokémon also skips raids. Turning off The Isle also skips the
embedded Steam/HUD API. Restart with command sync enabled to update Discord's
registered commands. Community feature settings still apply when the
corresponding deployment feature is enabled.

## Runtime operations

Run `/operations` as the Discord application owner. The private panel manages
registered extensions, the Steam/HUD API, the Twitch integration, and the
Pokémon stream overlay. Loading starts required extensions first. Unloading
stops loaded dependents first. Reloading also refreshes required extensions and
their loaded dependents. Optional integrations, such as the Twitch bridge for
Pokémon, do not trigger a cascade. Run **Sync Discord commands** after changing
which extensions are loaded.

Runtime changes last until the bot process restarts. Deployment flags decide
what comes back on startup. The panel can restart or stop SpryteAI itself after
confirmation. A stopped bot can only be started from its host or supervisor.
Database servers, tunnels, and game server processes remain host-managed.
