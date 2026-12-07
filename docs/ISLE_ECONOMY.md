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

## Store item

Keep parking and restoring dinosaurs free. The first store product should be a fixed-price, single-use **Growth Catalyst** bought with IsleCreds. On use, it should:

1. Set growth to about **60%**.
2. Let the player choose the first **two mutations**.
3. After those choices, set each **A, B, and Y diet meter to 60%**.
4. Fill hunger and water to **100%**.

Keep this deterministic and disclose the full effect before purchase. Do not sell randomized rewards, rerolls, or growth multipliers.

The intended target scope is any dinosaur instance on the server, including AI dinosaurs. The player must select an identifiable dinosaur instance; the server integration must verify the target and prevent duplicate use. The current bot integration can identify linked players' active dinosaurs, but it does not yet expose a selector or growth action for AI instances. SpryteBridge support is needed before advertising AI-targeting as available. Mutation and nutrition handling must also be verified for each AI class before enabling the item on it.

## Proposed earning source

Award IsleCreds from verified Isle server activity recorded by SpryteBridge, with a daily cap and duplicate-event protection. A user must have a linked Steam account. Define the exact activity milestone and rate before enabling payouts; do not reward repeated spawn/death loops or unverified Discord activity.

## Implementation status

The separate `isle_player_wallets` table is installed additively at startup and is keyed by community and player. Store, inventory, earnings, and growth application are not implemented yet. The Growth Catalyst effect is defined above; its fixed store price and IsleCreds earning rules remain open. The bridge needs an AI-instance targeting path before the full target scope can be enabled.
