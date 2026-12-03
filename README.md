# rETH Mint Conditions Monitor

A read-only sampler that tracks the live conditions which determine whether
minting **rETH** via Rocket Pool is possible and attractive — and publishes
them as an open, reproducible time series.

This repository is the **specimen** for the Rocket Pool GMC Round 43 grant
application *"rETH Mint Conditions Monitor — a six-week public pilot"*: the
pipeline run once against live mainnet, with one sample evidence brief. The
proposed pilot runs this sampler every 6 hours for six weeks, publishes the
full dataset, posts threshold alerts the same day conditions change
materially, and closes with a pilot report on where minting stalls.

## What it samples

Every figure is an `eth_call` read pinned to a single block, against
contracts **resolved at run time through RocketStorage** (the protocol's own
registry), so the sampler survives protocol upgrades. The only hard-coded
address is RocketStorage itself, taken from Rocket Pool's official
documentation repository (`rocket-pool/docs.rocketpool.net`, "Contracts &
Integrations"); the resolved rETH address is cross-checked against the same
official page.

| Metric | Source |
|---|---|
| Deposit pool balance, user balance, excess balance | `RocketDepositPool.getBalance / getUserBalance / getExcessBalance` |
| Maximum single deposit right now | `RocketDepositPool.getMaximumDepositAmount` |
| Deposit queue lengths (total / express / standard) | `RocketDepositPool.getTotalQueueLength` etc. |
| Deposits enabled, minimum deposit, pool size cap, deposit fee | `RocketDAOProtocolSettingsDeposit` getters |
| Protocol rETH/ETH exchange rate | `RocketTokenRETH.getExchangeRate` |
| rETH total supply (and change since the previous sample) | `RocketTokenRETH.totalSupply` |
| Secondary-market rETH price in ETH and USD | CoinGecko public API (no key), cross-checked with the best-liquidity rETH/WETH pair on DexScreener |
| Premium/discount | market price (CoinGecko) ÷ protocol rate − 1 |

Alert rules evaluated on every sample: deposits disabled · pool ≥95% or
≥99.5% of cap · maximum deposit = 0 · market discount or premium beyond a
±0.50% band.

## Run it

```bash
pip install -r requirements.txt
python3 reth_mint_monitor.py            # one sample, appended to data/feed.csv
python3 reth_mint_monitor.py --rpc https://your-endpoint.example
```

Requirements: Python 3.10+ and `requests`. The Keccak-256 used for function
selectors and RocketStorage keys is implemented in pure Python inside the
script (verified against published test vectors), so no web3 stack is
needed. No wallet, no signing, no transactions, no API keys.

## Outputs

- `data/feed.csv` — one row per sample, the public time series.
- `data/snapshots/snapshot_<timestamp>.json` — the full snapshot for each
  run: raw on-chain values (wei), derived figures, resolved contract
  addresses, market-source detail, and any alerts — everything needed to
  reproduce or audit a row of the feed.
- `briefs/` — evidence briefs in the pilot's weekly format. The specimen
  brief is `briefs/2026-12-03_specimen_brief.md`.

## Data dictionary (feed.csv)

| Column | Meaning |
|---|---|
| `timestamp_utc` | When the sample was taken (UTC, ISO 8601) |
| `block_number`, `block_timestamp_utc` | The mainnet block all on-chain reads are pinned to |
| `deposit_pool_balance_eth` | Total ETH balance of the deposit pool |
| `deposit_pool_user_balance_eth` | User-deposit component. **Signed** under Saturn credit accounting and can be negative; the binding capacity figures are total balance vs. cap |
| `deposit_pool_excess_balance_eth` | Pool excess balance |
| `deposit_pool_cap_eth` | Governance-set maximum deposit pool size |
| `pool_utilization_pct`, `pool_headroom_eth` | Balance ÷ cap, and cap − balance |
| `deposits_enabled` | Whether protocol deposits are switched on |
| `min_deposit_eth`, `max_deposit_amount_eth` | Minimum deposit; maximum single deposit the pool currently returns |
| `deposit_fee_pct` | Deposit fee, percent |
| `queue_total`, `queue_express`, `queue_standard` | Validators queued for deposit assignment |
| `protocol_rate_eth_per_reth` | Protocol exchange rate: ETH value of 1 rETH |
| `reth_total_supply` | rETH total supply |
| `reth_supply_change_since_prev` | Supply change vs. the previous feed row (blank on the first/baseline sample) |
| `market_price_eth_coingecko`, `market_price_usd_coingecko` | Market price of rETH (CoinGecko, by contract address) |
| `market_price_eth_dexscreener` | Best-liquidity rETH/WETH pair price (DexScreener) — a cross-check, **not** averaged into the headline figure |
| `premium_discount_pct` | (CoinGecko ETH price ÷ protocol rate − 1) × 100. Negative = market cheaper than minting |
| `alerts` | Alert rules triggered by this sample (`;`-separated; empty = none) |

## Methods & source discipline

- **Block-anchored.** All reads in a sample use one block, so a row is a
  consistent snapshot, not a smear across blocks.
- **Cross-checked, never silently merged.** The specimen run's pool balance
  matched Rocket Pool's official API payload exactly. Where market sources
  disagree materially (in the specimen, a thin DexScreener pair quoted
  ~2.7 pp below CoinGecko's aggregate), the discrepancy is flagged in the
  brief and the deeper source is used for the headline — figures from
  different sources are never averaged away.
- **Known stale getters are excluded.** `RocketTokenRETH.getTotalCollateral()`
  and `getCollateralRate()` return stale near-zero values on the current
  (Saturn-era) contract and do not reflect the collateral behind the
  exchange rate, so they are not sampled; the rate is taken from
  `getExchangeRate()` and sanity-checked against market prices.
- **Interpretation is separated from evidence** in every brief, and no
  brief makes price predictions or trading recommendations.

## Status

Specimen (one real run: 2026-12-03, block 26,548,849). If the GMC funds the
pilot, this repository becomes the pilot's public home: 6-hourly samples,
weekly briefs, an alert log, and the complete dataset at close.

## License

Code: MIT (see `LICENSE`). Dataset and briefs: CC BY 4.0.

*Not affiliated with Rocket Pool. Read-only public data only.*
