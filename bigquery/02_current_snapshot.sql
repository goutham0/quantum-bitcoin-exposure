-- 02: current snapshot: QEI with dormancy weighting, VaR^Q marks, concentration.
-- Paper Sections 4.3-4.5. "now" = latest block time in the dataset.
-- Dormancy of a script = time since it last signed, or since its first output if never.

DECLARE always_exposed ARRAY<STRING> DEFAULT ['pubkey', 'multisig', 'witness_v1_taproot'];
DECLARE now_ts TIMESTAMP DEFAULT (SELECT MAX(timestamp) FROM `bigquery-public-data.crypto_bitcoin.blocks`);

WITH outs AS (
  SELECT transaction_hash AS tx, `index` AS n, block_timestamp AS c, type,
         CAST(value AS INT64) AS sats, ARRAY_TO_STRING(addresses, ',') AS addr
  FROM `bigquery-public-data.crypto_bitcoin.outputs`
  WHERE type != 'nulldata'
),
ins AS (
  SELECT spent_transaction_hash AS tx, spent_output_index AS n, block_timestamp AS s,
         ARRAY_TO_STRING(addresses, ',') AS addr
  FROM `bigquery-public-data.crypto_bitcoin.inputs`
  WHERE spent_transaction_hash IS NOT NULL
),
sig AS (SELECT addr, MIN(s) AS r, MAX(s) AS last_sig FROM ins GROUP BY addr),
first_seen AS (SELECT addr, MIN(c) AS f FROM outs GROUP BY addr),
utxo AS (                                   -- unspent outputs only
  SELECT o.* FROM outs o LEFT JOIN ins i USING (tx, n) WHERE i.tx IS NULL
),
scored AS (
  SELECT u.addr, u.type, u.sats,
         (u.type IN UNNEST(always_exposed) OR sg.r IS NOT NULL) AS exposed,
         TIMESTAMP_DIFF(now_ts, COALESCE(sg.last_sig, fs.f), SECOND) / (365.25 * 86400) AS dormant_y
  FROM utxo u
  LEFT JOIN sig sg USING (addr)
  LEFT JOIN first_seen fs USING (addr)
),
per_script AS (
  SELECT addr, SUM(sats) AS v FROM scored WHERE exposed GROUP BY addr
),
ranked AS (
  SELECT v, ROW_NUMBER() OVER (ORDER BY v DESC) AS k,
         SUM(v) OVER (ORDER BY v DESC ROWS UNBOUNDED PRECEDING) AS cum
  FROM per_script
),
totals AS (
  SELECT SUM(sats) AS supply,
         SUM(IF(exposed, sats, 0)) AS exposed_sats,
         SUM(IF(exposed, sats * (1 - POW(2, -dormant_y / 2)), 0))  AS q2,
         SUM(IF(exposed, sats * (1 - POW(2, -dormant_y / 5)), 0))  AS q5,
         SUM(IF(exposed, sats * (1 - POW(2, -dormant_y / 10)), 0)) AS q10,
         SUM(IF(exposed, sats * (1 - POW(2, -dormant_y / 15)), 0)) AS q15,
         SUM(IF(exposed AND dormant_y > 10, sats, 0)) AS step10
  FROM scored
)
SELECT now_ts,
       t.supply / 1e8 AS supply_btc,
       t.exposed_sats / 1e8 AS exposed_btc,
       t.exposed_sats / t.supply AS qei_raw,
       t.q2 / t.supply AS qei_h2, t.q5 / t.supply AS qei_h5,
       t.q10 / t.supply AS qei_h10, t.q15 / t.supply AS qei_h15,
       t.step10 / t.supply AS qei_step10,
       (SELECT SUM(POW(v / t.exposed_sats, 2)) FROM per_script) AS hhi,
       ARRAY(SELECT AS STRUCT k AS keys_broken, cum / t.supply AS supply_share
             FROM ranked WHERE k IN (1, 10, 100, 1000, 10000, 100000, 1000000)
             ORDER BY k) AS var_q
FROM totals t;
