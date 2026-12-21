-- ── price_history: a compact record of how each chain's price moved ─────────
--
-- `prices` holds only the current price (one row per product + branch, upserted
-- nightly), so yesterday's price is gone the moment today's file loads. A
-- future "fake sale" check needs to know what a product cost before the sale
-- began, and that history cannot be rebuilt after the fact.
--
-- One row per (product, chain, day) — per CHAIN, not per branch: the branches
-- of a chain mostly share a price, so the chain's MIN/MAX across the branches
-- it published (plus how many branches that was) keeps the signal at a
-- fraction of the size (~25k rows for Rami Levy).
--
-- CHANGE-ONLY: etl.run writes a row only when min_price or max_price differs
-- from the latest row already stored for that product + chain, or when there
-- is none yet. The price on any day is therefore the latest row on or before
-- it. A rerun on the same day overwrites that day's row (upsert on the PK), so
-- it never duplicates.
--
-- No foreign keys, on purpose: this is written for every changed product of
-- every chain every night, and FK checks would add a lookup per row on TiDB's
-- free tier, where every write is memory-bounded.
CREATE TABLE IF NOT EXISTS price_history (
  product_id   INT UNSIGNED       NOT NULL                COMMENT 'products.id (no FK — keep writes cheap)',
  chain_id     VARCHAR(20)        NOT NULL                COMMENT 'stores.chain_id',
  observed_on  DATE               NOT NULL                COMMENT 'day this price was first seen',
  min_price    DECIMAL(10,2)      NOT NULL                COMMENT 'cheapest branch of the chain that day',
  max_price    DECIMAL(10,2)      NOT NULL                COMMENT 'dearest branch of the chain that day',
  store_count  SMALLINT UNSIGNED  NOT NULL                COMMENT 'branches of the chain that priced it',
  PRIMARY KEY (product_id, chain_id, observed_on),
  KEY idx_ph_chain_day (chain_id, observed_on)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
