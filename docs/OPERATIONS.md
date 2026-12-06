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

## Run SpryteAI headlessly with systemd

SpryteAI includes a systemd unit installer for Linux. It runs the bot with the project's `.venv/bin/python`, starts it automatically when the machine boots, and restarts it after an unexpected failure. A normal stop from the Operations panel stays stopped; start it from the host with `sudo systemctl start spryteai`. The installer does not reboot the machine.

1. Make sure the checkout, `.venv`, and `config/config.json` are present on the Linux host. The service account needs read access to configuration and write access to SpryteAI's log and token-storage locations.
2. From the checkout root, run the installer with the Linux account that should own the bot process:

   ```bash
   sudo ./scripts/install_systemd_service.sh spryteai
   ```

   Replace `spryteai` with the actual Linux username if different. The installer creates or updates `/etc/systemd/system/spryteai.service`, reloads systemd, enables the service at boot, and starts it now. It checks for the expected venv interpreter, `main.py`, and configuration first.
3. Check the service and follow its logs:

   ```bash
   sudo systemctl status spryteai
   sudo journalctl -u spryteai -f
   ```

Use `sudo systemctl start spryteai`, `stop spryteai`, or `restart spryteai` to manage it from the host. Use `sudo systemctl disable spryteai` to prevent startup at boot. Do not run the bot as root. A host reboot is unnecessary: systemd starts the bot on boot, and the bot itself cannot safely install a privileged service without administrator setup.
