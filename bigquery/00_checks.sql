-- 00: cheap sanity checks before any large query (dry-run each first).
-- Dataset: bigquery-public-data.crypto_bitcoin (Blockchain ETL).

-- (a) Freshness: is the public copy current to December 2026?
SELECT MAX(number) AS last_block, MAX(timestamp) AS last_time
FROM `bigquery-public-data.crypto_bitcoin.blocks`;

-- (b) Script-type labels used by the dataset, on one recent month only
--     (must include a Taproot label for the classifier to be right).
SELECT type, COUNT(*) AS n, SUM(value) / 1e8 AS btc
FROM `bigquery-public-data.crypto_bitcoin.outputs`
WHERE block_timestamp_month = DATE '2026-11-01'
GROUP BY type
ORDER BY n DESC;
