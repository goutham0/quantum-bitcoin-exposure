"""Q-Day Canary: simulation study of detection delay and false alarms (paper Sections 7.1, 9.1).

The real backtest (Section 8.4) runs on the full chain. Until that data is in, this script measures how the
detector behaves on a synthetic population of dormant exposed outputs whose shape follows the real one:
  * ~1,000 large reused-address keys (lognormal, median 500 BTC) held by 1-3-key owners;
  * 30,000 early pay-to-public-key coinbase outputs of 50 BTC, mined 2009-2010 by miner clusters;
  * 20,000 small exposed outputs (lognormal, median 1 BTC), 2009-2016.
Background (legitimate) activity, all Poisson per day:
  * early-miner wake-up (0.05/day): one miner consolidates 1-40 coinbase outputs never linked before,
    into one transaction and one fresh address (the hardest false-positive case: unrelated co-spending);
  * large-holder wake-up (0.03/day): an owner moves its 1-3 keys to 1-2 addresses;
  * migration wave (0.005/day): one entity moves 20-200 of its own, previously linked, keys from several
    eras to 1-3 addresses (what owner migration to post-quantum outputs looks like);
  * small dust movements (2/day).
Attacks start on day 30 and break r keys a day:
  * naive: the r most valuable remaining keys, swept in batches of up to 50 inputs to one address a day;
  * stealthy: r keys drawn at random from the top 5r, one key per transaction, a fresh address per key;
  * flat: r early 50-BTC coinbase outputs drawn at random across miners (ignoring the large keys), one key
    per transaction, a fresh address per key: an attacker going after the Satoshi-era supply quietly.
Features over a 7-day window (the five of Section 7.1, plus a sixth tested here):
  f1 log(1 + BTC moved from dormant exposed outputs); f2 log(1 + co-spent input pairs from owners never
  linked before); f3 log(1 + keys moved that were in the top 500 remaining by value); f4 distinct creation
  years among moved keys; f5 log(1 + most keys sent to one destination); f6 (owner breadth, tested here) log(1 + distinct
  inferred owners, by coinbase-miner and common-input clustering, among moved outputs of at least 10 BTC).
Score C = sum_j beta_j z_j with robust z-scores from the background; tau is set so that background-only runs
raise at most one alarm episode per decade.

Usage: py canary_sim.py [--years 200] [--trials 100]   (the defaults are the settings used in the paper)
"""
from __future__ import annotations

import argparse
import bisect
import math
import random
import statistics as st

TOP_T, WIN = 500, 7


class Pool:
    def __init__(self, rnd: random.Random):
        self.value, self.year, self.owner = [], [], []
        o = 0
        for _ in range(1000):                       # large reused-address keys, owners of 1-3 keys
            self._add(rnd.lognormvariate(math.log(500), 1.2), rnd.randint(2010, 2016), o)
            if rnd.random() < 0.5:
                o += 1
        o += 1
        self.large_owners = list(range(o))
        self.miner_first = o
        for m in range(300):                         # 300 early miners, 100 coinbase outputs each
            yr = 2009 if m < 180 else 2010
            for _ in range(100):
                self._add(50.0, yr, o + m)
        o += 300
        self.miners = list(range(self.miner_first, o))
        for _ in range(20000):
            self._add(rnd.lognormvariate(0, 1.5), rnd.randint(2009, 2016), o + rnd.randrange(5000))
        self.n_owners = o + 5000
        self.alive = [True] * len(self.value)
        self.by_owner: dict[int, list[int]] = {}
        for i, ow in enumerate(self.owner):
            self.by_owner.setdefault(ow, []).append(i)
        self.order = sorted(range(len(self.value)), key=lambda i: (-self.value[i], rnd.random()))
        self.head = 0
        self.total = sum(self.value)

    def _add(self, v, y, o):
        self.value.append(v); self.year.append(y); self.owner.append(o)

    def top(self, t: int) -> list[int]:
        while not self.alive[self.order[self.head]]:
            self.head += 1
        out, j = [], self.head
        while len(out) < t and j < len(self.order):
            if self.alive[self.order[j]]:
                out.append(self.order[j])
            j += 1
        return out

    def alive_of(self, owner: int) -> list[int]:
        return [i for i in self.by_owner.get(owner, []) if self.alive[i]]


