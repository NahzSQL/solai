# Raydium CLMM (Concentrated Liquidity Market Maker)

## Overview

Raydium's Concentrated Liquidity Market Maker (CLMM) allows liquidity providers to allocate capital within custom price ranges on Solana. Based on the concentrated liquidity model pioneered by Uniswap v3, Raydium CLMM enables LPs to provide liquidity at specific price intervals rather than across the entire price range, achieving significantly higher capital efficiency.

## How CLMM Works

### Price Ranges and Ticks

In Raydium CLMM, the price space is divided into discrete "ticks." LPs select a lower and upper tick to define their price range. Liquidity is only active (earning fees) when the current price is within the LP's selected range.

Key concepts:
- **Tick**: A discrete price point on the price axis
- **Tick spacing**: The minimum distance between ticks (varies by fee tier)
- **Position**: An LP's liquidity deposited between two ticks (lower and upper)
- **In-range**: When the current price is between your ticks, your position is active

### Fee Tiers

Raydium CLMM offers multiple fee tiers to accommodate different pair types:
- 0.01% — for very stable pairs (e.g., USDC-USDT)
- 0.05% — for stable or highly correlated pairs
- 0.25% — for standard pairs (e.g., SOL-USDC)
- 1% — for exotic or highly volatile pairs

Higher fee tiers compensate LPs for the greater impermanent loss risk of volatile pairs.

## Providing Liquidity

### Creating a Position

To create a position on Raydium CLMM:
1. Select the token pair and fee tier
2. Set your price range (lower and upper bounds)
3. Deposit tokens — the ratio depends on where the current price sits relative to your range
4. If current price is within your range: deposit both tokens
5. If current price is below your range: deposit only token Y
6. If current price is above your range: deposit only token X

### Capital Efficiency

The narrower your range, the more capital efficient your position becomes. A position concentrated in a 5% range around the current price can be 20x more capital efficient than a full-range position. However, this comes with higher IL risk and the need for more active management.

## Impermanent Loss in CLMM

Concentrated liquidity amplifies impermanent loss compared to traditional AMMs:

- **Narrower range = amplified IL**: If price moves to the edge of your range, you experience proportionally more IL than a full-range position
- **Out of range = maximum IL**: When price exits your range entirely, you hold 100% of the less valuable token
- **Fee offset**: Higher capital efficiency means more fees earned per unit of capital, which can offset the amplified IL

### IL Calculation for CLMM

For a position with range [Pa, Pb] and current price P:
- If P is within range: IL depends on how far P has moved from your entry price
- If P < Pa: You hold 100% token Y (the price went below your range)
- If P > Pb: You hold 100% token X (the price went above your range)

The mathematical relationship between range width and IL amplification means that a 2x narrower range roughly doubles the IL for the same price movement.

## Fees and Rewards

### Fee Accumulation
Fees accrue to in-range positions proportional to their share of liquidity at the active tick. Only positions where the current price falls within their range earn fees.

### Farm Rewards
Raydium often provides additional token rewards (RAY and partner tokens) to CLMM positions. These rewards are distributed to in-range positions and can significantly boost overall returns.

## Position Management Best Practices

1. **Monitor range**: Set alerts for when price approaches your range boundaries
2. **Rebalance strategy**: Decide in advance when to rebalance — common approaches include rebalancing when price is 80% through your range or when price exits the range
3. **Claim fees regularly**: Unclaimed fees sit idle and don't compound
4. **Consider volatility**: Use wider ranges during high volatility periods, tighter ranges during consolidation

## Integration

Raydium CLMM can be accessed via:
- Raydium web app (raydium.io)
- Raydium SDK (@raydium-io/raydium-sdk-v2)
- Direct program interaction (program ID: CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK)

Pool and position data is available through Raydium's API endpoints and on-chain account parsing.
