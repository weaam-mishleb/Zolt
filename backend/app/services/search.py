"""Read queries for the search service: product search/autocomplete and stores."""
from __future__ import annotations

import re

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from .store_filters import LIVE_STORES_JOIN, LIVE_STORES_WHERE

from . import fulltext, prices
from .cache import TTLCache, search_cache
from .categories import categorize, is_discarded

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


_COLUMNS = """id, barcode, name, manufacturer, unit_qty, unit_of_measure,
                   quantity, is_weighted, availability"""
_POOL = 300              # names read before ranking, most widely stocked first
_SPACES = re.compile(r"\s+")
_INVISIBLE = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_WORD = re.compile(r"[^\W_]+(?:['׳`’\"״][^\W_]+)*")

# What a name says beside the thing itself, unless the shopper asked for it.
_FLAVORED = re.compile(r"\b(?:ב?טעם(?! של פעם)|במילוי|בניחוח)")
# A different product that opens with the same word: 'ביצים דק … נודלס'.
_OTHER_KIND = ("יוגורט", "נודלס", "אטריות", "גלידת", "מעדן", "אדמה")
# Fresh produce is sold by the same word as its tins and juices, and the feeds
# write it in the singular as often as in the plural: 'תפוח עץ', 'עגבניות שרי'.
_PRODUCE = {
    "עגבניות": "עגבניה", "מלפפונים": "מלפפון", "תפוחים": "תפוח", "גזרים": "גזר", "פלפלים": "פלפל",
    "חצילים": "חציל", "אפרסקים": "אפרסק", "תותים": "תות", "לימונים": "לימון", "תפוזים": "תפוז",
    "בננות": "בננה", "בצלים": "בצל", "קישואים": "קישוא", "אגסים": "אגס", "קלמנטינות": "קלמנטינה",
}
_PRODUCE |= {one: many for many, one in _PRODUCE.items()} | {
    w: w for w in ("שום", "מנגו", "אננס", "ברוקולי", "כרובית", "כרוב", "סלק", "אבוקדו", "ענבים", "אבטיח", "מלון", "בטטה")
}
_EGGS = {"ביצה": "ביצים"}
_PROCESSED = re.compile(r"במלח|בחומץ|חמוצ|כבוש|קלוי|מיובש|קפוא|שימור|משומר|בסירופ|כתוש|טחון|אבקת|זרעי|פקק")


def _words(value: str) -> list[str]:
    return _WORD.findall(_INVISIBLE.sub("", value).lower())


def _rank(asked: list[str], name: str, branches: int) -> float:
    """Higher is better: how directly the name is what was asked, then how
    widely it is sold.

    'חלב' means milk. A name that opens with the whole word counts in full, one
    that only begins with the same letters ('חלבה') for less, and one that has it
    somewhere inside ('שוקולד חלב') for a tenth: enough for 'קולה' to find Coca-Cola
    before a six-pack one chain filed under that word. A flavored or filled
    version counts for half, so the plain product leads unless it is much rarer.
    """
    words = _words(name)
    opening = words[: len(asked)]
    weight = float(branches)
    if words[:2] == ["חלב", "הארץ"] and asked[:2] != ["חלב", "הארץ"]:
        weight *= 0.1                    # a goat dairy's name, not milk
    elif opening == asked:
        pass
    elif len(opening) == len(asked) and all(w.startswith(a) for w, a in zip(opening, asked)):
        weight *= 0.3
    else:
        weight *= 0.1
    said = " ".join(asked)
    if _FLAVORED.search(name) and not _FLAVORED.search(said):
        weight *= 0.5
    if len(asked) == 1 and any(k in words[1:] and k not in said for k in _OTHER_KIND):
        weight *= 0.05
    # No shelf is a sign of fresh produce: everything else about an apple has one.
    if len(asked) == 1 and asked[0] in _PRODUCE and (_PROCESSED.search(name) or categorize(name)):
        weight *= 0.05
    return weight


