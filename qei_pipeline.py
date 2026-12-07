"""Quantum Exposure Index (QEI) pipeline.

One chronological pass over the Bitcoin chain, read from a local Bitcoin Core
node over RPC. Implements the exposure rules of paper Section 5.2:

  * P2PK, bare multisig and P2TR outputs are exposed from creation.
  * Hashed outputs (P2PKH, P2WPKH, P2SH, P2WSH) become exposed when any output
    with the same locking script is spent (the spend reveals the key/script).
    Every unspent output sharing that script flips to exposed at that moment.
  * OP_RETURN outputs are excluded from supply.

Designed for a node running with prune=1 (manual pruning): after a batch of
blocks is committed, the pipeline asks the node to prune what it has already
processed, so the whole chain never has to fit on disk.

Usage:
  py qei_pipeline.py run   [--datadir D] [--db qei.sqlite] [--prune]
  py qei_pipeline.py status [--db qei.sqlite]

Snapshots (paper Section 4) are written to the `snapshot` table:
  monthly from genesis, daily from --daily-from (default 2026-10-01).
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import json
import os
import sqlite3
import sys
import time
import urllib.request

SATS = 100_000_000
CONFIRMATIONS = 6          # stay this far behind the tip to avoid reorgs
BATCH = 50                 # blocks per database transaction
KEEP_UNPRUNED = 288        # blocks kept on disk behind the processed height
HALF_LIVES_YEARS = (2, 5, 10, 15)
STEP_DORMANT_YEARS = 10
YEAR_S = 365.25 * 86400

ALWAYS_EXPOSED = {"pubkey", "multisig", "witness_v1_taproot"}
HASHED = {"pubkeyhash", "witness_v0_keyhash", "scripthash", "witness_v0_scripthash"}
UNSPENDABLE = {"nulldata"}


# --------------------------------------------------------------------------- RPC
class RPC:
    def __init__(self, datadir: str, url: str = "http://127.0.0.1:8332"):
        self.url = url
        cookie = os.path.join(datadir, ".cookie")
        with open(cookie, encoding="ascii") as f:
            token = f.read().strip()
        self.auth = "Basic " + base64.b64encode(token.encode()).decode()
        self._id = 0

    def __call__(self, method: str, *params):
        self._id += 1
        body = json.dumps({"jsonrpc": "1.0", "id": self._id,
                           "method": method, "params": list(params)}).encode()
        req = urllib.request.Request(self.url, data=body, headers={
            "Authorization": self.auth, "Content-Type": "application/json"})
        for attempt in range(5):
            try:
                with urllib.request.urlopen(req, timeout=600) as r:
                    out = json.loads(r.read())
                if out.get("error"):
                    raise RuntimeError(f"{method}: {out['error']}")
                return out["result"]
            except (OSError, urllib.error.URLError):
                if attempt == 4:
                    raise
                time.sleep(2 ** attempt)


# ----------------------------------------------------------------------- storage
SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
-- one row per distinct locking script (proxy for one key / owner)
CREATE TABLE IF NOT EXISTS script(
  sid        BLOB PRIMARY KEY,     -- first 16 bytes of sha256(scriptPubKey)
  stype      TEXT NOT NULL,
  first_seen INTEGER NOT NULL,     -- unix time of first output to this script
  revealed   INTEGER,              -- unix time the key/script became visible
  last_sig   INTEGER               -- unix time of the latest spend from it
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS utxo(
  op      BLOB PRIMARY KEY,        -- txid bytes + vout (4 bytes)
  sid     BLOB NOT NULL,
  sats    INTEGER NOT NULL,
  created INTEGER NOT NULL,
  exposed INTEGER NOT NULL
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS utxo_sid ON utxo(sid);
CREATE TABLE IF NOT EXISTS snapshot(
  day          TEXT PRIMARY KEY,   -- YYYY-MM-DD (UTC)
  height       INTEGER,
  supply_sats  INTEGER,
  exposed_sats INTEGER,
  by_type      TEXT,               -- JSON: exposed sats per script type
  qei          TEXT,               -- JSON: {half_life_years: QEI}, plus 'step10'
  var_q        TEXT,               -- JSON: {keys_broken: share of supply}
  hhi          REAL,               -- Herfindahl index of exposed value per script
  short_range_sats INTEGER         -- sats spent that day from never-exposed scripts
);
"""


