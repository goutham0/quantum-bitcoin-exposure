"""Hourly cumulative return of each coin from 30 Nov 23:59 UTC to 6 Dec 00:00 UTC (paper Figure 3).

Usage: py cross_asset_paths.py --data data --out data/cross_asset_hourly.csv
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import os

from leverage_test import COINS, U, load_closes


def at(closes: dict[int, float], t: int) -> float:
    while t not in closes:
        t -= 60
    return closes[t]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data")
    ap.add_argument("--out", default="data/cross_asset_hourly.csv")
    a = ap.parse_args()
    t0 = U("2026-12-01T00:00:00")
    coins = [c for c in COINS if os.path.exists(os.path.join(a.data, f"{c}_1m.csv"))]
    cl = {c: load_closes(os.path.join(a.data, f"{c}_1m.csv")) for c in coins}
    base = {c: at(cl[c], t0 - 60) for c in coins}
    with open(a.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["time_utc"] + coins)
        for h in range(0, 5 * 24 + 1):
            t = t0 + h * 3600 - 60
            w.writerow([dt.datetime.fromtimestamp(t + 60, dt.UTC).strftime("%Y-%m-%dT%H:%M")]
                       + [round((at(cl[c], t) / base[c] - 1) * 100, 2) for c in coins])
    print(f"wrote {a.out} for {', '.join(coins)}")


if __name__ == "__main__":
    main()
