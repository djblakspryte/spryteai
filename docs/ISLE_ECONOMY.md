# Isle Economy — Initial Design

## Separate currency

Use **IsleCreds** as a separate, server-specific virtual currency. Keep it distinct from PokéCord **PokeCreds** in the database, commands, rewards, stores, and logs.

- No conversion between IsleCreds and PokeCreds.
- No transfers, gifts, trading, cash-out, or redemption for real-world goods or currency.
- No real-money purchase, Patreon allowance, paid access, or paid advantage.
- Rewards and prices are fixed and disclosed before a user acts.
- Do not connect the currency to slots, loot boxes, random prizes, paid rerolls, or other chance-based payouts.

These boundaries are intended to keep the economy gameplay-only. Discord's gambling policy focuses on real-world-value wagers and prizes, while its monetization policy separately bars monetizing simulated casinos and their games. Do not include gambling features in monetized content.

## What exists today

The bot currently supports linking a Steam account, viewing Isle data, parking a dinosaur, and requesting a restore. A restore can target the current location or the saved location. The Isle repository currently reads SpryteBridge MariaDB data; economy balances should be stored separately and must be scoped to the Discord community and player.

## Recommended first sink

Keep a normal restore to the current in-game location free. Consider a fixed IsleCreds fee only for restoring at the saved location, which is an existing optional convenience. Do not charge for the core park action. Do not sell growth, health, stamina, combat advantages, or randomness with this currency.

## Proposed earning source

Award IsleCreds from verified Isle server activity recorded by SpryteBridge, with a daily cap and duplicate-event protection. A user must have a linked Steam account. Define the exact activity milestone and rate before enabling payouts; do not reward repeated spawn/death loops or unverified Discord activity.

## Implementation status

The separate `isle_player_wallets` table is installed additively at startup and is keyed by community and player. Balance commands, earnings, and fees are not enabled yet. The saved-location restore fee needs a confirmed amount and an earnings rate before it can be safely enabled.
