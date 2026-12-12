# The Isle economy

The Isle wallet, transaction ledger, daily claims, store catalog, and Growth Pass purchase records are stored in the **SpryteBridge MariaDB database on the game server**. They do not use SpryteAI's PostgreSQL wallet tables. PokeCreds remain in SpryteAI's PostgreSQL database and are not transferable to Isle Credits.

## Database setup

1. Back up the SpryteBridge MariaDB database.
2. Run `db/isle/05_economy.sql` as a database administrator.
3. Grant the SpryteAI MariaDB account access only to the new economy tables as described in the migration comments. Keep the existing telemetry tables read-only.
4. Add approved species, tier, and price rows to `spryte_isle_grow_catalog` for the configured `ISLE_SERVER_ID`. Prices are deliberately not seeded because the approved tier-price schedule must be supplied by the server owner.

The store is server-scoped. To disable an offer, set its `enabled` field to 0. A purchase deducts credits and writes a pending record in `spryte_isle_grow_purchases` in the same MariaDB transaction.

## Discord commands

Players link their Steam account with `/isle link`, then use the **Isle Economy** button on `/isle panel` or use these commands:

- `/isle-economy balance`
- `/isle-economy daily`
- `/isle-economy shop`
- `/isle-economy buy`

The disabled **Buy Dino** control was moved out of Dinosaur Vault and now appears as **Buy Dino** inside the Isle Economy panel. The panel shows balance and daily shortcuts, and its store selector pages through the configured species offers.

Daily claims currently award a random 200–500 Isle Credits, once every 24 hours, with a 50,000-credit balance cap. Purchases use only Isle Credits. Growth Pass purchases are recorded in the server database; applying a purchased pass to an in-game dinosaur is a separate SpryteBridge fulfillment step.
