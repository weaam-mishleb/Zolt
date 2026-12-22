"""More of the same: the other flavors and sizes of a product, and its rivals.

'מעדן פרו בטעם פסק זמן' → every other 'מעדן פרו', each with its flavor, and then
other 'מעדן' products of the same kind (protein puddings before ordinary ones).

The feeds have no flavor field and no product line, so both are read from the
name, which follows a steady order: kind, line, flavor, size.

* LINE — the words before the first flavor, number or packaging word, up to
  three: 'מעדן מולר פרופ | קציפת…', 'ביסלי | גריל'. When too few products share
  all of them the last word is dropped ('שוקולד פרה חלב' → 'שוקולד פרה').
* A leading 'מעדן' or 'יוגורט' is optional: 'דנונה פרו' and 'יוגורט דנונה פרו'
  are one line. It stays when only a company or a general word would be left
  ('יוגורט תנובה', 'מעדן פרו': 'פרו' alone is also shampoo and bread).
* FLAVOR — what follows 'בטעם' / 'במילוי', else the flavor words themselves.

One statement of capped index range scans reads the names; a second reads the
city's prices, only when a city is given and only for what is shown.
"""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from . import substitutes as S
from .cache import TTLCache
from .search import LATIN

MIN_FAMILY = 4            # fewer than this sharing a line: try a shorter one
MAX_FAMILY = 40
MAX_SIMILAR = 24
POOL = 400                # names read per prefix, most widely stocked first

# Names only change when the nightly ETL runs.
_family_cache = TTLCache(maxsize=1024, ttl=600)
_price_cache = TTLCache(maxsize=1024, ttl=600)

# Kinds that a line name may be written with or without, and that stand in for
# each other as rivals.
_OPTIONAL_KINDS = ("מעדן", "יוגורט")
# Words that are no line by themselves: companies, and what a product is like.
_COMPANIES = {
    "תנובה", "שטראוס", "טרה", "יטבתה", "יוטבתה", "גד", "עלית", "אסם", "תלמה", "נסטלה",
    "שופרסל", "רמי", "אושר", "סוגת", "ויסוצקי", "יוניליוור", "החברה",
}
_GENERAL = {
    "פרו", "גו", "חלבון", "חלב", "סויה", "דיאט", "לייט", "זירו", "קל", "גבינה", "ביו",
    "יווני", "יוגורט", "מעדן", "משקה", "קפוא", "עיזים", "כבשים", "מועשר", "קציפת", "מוס",
}
# Too wide to be a line on their own: every yogurt is not a flavor of this one.
_KINDS = {
    "מעדן", "יוגורט", "חלב", "קפה", "שוקולד", "גבינה", "גבינת", "לחם", "משקה", "חטיף", "חטיפי",
    "עוגיות", "עוגת", "קרקר", "פסטה", "אורז", "שמן", "רוטב", "ממרח", "סלט", "תה", "מיץ", "מים",
    "בירה", "יין", "שמפו", "סבון", "מגבונים", "חיתולים", "דגני", "גלידת", "גלידה", "שוקו", "קפסולות",
    "נקניקיות", "נקניק", "פיצה", "טונה", "תירס", "זיתים", "קמח", "סוכר", "ביצים", "משחת", "מרכך",
}
# A first word that says nothing alone: 'אבקת כביסה' is no rival of 'אבקת מרק'.
_HALF_KINDS = {
    "אבקת", "משחת", "נוזל", "נייר", "מברשת", "גבינת", "קרם", "סבון", "שקיות", "רסק", "תרסיס",
    "מסיר", "פירורי", "קוביות", "ממרח", "רוטב", "עוגת", "גלידת", "מגבוני", "תבשיל", "מארז",
    "חטיף", "חטיפי", "דגני", "שמן", "סכין", "כוסות", "צלחות", "מי", "תערובת", "ג׳ל", "גל", "תחליב",
}
# Between the kind and the line of a dairy cup: 'יוגורט חלבון GO', 'מעדן חלב גו'.
_SKIPPED = {"חלבון", "חלב"}
_PROTEIN = {"פרו", "גו", "חלבון", "בחלבון", "פרוטאין"}