def sid_of(script_hex: str) -> bytes:
    return hashlib.sha256(bytes.fromhex(script_hex)).digest()[:16]


def op_of(txid: str, vout: int) -> bytes:
    return bytes.fromhex(txid) + vout.to_bytes(4, "little")


def stype_of(spk: dict) -> str:
    t = spk.get("type", "nonstandard")
    return t


class Store:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.executescript(SCHEMA)
        self.db.execute("PRAGMA cache_size=-2000000")   # ~2 GB page cache

    def get(self, k, default=None):
        row = self.db.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        return row[0] if row else default

    def put(self, k, v):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, str(v)))


# ----------------------------------------------------------------- block process
def process_block(db: sqlite3.Connection, block: dict, day_flow: dict) -> None:
    t = block["time"]
    for tx in block["tx"]:
        # Inputs: reveal the spent script, delete the spent output.
        for vin in tx["vin"]:
            if "coinbase" in vin:
                continue
            prev = vin["prevout"]
            spk = prev["scriptPubKey"]
            sid = sid_of(spk["hex"])
            op = op_of(vin["txid"], vin["vout"])
            row = db.execute("SELECT revealed FROM script WHERE sid=?", (sid,)).fetchone()
            sats = round(prev["value"] * SATS)
            if row is not None and row[0] is None:
                # Short-range flow: key visible only while this spend is pending.
                day_flow["short_range"] += sats
                db.execute("UPDATE script SET revealed=?, last_sig=? WHERE sid=?", (t, t, sid))
                db.execute("UPDATE utxo SET exposed=1 WHERE sid=? AND exposed=0", (sid,))
            else:
                db.execute("UPDATE script SET last_sig=? WHERE sid=?", (t, sid))
            db.execute("DELETE FROM utxo WHERE op=?", (op,))
        # Outputs: create, exposed if always-exposed type or script already revealed.
        for vout in tx["vout"]:
            spk = vout["scriptPubKey"]
            st = stype_of(spk)
            if st in UNSPENDABLE:
                continue
            sid = sid_of(spk["hex"])
            row = db.execute("SELECT revealed FROM script WHERE sid=?", (sid,)).fetchone()
            if row is None:
                revealed = t if st in ALWAYS_EXPOSED else None
                db.execute("INSERT INTO script VALUES(?,?,?,?,NULL)", (sid, st, t, revealed))
                exposed = int(revealed is not None)
            else:
                exposed = int(row[0] is not None)
            db.execute("INSERT OR REPLACE INTO utxo VALUES(?,?,?,?,?)",
                       (op_of(tx["txid"], vout["n"]), sid, round(vout["value"] * SATS), t, exposed))


# --------------------------------------------------------------------- snapshots
def take_snapshot(db: sqlite3.Connection, day: str, height: int, now: int, short_range: int) -> None:
    supply = db.execute("SELECT COALESCE(SUM(sats),0) FROM utxo").fetchone()[0]
    by_type: dict[str, int] = {}
    qei_num = {h: 0.0 for h in HALF_LIVES_YEARS}
    step_num = 0
    per_script: dict[bytes, int] = {}
    q = """SELECT u.sid, s.stype, u.sats, COALESCE(s.last_sig, s.first_seen)
           FROM utxo u JOIN script s ON s.sid = u.sid WHERE u.exposed = 1"""
    exposed = 0
    for sid, st, sats, last_active in db.execute(q):
        exposed += sats
        by_type[st] = by_type.get(st, 0) + sats
        per_script[sid] = per_script.get(sid, 0) + sats
        dormant_y = max(0, now - last_active) / YEAR_S
        for h in HALF_LIVES_YEARS:
            qei_num[h] += sats * (1 - 2 ** (-dormant_y / h))
        if dormant_y > STEP_DORMANT_YEARS:
            step_num += sats
    qei = {str(h): (qei_num[h] / supply if supply else 0) for h in HALF_LIVES_YEARS}
    qei["step10"] = step_num / supply if supply else 0
    vals = sorted(per_script.values(), reverse=True)
    var_q, running, marks = {}, 0, {1, 10, 100, 1_000, 10_000, 100_000, 1_000_000}
    for i, v in enumerate(vals, 1):
        running += v
        if i in marks:
            var_q[str(i)] = running / supply
    hhi = sum((v / exposed) ** 2 for v in vals) if exposed else 0.0
    db.execute("INSERT OR REPLACE INTO snapshot VALUES(?,?,?,?,?,?,?,?,?)",
               (day, height, supply, exposed, json.dumps(by_type), json.dumps(qei),
                json.dumps(var_q), hhi, short_range))


