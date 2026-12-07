"""Event study of the 3 December 2026 sell-off (paper Section 5.4, H1 and the price side of H3).

Fetches 1-minute BTC-USD candles from Coinbase Exchange's public market-data API
(no account, no key), computes log returns, and reports:
  * cumulative return over windows around time 0,
  * the intraday low and the peak-to-trough drop,
  * abnormal returns against the pre-event mean and volatility (constant-mean model),
    with a t-statistic per window.

Usage:
  py event_study.py fetch --start 2026-10-01 --end 2026-12-06 --out btc_1m.csv
  py event_study.py analyse --csv btc_1m.csv --t0 "2026-12-03T14:00:00Z"
Time 0 must be set to the NSA advisory's release time once confirmed from the primary source.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import time
import urllib.request

API = "https://api.exchange.coinbase.com/products/{p}/candles?granularity=60&start={s}&end={e}"


def parse_t(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(dt.UTC)


def fetch(args) -> None:
    start, end = parse_t(args.start + "T00:00:00Z"), parse_t(args.end + "T00:00:00Z")
    rows: dict[int, list] = {}
    t = start
    while t < end:
        t2 = min(t + dt.timedelta(minutes=300), end)          # API returns at most 300 candles
        url = API.format(p=args.product, s=t.isoformat(), e=t2.isoformat())
        req = urllib.request.Request(url, headers={"User-Agent": "qei-research-script"})
        with urllib.request.urlopen(req, timeout=60) as r:
            for ts, low, high, opn, close, vol in json.loads(r.read()):
                rows[ts] = [ts, opn, high, low, close, vol]
        t = t2
        time.sleep(0.35)                                        # stay under the public rate limit
    with open(args.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ts", "open", "high", "low", "close", "volume"])
        for ts in sorted(rows):
            w.writerow(rows[ts])
    print(f"wrote {len(rows)} candles to {args.out}")


def analyse(args) -> None:
    with open(args.csv) as f:
        data = [(int(r["ts"]), float(r["close"]), float(r["low"])) for r in csv.DictReader(f)]
    data.sort()
    t0 = int(parse_t(args.t0).timestamp())
    rets = [(data[i][0], math.log(data[i][1] / data[i - 1][1])) for i in range(1, len(data))
            if data[i][0] - data[i - 1][0] == 60]
    est = [r for ts, r in rets if t0 - args.est_days * 86400 <= ts < t0 - 86400]
    mu = sum(est) / len(est)
    sd = math.sqrt(sum((r - mu) ** 2 for r in est) / (len(est) - 1))
    print(f"estimation window: {len(est)} minutes, mean {mu:.2e}, sd {sd:.2e}")
    for label, a, b in [("-60m..0", -60, 0), ("0..+15m", 0, 15), ("0..+60m", 0, 60),
                        ("0..+6h", 0, 360), ("0..+24h", 0, 1440), ("0..+48h", 0, 2880)]:
        win = [r for ts, r in rets if t0 + a * 60 <= ts < t0 + b * 60]
        if not win:
            continue
        car = sum(r - mu for r in win)
        tstat = car / (sd * math.sqrt(len(win)))
        print(f"{label:>9}: CAR {math.expm1(car):+.2%}  raw {math.expm1(sum(win)):+.2%}  t={tstat:+.1f}")
    day = [(ts, c, lo) for ts, c, lo in data if t0 - 86400 <= ts < t0 + 2 * 86400]
    pre = max(c for ts, c, lo in day if ts < t0)
    low_ts, _, low = min(day, key=lambda x: x[2])
    print(f"pre-event 24h high close {pre:,.0f}; low {low:,.0f} at "
          f"{dt.datetime.fromtimestamp(low_ts, dt.UTC):%Y-%m-%d %H:%M} UTC; drop {low / pre - 1:+.1%}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--product", default="BTC-USD")
    f.add_argument("--start", required=True)
    f.add_argument("--end", required=True)
    f.add_argument("--out", default="btc_1m.csv")
    a = sub.add_parser("analyse")
    a.add_argument("--csv", required=True)
    a.add_argument("--t0", required=True)
    a.add_argument("--est-days", type=int, default=60)
    args = p.parse_args()
    {"fetch": fetch, "analyse": analyse}[args.cmd](args)


if __name__ == "__main__":
    main()