# A flavor as written → the name it is filtered by.
_FLAVORS = {w: w for w in (
    "וניל", "בננה", "מנגו", "לימון", "ליים", "אפרסק", "משמש", "קרמל", "טופי", "מוקה",
    "קוקוס", "נענע", "מנטה", "גינגר", "קינמון", "דבש", "חלבה", "מרציפן", "פקאן", "טורטית", "פיסטוק", "אוכמניות", "פטל",
    "רימון", "אננס", "אבטיח", "מלון", "פסיפלורה", "גויאבה", "אפרסמון", "נוגט", "לוטוס",
    "טירמיסו", "אשכולית", "קיווי", "ליצי", "קפוצינו", "ברביקיו", "גריל", "פיצה", "פפריקה",
    "שום", "זיתים", "שמיר", "מעושן", "בצל", "המבורגר", "פלאפל", "זעתר",
    "קורנפלקס", "עוגיות", "עדשים", "סלסה", "ברולה", "וופל", "אגס", "תמרים", "אגוזים",
)}
_FLAVORS |= {
    "תותים": "תות", "תות": "תות", "דובדבנים": "דובדבן", "דובדבן": "דובדבן", "ענבים": "ענבים",
    "ענב": "ענבים", "תפוחים": "תפוח", "תפוח": "תפוח", "תפוזים": "תפוז", "תפוז": "תפוז",
    "שזיפים": "שזיף", "שזיף": "שזיף", "צימוקים": "צימוקים", "אגוזי": "אגוזים", "לוז": "אגוזים",
    "בוטנים": "בוטנים", "שקדים": "שקדים", "קפה": "קפה", "שוקולד": "שוקולד", "שוקו": "שוקולד",
    "מריר": "מריר", "מרירה": "מריר", "חלווה": "חלבה", "צדר": "צ׳דר", "צילי": "צ׳ילי", "לבן": "לבן", "לבנה": "לבן", "יער": "פירות יער", "עוגייה": "עוגיות",
    "טבעי": "טבעי", "לוטי": "לוטי", "חמוץ": "חמוץ", "חריף": "חריף", "חריפה": "חריף", "מתוקה": "מתוק", "מתוק": "מתוק",
    "גבינה": "גבינה", "שמנת": "שמנת", "עגבניות": "עגבניות", "פטריות": "פטריות",
    "אדומה": "אדומה", "פצפוצים": "פצפוצים", "פיצפוצי": "פצפוצים", "קונפלקס": "קורנפלקס",
}
# `_words` takes the geresh off; put it back on what the shopper reads.
_PRINTED = {"צדר": "צ׳דר", "צילי": "צ׳ילי", "פיצפוצי": "פצפוצים"}
# Said about a flavor, but no flavor to filter by on their own.
_NOT_A_CHOICE = {"אדומה"}
_JOINERS = {"פירות", "קרם", "חמאת", "עם", "ו", "פינה", "עוגת", "רול", "שברי", "מלוח", "מלוחה"}
_LEADS = {"בטעם", "טעם", "במילוי", "בניחוח"}
# The flavor is over: size, diet and marketing words.
_AFTER = {
    "ללא", "דל", "נטול", "ללס", "לללס", "לס", "חלבון", "שומן", "מארז", "חמישייה", "במתיקות",
    "בתוספת", "מועשר", "כשלפ", "מנות", "|", "של", "מיקס", "קפוא", "ויגן", "צמחי", "אחר", "אחרי", "חדש",
}


def _words(name: str | None) -> list[str]:
    """Bare lower-case words, one spelling each; '' where punctuation stood alone."""
    out = []
    for w in S._fold(name).lower().split(" "):
        w = w.strip(S._WORD_PUNCT + "`*").replace("'", "").replace('"', "").replace("׳", "")
        out.append(LATIN.get(w, w))
    return out


def _flavor_of(word: str) -> str | None:
    """The flavor a word names, also with an attached prefix ('ותות', 'בננה')."""
    if word in _FLAVORS:
        return _FLAVORS[word]
    # Not 'ל': 'חלב לקפה' is milk for coffee.
    if len(word) > 3 and word[0] in "ובה" and word[1:] in _FLAVORS:
        return _FLAVORS[word[1:]]
    return None


def _ends_line(word: str) -> bool:
    return (
        not word
        or bool(S._HAS_DIGIT.search(word))
        or word in _LEADS or word in _AFTER or word in S._NOISE or word in S._STOP_TOKENS
        or word in ("עם", "קרם", "פירות", "אגוזי")
        or _flavor_of(word) is not None
    )


def line_words(name: str | None) -> list[str]:
    """Kind and line: 'מעדן מולר פרופ קציפת תות' → ['מעדן', 'מולר', 'פרופ']."""
    words = _words(name)
    if not words or len(words[0]) < 2 or S._HAS_DIGIT.search(words[0]) or words[0] in S._STOP_TOKENS:
        return []
    out = [words[0]]
    for w in words[1:]:
        if w in _SKIPPED and out == [words[0]] and words[0] in _OPTIONAL_KINDS:
            continue
        if _ends_line(w) or len(out) == 3:
            break
        out.append(w)
    return _without_kind(out)


