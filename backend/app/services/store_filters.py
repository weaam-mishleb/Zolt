"""Which branches the app shows — one rule, shared by every query that lists them.

Two kinds of rows in `stores` must never reach a shopper:

1. Branches that are not grocery stores. Shufersal publishes its Be Pharm
   drugstores (sub-chain 5) in the same feed as its supermarkets, so "BE
   אריאל" showed up as a second Shufersal in Ariel, which has one.

2. Branches the chain no longer publishes. Chains renumber and rebrand
   branches ("דיל צפת" → "יוניברס צפת" under a new sub-chain), and the ETL only
   upserts, so the retired row lingered with stale prices beside the live one.
   `stores.last_seen_at` is stamped by etl.run for every branch in a chain's
   price file. A branch is live when it was seen in its chain's latest load —
   compared per CHAIN, so a chain whose nightly load failed keeps all of its
   branches instead of vanishing.

Callers alias the stores table as `s` and add `LIVE_STORES_JOIN` plus
`LIVE_STORES_WHERE` to their query.
"""

# (chain_id, sub_chain_id) pairs that are not grocery stores.
EXCLUDED_SUB_CHAINS = (
    ("7290027600007", "5"),  # Shufersal → Be Pharm (drugstores)
)

# A chain's branches are all stamped within one load, which takes minutes to a
# couple of hours. A day of slack keeps every branch of the latest load while
# dropping anything the previous night's load already missed.
STALE_AFTER_HOURS = 24

LIVE_STORES_JOIN = """
    JOIN (
        SELECT chain_id AS cid, MAX(last_seen_at) AS latest
        FROM stores
        GROUP BY chain_id
    ) chain_load ON chain_load.cid = s.chain_id
"""

# Branches that only deliver: a web shop or a delivery-app venue with no
# storefront. They stay listed (their prices are real) but under "online"
# rather than a city. Most give themselves away by name; these do not.
ONLINE_STORES = (
    ("7290058108879", "0", "3363"),  # קינג סטור → "וולט צים סנטר"
)

# Single branches that are not shops at all.
EXCLUDED_STORES = (
    ("7290058249350", "0", "38"),  # Wolt Market → "Wolt Market Israel Test Venue"
)

_excluded = " AND ".join(
    [
        f"NOT (s.chain_id = '{chain}' AND s.sub_chain_id = '{sub}')"
        for chain, sub in EXCLUDED_SUB_CHAINS
    ]
    + [
        f"NOT (s.chain_id = '{chain}' AND s.sub_chain_id = '{sub}' AND s.store_code = '{code}')"
        for chain, sub, code in EXCLUDED_STORES
    ]
)

# A chain that has never been stamped (latest IS NULL — data loaded before this
# column existed) keeps every branch: hiding a whole chain is worse than a
# duplicate.
LIVE_STORES_WHERE = f"""
    {_excluded}
    AND (
        chain_load.latest IS NULL
        OR s.last_seen_at >= chain_load.latest - INTERVAL {STALE_AFTER_HOURS} HOUR
    )
"""
