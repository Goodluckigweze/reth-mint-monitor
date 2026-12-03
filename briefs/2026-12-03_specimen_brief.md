# rETH Mint Conditions — Specimen Brief

**Sample:** 2026-12-03, 09:54:59 UTC · Ethereum mainnet block **26,548,849**
**Produced by:** `reth_mint_monitor.py` (one-shot specimen run of the proposed pilot pipeline)
**Contracts resolved via:** RocketStorage `0x1d8f8f00cfa6758d7bE78336684788Fb0ee0Fa46` — RocketDepositPool `0xCE15294273CFb9D9b628F4D61636623decDF4fdC`, RocketTokenRETH `0xae78736Cd615f374D3085123A210448E74Fc6393` (matches the address in Rocket Pool's official docs), RocketDAOProtocolSettingsDeposit `0x227be8dd01df8ad9bed0178e4f8cec2996c5c365`
**RPC used:** ethereum-rpc.publicnode.com (public endpoint)

> This is the specimen for the Rocket Pool GMC Round 43 application "rETH Mint Conditions Monitor". It shows the exact format of the proposed weekly evidence brief: evidence first, interpretation visibly separate, every figure reproducible from its cited read at the stated block.

---

## Evidence (all values read at block 26,548,849 unless noted)

**Minting gate**
- Deposits enabled: **yes** (`getDepositEnabled`)
- Minimum deposit: **0.01 ETH** · Deposit fee: **0.05%**
- Maximum single deposit currently returned by the pool: **6,021,503.66 ETH** — i.e. not a practical constraint (see note on Saturn accounting below)

**Deposit pool capacity**
- Pool balance: **0.3363 ETH** (`getBalance`) — cross-checked against Rocket Pool's official API payload (`api.rocketpool.net/api/mainnet/payload`), which reported the identical figure, 0.336320333442741935 ETH
- Protocol cap on pool size: **6,000,000 ETH** (`getMaximumDepositPoolSize`) → utilisation ≈ **0.000006%**, headroom ≈ **5,999,999.66 ETH**
- Excess balance: **0 ETH**
- Note: under Saturn, the deposit pool sits near-empty by design — deposits are assigned onward to megapools rather than accumulating — so a near-zero balance is the normal state, not a stall. The pool's *user-balance* component reads **−2,687.66 ETH** (it is a signed value under Saturn credit accounting), which is also why the pool's maximum-deposit figure can arithmetically exceed the cap headroom.

**Validator queue (demand waiting on the operator side)**
- Total queue: **672** validators — express **214**, standard **458**

**rETH state**
- Protocol exchange rate: **1 rETH = 1.176880 ETH** (`getExchangeRate`)
- Total supply: **300,919.66 rETH**
- Supply change since previous sample: **n/a — this specimen is the baseline sample**; mint/burn flow direction is measured from the next sample onward

**Secondary market (sampled ~09:55 UTC, off-chain sources)**
- CoinGecko (rETH by contract, ETH terms): **1.175513 ETH** → **−0.116%** vs. the protocol rate (a slight discount)
- DexScreener, best rETH/WETH pair by liquidity (Uniswap, ~$490K liquidity): **1.1434 ETH** → −2.84% vs. the protocol rate
- ⚠️ **Source discrepancy, flagged not averaged:** the DexScreener pair's quote sits ~2.7 percentage points below CoinGecko's aggregate. The pair is thin relative to rETH's main venues, so its quote is treated as a stale/thin-pair outlier; the headline premium/discount uses CoinGecko. In the pilot, discrepancies of this size are reported in the brief exactly like this.

**Alerts triggered:** none. (Rules: deposits disabled; pool ≥95% / ≥99.5% of cap; maximum deposit = 0; market discount or premium beyond a ±0.50% band. The −0.116% discount is inside the band.)

---

## Interpretation (kept separate from the evidence above)

**Mint conditions right now: OPEN, and capacity is not the constraint.** A prospective minter can deposit today — deposits are enabled, the minimum is 0.01 ETH, and neither the pool cap nor the per-deposit maximum binds at any realistic size. Anyone who wants rETH is not being turned away by the deposit pool.

**Mint vs. buy is close to a coin flip today.** At the sample moment, the deepest public market price was ~0.12% *below* the protocol rate, while minting carries a 0.05% deposit fee — so buying on the market was marginally cheaper than minting, by roughly a tenth of a percent. That gap is well inside normal market noise and inside this monitor's ±0.50% alert band; it is a headwind to minting only in the weakest sense. It becomes a real story only if the discount widens beyond the band or persists across many samples — which is precisely what the pilot's 6-hour sampling is designed to detect.

**The queue says the other side is waiting.** 672 validators are queued for assignment, so at this moment the constraint on rETH growth is not deposit capacity either — the system has room for mint demand that isn't arriving at scale today. Where that demand stalls over a six-week window (fee? discount episodes? awareness?) is the question the pilot's dataset would answer with evidence instead of impressions.

**What to watch next:** (1) any widening of the market discount beyond −0.50%; (2) whether the near-zero pool balance pattern changes (a rising balance would signal deposits arriving faster than assignment); (3) net supply direction from this baseline — growth, stagnation, or shrinkage over the coming samples.

---

*Methods: all on-chain figures are `eth_call` reads pinned to block 26,548,849 against contracts resolved through RocketStorage at that block; no wallet, no transactions. Market prices are public API reads (CoinGecko, DexScreener) taken within a minute of the block timestamp. Full raw values: `data/snapshots/snapshot_20261203T095509Z.json`; time-series row: `data/feed.csv`. Code: `reth_mint_monitor.py` (MIT). Brief and dataset: CC BY 4.0.*
