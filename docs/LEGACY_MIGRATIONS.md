# Historical migration notes

These notes consolidate one-time rebrand and clean-v8 guidance. They describe past project transitions and are not a current database migration procedure. For current deployment behavior, read [Architecture and data](ARCHITECTURE.md).

## Clean-v8

Clean-v8 and clean-v8.1 were intermediate schemas. The current schema is clean-v9. Old instructions to run apply_clean_v8.sh, manually remove old command files, or use the v8 schema are superseded.

The current clean-v9 bootstrap has destructive reset behavior. Do not assume an older schema will be migrated in place or that data will be preserved. Use a dedicated development database and a verified backup.

## SpryteAI rebrand

The project formerly used older Blakbot/SpryteAI identifiers. Historical notes included renaming the default database from discord_data to spryteai_data, refreshing persistent self-role panels after component IDs changed, and renaming the webhook environment variable to SPRYTEAI_WEBHOOK_URL.

Verify current configuration and migration code before applying any of those old steps to an installation. The rebrand notes do not override the clean-v9 database warning or provide a safe production migration plan.

## Archived chatbot

The former cogs-old/chat NLP chatbot and its model artifacts are archived legacy material. They are not loaded by the current feature manifest.
