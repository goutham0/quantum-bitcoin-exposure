"""Re-run the paper's analyses and compare each result with the saved copy in data/.

  py reproduce.py            tests, post-quantum fit, and the market analyses if the raw data are present
  py reproduce.py --all      also the two Canary simulations (about 30-40 minutes in pure Python)

Each step prints MATCH when the fresh output equals the saved file line for line, DIFFERS (with the first
lines that differ) when it does not, and SKIPPED when its input data are missing. The PoQR benchmark is not
compared because its timings depend on the machine; its proof sizes are checked by test_poqr.py.
Raw exchange data are not in the repository: download them with the commands in README.md, then check them
against data/SHA256SUMS with `py reproduce.py --check-data`.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable

TESTS = [("exposure rules (Section 8.2)", ["test_pipeline.py"]),
         ("PoQR soundness (Section 7.2)", ["test_poqr.py"])]
COMPARE = [  # (label, command, saved output, input file that must exist)
    ("post-quantum fit (Table III, Section 4.4)", ["pq_fit.py"], "data/pq_fit.txt", None),
    ("event study (Table XI, Appendix A.2)", ["event_study.py", "daily", "--csv", "data/btc_1m.csv"],
     "data/event_study_results.txt", "data/btc_1m.csv"),
    ("leverage and cross-asset (Tables XII-XIV)", ["leverage_test.py", "--data", "data"],
     "data/leverage_results.txt", "data/btc_kraken_5m.csv"),
    ("robustness (Table XV, Appendix A.5)", ["robustness.py", "--data", "data"],
     "data/robustness_results.txt", "data/eth_1m.csv"),
]
SLOW = [
    ("Canary simulation (Table VIII, Figure 3)", ["canary_sim.py"], "data/canary_results.txt", None),
    ("Canary vs informed attackers (Table IX)", ["canary_adaptive.py"], "data/canary_adaptive_results.txt", None),
]


def run(cmd: list[str]) -> tuple[int, str]:
    p = subprocess.run([PY, *cmd], cwd=HERE, capture_output=True, text=True)
    return p.returncode, p.stdout


def compare(label: str, cmd: list[str], saved: str, need: str | None) -> bool:
    if need and not os.path.exists(os.path.join(HERE, need)):
        print(f"SKIPPED  {label}: {need} not found (see README, Data)")
        return True
    if saved == "data/event_study_results.txt":
        code, out = run(cmd)
        code2, out2 = run(["event_study.py", "analyse", "--csv", "data/btc_1m.csv", "--t0", "2026-12-01T00:00:00Z"])
        out = out + "\nMinute windows around 1 Dec 00:00 UTC:\n" + out2
        code = code or code2
    else:
        code, out = run(cmd)
    with open(os.path.join(HERE, saved), encoding="utf-8") as f:
        want = f.read()
    fresh, old = out.strip().splitlines(), want.strip().splitlines()
    if code == 0 and fresh == old:
        print(f"MATCH    {label}  ({saved}, {len(old)} lines)")
        return True
    print(f"DIFFERS  {label}  ({saved}, exit code {code})")
    for line in list(difflib.unified_diff(old, fresh, "saved", "fresh", lineterm="", n=0))[:12]:
        print("         " + line)
    return False


def check_data() -> bool:
    path = os.path.join(HERE, "data", "SHA256SUMS")
    ok = True
    with open(path, encoding="utf-8") as f:
        for line in f:
            digest, name = line.split()
            fp = os.path.join(HERE, "data", name)
            if not os.path.exists(fp):
                print(f"MISSING  data/{name}")
                ok = False
                continue
            h = hashlib.sha256(open(fp, "rb").read()).hexdigest()
            same = h == digest
            ok &= same
            print(f"{'MATCH   ' if same else 'DIFFERS '} data/{name}")
    return ok


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--all", action="store_true", help="also run the slow Canary simulations")
    ap.add_argument("--check-data", action="store_true", help="only check raw data against data/SHA256SUMS")
    a = ap.parse_args()
    if a.check_data:
        sys.exit(0 if check_data() else 1)
    ok = True
    for label, cmd in TESTS:
        code, out = run(cmd)
        passed = code == 0
        ok &= passed
        print(f"{'PASS    ' if passed else 'FAIL    '} {label}")
    for step in COMPARE + (SLOW if a.all else []):
        ok &= compare(*step)
    print("\nall checks passed" if ok else "\nsome checks failed")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