def day_events(pool: Pool, rnd: random.Random):
    """Background transactions for one day: list of (inputs, destination_id, linked_before)."""
    txs = []
    pois = lambda lam: sum(1 for _ in range(50) if rnd.random() < lam / 50)
    for _ in range(pois(0.05)):
        keys = pool.alive_of(rnd.choice(pool.miners))[: rnd.randint(1, 40)]
        if keys:
            txs.append((keys, rnd.random(), False))
    for _ in range(pois(0.03)):
        keys = pool.alive_of(rnd.choice(pool.large_owners))
        if keys:
            k = rnd.randint(1, 2)
            for j in range(k):
                part = keys[j::k]
                if part:
                    txs.append((part, rnd.random(), True))
    for _ in range(pois(0.005)):
        keys = [i for i in pool.alive_of(rnd.randrange(pool.miner_first, pool.n_owners))]
        extra = [i for i in pool.top(3000)[1000:] if rnd.random() < 0.03]      # an entity holding many eras
        keys = (keys + extra)[: rnd.randint(20, 200)]
        dests = [rnd.random() for _ in range(rnd.randint(1, 3))]
        for j, d in enumerate(dests):
            part = keys[j::len(dests)]
            if part:
                txs.append((part, d, True))
    for _ in range(pois(2.0)):
        i = rnd.randrange(31000, len(pool.value))
        if pool.alive[i]:
            txs.append(([i], rnd.random(), True))
    return txs


def attack_events(pool: Pool, rnd: random.Random, r: int, mode: str):
    if mode == "naive":
        keys = pool.top(r)
        dest = rnd.random()
        return [(keys[j:j + 50], dest, False) for j in range(0, len(keys), 50)]
    if mode == "stealthy":
        band = pool.top(5 * r)
        keys = rnd.sample(band, min(r, len(band)))
    else:
        keys = set()
        for _ in range(50 * r):                      # rejection sampling; stops when the pool runs dry
            if len(keys) == r:
                break
            k = rnd.randrange(1000, 31000)
            if pool.alive[k]:
                keys.add(k)
        keys = list(keys)
    return [([k], rnd.random(), False) for k in keys]


