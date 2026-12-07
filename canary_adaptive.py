"""Q-Day Canary against an attacker who knows the detector (paper Section 9.1, "Adaptive attacker").

The fitted weights in canary_sim.py were trained on the naive, stealthy and flat attackers. An attacker who
knows the six features can try to look like the commonest legitimate event in old coins, an early miner
waking up. Two such attackers are added here, both working through the early coinbase outputs one miner at
a time, so every output moved on a given day belongs to one inferred owner:
  * mimic:  breaks r outputs of the current miner a day and consolidates them in one transaction to one
            fresh address, exactly like a miner wake-up, only more often;
  * drip:   the same keys, but one output per transaction, each to a fresh address (no co-spending at all).
Both defeat owner breadth. What they cannot hide is volume: at r keys a day they move 50r BTC of early
coinbase outputs a day, against a background average of about 50 BTC. A second alarm watches that volume
directly: BTC moved from early (2009-2010) coinbase outputs over the last 90 days.
Detectors compared, each set for at most one false-alarm episode per decade on the same background:
  six features, equal weights or fitted on naive/stealthy/flat (Section 7.1);
  the volume alarm alone;
  the fitted score and the volume alarm together, each given half the false-alarm budget.

Usage: py canary_adaptive.py [--years 200] [--trials 100]
"""
from __future__ import annotations

import argparse
import random

import canary_sim as cs

LONG = 90
CB = range(1000, 31000)            # indices of the early 50-BTC coinbase outputs in canary_sim.Pool
_base_attack = cs.attack_events


def attack_events(pool, rnd: random.Random, r: int, mode: str):
    if mode not in ("mimic", "drip"):
        return _base_attack(pool, rnd, r, mode)
    keys = []
    while len(keys) < r:
        m = getattr(pool, "atk_miner", None)
        taken = set(keys)
        left = [k for k in (pool.alive_of(m) if m is not None else []) if k not in taken]
        if not left:
            alive = [mm for mm in pool.miners if any(k not in taken for k in pool.alive_of(mm))]
            if not alive:
                break
            pool.atk_miner = rnd.choice(alive)
            continue
        keys += left[: r - len(keys)]
    if mode == "mimic":
        return [(keys, rnd.random(), False)] if keys else []
    return [([k], rnd.random(), False) for k in keys]


def run(seed: int, n_days: int, attack=None):
    """canary_sim.run, with the 90-day early-coinbase outflow (BTC) appended to each window."""
    rnd = random.Random(seed)
    pool = cs.Pool(rnd)
    daily, cb, out = [], [], []
    for d in range(n_days):
        txs = cs.day_events(pool, rnd)
        if attack and d >= attack[0]:
            txs += attack_events(pool, rnd, attack[1], attack[2])
        moved = {i for ins, _, _ in txs for i in ins if pool.alive[i]}
        cb.append(sum(pool.value[i] for i in moved if i in CB))
        daily.append(cs.features(pool, txs))
        if d >= cs.WIN - 1:
            out.append(cs.window_feats(daily[-cs.WIN:]) + [sum(cb[-LONG:])])
    return out


def first_alarm(w, alarm) -> int:
    hit = next((i + cs.WIN - 1 for i, f in enumerate(w) if i + cs.WIN - 1 >= 30 and alarm(f)), None)
    return (hit - 30) if hit is not None else 366


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=int, default=200)
    ap.add_argument("--trials", type=int, default=100)
    a = ap.parse_args()

    bg = run(1, a.years * 365)
    params = cs.robust(list(zip(*bg)))
    train = bg[: 365 * 20]
    att = []
    for k, (r, mode) in enumerate([(1, "naive"), (10, "naive"), (1, "stealthy"), (10, "stealthy"),
                                   (1, "flat"), (10, "flat")]):
        att += run(1000 + k, 120, (30, r, mode))[30:]

    beta6 = cs.fit_beta(train, [f[:6] for f in att], params, 6)
    bg6 = [f[:6] for f in bg]
    tau_eq, n_eq = cs.calibrate(bg6, params, [1.0] * 6, a.years)
    tau_fit, n_fit = cs.calibrate(bg6, params, beta6, a.years)
    # Two alarms sharing the budget: each set for one episode per 20 years, then checked together.
    tau_half, _ = cs.calibrate(bg6, params, beta6, a.years / 2)
    vol = sorted(f[6] for f in bg)
    lo, hi = vol[len(vol) // 2], vol[-1] + 1
    for _ in range(50):
        mid = (lo + hi) / 2
        if cs.episodes([f[6] for f in bg], mid) <= a.years / 20:
            hi = mid
        else:
            lo = mid
    v_star = hi
    both = lambda f: cs.score(f[:6], params, beta6) > tau_half or f[6] > v_star
    n_both = cs.episodes([1.0 if both(f) else 0.0 for f in bg], 0.5)
    print(f"background 90-day early-coinbase outflow: median {vol[len(vol) // 2]:,.0f} BTC, "
          f"99th pct {vol[int(len(vol) * .99)]:,.0f}, max {vol[-1]:,.0f}")
    print(f"[6 features, equal] tau {tau_eq:.2f} episodes {n_eq}; [6 features, fitted] beta "
          f"{[round(b, 2) for b in beta6]} tau {tau_fit:.2f} episodes {n_fit}")
    print(f"[volume alarm] 90-day outflow > {v_star:,.0f} BTC; [fitted + volume] fitted tau {tau_half:.2f}, "
          f"combined background episodes {n_both} in {a.years} y")
    det = {"6 features, equal": lambda f: cs.score(f[:6], params, [1.0] * 6) > tau_eq,
           "6 features, fitted": lambda f: cs.score(f[:6], params, beta6) > tau_fit,
           "volume alarm alone": lambda f: f[6] > v_star,
           "fitted + volume alarm": both}

    combos = [(r, m) for m in ("mimic", "drip") for r in (1, 3, 10, 30, 100)] + \
             [(r, m) for m in ("naive", "stealthy", "flat") for r in (1, 3, 10)]
    print("\ncolumns per detector: detected within 30 days, median delay (days), 90th percentile (days)")
    print("attacker          | " + " | ".join(f"{n:>22}" for n in det))
    for r, mode in combos:
        trials = [run(70_000 + t * 7 + r, 30 + 365, (30, r, mode)) for t in range(a.trials)]
        cells = []
        for alarm in det.values():
            d = sorted(first_alarm(w, alarm) for w in trials)
            cells.append(f"{sum(x <= 30 for x in d) / len(d):>5.0%} {d[len(d) // 2]:>6} {d[int(len(d) * .9)]:>5}")
        print(f"{mode:>8}, {r:>3}/day | " + " | ".join(f"{c:>22}" for c in cells), flush=True)


if __name__ == "__main__":
    main()
