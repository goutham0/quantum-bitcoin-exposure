-- 01: monthly supply and exposed supply, by script type, genesis -> latest.
-- Paper Section 5.2 rules, computed as events instead of a replay:
--   each output adds its value to supply when created (c) and removes it when spent (s);
--   it adds to EXPOSED supply from exposed_from = max(c, reveal time of its script)
--   until s, if exposed_from < s. Always-exposed types reveal at creation.
--   An output whose key is first revealed by its own spend is never exposed at rest
--   (that is short-range flow, counted separately).
-- Script key = the dataset's address list (one address per standard script).
-- Values are assumed to be in satoshis; check 00(b) confirms.

DECLARE always_exposed ARRAY<STRING> DEFAULT ['pubkey', 'multisig', 'witness_v1_taproot'];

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
  WHERE spent_transaction_hash IS NOT NULL          -- skip coinbase inputs
),
reveal AS (                                         -- first time each script signed
  SELECT addr, MIN(s) AS r FROM ins GROUP BY addr
),
life AS (
  SELECT o.type, o.sats, o.c, i.s,
         IF(o.type IN UNNEST(always_exposed), o.c, GREATEST(o.c, rv.r)) AS exposed_from
  FROM outs o
  LEFT JOIN ins i USING (tx, n)
  LEFT JOIN reveal rv ON rv.addr = o.addr
),
events AS (
  SELECT DATE_TRUNC(DATE(c), MONTH) AS m, type, sats AS d_supply, 0 AS d_exposed FROM life
  UNION ALL
  SELECT DATE_TRUNC(DATE(s), MONTH), type, -sats, 0 FROM life WHERE s IS NOT NULL
  UNION ALL
  SELECT DATE_TRUNC(DATE(exposed_from), MONTH), type, 0, sats FROM life
    WHERE exposed_from IS NOT NULL AND (s IS NULL OR exposed_from < s)
  UNION ALL
  SELECT DATE_TRUNC(DATE(s), MONTH), type, 0, -sats FROM life
    WHERE exposed_from IS NOT NULL AND s IS NOT NULL AND exposed_from < s
),
monthly AS (
  SELECT m, type, SUM(d_supply) AS d_supply, SUM(d_exposed) AS d_exposed
  FROM events GROUP BY m, type
)
-- Running totals = levels at the END of each month.
SELECT m AS month_start, type,
       SUM(d_supply)  OVER (PARTITION BY type ORDER BY m) / 1e8 AS supply_btc,
       SUM(d_exposed) OVER (PARTITION BY type ORDER BY m) / 1e8 AS exposed_btc
FROM monthly
ORDER BY month_start, type;