def _without_kind(line: list[str]) -> list[str]:
    """Drop a leading 'מעדן' when what is left still names a line."""
    if len(line) > 1 and line[0] in _OPTIONAL_KINDS and line[1] not in _GENERAL | _COMPANIES:
        return line[1:]
    return line


def _line(row: dict) -> list[str]:
    """The line of a row. Strauss files most of its PRO puddings without the word
    PRO, as 'מעדן חלב מועשר בחלבון בטעם שוקולד'."""
    line = line_words(row["name"])
    if line == ["מעדן"] and _maker(row) == "שטראוס" and "בחלבון" in _words(row["name"]):
        return ["מעדן", "פרו"]
    return line


def flavor(name: str | None) -> tuple[str | None, list[str]]:
    """(what to print, what to filter by): 'במילוי קרם נוגט' → ('קרם נוגט', ['נוגט'])."""
    words = _words(name)
    shown: list[str] = []
    lead = next((i for i, w in enumerate(words) if w in _LEADS and i + 1 < len(words)), None)
    if lead is not None:
        for w in words[lead + 1:]:
            if not w or S._HAS_DIGIT.search(w) or w in _AFTER or w in _LEADS or w in _COMPANIES \
                    or w in S._NOISE or w in S._STOP_TOKENS - {"עם"} or len(shown) == 4:
                break
            shown.append(w)
        # The feeds cut some names at 20 letters: 'בטעם שוק' is chocolate.
        if shown and lead + 1 + len(shown) == len(words) and not _flavor_of(shown[-1]):
            whole = {f for k, f in _FLAVORS.items() if len(shown[-1]) > 1 and k.startswith(shown[-1])}
            shown[-1:] = list(whole) if len(whole) == 1 else shown[-1:]
    else:
        for i, w in enumerate(words[1:], 1):
            if _flavor_of(w) or (w in _JOINERS and i + 1 < len(words) and _flavor_of(words[i + 1])):
                shown.append(w)
        shown = shown[:4]
    while shown and shown[-1] in {"עם", "ו", "קרם"}:
        shown.pop()
    if shown and shown[0] == "עם":
        shown.pop(0)
    if not shown:
        return None, []
    keys = [f for w in shown if (f := _flavor_of(w)) and f not in _NOT_A_CHOICE]
    label = " ".join(_PRINTED.get(w, w) for w in shown)
    # 'בטעם פסק זמן' is a flavor of its own though no word of it is on the list.
    return label, list(dict.fromkeys(keys)) or [label]


def _kind_words(name: str | None) -> set[str]:
    """What the product is like, for ranking rivals: protein, soy, diet, goat…"""
    words = set(_words(name))
    out = words & (_GENERAL - _PROTEIN - {"חלב", "מועשר", "מעדן", "יוגורט"})
    if words & _PROTEIN:
        out.add("חלבון")
    return out


def _maker(row: dict) -> str:
    """'שטראוס בריאות בע"מ' and 'שטראוס מצונן' are one maker."""
    return _words(row.get("manufacturer"))[0]


def _size(row: dict) -> tuple | None:
    fam = S.unit_family(row.get("unit_qty"), row.get("quantity"))
    return (fam[0], int(fam[1])) if fam else None


def _tidy(rows: list[dict], seen: set | None = None) -> list[dict]:
    """One entry per product. Small chains list the same thing under their own
    code with a bare name ('דנונה פרו' × 12) or with no size: the most widely
    stocked spelling stays."""
    seen = set() if seen is None else seen
    out = []
    for r in sorted(rows, key=lambda r: -(r["availability"] or 0)):
        _, keys = flavor(r["name"])
        name = " ".join(_words(r["name"]))
        # Everything but the size and the order of the words.
        spec = frozenset(w for w in _words(r["name"]) if w and not S._HAS_DIGIT.search(w)
                         and w not in _LEADS | S._STOP_TOKENS | S._NOISE | _COMPANIES | set(_OPTIONAL_KINDS))
        size = _size(r)
        if name in seen or (spec, size) in seen or (size is None and spec in seen):
            continue
        seen.update({name, (spec, size), spec})
        out.append(r)
    return out


