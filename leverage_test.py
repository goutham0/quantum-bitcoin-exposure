"""H3 (leverage) and H2 (cross-asset) analysis for the December 2026 sell-off.

H3: 5-minute BTC returns (Coinbase spot) regressed on Kraken Futures liquidation volume,
    open-interest change and taker imbalance, OLS with Newey-West (HAC) standard errors,
    on the baseline (1-30 Nov) and the event window (3-5 Dec).
H2 (price side): daily constant-mean cumulative abnormal returns, 1-5 Dec, per coin,
    with each coin's open-interest change as a leverage measure. Exposure shares per coin
    come later from BigQuery.

Usage: py leverage_test.py --data data
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import math
import os

import numpy as np

U = lambda s: int(dt.datetime.fromisoformat(s + "+00:00").timestamp())
BASE = (U("2026-11-01T00:00:00"), U("2026-12-01T00:00:00"))
EVENT = (U("2026-12-03T00:00:00"), U("2026-12-06T00:00:00"))
COINS = ["btc", "eth", "sol", "xrp", "ltc", "bch", "doge"]


def load_closes(path: str) -> dict[int, float]:
    with open(path) as f:
        return {int(r["ts"]): float(r["close"]) for r in csv.DictReader(f)}


def load_kraken(path: str) -> dict[int, dict]:
    with open(path) as f:
        return {int(r["ts"]): {k: float(v) if v not in ("", None) else math.nan
                               for k, v in r.items() if k != "ts"} for r in csv.DictReader(f)}


def ols_hac(y: np.ndarray, X: np.ndarray, lags: int = 12):
    """OLS with Newey-West standard errors. X includes the constant."""
    XtX_inv = np.linalg.inv(X.T @ X)
    b = XtX_inv @ X.T @ y
    e = y - X @ b
    Xe = X * e[:, None]
    S = Xe.T @ Xe
    for l in range(1, lags + 1):
        w = 1 - l / (lags + 1)
        G = Xe[l:].T @ Xe[:-l]
        S += w * (G + G.T)
    V = XtX_inv @ S @ XtX_inv
    se = np.sqrt(np.diag(V))
    r2 = 1 - (e @ e) / ((y - y.mean()) @ (y - y.mean()))
    return b, se, r2


def five_min_returns(closes: dict[int, float], buckets: list[int]) -> dict[int, float]:
    """Return over bucket [ts, ts+300): close of last minute vs close of last minute of previous bucket."""
    out = {}
    for ts in buckets:
        a, b = closes.get(ts - 60), closes.get(ts + 240)
        if a and b:
            out[ts] = math.log(b / a)
    return out


def h3(data: str) -> None:
    closes = load_closes(os.path.join(data, "btc_1m.csv"))
    k = load_kraken(os.path.join(data, "btc_kraken_5m.csv"))
    ts_sorted = sorted(k)
    ret = five_min_returns(closes, ts_sorted)
    rows = []
    prev = None
    for ts in ts_sorted:
        r = k[ts]
        if prev is not None and ts in ret and r["oi_close"] > 0 and prev["oi_close"] > 0:
            rows.append((ts, ret[ts] * 100, r["liq"], math.log(r["oi_close"] / prev["oi_close"]) * 100,
                         r["aggr_diff"]))
        prev = r
    arr = np.array(rows)
    print(f"H3 sample: {len(arr)} five-minute buckets with spot return and Kraken data")
    for label, (a, b) in [("baseline 1-30 Nov", BASE), ("event 3-5 Dec", EVENT)]:
        m = (arr[:, 0] >= a) & (arr[:, 0] < b)
        sub = arr[m]
        # Standardise regressors on the baseline so coefficients are per baseline-SD.
        base = arr[(arr[:, 0] >= BASE[0]) & (arr[:, 0] < BASE[1])]
        mu, sd = base[:, 2:].mean(0), base[:, 2:].std(0)
        Z = (sub[:, 2:] - mu) / sd
        X = np.column_stack([np.ones(len(sub)), Z])
        b, se, r2 = ols_hac(sub[:, 1], X)
        names = ["const", "liquidations", "dOI", "taker imbalance"]
        print(f"\n{label}: n={len(sub)}, R2={r2:.3f}  (return in %, regressors per baseline SD)")
        for n, bi, si in zip(names, b, se):
            print(f"  {n:>16}: {bi:+.4f}  (t={bi / si:+.1f})")
    # Descriptives for the event window.
    base = arr[(arr[:, 0] >= BASE[0]) & (arr[:, 0] < BASE[1])]
    ev = arr[(arr[:, 0] >= EVENT[0]) & (arr[:, 0] < EVENT[1])]
    p99 = np.percentile(base[:, 2], 99)
    hot = ev[:, 2] > p99
    down = ev[:, 1] < 0
    print(f"\nliquidations: baseline daily mean {base[:, 2].sum() / 30:.1f} BTC; "
          f"event daily mean {ev[:, 2].sum() / 3:.1f} BTC ({ev[:, 2].sum() / 3 / (base[:, 2].sum() / 30):.1f}x)")
    print(f"buckets above baseline p99 liquidation ({p99:.2f} BTC): {hot.sum()} of {len(ev)} "
          f"({hot.mean():.1%}); they carry {(-ev[hot & down, 1]).sum() / (-ev[down, 1]).sum():.1%} "
          f"of the event window's summed down-moves")
    oi = {ts: k[ts]["oi_close"] for ts in ts_sorted}
    def oi_at(s):
        t = U(s)
        return oi.get(t) or oi[min(oi, key=lambda x: abs(x - t))]
    o1, o2, o3 = oi_at("2026-12-02T00:00:00"), oi_at("2026-12-04T12:00:00"), oi_at("2026-12-05T23:55:00")
    print(f"Kraken BTC open interest: 2 Dec 00:00 {o1:,.0f} BTC; 4 Dec 12:00 {o2:,.0f}; 5 Dec end {o3:,.0f} "
          f"({o3 / o1 - 1:+.1%})")
    # Largest liquidation buckets
    top = ev[np.argsort(-ev[:, 2])[:5]]
    for t, r, lq, d, ag in top:
        print(f"  top liq bucket {dt.datetime.fromtimestamp(int(t), dt.UTC):%m-%d %H:%M} UTC: "
              f"{lq:.1f} BTC liquidated, return {r:+.2f}%, dOI {d:+.2f}%, taker imbalance {ag:+.0f} BTC")
    fpath = os.path.join(data, "btc_deribit_funding_1h.csv")
    if os.path.exists(fpath):
        with open(fpath) as f:
            fr = [(int(r["ts"]), float(r["interest_8h"])) for r in csv.DictReader(f)]
        b8 = [v for t, v in fr if BASE[0] <= t < BASE[1]]
        pre = [v for t, v in fr if U("2026-12-01T00:00:00") <= t < U("2026-12-03T00:00:00")]
        evf = [v for t, v in fr if EVENT[0] <= t < EVENT[1]]
        print(f"Deribit BTC 8h funding, mean: Nov {np.mean(b8) * 100:+.4f}%  1-2 Dec {np.mean(pre) * 100:+.4f}%  "
              f"3-5 Dec {np.mean(evf) * 100:+.4f}%")


def daily_car(closes: dict[int, float]):
    days = {}
    for ts in sorted(closes):
        days[dt.datetime.fromtimestamp(ts, dt.UTC).date()] = closes[ts]
    d = sorted(days)
    r = {d[i]: math.log(days[d[i]] / days[d[i - 1]]) for i in range(1, len(d))}
    est = [v for k, v in r.items() if k < dt.date(2026, 12, 1)]
    mu, sd = float(np.mean(est)), float(np.std(est, ddof=1))
    win = [r[dt.date(2026, 12, k)] for k in range(1, 6)]
    car = sum(x - mu for x in win)
    return math.expm1(car), car / (sd * math.sqrt(5)), sd


def daily_returns(closes: dict[int, float]) -> dict:
    days = {}
    for ts in sorted(closes):
        days[dt.datetime.fromtimestamp(ts, dt.UTC).date()] = closes[ts]
    d = sorted(days)
    return {d[i]: math.log(days[d[i]] / days[d[i - 1]]) for i in range(1, len(d))}


def beta_test(data: str) -> None:
    """Each coin's beta to BTC on the estimation window, and its 1-5 Dec return vs beta x BTC return."""
    btc = daily_returns(load_closes(os.path.join(data, "btc_1m.csv")))
    ev_days = [dt.date(2026, 12, k) for k in range(1, 6)]
    btc_ev = sum(btc[d] for d in ev_days)
    print(f"\nBeta to BTC (2 Oct-30 Nov daily) and 1-5 Dec return vs prediction; BTC raw {math.expm1(btc_ev):+.1%}")
    for c in COINS[1:]:
        p = os.path.join(data, f"{c}_1m.csv")
        if not os.path.exists(p):
            continue
        r = daily_returns(load_closes(p))
        est = [d for d in r if d < dt.date(2026, 12, 1) and d in btc]
        x = np.array([btc[d] for d in est]); y = np.array([r[d] for d in est])
        X = np.column_stack([np.ones(len(x)), x])
        (a, b), *_ = np.linalg.lstsq(X, y, rcond=None)
        resid_sd = float(np.std(y - X @ np.array([a, b]), ddof=2))
        corr = float(np.corrcoef(x, y)[0, 1])
        raw = sum(r[d] for d in ev_days)
        pred = 5 * a + b * btc_ev
        rel = raw - pred
        print(f"  {c.upper():>4}: beta {b:.2f} (corr {corr:.2f}); raw {math.expm1(raw):+.1%}, "
              f"predicted {math.expm1(pred):+.1%}, relative to BTC-implied {rel * 100:+.1f} pp "
              f"(t={rel / (resid_sd * math.sqrt(5)):+.1f})")


def h2(data: str) -> None:
    print("\nH2 price side: CAR 1-5 Dec (constant-mean, 60-day estimation)")
    for c in COINS:
        p = os.path.join(data, f"{c}_1m.csv")
        if not os.path.exists(p):
            print(f"  {c}: no price file")
            continue
        car, t, sd = daily_car(load_closes(p))
        kp = os.path.join(data, f"{c}_kraken_5m.csv")
        doi = ""
        if os.path.exists(kp):
            k = load_kraken(kp)
            ts = sorted(t_ for t_ in k if k[t_]["oi_close"] > 0)
            a = min(ts, key=lambda x: abs(x - U("2026-12-02T00:00:00")))
            b = min(ts, key=lambda x: abs(x - U("2026-12-05T23:55:00")))
            doi = f"  Kraken OI change {k[b]['oi_close'] / k[a]['oi_close'] - 1:+.1%}"
        print(f"  {c.upper():>4}: CAR {car:+.1%} (t={t:+.1f}, daily sd {sd * 100:.2f}%){doi}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data")
    a = ap.parse_args()
    h3(a.data)
    h2(a.data)
    beta_test(a.data)
