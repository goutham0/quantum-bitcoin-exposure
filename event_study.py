"""Event study of the December 2026 sell-off (paper Appendix A.2, H1).

Fetches 1-minute BTC-USD candles from Coinbase Exchange's public market-data API
(no account, no key), computes log returns, and reports:
  * cumulative return over windows around time 0,
  * the intraday low and the peak-to-trough drop,
  * abnormal returns against the pre-event mean and volatility (constant-mean model),
    with a t-statistic per window.

Usage:
  py event_study.py fetch --start 2026-10-01 --end 2026-12-06 --out btc_1m.csv
  py event_study.py analyse --csv data/btc_1m.csv --t0 "2026-12-01T00:00:00Z"
  py event_study.py daily --csv data/btc_1m.csv      (the day-by-day table, worst hours and trough of A.2)
The time of day of the 2 December releases is not confirmed, so the paper works with daily event times.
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


def daily(args) -> None:
    """The day-by-day table of Appendix A.2, the two worst hours and the trough."""
    with open(args.csv) as f:
        data = sorted((int(r["ts"]), float(r["close"]), float(r["low"]), float(r["high"]), float(r["volume"]))
                      for r in csv.DictReader(f))
    day_of = lambda ts: dt.datetime.fromtimestamp(ts, dt.UTC).date()
    close, vol, rv2, prev = {}, {}, {}, None
    for ts, c, lo, hi, v in data:
        d = day_of(ts)
        close[d] = c
        vol[d] = vol.get(d, 0.0) + v
        if prev and ts - prev[0] == 60:
            rv2[d] = rv2.get(d, 0.0) + math.log(c / prev[1]) ** 2
        prev = (ts, c)
    days = sorted(close)
    lr = {days[i]: math.log(close[days[i]] / close[days[i - 1]]) for i in range(1, len(days))}
    est = [d for d in lr if dt.date(2026, 10, 2) <= d <= dt.date(2026, 11, 30)]
    mu = sum(lr[d] for d in est) / len(est)
    sd = math.sqrt(sum((lr[d] - mu) ** 2 for d in est) / (len(est) - 1))
    base = [d for d in vol if dt.date(2026, 10, 1) <= d <= dt.date(2026, 11, 30)]   # Oct-Nov daily median
    med = lambda xs: (sorted(xs)[(len(xs) - 1) // 2] + sorted(xs)[len(xs) // 2]) / 2
    vmed, rmed = med([vol[d] for d in base]), med([math.sqrt(rv2[d]) for d in base])
    print(f"constant-mean model on {len(est)} daily log returns, {est[0]} to {est[-1]}: "
          f"mean {mu:+.2%}/day, sd {sd:.2%}; largest daily fall {math.expm1(min(lr[d] for d in est)):+.1%}")
    print("day      return   abnormal   z     cum(from 1 Dec)  t     volume/median  realised vol/median")
    cum, n = 0.0, 0
    for d in [dt.date(2026, 12, k) for k in range(1, 6)]:
        ar = lr[d] - mu
        cum += ar; n += 1
        print(f"{d:%d %b}  {math.expm1(lr[d]):+7.2%}  {ar:+7.2%}  {ar / sd:+5.1f}  {math.expm1(cum):+8.2%}"
              f"  {cum / (sd * math.sqrt(n)):+5.1f}  {vol[d] / vmed:9.1f}x  {math.sqrt(rv2[d]) / rmed:12.1f}x")
    ev = [x for x in data if dt.date(2026, 12, 1) <= day_of(x[0]) <= dt.date(2026, 12, 5)]
    by_ts = {ts: c for ts, c, *_ in ev}
    hours = sorted(((by_ts[ts] / by_ts[ts - 3600] - 1, ts) for ts in by_ts if ts - 3600 in by_ts))
    shown = []
    for r, ts in hours:
        if all(abs(ts - s) >= 3600 * 6 for _, s in shown):
            shown.append((r, ts))
        if len(shown) == 2:
            break
    for r, ts in shown:
        print(f"worst hour: {r:+.2%} in the hour to {dt.datetime.fromtimestamp(ts, dt.UTC):%d %b %H:%M} UTC")
    hi = max((x for x in ev if day_of(x[0]) <= dt.date(2026, 12, 2)), key=lambda x: x[1])   # highest close
    lo = min(ev, key=lambda x: x[2])
    print(f"1-2 Dec high close {hi[1]:,.0f}; trough {lo[2]:,.0f} at "
          f"{dt.datetime.fromtimestamp(lo[0], dt.UTC):%d %b %H:%M} UTC ({lo[2] / hi[3] - 1:+.1%}); "
          f"{len(data):,} candles in the file")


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
    d = sub.add_parser("daily")
    d.add_argument("--csv", required=True)
    args = p.parse_args()
    {"fetch": fetch, "analyse": analyse, "daily": daily}[args.cmd](args)


if __name__ == "__main__":
    main()