def features(pool: Pool, txs) -> tuple:
    """Daily raw quantities, summed into 7-day windows later."""
    top = set(pool.top(TOP_T))
    moved = [i for ins, _, _ in txs for i in ins if pool.alive[i]]
    value = sum(pool.value[i] for i in moved)
    # Inputs co-spent in one transaction that no earlier transaction linked (same miner or not: the chain
    # cannot tell, which is why early-miner consolidations are the hard false-positive case).
    pairs = sum(len(ins) * (len(ins) - 1) // 2 for ins, _, linked in txs if not linked)
    # Inferred owners: inputs of a transaction already linked on chain count as one cluster (common-input
    # heuristic); unlinked inputs count separately unless they share a coinbase miner (miner clustering).
    owners = set()
    for ins, _, linked in txs:
        big = [i for i in ins if pool.alive[i] and pool.value[i] >= 10]
        if big:
            owners |= {("c", pool.owner[big[0]])} if linked else {("o", pool.owner[i]) for i in big}
    ntop = sum(1 for i in moved if i in top)
    years = {pool.year[i] for i in moved}
    dest: dict[float, int] = {}
    for ins, d, _ in txs:
        dest[d] = dest.get(d, 0) + len(ins)
    for i in moved:
        pool.alive[i] = False
    return value, pairs, ntop, years, max(dest.values(), default=0), owners


def window_feats(days: list[tuple]) -> list[float]:
    v = sum(d[0] for d in days); p = sum(d[1] for d in days); t = sum(d[2] for d in days)
    yrs = set().union(*[d[3] for d in days]); mx = max(d[4] for d in days)
    own = set().union(*[d[5] for d in days])
    return [math.log1p(v), math.log1p(p), math.log1p(t), float(len(yrs)), math.log1p(mx), math.log1p(len(own))]


def run(seed: int, n_days: int, attack=None):
    rnd = random.Random(seed)
    pool = Pool(rnd)
    exposed0 = pool.total
    daily, out, stolen = [], [], []
    for d in range(n_days):
        txs = day_events(pool, rnd)
        s = 0.0
        if attack and d >= attack[0]:
            atx = attack_events(pool, rnd, attack[1], attack[2])
            s = sum(pool.value[i] for ins, _, _ in atx for i in ins if pool.alive[i])
            txs += atx
        stolen.append(s)
        daily.append(features(pool, txs))
        if d >= WIN - 1:
            out.append(window_feats(daily[-WIN:]))
    return out, stolen


def robust(cols):
    params = []
    for c in cols:
        med = st.median(c)
        mad = 1.4826 * st.median([abs(x - med) for x in c])
        params.append((med, mad if mad > 0 else (st.pstdev(c) or 1.0)))
    return params


def score(f, params, beta):
    return sum(b * (x - m) / s for x, (m, s), b in zip(f, params, beta))


def episodes(scores, tau):
    n, on = 0, False
    for c in scores:
        if c > tau and not on:
            n += 1
        on = c > tau
    return n


def fit_beta(bg, att, params, k):
    """Weighted logistic regression of attack vs background windows on the first k z-scores."""
    X = [[(x - m) / s for x, (m, s) in zip(f[:k], params)] for f in bg + att]
    y = [0] * len(bg) + [1] * len(att)
    wt = [len(att) / len(bg)] * len(bg) + [1.0] * len(att)
    w = [0.0] * (k + 1)
    for _ in range(400):
        g = [0.0] * (k + 1)
        for xi, yi, wi in zip(X, y, wt):
            z = w[0] + sum(a * b for a, b in zip(w[1:], xi))
            e = (yi - 1 / (1 + math.exp(-max(-30, min(30, z))))) * wi
            g[0] += e
            for j in range(k):
                g[j + 1] += e * xi[j]
        w = [wj + 0.05 * gj / len(X) for wj, gj in zip(w, g)]
    return [max(0.0, b) for b in w[1:]]


def calibrate(bg, params, beta, years):
    s = [score(f, params, beta) for f in bg]
    lo, hi = sorted(s)[len(s) // 2], max(s) + 1
    for _ in range(40):                              # smallest tau with <= 1 alarm episode per decade
        mid = (lo + hi) / 2
        if episodes(s, mid) <= years / 10:
            hi = mid
        else:
            lo = mid
    return hi, episodes(s, hi)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=int, default=200)
    ap.add_argument("--trials", type=int, default=100)
    a = ap.parse_args()
    bg, _ = run(1, a.years * 365)
    params = robust(list(zip(*bg)))
    print("background feature medians/scales:", [(round(m, 2), round(s, 2)) for m, s in params])
    att = []
    for k, (r, mode) in enumerate([(1, "naive"), (10, "naive"), (1, "stealthy"), (10, "stealthy"),
                                   (1, "flat"), (10, "flat")]):
        w, _ = run(1000 + k, 120, (30, r, mode))
        att += w[30:]
    train = bg[: 365 * 20]
    variants = {"5 features, equal": (5, [1.0] * 5), "5 features, fitted": (5, fit_beta(train, att, params, 5)),
                "6 features, equal": (6, [1.0] * 6), "6 features, fitted": (6, fit_beta(train, att, params, 6))}
    taus = {}
    for name, (k, beta) in variants.items():
        taus[name] = calibrate([f[:k] for f in bg], params, beta, a.years)
        print(f"[{name}] beta {[round(b, 2) for b in beta]} tau {taus[name][0]:.2f} "
              f"background episodes {taus[name][1]} in {a.years} y")
    res = {name: {} for name in variants}
    combos = [(r, m) for m in ("naive", "stealthy") for r in (1, 10, 100)] + [(r, "flat") for r in (1, 3, 10, 30, 100)]
    for r, mode in combos:
        if True:
            trials = [run(50_000 + t * 7 + r, 30 + 365, (30, r, mode)) for t in range(a.trials)]
            for name, (k, beta) in variants.items():
                tau = taus[name][0]
                delays, btc = [], []
                for w, stolen in trials:
                    hit = next((i + WIN - 1 for i, f in enumerate(w)
                                if i + WIN - 1 >= 30 and score(f[:k], params, beta) > tau), None)
                    dly = (hit - 30) if hit is not None else 366
                    delays.append(dly)
                    btc.append(sum(stolen[30: 30 + min(dly, 365) + 1]))
                delays.sort(); btc.sort()
                res[name][(r, mode)] = (sum(d <= 30 for d in delays) / len(delays), delays[len(delays) // 2],
                                        delays[int(len(delays) * .9)], btc[len(btc) // 2])
    for name in variants:
        print(f"\n[{name}]  r/day attacker | detected<=30d  median delay  p90 delay  keys broken by alarm  median BTC lost")
        for (r, mode), (p30, md, p90, b) in res[name].items():
            keys = "365+ days" if md > 365 else f"{r * (md + 1):,}"
            print(f"  {r:>4} {mode:>9} | {p30:>12.0%} {md:>12} {p90:>10} {keys:>20} {b:>16,.0f}")


if __name__ == "__main__":
    main()