def _candidates(db: Session, q: str, opening_only: bool = False) -> list[dict]:
    """Stocked products whose name (or maker) holds every word of the query, or
    with `opening_only` just the names that open with it, which is much quicker."""

    def read(where: str, params: dict, hint: str = "", order: str = "") -> list[dict]:
        # `availability > 0`: 12,690 products have no price anywhere, and adding
        # one to a basket gives an item missing from every single branch.
        rows = db.execute(
            text(
                f"""
                SELECT {_COLUMNS} FROM products {hint}
                WHERE {where} AND availability > 0
                ORDER BY {order} availability DESC
                LIMIT {_POOL}
                """
            ),
            params,
        ).mappings().all()
        return [dict(r) for r in rows]

    expr = _boolean_expr(q)
    if expr:
        # None ⇒ this database has no FULLTEXT; the name index answers instead.
        rows = fulltext.fetch(
            db,
            text(
                f"""
                SELECT {_COLUMNS} FROM products
                WHERE MATCH(name) AGAINST (:expr IN BOOLEAN MODE) AND availability > 0
                ORDER BY (name LIKE :starts) DESC, availability DESC
                LIMIT {_POOL}
                """
            ),
            {"expr": expr, "starts": f"{q}%"},
        )
        if rows:
            return [dict(r) for r in rows]

    # Names that open with the query: a short range of the name index (0.08 s,
    # against over a second for reading every row). They come first in the
    # results anyway, so when they fill the list there is nothing else to look for.
    by_name = "USE INDEX (idx_products_name_norm)"
    rows = read(
        "(name_norm LIKE :starts OR name_norm LIKE :marked)",
        # Some names open with an invisible right-to-left mark.
        {"starts": f"{_like(q)}%", "marked": f"\u202b{_like(q)}%"},
        hint=by_name,
    )
    if len({r["name"] for r in rows}) >= ENOUGH and rows[9]["availability"] >= WELL_KNOWN:
        return rows
    if opening_only:
        return rows

    # The words anywhere in the name, in any order. The index holds every name in
    # a fraction of the space of the rows, so it is read first and the rows after.
    tokens = q.split()
    words = {f"w{i}": f"%{_like(t)}%" for i, t in enumerate(tokens)}
    ids = [
        r["id"]
        for r in db.execute(
            text(
                f"SELECT id FROM products {by_name} WHERE "
                + " AND ".join(f"name_norm LIKE :{w}" for w in words)
                + " LIMIT 5000"
            ),
            words,
        ).mappings().all()
    ]
    if ids:
        inside = db.execute(
            text(
                f"""
                SELECT {_COLUMNS} FROM products
                WHERE id IN :ids AND availability > 0
                ORDER BY availability DESC LIMIT {_POOL}
                """
            ).bindparams(bindparam("ids", expanding=True)),
            {"ids": ids},
        ).mappings().all()
        seen = {r["id"] for r in rows}
        rows += [dict(r) for r in inside if r["id"] not in seen]
    if rows:
        return rows

    # Nothing by name: a maker, or a maker with a word of the name.
    return read(
        " AND ".join(f"(name LIKE :{w} OR manufacturer LIKE :{w})" for w in words), words
    )


# So many names opening with the query, ten of them sold in so many branches,
# make a full list without looking further.
ENOUGH = 60
WELL_KNOWN = 200


def _like(value: str) -> str:
    """The query as plain text: '100%' is not a wildcard."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_products(db: Session, q: str, limit: int = 10) -> list[dict]:
    """Search products by name, barcode or manufacturer (FR-2.1), one entry per
    distinct name.

    Different chains use different barcodes for the same item, so `products`
    holds several rows with the same `name`. They become one entry, shown as the
    barcode most branches carry.

    Candidates are ranked by `products.availability`, which etl.run maintains, so
    ranking never touches `prices`. Only for the entries about to be shown are
    the real branch count and the lowest price read. The counts used to be added
    up over the barcodes of a name, which gave a goat yogurt 3,093 branches in a
    country with 1,746, and the first place for 'חלב' with it.

    An all-digit query is a barcode prefix. A brand word written in two alphabets
    ('pro', 'פרו') is looked for in both, and so is produce in singular and plural.
    """
    q = _SPACES.sub(" ", q).strip()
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

    if q.isdigit() and len(q) >= 4:
        spellings: list[list[str]] = [[]]
        rows = [
            dict(r)
            for r in db.execute(
                text(
                    f"""
                    SELECT {_COLUMNS} FROM products
                    WHERE barcode LIKE :prefix AND availability > 0
                    ORDER BY availability DESC LIMIT {_POOL}
                    """
                ),
                {"prefix": f"{q}%"},
            ).mappings().all()
        ]
    else:
        other, number = _other_alphabet(q), _PRODUCE.get(q) or _EGGS.get(q)
        spellings = [_words(each) for each in (q, other, number) if each]
        rows = _candidates(db, q)
        if other:
            rows += _candidates(db, other)
        if number and number != q:
            rows += _candidates(db, number, opening_only=True)
        rows = list({r["id"]: r for r in rows}.values())

    # One entry per name, its most widely stocked barcode first.
    names: dict[str, list[dict]] = {}
    for r in sorted(rows, key=lambda r: -(r["availability"] or 0)):
        if not is_discarded(r["name"]):
            names.setdefault(_SPACES.sub(" ", _INVISIBLE.sub("", r["name"])).strip(), []).append(r)

    def rank(name: str, branches: int) -> float:
        return max(_rank(asked, name, branches) for asked in spellings)

    # The barcodes of one name may share branches: only the largest is certain.
    ranked = sorted(
        names.items(), key=lambda item: rank(item[0], item[1][0]["availability"] or 0), reverse=True
    )

    # A few spare, for products that only retired branches still list.
    shown = ranked[: limit + 4]
    real = prices.nationwide(db, {name: [r["id"] for r in group] for name, group in shown})
    out = []
    for name, group in shown:
        if name not in real:
            continue
        entry = {**group[0], "name": name, "availability": real[name]["branches"], "price": real[name]["price"]}
        if len({(r["quantity"], r["unit_qty"]) for r in group}) > 1:
            entry["quantity"] = entry["unit_qty"] = None       # sold in several sizes
        out.append(entry)
    out.sort(key=lambda e: rank(e["name"], e["availability"]), reverse=True)
    return _remember(cache_key, out[:limit])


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
