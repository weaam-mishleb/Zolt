-- ── last_seen_at: when the chain last published prices for this branch ───────
--
-- Chains renumber and rebrand branches all the time (Shufersal "דיל צפת"
-- became "יוניברס צפת" under a new sub-chain), and the ETL only ever upserts.
-- So the old row stayed forever with its old prices and the comparison showed
-- the same branch twice, one of them weeks out of date. 241 such pairs were
-- found across the country.
--
-- etl.run stamps this for every branch that appears in a chain's price file,
-- once the chain has loaded successfully. The app then shows only branches the
-- chain published in its latest load — see services/store_filters.py. Nothing
-- is deleted: a branch that comes back simply reappears.
--
-- Guarded like 05_product_availability.sql: MySQL 8 has no
-- `ADD COLUMN IF NOT EXISTS`, and the generated statement has no semicolon.
SET @ddl := (
  SELECT IF(
    COUNT(*) = 0,
    'ALTER TABLE stores ADD COLUMN last_seen_at DATETIME NULL COMMENT ''last price file that listed this branch — maintained by etl.run''',
    'DO 0'
  )
  FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME   = 'stores'
    AND COLUMN_NAME  = 'last_seen_at'
);
PREPARE _add_last_seen FROM @ddl;
EXECUTE _add_last_seen;
DEALLOCATE PREPARE _add_last_seen;
