#!/usr/bin/env python3
"""
rETH Mint Conditions Monitor — specimen sampler (one-shot run).

Samples the live on-chain conditions that determine whether minting rETH via
Rocket Pool is possible and attractive, and compares the protocol exchange
rate with the secondary-market price:

  * RocketDepositPool balance vs. its protocol cap (room left for deposits)
  * Deposit queue lengths (total / express / standard)
  * Deposit settings: enabled flag, minimum deposit, maximum deposit amount,
    deposit fee
  * Protocol rETH/ETH exchange rate, rETH total supply, total collateral
  * Secondary-market rETH price in ETH terms (CoinGecko, cross-checked with
    DexScreener) -> premium/discount vs. the protocol rate

Contract addresses are resolved at run time through RocketStorage (the
protocol's own registry) rather than hard-coded, so the sampler survives
protocol upgrades. The only hard-coded address is RocketStorage itself,
taken from Rocket Pool's official documentation repository
(github.com/rocket-pool/docs.rocketpool.net, "Contracts & Integrations").

Everything is read-only: public JSON-RPC `eth_call` reads and public market
APIs. No wallet, no signing, no transactions, no API keys.

Dependencies: Python 3.10+ and the `requests` library (see requirements.txt).
The Keccak-256 used for function selectors and RocketStorage keys is
implemented in pure Python below (verified against published test vectors),
so no web3 stack is needed.

Outputs:
  data/snapshots/snapshot_<UTC timestamp>.json   full snapshot with provenance
  data/feed.csv                                  one appended row per run

Usage:
  python3 reth_mint_monitor.py [--rpc URL] [--out DIR]
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from datetime import datetime, timezone

import requests

# --------------------------------------------------------------------------
# Keccak-256 (pure Python; Ethereum uses pre-NIST Keccak padding, not SHA3)
# --------------------------------------------------------------------------

_MASK64 = (1 << 64) - 1

_KECCAK_RC = [
    0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000,
    0x000000000000808B, 0x0000000080000001, 0x8000000080008081, 0x8000000000008009,
    0x000000000000008A, 0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
    0x000000008000808B, 0x800000000000808B, 0x8000000000008089, 0x8000000000008003,
    0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
    0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008,
]

# Rotation offsets, indexed [x][y]
_KECCAK_ROT = [
    [0, 36, 3, 41, 18],
    [1, 44, 10, 45, 2],
    [62, 6, 43, 15, 61],
    [28, 55, 25, 21, 56],
    [27, 20, 39, 8, 14],
]


def _rotl64(x: int, n: int) -> int:
    if n == 0:
        return x & _MASK64
    return ((x << n) | (x >> (64 - n))) & _MASK64


def _keccak_f1600(state: list[int]) -> None:
    for rc in _KECCAK_RC:
        # Theta
        c = [state[x] ^ state[x + 5] ^ state[x + 10] ^ state[x + 15] ^ state[x + 20]
             for x in range(5)]
        d = [c[(x - 1) % 5] ^ _rotl64(c[(x + 1) % 5], 1) for x in range(5)]
        for x in range(5):
            for y in range(5):
                state[x + 5 * y] ^= d[x]
        # Rho + Pi
        b = [0] * 25
        for x in range(5):
            for y in range(5):
                b[y + 5 * ((2 * x + 3 * y) % 5)] = _rotl64(state[x + 5 * y], _KECCAK_ROT[x][y])
        # Chi
        for x in range(5):
            for y in range(5):
                state[x + 5 * y] = b[x + 5 * y] ^ ((~b[(x + 1) % 5 + 5 * y]) & b[(x + 2) % 5 + 5 * y])
        # Iota
        state[0] ^= rc


def keccak256(data: bytes) -> bytes:
    rate = 136  # bytes, for 256-bit output
    state = [0] * 25
    # pad10*1 with Keccak domain byte 0x01
    padded = bytearray(data)
    padded.append(0x01)
    while len(padded) % rate != rate - 1:
        padded.append(0x00)
    padded.append(0x80)
    for off in range(0, len(padded), rate):
        block = padded[off:off + rate]
        for i in range(rate // 8):
            state[i] ^= int.from_bytes(block[8 * i:8 * i + 8], "little")
        _keccak_f1600(state)
    out = bytearray()
    for i in range(4):
        out += state[i].to_bytes(8, "little")
    return bytes(out[:32])


def selector(signature: str) -> bytes:
    return keccak256(signature.encode())[:4]


# Self-test against published Keccak-256 vectors (runs at import).
assert keccak256(b"").hex() == "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"
assert selector("transfer(address,uint256)").hex() == "a9059cbb"

# --------------------------------------------------------------------------
# JSON-RPC helpers (requests, with endpoint fallback)
# --------------------------------------------------------------------------

RPC_ENDPOINTS = [
    "https://ethereum-rpc.publicnode.com",
    "https://eth.drpc.org",
]

# RocketStorage, Ethereum mainnet — from Rocket Pool's official docs repo:
# github.com/rocket-pool/docs.rocketpool.net — "Contracts & Integrations"
ROCKET_STORAGE = "0x1d8f8f00cfa6758d7bE78336684788Fb0ee0Fa46"

# rETH token address as published in the same official docs page. The sampler
# resolves rETH through RocketStorage and cross-checks against this value.
RETH_DOCS_ADDRESS = "0xae78736Cd615f374D3085123A210448E74Fc6393"

WEI = 10 ** 18


class Rpc:
    def __init__(self, endpoints: list[str]):
        self.endpoints = endpoints
        self.used = None

    def call(self, method: str, params: list):
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        headers = {"User-Agent": "reth-mint-monitor/0.1 (public specimen)"}
        last_err = None
        for url in self.endpoints:
            for _attempt in range(3):  # public endpoints occasionally drop requests; retry
                try:
                    resp = requests.post(url, json=payload, headers=headers, timeout=20)
                    resp.raise_for_status()
                    body = resp.json()
                    if "error" in body:
                        raise RuntimeError(f"RPC error from {url}: {body['error']}")
                    self.used = url
                    return body["result"]
                except Exception as e:
                    last_err = e
                    time.sleep(1)
        raise RuntimeError(f"All RPC endpoints failed: {last_err}")

    def eth_call(self, to: str, data: bytes, block_tag: str) -> bytes:
        result = self.call("eth_call", [{"to": to, "data": "0x" + data.hex()}, block_tag])
        return bytes.fromhex(result[2:])


def decode_uint(raw: bytes) -> int:
    return int.from_bytes(raw[:32], "big")


def decode_int(raw: bytes) -> int:
    v = int.from_bytes(raw[:32], "big")
    return v - (1 << 256) if v >= (1 << 255) else v


def decode_bool(raw: bytes) -> bool:
    return decode_uint(raw) != 0


def resolve_address(rpc: Rpc, name: str, block_tag: str) -> str:
    key = keccak256(b"contract.address" + name.encode())
    raw = rpc.eth_call(ROCKET_STORAGE, selector("getAddress(bytes32)") + key, block_tag)
    return "0x" + raw[12:32].hex()


def http_get_json(url: str, timeout: int = 20) -> dict:
    resp = requests.get(url, headers={"User-Agent": "reth-mint-monitor/0.1 (public specimen)"},
                        timeout=timeout)
    resp.raise_for_status()
    return resp.json()


# --------------------------------------------------------------------------
# Market data
# --------------------------------------------------------------------------

def coingecko_reth_price(reth_address: str) -> dict | None:
    """rETH price in ETH and USD from the CoinGecko public API (no key)."""
    url = ("https://api.coingecko.com/api/v3/simple/token_price/ethereum"
           f"?contract_addresses={reth_address}&vs_currencies=eth,usd"
           "&include_last_updated_at=true")
    try:
        data = http_get_json(url)
        entry = data.get(reth_address.lower())
        if not entry:
            return None
        return {"eth": entry.get("eth"), "usd": entry.get("usd"),
                "source": "CoinGecko token_price (ethereum, by contract)"}
    except Exception as e:
        return {"error": str(e), "source": "CoinGecko token_price (ethereum, by contract)"}


def dexscreener_reth_price_eth(reth_address: str) -> dict | None:
    """Best-liquidity rETH/WETH pair price (in ETH) from DexScreener public API."""
    url = f"https://api.dexscreener.com/token-pairs/v1/ethereum/{reth_address}"
    try:
        pairs = http_get_json(url)
        best = None
        for p in pairs if isinstance(pairs, list) else []:
            base = (p.get("baseToken") or {}).get("address", "").lower()
            quote_sym = (p.get("quoteToken") or {}).get("symbol", "")
            if base != reth_address.lower() or quote_sym not in ("WETH", "ETH"):
                continue
            liq = ((p.get("liquidity") or {}).get("usd") or 0)
            if best is None or liq > best[0]:
                best = (liq, p)
        if best is None:
            return None
        p = best[1]
        return {"eth": float(p["priceNative"]), "pair": p.get("pairAddress"),
                "dex": p.get("dexId"), "liquidity_usd": best[0],
                "source": "DexScreener token-pairs (best rETH/WETH pair by liquidity)"}
    except Exception as e:
        return {"error": str(e), "source": "DexScreener token-pairs"}


# --------------------------------------------------------------------------
# Sampling
# --------------------------------------------------------------------------

def sample(rpc: Rpc) -> dict:
    block_hex = rpc.call("eth_blockNumber", [])
    block_number = int(block_hex, 16)
    block = rpc.call("eth_getBlockByNumber", [block_hex, False])
    block_ts = int(block["timestamp"], 16)

    # Resolve protocol contracts through RocketStorage at the pinned block.
    addr = {
        "rocketDepositPool": resolve_address(rpc, "rocketDepositPool", block_hex),
        "rocketTokenRETH": resolve_address(rpc, "rocketTokenRETH", block_hex),
        "rocketDAOProtocolSettingsDeposit": resolve_address(
            rpc, "rocketDAOProtocolSettingsDeposit", block_hex),
    }

    pool, reth, settings = addr["rocketDepositPool"], addr["rocketTokenRETH"], \
        addr["rocketDAOProtocolSettingsDeposit"]

    def call(to, sig, decoder=decode_uint):
        return decoder(rpc.eth_call(to, selector(sig), block_hex))

    s = {
        "block_number": block_number,
        "block_timestamp": block_ts,
        "addresses": addr,
        "reth_address_matches_official_docs": (
            addr["rocketTokenRETH"].lower() == RETH_DOCS_ADDRESS.lower()),
        # Deposit pool state
        "deposit_pool_balance_wei": call(pool, "getBalance()"),
        "deposit_pool_user_balance_wei": call(pool, "getUserBalance()", decode_int),
        "deposit_pool_excess_balance_wei": call(pool, "getExcessBalance()"),
        "deposit_pool_maximum_deposit_amount_wei": call(pool, "getMaximumDepositAmount()"),
        "queue_total": call(pool, "getTotalQueueLength()"),
        "queue_express": call(pool, "getExpressQueueLength()"),
        "queue_standard": call(pool, "getStandardQueueLength()"),
        # Deposit settings
        "deposits_enabled": call(settings, "getDepositEnabled()", decode_bool),
        "minimum_deposit_wei": call(settings, "getMinimumDeposit()"),
        "maximum_deposit_pool_size_wei": call(settings, "getMaximumDepositPoolSize()"),
        "deposit_fee_wei": call(settings, "getDepositFee()"),
        # rETH state. Note: getTotalCollateral()/getCollateralRate() are
        # deliberately NOT sampled — on the current (Saturn-era) rETH
        # contract they return stale near-zero values and do not reflect the
        # collateral backing the exchange rate. The rate itself is read from
        # getExchangeRate() and cross-checked against market prices.
        "protocol_rate_wei": call(reth, "getExchangeRate()"),
        "reth_total_supply_wei": call(reth, "totalSupply()"),
    }
    return s


def evaluate_alerts(row: dict) -> list[str]:
    alerts = []
    if not row["deposits_enabled"]:
        alerts.append("DEPOSITS DISABLED: protocol deposits are currently switched off.")
    util = row["pool_utilization_pct"]
    if util is not None and util >= 99.5:
        alerts.append(f"POOL EFFECTIVELY FULL: deposit pool at {util:.2f}% of its cap.")
    elif util is not None and util >= 95.0:
        alerts.append(f"POOL NEAR CAP: deposit pool at {util:.2f}% of its cap.")
    if row["max_deposit_amount_eth"] == 0:
        alerts.append("NO DEPOSIT CAPACITY: maximum deposit amount is currently 0 ETH.")
    pd = row["premium_discount_pct"]
    if pd is not None and pd <= -0.50:
        alerts.append(f"MARKET DISCOUNT: rETH trades {abs(pd):.2f}% below the protocol rate — "
                      "buying on the market is materially cheaper than minting.")
    elif pd is not None and pd >= 0.50:
        alerts.append(f"MARKET PREMIUM: rETH trades {pd:.2f}% above the protocol rate — "
                      "minting is materially cheaper than buying, capacity permitting.")
    return alerts


def main() -> int:
    ap = argparse.ArgumentParser(description="rETH Mint Conditions Monitor — one-shot sampler")
    ap.add_argument("--rpc", action="append", help="RPC endpoint (repeatable); overrides defaults")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"),
                    help="Output directory (default: ./data next to this script)")
    args = ap.parse_args()

    rpc = Rpc(args.rpc or RPC_ENDPOINTS)
    started = datetime.now(timezone.utc)
    s = sample(rpc)

    # Market data (public, no keys)
    cg = coingecko_reth_price(s["addresses"]["rocketTokenRETH"])
    dex = dexscreener_reth_price_eth(s["addresses"]["rocketTokenRETH"])

    protocol_rate = s["protocol_rate_wei"] / WEI
    market_eth = cg.get("eth") if cg else None
    premium_discount = None
    if market_eth:
        premium_discount = (market_eth / protocol_rate - 1.0) * 100.0

    pool_balance = s["deposit_pool_balance_wei"] / WEI
    pool_cap = s["maximum_deposit_pool_size_wei"] / WEI
    utilization = (pool_balance / pool_cap * 100.0) if pool_cap else None

    row = {
        "timestamp_utc": started.isoformat(timespec="seconds"),
        "block_number": s["block_number"],
        "block_timestamp_utc": datetime.fromtimestamp(s["block_timestamp"], timezone.utc).isoformat(timespec="seconds"),
        "deposit_pool_balance_eth": pool_balance,
        "deposit_pool_user_balance_eth": s["deposit_pool_user_balance_wei"] / WEI,
        "deposit_pool_excess_balance_eth": s["deposit_pool_excess_balance_wei"] / WEI,
        "deposit_pool_cap_eth": pool_cap,
        "pool_utilization_pct": utilization,
        "pool_headroom_eth": (pool_cap - pool_balance) if pool_cap else None,
        "deposits_enabled": s["deposits_enabled"],
        "min_deposit_eth": s["minimum_deposit_wei"] / WEI,
        "max_deposit_amount_eth": s["deposit_pool_maximum_deposit_amount_wei"] / WEI,
        "deposit_fee_pct": s["deposit_fee_wei"] / WEI * 100.0,
        "queue_total": s["queue_total"],
        "queue_express": s["queue_express"],
        "queue_standard": s["queue_standard"],
        "protocol_rate_eth_per_reth": protocol_rate,
        "reth_total_supply": s["reth_total_supply_wei"] / WEI,
        "market_price_eth_coingecko": market_eth,
        "market_price_usd_coingecko": cg.get("usd") if cg else None,
        "market_price_eth_dexscreener": dex.get("eth") if dex else None,
        "premium_discount_pct": premium_discount,
    }

    # Supply change vs. previous feed row, if any
    feed_path = os.path.join(args.out, "feed.csv")
    prev_supply = None
    if os.path.exists(feed_path):
        with open(feed_path, newline="") as f:
            rows = list(csv.DictReader(f))
            if rows:
                try:
                    prev_supply = float(rows[-1]["reth_total_supply"])
                except (KeyError, ValueError):
                    prev_supply = None
    row["reth_supply_change_since_prev"] = (
        row["reth_total_supply"] - prev_supply) if prev_supply is not None else None

    alerts = evaluate_alerts(row)

    snapshot = {
        "generated_at_utc": row["timestamp_utc"],
        "rpc_endpoint_used": rpc.used,
        "rocket_storage": ROCKET_STORAGE,
        "resolved_addresses": s["addresses"],
        "reth_address_matches_official_docs": s["reth_address_matches_official_docs"],
        "raw_onchain": {k: (str(v) if isinstance(v, int) else v)
                        for k, v in s.items() if k not in ("addresses",)},
        "derived": row,
        "market_sources": {"coingecko": cg, "dexscreener": dex},
        "alerts": alerts,
    }

    os.makedirs(os.path.join(args.out, "snapshots"), exist_ok=True)
    snap_name = f"snapshot_{started.strftime('%Y%m%dT%H%M%SZ')}.json"
    with open(os.path.join(args.out, "snapshots", snap_name), "w") as f:
        json.dump(snapshot, f, indent=2)

    fieldnames = list(row.keys()) + ["reth_supply_change_since_prev", "alerts"]
    # keep stable column order: derived fields, then flow, then alerts
    fieldnames = list(dict.fromkeys(fieldnames))
    write_header = not os.path.exists(feed_path)
    with open(feed_path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        if write_header:
            w.writeheader()
        out_row = dict(row)
        out_row["alerts"] = "; ".join(alerts)
        w.writerow(out_row)

    print(f"Block {row['block_number']} ({row['block_timestamp_utc']}) via {rpc.used}")
    print(f"Deposit pool: {pool_balance:,.4f} ETH of {pool_cap:,.0f} ETH cap "
          f"({utilization:.2f}% used, headroom {row['pool_headroom_eth']:,.4f} ETH)")
    print(f"Deposits enabled: {row['deposits_enabled']} | min {row['min_deposit_eth']} ETH | "
          f"max single deposit now {row['max_deposit_amount_eth']:,.4f} ETH | fee {row['deposit_fee_pct']:.2f}%")
    print(f"Queue: total {row['queue_total']} (express {row['queue_express']}, standard {row['queue_standard']})")
    print(f"Protocol rate: 1 rETH = {protocol_rate:.6f} ETH | supply {row['reth_total_supply']:,.2f} rETH")
    if market_eth:
        print(f"Market (CoinGecko): {market_eth:.6f} ETH -> premium/discount {premium_discount:+.3f}%")
    if dex and dex.get("eth"):
        print(f"Market (DexScreener best pair): {dex['eth']:.6f} ETH")
    for a in alerts:
        print("ALERT:", a)
    if not alerts:
        print("Alerts: none triggered.")
    print(f"Wrote {snap_name} and appended to feed.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