def snapshot_due(prev_day: str, day: str, daily_from: str) -> bool:
    """Snapshot at each month boundary, and every day once past daily_from."""
    if prev_day >= daily_from:
        return day != prev_day
    return day[:7] != prev_day[:7]


# --------------------------------------------------------------------------- run
def run(args) -> None:
    rpc = RPC(args.datadir)
    store = Store(args.db)
    db = store.db
    height = int(store.get("height", -1))
    prev_day = store.get("day", "2009-01-03")
    flow = {"short_range": int(store.get("short_range", 0))}
    print(f"resuming after height {height}", flush=True)
    while True:
        tip = rpc("getblockcount")
        target = tip - CONFIRMATIONS
        if height >= target:
            info = rpc("getblockchaininfo")
            if not info.get("initialblockdownload", False) and args.once:
                break
            time.sleep(30)
            continue
        db.execute("BEGIN")
        last_t = None
        end = min(target, height + BATCH)
        for h in range(height + 1, end + 1):
            block = rpc("getblock", rpc("getblockhash", h), 3)
            day = dt.datetime.fromtimestamp(block["time"], dt.UTC).strftime("%Y-%m-%d")
            if day > prev_day and snapshot_due(prev_day, day, args.daily_from):
                take_snapshot(db, prev_day, h - 1, last_t or block["time"], flow["short_range"])
                flow["short_range"] = 0
            if day > prev_day:
                prev_day = day
            process_block(db, block, flow)
            last_t = block["time"]
        height = end
        store.put("height", height)
        store.put("day", prev_day)
        store.put("short_range", flow["short_range"])
        db.execute("COMMIT")
        if args.prune and height > KEEP_UNPRUNED:
            try:
                rpc("pruneblockchain", height - KEEP_UNPRUNED)
            except RuntimeError as e:   # node not in prune mode, or nothing to prune yet
                print(f"prune skipped: {e}", flush=True)
            # The node downloads faster than we process. Pause its networking when
            # unprocessed blocks pile up on disk, resume once pruning frees space.
            size_gb = rpc("getblockchaininfo")["size_on_disk"] / 1e9
            active = rpc("getnetworkinfo")["networkactive"]
            if active and size_gb > args.max_blocks_gb:
                rpc("setnetworkactive", False)
                print(f"paused node networking at {size_gb:.0f} GB of blocks", flush=True)
            elif not active and size_gb < 0.7 * args.max_blocks_gb:
                rpc("setnetworkactive", True)
                print(f"resumed node networking at {size_gb:.0f} GB of blocks", flush=True)
        if height % 1000 < BATCH:
            print(f"{dt.datetime.now():%H:%M:%S} height {height}/{tip} day {prev_day}", flush=True)


def status(args) -> None:
    store = Store(args.db)
    print("processed height:", store.get("height"), "day:", store.get("day"))
    for row in store.db.execute(
            "SELECT day, supply_sats, exposed_sats, qei FROM snapshot ORDER BY day DESC LIMIT 5"):
        day, sup, exp, qei = row
        print(day, f"supply {sup / SATS:,.0f} BTC", f"exposed {exp / SATS:,.0f} BTC "
              f"({exp / sup:.1%})" if sup else "", "QEI(h=5)", json.loads(qei).get("5"))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cmd", choices=["run", "status"])
    p.add_argument("--datadir", default=os.path.join(os.environ.get("APPDATA", ""), "Bitcoin"))
    p.add_argument("--db", default="qei.sqlite")
    p.add_argument("--daily-from", default="2026-10-01")
    p.add_argument("--prune", action="store_true", help="manually prune processed blocks (node must use prune=1)")
    p.add_argument("--max-blocks-gb", type=float, default=120,
                   help="pause node networking when its block files exceed this (with --prune)")
    p.add_argument("--once",action="store_true", help="stop once caught up with a synced node")
    args = p.parse_args()
    {"run": run, "status": status}[args.cmd](args)


if __name__ == "__main__":
    main()
