"""Fetch free, public futures data for the leverage test (paper H3) and the cross-asset controls (H2).

Sources (both reachable from the authors' location; Binance and Bybit geo-block it and are not used):
  * Kraken Futures analytics, 5-minute: open interest (OHLC, in coins), liquidation volume (coins),
    aggressor differential (taker buy minus taker sell volume, coins).
  * Deribit public API: BTC and ETH perpetual funding, hourly.

Usage: py fetch_derivs.py --start 2026-11-01 --end 2026-12-06 --out data
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import time
import urllib.request

KRAKEN = "https://futures.kraken.com/api/charts/v1/analytics/{sym}/{kind}?since={s}&to={e}&interval=300"
DERIBIT = ("https://www.deribit.com/api/v2/public/get_funding_rate_history"
           "?instrument_name={inst}&start_timestamp={s}&end_timestamp={e}")
SYMBOLS = {"btc": "PF_XBTUSD", "eth": "PF_ETHUSD", "sol": "PF_SOLUSD", "xrp": "PF_XRPUSD",
           "ltc": "PF_LTCUSD", "bch": "PF_BCHUSD", "doge": "PF_DOGEUSD"}
UA = {"User-Agent": "qei-research-script"}


def get(url: str):
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return json.loads(r.read())
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)


def day_range(start: str, end: str):
    t = int(dt.datetime.fromisoformat(start + "T00:00:00+00:00").timestamp())
    stop = int(dt.datetime.fromisoformat(end + "T00:00:00+00:00").timestamp())
    while t < stop:
        yield t, min(t + 86400, stop)
        t += 86400


def kraken(coin: str, sym: str, args) -> None:
    rows: dict[int, dict] = {}
    for s, e in day_range(args.start, args.end):
        for kind in ("open-interest", "liquidation-volume", "aggressor-differential"):
            res = get(KRAKEN.format(sym=sym, kind=kind, s=s, e=e - 1))["result"]
            for ts, v in zip(res["timestamp"], res["data"]):
                r = rows.setdefault(ts, {"ts": ts})
                if kind == "open-interest":
                    r["oi_close"] = float(v[3])
                elif kind == "liquidation-volume":
                    r["liq"] = float(v)
                else:
                    r["aggr_diff"] = float(v)
            time.sleep(0.2)
    path = os.path.join(args.out, f"{coin}_kraken_5m.csv")
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["ts", "oi_close", "liq", "aggr_diff"])
        w.writeheader()
        for ts in sorted(rows):
            w.writerow(rows[ts])
    print(f"{path}: {len(rows)} rows")


def deribit(inst: str, name: str, args) -> None:
    out = []
    for s, e in day_range(args.start, args.end):
        out += get(DERIBIT.format(inst=inst, s=s * 1000, e=e * 1000))["result"]
        time.sleep(0.2)
    path = os.path.join(args.out, f"{name}_deribit_funding_1h.csv")
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ts", "interest_1h", "interest_8h", "index_price"])
        seen = set()
        for r in sorted(out, key=lambda r: r["timestamp"]):
            if r["timestamp"] in seen:
                continue
            seen.add(r["timestamp"])
            w.writerow([r["timestamp"] // 1000, r["interest_1h"], r["interest_8h"], r["index_price"]])
    print(f"{path}: {len(seen)} rows")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p.add_argument("--out", default="data")
    args = p.parse_args()
    os.makedirs(args.out, exist_ok=True)
    for coin, sym in SYMBOLS.items():
        try:
            kraken(coin, sym, args)
        except Exception as e:  # a missing contract should not stop the others
            print(f"{coin}: kraken failed: {e}")
    deribit("BTC-PERPETUAL", "btc", args)
    deribit("ETH-PERPETUAL", "eth", args)


if __name__ == "__main__":
    main()
