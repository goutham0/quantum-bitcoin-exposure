"""Robustness checks for the event study (paper Appendix A.5).

1. BTC CAR, 1-5 Dec, under alternative normal-return models:
   constant mean (60 d), constant mean (30 d), zero mean, and a robust scale (MAD) for the t-statistic.
2. Placebo: every 5-day window in the 2 Oct - 30 Nov estimation sample, so the event CAR can be ranked
   against windows with no event.
3. Beta gap (each altcoin vs BTC) with: a 30-day beta, and hourly returns instead of daily.

Usage: py robustness.py --data data
"""
from __future__ import annotations

import argparse
import datetime as dt
import math
import os

import numpy as np

from leverage_test import COINS, daily_returns, load_closes

EV = [dt.date(2026, 12, k) for k in range(1, 6)]
D1 = dt.date(2026, 12, 1)


def car_variants(r: dict) -> None:
    est = sorted(d for d in r if d < D1)
    ev = sum(r[d] for d in EV)
    print(f"BTC raw 1-5 Dec log return {ev * 100:+.1f}% (simple {math.expm1(ev):+.1%})")
    for label, days in [("constant mean, 60 d", est), ("constant mean, 30 d", est[-30:])]:
        x = np.array([r[d] for d in days])
        mu, sd = x.mean(), x.std(ddof=1)
        mad = 1.4826 * np.median(np.abs(x - np.median(x)))
        car = ev - 5 * mu
        print(f"  {label}: mu {mu * 100:+.2f}%/d sd {sd * 100:.2f}%  CAR {math.expm1(car):+.1%}  "
              f"t {car / (sd * math.sqrt(5)):+.1f}  t(MAD scale {mad * 100:.2f}%) {car / (mad * math.sqrt(5)):+.1f}")
    x = np.array([r[d] for d in est])
    sd0 = math.sqrt(np.mean(x ** 2))
    print(f"  zero mean: CAR {math.expm1(ev):+.1%}  t {ev / (sd0 * math.sqrt(5)):+.1f}")
    # Placebo windows
    w = [sum(r[est[i + k]] for k in range(5)) for i in range(len(est) - 4)]
    w = np.array(w)
    print(f"  placebo: {len(w)} overlapping 5-day windows in the estimation sample; "
          f"min {w.min() * 100:+.1f}%, 5th pct {np.percentile(w, 5) * 100:+.1f}%, "
          f"windows at or below the event: {(w <= ev).sum()}")
    one = np.array([r[d] for d in est])
    worst = min(r[d] for d in EV)
    print(f"  worst event day {worst * 100:+.1f}% vs worst estimation day {one.min() * 100:+.1f}% "
          f"({min(est, key=lambda d: r[d])})")


def hourly(closes: dict[int, float]) -> dict[int, float]:
    hrs = {}
    for ts in sorted(closes):
        if ts % 3600 == 3540:
            hrs[ts] = closes[ts]
    t = sorted(hrs)
    return {t[i]: math.log(hrs[t[i]] / hrs[t[i - 1]]) for i in range(1, len(t)) if t[i] - t[i - 1] == 3600}


def beta_gap(x, y, ev_x, ev_y, n_ev):
    X = np.column_stack([np.ones(len(x)), x])
    (a, b), *_ = np.linalg.lstsq(X, y, rcond=None)
    sd = float(np.std(y - X @ np.array([a, b]), ddof=2))
    rel = ev_y - (n_ev * a + b * ev_x)
    return b, rel, rel / (sd * math.sqrt(n_ev))


def beta_variants(data: str) -> None:
    btc_cl = load_closes(os.path.join(data, "btc_1m.csv"))
    btc_d, btc_h = daily_returns(btc_cl), hourly(btc_cl)
    t1 = int(dt.datetime(2026, 12, 1, tzinfo=dt.UTC).timestamp())
    t6 = int(dt.datetime(2026, 12, 6, tzinfo=dt.UTC).timestamp())
    print("\nBeta gap robustness: [daily 60 d] [daily 30 d] [hourly 60 d]  (pp, t)")
    for c in COINS[1:]:
        cl = load_closes(os.path.join(data, f"{c}_1m.csv"))
        r_d, r_h = daily_returns(cl), hourly(cl)
        est = sorted(d for d in r_d if d < D1 and d in btc_d)
        out = []
        for days in (est, est[-30:]):
            b, rel, t = beta_gap(np.array([btc_d[d] for d in days]), np.array([r_d[d] for d in days]),
                                 sum(btc_d[d] for d in EV), sum(r_d[d] for d in EV), 5)
            out.append(f"b {b:.2f} {rel * 100:+.1f} (t {t:+.1f})")
        hs = [h for h in r_h if h < t1 and h in btc_h]
        he = [h for h in r_h if t1 <= h < t6 and h in btc_h]
        b, rel, t = beta_gap(np.array([btc_h[h] for h in hs]), np.array([r_h[h] for h in hs]),
                             sum(btc_h[h] for h in he), sum(r_h[h] for h in he), len(he))
        out.append(f"b {b:.2f} {rel * 100:+.1f} (t {t:+.1f})")
        print(f"  {c.upper():>4}: " + "  |  ".join(out))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data")
    a = ap.parse_args()
    car_variants(daily_returns(load_closes(os.path.join(a.data, "btc_1m.csv"))))
    beta_variants(a.data)
