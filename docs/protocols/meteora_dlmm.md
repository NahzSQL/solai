# Meteora DLMM (Dynamic Liquidity Market Maker)

## Overview

Meteora's DLMM (Dynamic Liquidity Market Maker) is a concentrated liquidity AMM on Solana that introduces the concept of "bins" for precise liquidity placement. Unlike traditional AMMs that spread liquidity across the entire price range, DLMM allows liquidity providers to concentrate their capital in specific price bins, resulting in higher capital efficiency and better fee earnings.

## How DLMM Works

### Bin-Based Liquidity

DLMM organizes liquidity into discrete price bins. Each bin represents a specific price point, and liquidity providers can choose exactly which bins to deposit their liquidity into. When a trade occurs, it moves through bins sequentially, consuming liquidity from each bin at its fixed price before moving to the next.

Key characteristics of bins:
- Each bin has a fixed price
- Bins are spaced according to the bin step (basis points)
- The active bin is where the current market price sits
- Only the active bin earns trading fees at any given time

### Bin Step

The bin step determines the price difference between adjacent bins, measured in basis points. Common bin steps include:
- 1 bps (0.01%) — very tight, for stable pairs
- 10 bps (0.1%) — moderate, for major pairs
- 100 bps (1%) — wide, for volatile pairs

A smaller bin step means more granular price points but requires more active management.

## Liquidity Strategies

### Spot Strategy
Concentrates liquidity around the current price in a uniform distribution. Best for pairs you expect to trade sideways. Provides consistent fee income but is exposed to impermanent loss if price moves significantly.

### Curve Strategy
Distributes liquidity in a bell curve centered on the current price. More liquidity near the center, less at the edges. Balances fee earning potential with some protection against price movements.

### Bid-Ask Strategy
Places liquidity on both sides of the current price with a gap in the middle. Mimics a traditional order book with bid and ask sides. Good for LPs who want to provide liquidity without being immediately filled.

## Impermanent Loss in DLMM

Impermanent loss (IL) in DLMM works differently than in traditional AMMs:

1. **Active bin IL**: When the price moves away from your liquidity range, you experience maximum IL because all your liquidity converts to the less valuable token
2. **Fee compensation**: Concentrated liquidity means higher fees per unit of capital, which can offset IL
3. **Range width matters**: Tighter ranges = higher fees but higher IL risk. Wider ranges = lower fees but more IL protection

The key metric for DLMM LPs is whether fees earned exceed impermanent loss. This depends on:
- Trading volume in your bins
- Volatility of the pair
- How frequently you rebalance
- The bin step you choose

## Fee Structure

DLMM fees have two components:
1. **Base fee**: A fixed percentage of each swap (varies by pool)
2. **Variable fee**: Increases with volatility to compensate LPs for higher risk

Total fee = Base fee + Variable fee

Fees are earned only by the active bin. When a swap moves through multiple bins, each bin earns fees proportional to the liquidity consumed from it.

## Common LP Metrics

### Fee APR
Annualized fee return based on recent trading activity:
Fee APR = (Fees earned / Liquidity deposited) * (365 / days)

### Impermanent Loss Percentage
The loss compared to simply holding the tokens:
IL = (Value of LP position / Value if held) - 1

### Net PnL
The actual profit or loss including both fees and IL:
Net PnL = Fees earned + IL (where IL is typically negative)

## Position Management

Active DLMM positions require monitoring and management:

1. **Rebalancing**: When price moves outside your range, you stop earning fees. Rebalancing means closing the position and opening a new one centered on the current price.
2. **Compounding**: Claimed fees can be re-deposited to compound returns
3. **Range adjustment**: Widening or narrowing your range based on observed volatility

## Integration Notes

Meteora DLMM pools can be accessed via:
- Meteora web interface (app.meteora.ag)
- Meteora SDK (@meteora-ag/dlmm)
- Direct Solana program interaction (program ID: LBUZKhRxPF3XUpBCjp4YzTKgLccjZhTSDM9YuVaPwxo)

Pool data is available through the Meteora API and on-chain account parsing.
