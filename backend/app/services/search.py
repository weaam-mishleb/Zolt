"""Read queries for the search service: product search/autocomplete and stores."""
from __future__ import annotations

import re

from sqlalchemy import text
from sqlalchemy.orm import Session

from .store_filters import LIVE_STORES_JOIN, LIVE_STORES_WHERE

from . import fulltext
from .cache import TTLCache, search_cache

# Characters that carry special meaning in MySQL FULLTEXT BOOLEAN MODE.
_BOOLEAN_OPERATORS = re.compile(r'[+\-><()~*"@]')


def _boolean_expr(q: str) -> str:
    """Turn a free-text query into a prefix-matching boolean expression.

    "חלב תנו" -> "+חלב* +תנו*"  (every token required, prefix-matched).
    """
    tokens = [_BOOLEAN_OPERATORS.sub(" ", t).strip() for t in q.split()]
    tokens = [t for t in tokens if t]
    return " ".join(f"+{t}*" for t in tokens)


# One brand word, two alphabets: the feeds write 'מעדן פרו' and 'לחם PRO'.
LATIN = {"pro": "פרו", "go": "גו", "zero": "זירו", "light": "לייט", "diet": "דיאט"}
_ALPHABETS = LATIN | {v: k for k, v in LATIN.items()}


def _other_alphabet(q: str) -> str | None:
    """'מעדן pro' → 'מעדן פרו', or None when there is nothing to swap."""
    swapped = " ".join(_ALPHABETS.get(w.lower(), w) for w in q.split())
    return swapped if swapped != " ".join(q.split()) else None


def _remember(key, rows: list[dict]) -> list[dict]:
    """Cache and return. A COPY goes in, so a caller mutating the list it got
    back cannot corrupt what the next request sees."""
    search_cache.set(key, [dict(r) for r in rows])
    return rows


