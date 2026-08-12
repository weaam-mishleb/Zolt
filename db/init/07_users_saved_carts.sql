-- ── users + saved_carts: accounts and named baskets ────────────────────────
--
-- Applied by `python -m scripts.init_db`, which strips CREATE DATABASE/USE and
-- retries on transient drops. Every statement here is IF NOT EXISTS so a
-- re-run against a live database is a no-op.

-- ────────────────────────────────────────────────────────────────────
--  users — one row per account, whichever way it was created.
--
--  Local and OAuth accounts share this table rather than living in
--  separate ones: the same person signs up with a password on the phone
--  and taps "continue with Google" on the laptop, and they must land on
--  the same basket. `email` is the join between those two paths, so it is
--  the natural key, and the provider columns hang off it.
-- ────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS users (
  id             BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  email          VARCHAR(255)    NOT NULL                COMMENT 'lowercased by the app before insert',
  -- NULL is a real state, not missing data: an account created with
  -- "continue with Google" has no password and must not be loginable with
  -- one. verify_password() already returns False for an empty hash, so the
  -- password path fails closed for these rows.
  password_hash  VARCHAR(255)    NULL                    COMMENT 'bcrypt; NULL ⇒ OAuth-only account',
  display_name   VARCHAR(120)    NULL,
  -- Provider subject IDs ("sub" claim). UNIQUE, and MySQL allows many NULLs
  -- in a UNIQUE index, so accounts that never used a provider do not collide.
  google_sub     VARCHAR(255)    NULL,
  apple_sub      VARCHAR(255)    NULL,
  created_at     TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at     TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  -- The table collation is utf8mb4_unicode_ci, so this uniqueness is already
  -- case-insensitive: Weaam@x.com cannot be registered twice in different
  -- cases. The app lowercases anyway so the stored value is canonical too.
  UNIQUE KEY uq_users_email      (email),
  UNIQUE KEY uq_users_google_sub (google_sub),
  UNIQUE KEY uq_users_apple_sub  (apple_sub)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ────────────────────────────────────────────────────────────────────
--  saved_carts — a named basket belonging to one user.
--
--  cart_data holds [{"product_id": 123, "quantity": 2}, …] — the same shape
--  the compare endpoint already takes (BasketItemIn), so a saved cart can be
--  posted straight back to /basket/compare without a translation step.
--
--  Product IDs are stored, NOT names or prices. Prices move nightly and a
--  cart saved in March must be re-priced when it is loaded in August, not
--  reloaded with stale numbers.
-- ────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS saved_carts (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id     BIGINT UNSIGNED NOT NULL,
  cart_name   VARCHAR(120)    NOT NULL                COMMENT 'user-supplied, e.g. קניות לשבת',
  cart_data   JSON            NOT NULL                COMMENT '[{product_id, quantity}, …]',
  created_at  TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at  TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  -- Saving "קניות לשבת" twice overwrites rather than piling up near-identical
  -- rows: the shopper thinks of it as one list they keep updating, and a list
  -- of six carts all called "קניות לשבת" is unusable. The app relies on this
  -- constraint for its upsert.
  UNIQUE KEY uq_cart_per_user (user_id, cart_name),
  -- Covers the only read there is: this user's carts, newest first.
  KEY idx_cart_user_recent (user_id, updated_at),
  CONSTRAINT fk_saved_carts_user
    FOREIGN KEY (user_id) REFERENCES users(id)
    ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
