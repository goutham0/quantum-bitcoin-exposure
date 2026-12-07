"""Synthetic-block checks of the exposure rules (paper Section 5.2). Run: py test_pipeline.py"""
import json
import os
import sqlite3
import tempfile

import qei_pipeline as q

P2PK = {"hex": "21" + "02" * 33 + "ac", "type": "pubkey"}
P2PKH_A = {"hex": "76a914" + "aa" * 20 + "88ac", "type": "pubkeyhash"}
P2PKH_B = {"hex": "76a914" + "bb" * 20 + "88ac", "type": "pubkeyhash"}
P2TR = {"hex": "5120" + "cc" * 32, "type": "witness_v1_taproot"}
OPRET = {"hex": "6a04deadbeef", "type": "nulldata"}
YEAR = int(q.YEAR_S)


def tx(txid, vin, vout):
    return {"txid": txid, "vin": vin, "vout": [{"n": i, "value": v, "scriptPubKey": s} for i, (s, v) in enumerate(vout)]}


def spend(txid, n, spk, value):
    return {"txid": txid, "vout": n, "prevout": {"value": value, "scriptPubKey": spk}}


def main():
    path = os.path.join(tempfile.mkdtemp(), "t.sqlite")
    db = q.Store(path).db
    flow = {"short_range": 0}
    t0 = 1_230_000_000
    # Block 1: coinbase pays P2PK 50, two outputs to A (10, 5), one to B 7, OP_RETURN.
    b1 = {"time": t0, "tx": [
        tx("11" * 32, [{"coinbase": "00"}], [(P2PK, 50), (P2PKH_A, 10), (P2PKH_A, 5), (P2PKH_B, 7), (OPRET, 0)])]}
    q.process_block(db, b1, flow)
    exp = dict(db.execute("SELECT hex(op), exposed FROM utxo").fetchall())
    assert sum(exp.values()) == 1, "only P2PK exposed at creation"
    assert db.execute("SELECT COUNT(*) FROM utxo").fetchone()[0] == 4, "OP_RETURN excluded"

    # Block 2, one year later: spend A's 10-BTC output -> A revealed; A's 5-BTC sibling flips.
    b2 = {"time": t0 + YEAR, "tx": [
        tx("22" * 32, [spend("11" * 32, 1, P2PKH_A, 10)], [(P2TR, 9), (P2PKH_A, 1)])]}
    q.process_block(db, b2, flow)
    rows = db.execute("SELECT s.stype, u.sats, u.exposed FROM utxo u JOIN script s USING(sid) ORDER BY u.sats").fetchall()
    got = {(st, sats): e for st, sats, e in rows}
    assert got[("pubkeyhash", 5 * q.SATS)] == 1, "sibling at revealed address flips to exposed"
    assert got[("pubkeyhash", 1 * q.SATS)] == 1, "reused address output exposed at creation"
    assert got[("pubkeyhash", 7 * q.SATS)] == 0, "untouched hashed address stays hidden"
    assert got[("witness_v1_taproot", 9 * q.SATS)] == 1, "taproot exposed at creation"
    assert flow["short_range"] == 10 * q.SATS, "first spend counted as short-range flow"

    # Snapshot ten years after block 1: P2PK (50) dormant 10y; A (5+1) last signed 9y ago; P2TR 9y.
    now = t0 + 10 * YEAR
    q.take_snapshot(db, "2019-01-01", 2, now, flow["short_range"])
    day, h, supply, exposed, by_type, qei, var_q, hhi, sr = db.execute("SELECT * FROM snapshot").fetchone()
    assert supply == (50 + 5 + 1 + 7 + 9) * q.SATS, supply
    assert exposed == (50 + 5 + 1 + 9) * q.SATS, exposed
    qei = json.loads(qei)
    expect5 = (50 * (1 - 2 ** (-10 / 5)) + 15 * (1 - 2 ** (-9 / 5))) / 72
    assert abs(qei["5"] - expect5) < 1e-9, (qei["5"], expect5)
    assert json.loads(var_q)["1"] == 50 / 72, "largest exposed key = P2PK 50 BTC"
    assert 0 < hhi <= 1
    print("all exposure-rule checks passed")
    print(f"raw exposure {exposed / supply:.3f}, QEI(h=5) {qei['5']:.3f}, step10 {qei['step10']:.3f}")


if __name__ == "__main__":
    main()