def search_products(db: Session, q: str, limit: int = 10, swap: bool = True) -> list[dict]:
    """Search products by name, barcode or manufacturer (FR-2.1), one entry per
    distinct name.

    Different chains use different barcodes for the same item, so `products`
    holds several rows with the same `name`. We `GROUP BY name` (picking the
    lowest id as the representative) so the autocomplete shows no duplicates.

    `availability` is READ from products, not computed. It used to be
    COUNT(DISTINCT pr.store_id) over 8.2M price rows, recomputed for every
    matched product on every keystroke — that join was the entire remaining 1.5s
    once the FULLTEXT tombstones were cleared. The value only changes when the
    ETL runs, so etl.run maintains the column and search never touches `prices`.

    Summed rather than maxed across a name group: the rows grouped under one name
    are distinct barcodes, so their branch counts add. This can overcount only
    when a single branch stocks two barcodes carrying the identical name, which
    is rare and moves a ranking signal, not a price.

    Barcode path: an all-digit query is treated as a barcode prefix (uses the
    UNIQUE(barcode) index).
    Primary path: FULLTEXT boolean search with prefix wildcards (fast, ranked).
    Fallback: LIKE substring match on name OR manufacturer — covers very short
    queries and tokens below the FULLTEXT minimum token length.
    Nothing at all: once more with 'pro' spelled 'פרו' or the other way (`swap`).
    """
    q = q.strip()
    if not q:
        return []

    # Autocomplete repeats the same prefixes constantly within a session, and
    # the underlying data only changes when the nightly ETL runs. Keyed on the
    # query and limit — never the Session, which is per-request.
    cache_key = (q, limit)
    cached = search_cache.get(cache_key)
    if cached is not None:
        # A COPY on the way out as well as in. Handing back the cached list
        # itself let a caller mutating one row rewrite what every later request
        # sees — caught by a test, not by reading it.
        return [dict(r) for r in cached]

    # Ranking: staples first. `availability` = number of branches carrying the
    # product — 'חלב 3% תנובה' (441 branches) must outrank 'מקציף חלב', which a
    # shortest-name-first sort used to bury. Prefix matches ("חלב…") still beat
    # substring matches ("שוקולד חלב"), so the adjective 'חלבי' pollution sinks.
    if q.isdigit() and len(q) >= 4:
        bc_sql = text(
            """
            SELECT MIN(p.id) AS id, MIN(p.barcode) AS barcode, p.name,
                   MIN(p.manufacturer) AS manufacturer, MIN(p.unit_qty) AS unit_qty,
                   MIN(p.unit_of_measure) AS unit_of_measure,
                   MIN(p.quantity) AS quantity, MAX(p.is_weighted) AS is_weighted,
                   SUM(p.availability) AS availability
            FROM products p
            WHERE p.barcode LIKE :prefix
            -- Stocked somewhere, or it is not buyable. 12,690 products carry
            -- ZERO price rows (availability 0) and still matched autocomplete —
            -- adding one to a basket produced an item missing from every single
            -- branch. The rows stay in the table; they just stop being offered.
              AND p.availability > 0
            GROUP BY p.name
            ORDER BY availability DESC, CHAR_LENGTH(p.name) ASC
            LIMIT :limit
            """
        )
        rows = db.execute(bc_sql, {"prefix": f"{q}%", "limit": limit}).mappings().all()
        return _remember(cache_key, [dict(r) for r in rows])

    expr = _boolean_expr(q)
    if expr:
        ft_sql = text(
            """
            SELECT MIN(p.id) AS id, MIN(p.barcode) AS barcode, p.name,
                   MIN(p.manufacturer) AS manufacturer, MIN(p.unit_qty) AS unit_qty,
                   MIN(p.unit_of_measure) AS unit_of_measure,
                   MIN(p.quantity) AS quantity, MAX(p.is_weighted) AS is_weighted,
                   SUM(p.availability) AS availability,
                   MAX(MATCH(p.name) AGAINST (:expr IN BOOLEAN MODE)) AS score
            FROM products p
            WHERE MATCH(p.name) AGAINST (:expr IN BOOLEAN MODE)
              AND p.availability > 0
            GROUP BY p.name
            ORDER BY (p.name LIKE :starts) DESC, availability DESC,
                     score DESC, CHAR_LENGTH(p.name) ASC
            LIMIT :limit
            """
        )
        # None ⇒ this database has no FULLTEXT; fall through to LIKE below.
        rows = fulltext.fetch(db, ft_sql, {"expr": expr, "starts": f"{q}%", "limit": limit})
        if rows:
            return _remember(cache_key, [dict(r) for r in rows])

    # Fallback — substring match, ranking exact prefixes first.
    like_sql = text(
        """
        SELECT MIN(p.id) AS id, MIN(p.barcode) AS barcode, p.name,
               MIN(p.manufacturer) AS manufacturer, MIN(p.unit_qty) AS unit_qty,
               MIN(p.unit_of_measure) AS unit_of_measure,
               MIN(p.quantity) AS quantity, MAX(p.is_weighted) AS is_weighted,
               SUM(p.availability) AS availability
        FROM products p
        WHERE (p.name LIKE :contains OR p.manufacturer LIKE :contains)
          AND p.availability > 0
        GROUP BY p.name
        ORDER BY (p.name LIKE :prefix) DESC, availability DESC, CHAR_LENGTH(p.name) ASC
        LIMIT :limit
        """
    )
    rows = db.execute(
        like_sql, {"contains": f"%{q}%", "prefix": f"{q}%", "limit": limit}
    ).mappings().all()
    if not rows and swap and (other := _other_alphabet(q)):
        return _remember(cache_key, search_products(db, other, limit, swap=False))
    return _remember(cache_key, [dict(r) for r in rows])


def list_stores(
    db: Session,
    city: str | None = None,
    chain: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict]:
    """List stores, optionally filtered by city (and chain name/id)."""
    clauses: list[str] = []
    params: dict = {"limit": limit, "offset": offset}

    if city:
        clauses.append("city LIKE :city")
        params["city"] = f"%{city}%"
    if chain:
        clauses.append("(chain_name LIKE :chain OR chain_id = :chain_exact)")
        params["chain"] = f"%{chain}%"
        params["chain_exact"] = chain

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = text(
        f"""
        SELECT id, chain_id, chain_name, sub_chain_id, store_code,
               store_name, address, city, zip_code
        FROM stores
        {where}
        ORDER BY chain_name, city, store_name
        LIMIT :limit OFFSET :offset
        """
    )
    return [dict(r) for r in db.execute(sql, params).mappings().all()]


_cities_cache = TTLCache(maxsize=1, ttl=600)


def list_cities(db: Session) -> list[str]:
    """Distinct, non-empty city names — used to populate the city filter."""
    cities = _cities_cache.get("all")
    if cities is not None:
        return list(cities)
    # Only cities with a branch the comparison would actually show: a city whose
    # sole branch is a Be Pharm, or a retired duplicate, would offer a choice
    # that always comes back empty.
    sql = text(
        f"""
        SELECT DISTINCT s.city FROM stores s
        {LIVE_STORES_JOIN}
        WHERE s.city IS NOT NULL AND s.city <> ''
          AND {LIVE_STORES_WHERE}
        ORDER BY s.city
        """
    )
    cities = [row[0] for row in db.execute(sql).all()]
    if cities:      # an empty list is a database mid-load; do not keep it
        _cities_cache.set("all", cities)
    return list(cities)
