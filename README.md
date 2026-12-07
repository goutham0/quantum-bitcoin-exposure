# Quantifying Quantum Risk in Bitcoin: code and data

[![reproduce](https://github.com/goutham0/quantum-bitcoin-exposure/actions/workflows/reproduce.yml/badge.svg)](https://github.com/goutham0/quantum-bitcoin-exposure/actions/workflows/reproduce.yml)

Code, queries and result files for the paper *Quantifying Quantum Risk in Bitcoin: Exposure Measurement, Post-Quantum Migration, and Readiness Verification* (manuscript in preparation for IEEE Access). The December 2026 market reaction is Appendix A of the paper.

The three parts of the title map to the code as follows:

- **Exposure measurement** (Sections 6 and 8): `qei_pipeline.py` and the queries in `bigquery/`.
- **Post-quantum migration** (Section 4): `pq_fit.py`.
- **Readiness verification** (Section 7): `canary_sim.py` and `canary_adaptive.py` for theft detection, `poqr.py` for Proof of Quantum Readiness.

Requires Python 3.11+ and numpy (`pip install -r requirements.txt`). One command re-runs the analyses and
compares every result with the saved copy in `data/`:

```
python reproduce.py            # tests, post-quantum fit, market analyses (if the raw data are downloaded)
python reproduce.py --all      # also both Canary simulations, about 30-40 minutes
python reproduce.py --check-data   # check downloaded raw data against data/SHA256SUMS
```

GitHub Actions runs `python reproduce.py` on every push (badge above). Raw exchange data are not in the
repository, so the market steps run only on a machine where they have been downloaded; `data/SHA256SUMS`
lets anyone confirm that their download is byte-for-byte the data the paper used.

## Scripts
| File | Purpose | Paper section |
| --- | --- | --- |
| `qei_pipeline.py` | Full-chain replay from a local Bitcoin Core node (manual pruning); exposure rules, QEI, VaR^Q, HHI, short-range flow | 6, 8.2 |
| `test_pipeline.py` | Synthetic-block tests of every exposure rule (`py test_pipeline.py`) | 8.2 |
| `bigquery/00_checks.sql` | Freshness and script-type label checks | 8.1 |
| `bigquery/01_monthly_series.sql` | Monthly supply and exposed supply by script type, genesis to latest | 9.2, E1–E3 |
| `bigquery/02_current_snapshot.sql` | Dormancy-weighted QEI, VaR^Q marks, concentration | 9.2, E4–E5 |
| `event_study.py` | Coinbase 1-minute candle fetcher and BTC event study | A.2 |
| `fetch_derivs.py` | Kraken Futures 5-minute OI / liquidations / taker imbalance; Deribit funding | A.3 |
| `leverage_test.py` | H3 regression (Newey-West), H2 cross-asset CARs, beta-to-BTC gap (`beta_test`) | A.3, A.4, Figure A2 |
| `robustness.py` | Alternative normal-return models, placebo windows, beta-gap variants | A.5 |
| `poqr.py` | Proof of Quantum Readiness parts 1-2 (public exposure commitment, two-sum Merkle tree), auditor-mode check, `bench` | 7.2 |
| `test_poqr.py` | Soundness tests for PoQR (`py test_poqr.py`) | 7.2 |
| `canary_sim.py` | Q-Day Canary simulation: synthetic dormant supply, naive/stealthy/flat attackers, detection delay at a fixed false-alarm rate (`data/canary_results.txt`) | 7.1, 9.1, Figure 3 |
| `canary_adaptive.py` | Canary against attackers who know the detector (mimic and drip early-miner wake-ups) and the 90-day early-coinbase volume feature (`data/canary_adaptive_results.txt`) | 9.1 |
| `pq_fit.py` | Post-quantum signature fit: key/signature sizes, transaction vbytes, block capacity, migration block space (`data/pq_fit.txt`) | 4.3, 4.4 |
| `cross_asset_paths.py` | Hourly cumulative returns of all seven coins, 1-5 Dec (`data/cross_asset_hourly.csv`) | A.4 |

## Reproducing the results

Every number in the paper comes from a script in this repository (`reproduce.py` runs them all). The saved output of each run is in `data/`,
so a reader can compare it with the paper without rerunning anything.

| Paper | Command | Saved output |
| --- | --- | --- |
| Table III, Section 4.4 (post-quantum sizes, block capacity, migration time) | `py pq_fit.py` | `data/pq_fit.txt` |
| Table VI, Section 7.2 (PoQR costs) | `py poqr.py bench`; soundness tests `py test_poqr.py` | `data/poqr_bench.txt` |
| Table VIII, Figure 3, Section 9.1 (Canary in simulation) | `py canary_sim.py` | `data/canary_results.txt` |
| Table IX, Section 9.1 (attackers who know the Canary, volume alarm) | `py canary_adaptive.py` | `data/canary_adaptive_results.txt` |
| Section 8.2 (exposure rules) | `py test_pipeline.py` | (test passes or fails) |
| Table XI, Appendix A.2 (daily abnormal returns, worst hours, trough; Figure A1 plots the same 1-minute file) | `py event_study.py daily --csv data/btc_1m.csv` | `data/event_study_results.txt` |
| Tables XII-XIV, Figure A2, Appendix A.3-A.4 (leverage regression, cross-asset CARs, beta gap) | `py leverage_test.py --data data` | `data/leverage_results.txt` |
| Table XV, Appendix A.5 (robustness, placebo windows) | `py robustness.py --data data` | `data/robustness_results.txt` |
| Appendix A.4 hourly paths | `py cross_asset_paths.py --data data --out data/cross_asset_hourly.csv` | `data/cross_asset_hourly.csv` |

The simulations use fixed random seeds, so they give the same numbers on every run. The on-chain exhibits
(Section 9.2) will be added here after the full-chain run.

## Data (`data/`)
Raw exchange data are not redistributed; download them with the commands below (public APIs, no account or key),
then run the scripts above.

```
py event_study.py fetch --product BTC-USD --start 2026-10-01 --end 2026-12-06 --out data/btc_1m.csv
py fetch_derivs.py --start 2026-11-01 --end 2026-12-06 --out data
```

Repeat the first command with ETH-USD, SOL-USD, XRP-USD, LTC-USD, BCH-USD and DOGE-USD for the cross-asset tables.

- `*_1m.csv`: Coinbase Exchange public API, 1-minute candles, 1 Oct to 6 Dec 2026 (BTC, ETH, SOL, XRP, LTC, BCH, DOGE).
- `*_kraken_5m.csv`: Kraken Futures public analytics, 1 Nov to 5 Dec 2026. Column `aggr_diff`: positive = net taker selling on this endpoint (correlation -0.63 with Kraken's own 5-minute returns), despite Kraken's spot help page describing buy minus sell.
- `*_deribit_funding_1h.csv`: Deribit public funding history.
- Binance and Bybit public APIs geo-block the author's location and are not used.

## Node route (fallback)
`bitcoin.conf` (prune=1), then `py qei_pipeline.py run --prune`. A full chain replay needs about 600 GB of disk.
