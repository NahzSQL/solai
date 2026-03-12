# Orca Whirlpools (Concentrated Liquidity on Solana)

## Overview

Orca Whirlpools is a concentrated liquidity protocol on Solana, enabling LPs to allocate capital within custom price ranges for significantly higher capital efficiency. Built as Orca's next-generation AMM, Whirlpools uses a tick-based system inspired by Uniswap v3 but optimized for Solana's high-throughput, low-cost architecture.

Whirlpools is the most widely integrated concentrated liquidity source on Solana, with deep integrations into Jupiter, Raydium routing, and other DeFi aggregators.

## How Whirlpools Work

### Tick-Based Liquidity

Like other concentrated liquidity AMMs, Whirlpools divides the price space into discrete ticks. LPs select a lower and upper tick to define the price range where their liquidity is active. Liquidity only earns trading fees when the current price is within the LP's selected range.

Key concepts:
- **Tick**: A discrete price point on a logarithmic price scale
- **Tick spacing**: The minimum gap between usable ticks, determined by the fee tier
- **Tick array**: Solana-specific optimization — ticks are grouped into arrays stored in on-chain accounts for efficient access
- **Position**: Liquidity deposited between two ticks (lower bound and upper bound)
- **In-range**: When the current pool price falls within your position's tick range

### Tick Arrays (Solana-Specific)

Unlike Ethereum-based CLMMs, Orca Whirlpools uses tick arrays to manage ticks efficiently on Solana. Each tick array account stores a fixed number of ticks. This design:
- Reduces the number of accounts a swap transaction needs to reference
- Enables efficient on-chain storage of tick data
- Requires LPs to ensure tick array accounts are initialized before placing liquidity at new price points

This is a Solana-specific implementation detail that affects how positions are created and managed programmatically.

## Fee Tiers

Orca Whirlpools offers multiple fee tiers to suit different pair types:
- 0.01% (1 bps) — for highly stable pairs (e.g., USDC-USDT)
- 0.02% (2 bps) — for tightly correlated pairs
- 0.04% (4 bps) — for stable pairs with moderate volume
- 0.05% (5 bps) — commonly used for major pairs
- 0.16% (16 bps) — for standard pairs (e.g., SOL-USDC)
- 0.64% (64 bps) — for more volatile pairs
- 1% (100 bps) — for exotic or highly volatile pairs
- 2% (200 bps) — for maximum volatility pairs (e.g., memecoins)

Higher fee tiers compensate LPs for the greater impermanent loss risk associated with volatile token pairs. Orca provides more granular fee tier options than most competitors.

## Providing Liquidity

### Creating a Position

To create a Whirlpool position:
1. Select the token pair and fee tier (each combination has a unique Whirlpool address)
2. Set your price range by choosing lower and upper tick bounds
3. Deposit tokens — the ratio depends on where the current price sits relative to your range
4. If current price is within your range: deposit both tokens in the ratio determined by your range boundaries
5. If current price is below your range: deposit only token B (the quote token)
6. If current price is above your range: deposit only token A (the base token)

### Capital Efficiency

Concentrated liquidity enables dramatically higher capital efficiency compared to constant-product AMMs. A position concentrated in a ±5% range around the current price can achieve 10–20x the capital efficiency of a full-range position, meaning you earn the same fees with 5–10% of the capital.

However, tighter ranges come with tradeoffs:
- Higher fee income per dollar of liquidity deployed
- Greater impermanent loss exposure when price moves
- More frequent rebalancing required
- Higher risk of going out of range entirely

### Bundle Positions

Orca supports "bundled" positions through the Position Bundle feature, allowing LPs to manage multiple positions under a single NFT. This is useful for:
- Running multiple range strategies simultaneously
- Easier portfolio management
- Reduced transaction overhead when managing many positions

## Impermanent Loss in Whirlpools

Concentrated liquidity amplifies impermanent loss compared to traditional AMMs:

- **In-range IL**: When price moves within your range, you experience IL proportional to the price movement and your range width. Narrower ranges amplify IL for the same price movement.
- **Out of range**: When price moves entirely outside your range, you hold 100% of the less valuable token and earn zero fees. Your position has maximum IL.
- **Fee offset**: The higher fee income from concentrated liquidity can offset amplified IL, but this depends on volume, volatility, and range width.

### IL Risk Management

Key principles for managing IL in Whirlpools:
1. Wider ranges reduce IL risk but lower fee APR
2. Higher volume pairs generate more fees to offset IL
3. Stablecoin pairs have minimal IL risk, making tight ranges viable
4. Volatile pairs require wider ranges or more active management
5. Monitor the ratio of fees earned vs. IL — if IL consistently exceeds fees, widen your range or exit

## Fees and Rewards

### Fee Accumulation
Trading fees accrue to in-range positions proportional to their share of liquidity at the active tick. Only positions where the current pool price falls within their range earn fees. Fees are not auto-compounded — they must be claimed and manually re-deposited.

### Fee APR Calculation
Fee APR = (Fees earned / Liquidity deposited) * (365 / days)

This metric is commonly used but can be misleading for concentrated positions because the effective liquidity is amplified by the range width.

### Emission Rewards
Many Whirlpool pools offer additional token rewards (ORCA and partner tokens) distributed to in-range positions. These rewards are configured per pool and have specific emission schedules. Reward eligibility requires your position to be in-range at the time of distribution.

## Position Management Best Practices

1. **Monitor range boundaries**: Set alerts for when price approaches 80% of your range boundary
2. **Rebalance proactively**: Don't wait until you're fully out of range — rebalance when price is 70–80% through your range to minimize single-token exposure
3. **Claim fees regularly**: Unclaimed fees sit idle as non-compounding capital
4. **Match range to volatility**: Use historical volatility data to size your range — a 7-day rolling standard deviation is a useful baseline
5. **Consider multiple positions**: Split capital across 2–3 overlapping ranges rather than one narrow position for more resilient fee income
6. **Track net PnL, not just APR**: APR looks impressive but ignores IL — always track (fees earned + rewards) minus IL for the true picture

## Common LP Metrics

### Fee APR
Annualized fee return on deposited liquidity:
Fee APR = (Total fees earned / Total liquidity value) * (365 / position_age_days)

### Impermanent Loss
Loss compared to simply holding the tokens:
IL = (Value of LP position / Value if held) - 1

### Net PnL
True profit or loss including all components:
Net PnL = Fees earned + Reward emissions + IL (where IL is typically negative)

### Capital Efficiency Multiplier
How much more effective your capital is vs. full-range:
CE Multiplier = Full range liquidity required / Your actual deposit

## Integration

Orca Whirlpools can be accessed via:
- Orca web interface (orca.so)
- Orca Whirlpools SDK (@orca-so/whirlpools-sdk)
- Direct Solana program interaction (program ID: whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc)

Pool and position data is available through the Orca API and on-chain account parsing via `@solana/web3.js` or similar clients.
