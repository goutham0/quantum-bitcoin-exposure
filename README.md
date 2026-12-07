# Quantifying Quantum Risk in Bitcoin: code and data

Code, queries and result files for the paper *Quantifying Quantum Risk in Bitcoin: Exposure Measurement, Post-Quantum Migration, and Readiness Verification* (manuscript in preparation for IEEE Access). The December 2026 market reaction is Appendix A of the paper.

The three parts of the title map to the code as follows:

- **Exposure measurement** (Sections 6 and 8): `qei_pipeline.py` and the queries in `bigquery/`.
- **Post-quantum migration** (Section 4): `pq_fit.py`.
- **Readiness verification** (Section 7): `canary_sim.py` and `canary_adaptive.py` for theft detection, `poqr.py` for Proof of Quantum Readiness.

Requires Python 3.10+ and numpy (`pip install -r requirements.txt`). Quick checks:

```
python test_pipeline.py
python test_poqr.py
python pq_fit.py
```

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

## Data (`data/`)
Result files (`canary_results.txt`, `canary_adaptive_results.txt`, `poqr_bench.txt`, `pq_fit.txt`, `cross_asset_hourly.csv`) are included. Raw exchange data are not redistributed; `event_study.py` and `fetch_derivs.py` download them from the public APIs below.

- `*_1m.csv`: Coinbase Exchange public API, 1-minute candles, 1 Oct to 6 Dec 2026 (BTC, ETH, SOL, XRP, LTC, BCH, DOGE).
- `*_kraken_5m.csv`: Kraken Futures public analytics, 1 Nov to 5 Dec 2026. Column `aggr_diff`: positive = net taker selling on this endpoint (correlation -0.63 with Kraken's own 5-minute returns), despite Kraken's spot help page describing buy minus sell.
- `*_deribit_funding_1h.csv`: Deribit public funding history.
- Binance and Bybit public APIs geo-block the author's location and are not used.

## Node route (fallback)
`bitcoin.conf` (prune=1), then `py qei_pipeline.py run --prune`. C: has ~632 GB free; full chain ~600 GB.