def build(product: dict, pool: list[dict]) -> dict:
    """The answer from rows already read. Pure, so the rules can be tested."""
    line = _line(product)
    empty = {"line": None, "family": [], "similar": []}
    if not line or line[0] in _PROTEIN:  # 'PRO 20': of what, the name does not say
        return empty
    others = [r for r in pool if r["id"] != product["id"]]
    pair = len(line) > 1 and line[0] in _HALF_KINDS
    floor = 3 if pair else 2
    lines = {r["id"]: _line(r) for r in others}
    seen_self: set = set()
    _tidy([product], seen_self)

    family: list[dict] = []
    # The natural line first, then shorter ones; never below kind + line.
    for n in range(len(line), min(len(line), floor) - 1, -1):
        key = line[:n]
        family = _tidy([r for r in others if lines[r["id"]][:n] == key], set(seen_self))
        if len(family) >= MIN_FAMILY:
            break
    line = key
    if line[0] in _KINDS | _HALF_KINDS and len(line) < floor:
        family = []
    family = family[:MAX_FAMILY]

    taken = {r["id"] for r in family}
    seen = set(seen_self)
    _tidy(family, seen)
    head = _words(product["name"])[0]
    heads = set(_OPTIONAL_KINDS) if head in _OPTIONAL_KINDS else {head}
    kind = _kind_words(product["name"])
    maker = _maker(product)
    rivals = [r for r in others if r["id"] not in taken
              and (lines[r["id"]][:2] == line[:2] if pair else
                   _words(r["name"])[0] in heads or lines[r["id"]][:1] == line[:1])]
    rivals = _tidy(rivals, seen)
    alike = [r for r in rivals if kind & _kind_words(r["name"])]
    if len(alike) >= 3:
        rivals = alike
    # Closest first: same traits, the same kind of cup, the same maker, then how
    # many branches carry it.
    rivals.sort(key=lambda r: (-len(kind & _kind_words(r["name"])),
                               _words(r["name"])[0] != head, _maker(r) != maker,
                               -(r["availability"] or 0)))
    return {"line": " ".join(line), "family": family, "similar": rivals[:MAX_SIMILAR]}


def _prefixes(product: dict) -> list[str]:
    """What the names worth reading start with, in the feeds' own spelling."""
    line = line_words(product["name"])
    if not line:
        return []
    raw = S._fold(product.get("name_norm") or product["name"]).split(" ")[0].strip(S._WORD_PUNCT)
    out = [raw, line[0]]
    if raw in _OPTIONAL_KINDS:
        out += _OPTIONAL_KINDS
    elif line[0] not in _KINDS:
        out += [f"{k} {line[0]}" for k in _OPTIONAL_KINDS]
    return list(dict.fromkeys(p for p in out if len(p) >= 2))


def _fetch_pool(db: Session, prefixes: list[str]) -> list[dict]:
    parts, params = [], {"avail": S.MIN_AVAILABILITY, "cap": POOL}
    for prefix in prefixes:
        for spelling in S._spellings(prefix):
            i = len(parts)
            params[f"s{i}"] = S._like_prefix(spelling)
            parts.append(
                f"(SELECT {S._COLUMNS} FROM products p "
                f"WHERE p.name_norm LIKE :s{i} AND p.availability >= :avail "
                f"ORDER BY p.availability DESC LIMIT :cap)"
            )
    return [dict(r) for r in db.execute(text(" UNION ".join(parts)), params).mappings().all()]


def _out(row: dict, prices: dict) -> dict:
    label, keys = flavor(row["name"])
    price = prices.get(row["id"])
    return {
        **{k: row.get(k) for k in ("id", "barcode", "manufacturer", "unit_qty", "unit_of_measure",
                                   "quantity", "availability")},
        "name": (row["name"] or "").strip(),
        "is_weighted": bool(row.get("is_weighted")),
        "flavor": label,
        "flavors": keys,
        "price": float(price) if price is not None else None,
    }


def find_family(db: Session, product_id: int, city: str | None = None) -> dict | None:
    """The product, its line-mates and its rivals; None for an unknown product.
    With a city, each carries its cheapest price among that city's branches."""
    found = _family_cache.get(product_id)
    if found is None:
        product = S._fetch_originals(db, [product_id]).get(product_id)
        if product is None:
            return None
        prefixes = _prefixes(product)
        found = {"product": product, **build(product, _fetch_pool(db, prefixes) if prefixes else [])}
        _family_cache.set(product_id, found)

    prices: dict = {}
    if city:
        prices = _price_cache.get((product_id, city))
        if prices is None:
            ids = [product_id] + [r["id"] for r in found["family"] + found["similar"]]
            prices = S._fetch_city_prices(db, city, ids)
            _price_cache.set((product_id, city), prices)
    def listed(rows: list[dict]) -> list[dict]:
        # What this city does not sell goes last.
        return sorted((_out(r, prices) for r in rows), key=lambda r: bool(city) and r["price"] is None)

    return {
        "product": _out(found["product"], prices),
        "family": listed(found["family"]),
        "similar": listed(found["similar"]),
    }
