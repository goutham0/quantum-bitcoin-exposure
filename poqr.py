"""Proof of Quantum Readiness (PoQR): reference implementation of parts 1 and 2 (paper Section 7.2).

Part 1, public exposure commitment: a binary Merkle tree over every unspent output at block N,
    leaf = H(0x00 | outpoint | value | x), sorted by outpoint, so anyone can rebuild the root from the chain.
Part 2, custodian commitment: a Merkle-sum tree over the custodian's reserve outputs. Each node carries two
    sums, total value V and hidden value H = sum v(1-x), and the hash of a node commits to both children's
    hashes AND sums (the fix for the Merkle-sum-tree flaw of Hu, Zhang and Guo 2019, where only the parent sum
    was hashed). A leaf hides its outpoint behind a random 32-byte salt.
Part 3 (the zero-knowledge proof) is not implemented here. `audit()` checks the same statements (a) and (c)
    in the clear, for an auditor who is shown the leaves; `zk_cost()` counts what a circuit must prove per output.

Usage:
  py poqr.py bench               # build/prove/verify times and proof sizes, 10^3..10^6 reserve outputs
"""
from __future__ import annotations

import hashlib
import os
import struct
import sys
import time
from dataclasses import dataclass

H = lambda b: hashlib.sha256(b).digest()
LEAF, NODE = b"\x00", b"\x01"


@dataclass(frozen=True)
class Utxo:
    outpoint: bytes          # 36 bytes: txid (32) + vout (4)
    value: int               # satoshis, >= 0
    exposed: int             # 1 if the public key is visible on chain (paper Section 8.2), else 0


# ---------- Part 1: public exposure commitment ----------

def public_leaf(u: Utxo) -> bytes:
    return H(LEAF + u.outpoint + struct.pack(">QB", u.value, u.exposed))


def merkle_levels(leaves: list[bytes]) -> list[list[bytes]]:
    levels = [leaves]
    while len(levels[-1]) > 1:
        cur = levels[-1]
        if len(cur) % 2:
            cur = cur + [cur[-1]]
        levels.append([H(NODE + cur[i] + cur[i + 1]) for i in range(0, len(cur), 2)])
    return levels


class ExposureCommitment:
    def __init__(self, utxos: list[Utxo]):
        self.utxos = sorted(utxos, key=lambda u: u.outpoint)
        self.index = {u.outpoint: i for i, u in enumerate(self.utxos)}
        self.levels = merkle_levels([public_leaf(u) for u in self.utxos])
        self.root = self.levels[-1][0]

    def prove(self, outpoint: bytes) -> list[bytes]:
        i, path = self.index[outpoint], []
        for lvl in self.levels[:-1]:
            sib = i ^ 1
            path.append(lvl[sib] if sib < len(lvl) else lvl[i])
            i //= 2
        return path

    def position(self, outpoint: bytes) -> int:
        return self.index[outpoint]


def verify_public(root: bytes, u: Utxo, pos: int, path: list[bytes]) -> bool:
    h = public_leaf(u)
    for sib in path:
        h = H(NODE + (h + sib if pos % 2 == 0 else sib + h))
        pos //= 2
    return h == root


# ---------- Part 2: custodian Merkle-sum tree ----------

@dataclass(frozen=True)
class SumNode:
    h: bytes
    v: int      # total value
    hid: int    # hidden value, sum v(1-x)


def custodian_leaf(u: Utxo, salt: bytes) -> SumNode:
    hid = u.value * (1 - u.exposed)
    return SumNode(H(LEAF + salt + u.outpoint + struct.pack(">QQ", u.value, hid)), u.value, hid)


def combine(a: SumNode, b: SumNode) -> SumNode:
    if min(a.v, a.hid, b.v, b.hid) < 0 or a.hid > a.v or b.hid > b.v:
        raise ValueError("negative or inconsistent sum")
    return SumNode(H(NODE + a.h + struct.pack(">QQ", a.v, a.hid) + b.h + struct.pack(">QQ", b.v, b.hid)),
                   a.v + b.v, a.hid + b.hid)


EMPTY = SumNode(H(b"poqr-empty"), 0, 0)


