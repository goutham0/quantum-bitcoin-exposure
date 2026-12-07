"""Tests for poqr.py: soundness checks an auditor or customer relies on. Run: py test_poqr.py"""
import os
import struct

import poqr as P


def u(v, x):
    return P.Utxo(os.urandom(32) + struct.pack(">I", 0), v, x)


def main() -> None:
    reserves = [u(100, 0), u(250, 1), u(50, 0), u(600, 0), u(10, 1)]
    other = [u(7, 1) for _ in range(20)]
    pub = P.ExposureCommitment(reserves + other)
    salts = [os.urandom(32) for _ in reserves]
    cust = P.CustodianTree(reserves, salts)

    # Sums are right, and odd-length levels are padded with zero, not with a copy (no double count).
    assert cust.root.v == 1010 and cust.root.hid == 750, (cust.root.v, cust.root.hid)

    # Every customer can verify inclusion of their output against the custodian root.
    for i, r in enumerate(reserves):
        assert P.verify_custodian(cust.root, r, salts[i], i, cust.prove(i))
        assert P.verify_public(pub.root, r, pub.position(r.outpoint), pub.prove(r.outpoint))

    # Auditor mode: readiness = 750/1010 = 0.743.
    ok, r = P.audit(pub, cust, 0.70); assert ok and abs(r - 750 / 1010) < 1e-12
    ok, _ = P.audit(pub, cust, 0.80); assert not ok

    # A custodian cannot claim an exposed output is hidden: the public commitment pins the flag.
    lie = P.Utxo(reserves[1].outpoint, reserves[1].value, 0)
    assert not P.verify_public(pub.root, lie, pub.position(lie.outpoint), pub.prove(lie.outpoint))
    cust_lie = P.CustodianTree([reserves[0], lie] + reserves[2:], salts)
    ok, _ = P.audit(pub, cust_lie, 0.0); assert not ok

    # A custodian cannot hide a liability-style negative or a hidden > total node in a sibling.
    path = cust.prove(0)
    path[0] = P.SumNode(path[0].h, path[0].v, path[0].v + 1)
    assert not P.verify_custodian(cust.root, reserves[0], salts[0], 0, path)

    # Changing a sibling's sum (the Merkle-sum flaw) breaks the root, because sums are inside the hash.
    path = cust.prove(0)
    path[1] = P.SumNode(path[1].h, path[1].v + 1, path[1].hid)
    assert not P.verify_custodian(cust.root, reserves[0], salts[0], 0, path)

    # An output not on chain at block N cannot be included.
    fake = u(999, 0)
    try:
        pub.prove(fake.outpoint); assert False
    except KeyError:
        pass
    print("all PoQR checks passed")


if __name__ == "__main__":
    main()