class CustodianTree:
    def __init__(self, reserves: list[Utxo], salts: list[bytes]):
        self.reserves, self.salts = reserves, salts
        lvl = [custodian_leaf(u, s) for u, s in zip(reserves, salts)]
        self.levels = [lvl]
        while len(lvl) > 1:
            if len(lvl) % 2:
                lvl = lvl + [EMPTY]           # pad with a zero-sum node, never a copy (a copy double-counts)
            lvl = [combine(lvl[i], lvl[i + 1]) for i in range(0, len(lvl), 2)]
            self.levels.append(lvl)
        self.root = self.levels[-1][0]

    def prove(self, i: int) -> list[SumNode]:
        path = []
        for lvl in self.levels[:-1]:
            sib = i ^ 1
            path.append(lvl[sib] if sib < len(lvl) else EMPTY)
            i //= 2
        return path


def verify_custodian(root: SumNode, u: Utxo, salt: bytes, pos: int, path: list[SumNode]) -> bool:
    n = custodian_leaf(u, salt)
    try:
        for sib in path:
            n = combine(n, sib) if pos % 2 == 0 else combine(sib, n)
            pos //= 2
    except ValueError:
        return False
    return n == root


# ---------- Statements (a) and (c), auditor mode ----------

def audit(pub: ExposureCommitment, cust: CustodianTree, theta: float) -> tuple[bool, float]:
    """(a) every reserve leaf is in the public commitment with the stated value and flag;
    (c) hidden / total >= theta. Returns (passed, readiness)."""
    for i, (u, s) in enumerate(zip(cust.reserves, cust.salts)):
        if not verify_public(pub.root, u, pub.position(u.outpoint), pub.prove(u.outpoint)):
            return False, 0.0
        if not verify_custodian(cust.root, u, s, i, cust.prove(i)):
            return False, 0.0
    r = cust.root.hid / cust.root.v if cust.root.v else 1.0
    return r >= theta, r


def zk_cost(n_reserve: int, utxo_set: int) -> dict:
    """Per-output work a zero-knowledge circuit must do for statements (a)-(c)."""
    d_pub = max(1, (utxo_set - 1).bit_length())
    d_cust = max(1, (n_reserve - 1).bit_length())
    return {"sha256_public_path": d_pub, "sha256_custodian_path": d_cust + 1,
            "key_knowledge": "1 secp256k1 scalar mult + SHA-256 + RIPEMD-160 (P2PKH/P2WPKH)",
            "per_output_sha256": d_pub + d_cust + 2}


# ---------- Benchmark ----------

def synthetic(n: int, exposed_share: float, seed: int) -> list[Utxo]:
    rnd = __import__("random").Random(seed)
    return [Utxo(os.urandom(32) + struct.pack(">I", rnd.randrange(4)), rnd.randrange(10_000, 10**9),
                 int(rnd.random() < exposed_share)) for _ in range(n)]


def bench() -> None:
    print(f"{'reserve n':>10} {'public N':>10} {'pub build s':>11} {'cust build s':>12} "
          f"{'pub proof B':>11} {'cust proof B':>12} {'verify ms':>9} {'audit s':>8}")
    for n in (10**3, 10**4, 10**5, 10**6):
        reserves = synthetic(n, 0.05, n)
        background = synthetic(max(n, 10**5) if n < 10**6 else 10**6, 0.3, n + 1)
        t = time.perf_counter(); pub = ExposureCommitment(reserves + background); t_pub = time.perf_counter() - t
        salts = [os.urandom(32) for _ in reserves]
        t = time.perf_counter(); cust = CustodianTree(reserves, salts); t_c = time.perf_counter() - t
        pp, cp = pub.prove(reserves[0].outpoint), cust.prove(0)
        t = time.perf_counter()
        for _ in range(100):
            assert verify_custodian(cust.root, reserves[0], salts[0], 0, cp)
        t_v = (time.perf_counter() - t) * 10
        if n <= 10**5:
            t = time.perf_counter(); ok, r = audit(pub, cust, 0.9); t_a = f"{time.perf_counter() - t:8.1f}"
            assert ok
        else:
            t_a = "     n/a"
        print(f"{n:>10,} {len(pub.utxos):>10,} {t_pub:>11.1f} {t_c:>12.1f} {32 * len(pp):>11} "
              f"{(32 + 16) * len(cp):>12} {t_v:>9.3f} {t_a}")
    print("ZK work per output at today's UTXO-set size (~1.7e8) for 10^6 reserves:", zk_cost(10**6, 170_000_000))


if __name__ == "__main__":
    if sys.argv[1:] == ["bench"]:
        bench()
    else:
        print(__doc__)
