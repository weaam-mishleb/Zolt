"""Cheaper substitutes: for each basket item, an equivalent product that costs
meaningfully less per liter / kg / unit in the chosen city.

'משקה סויה אלטרנטיב 1 ליטר' (Tnuva) → 'משקה סויה אלפרו 1 ליטר', 25% cheaper per
liter. The rules, all applied in Python on rows that two queries fetch:

* SAME KIND — the candidate's name starts with the original's stem: its first
  two meaningful words ('משקה סויה'), or one word when the second is a brand
  ('חלב תנובה' → 'חלב'), so other brands of the same product qualify. A
  one-word stem also needs the original's next real word ('יוגורט מולר
  קציפת' → 'קציפת'), or any yogurt would stand in for a mousse.
* SAME MEASURE — both in grams/ml (one family, see `unit_family`) or both in
  units, and the candidate's size is within 0.5×–2× of the original's.
* SAME SPEC — the same flavor/style/diet words ('נענע', 'פרוס', 'ללא סוכר');
  when both names state a percentage (fat, alcohol) they must agree
  ('קוטג׳ 5%' never becomes 'קוטג׳ 9%'); a multipack only
  replaces a multipack; a unit-priced item only replaces one with the same
  numbers in its name, because the feeds' count is often a bare 1.
* WORTH IT — at least 15% cheaper per unit, and not implausibly cheap (a
  60%+ "saving" is almost always a mislabeled quantity, not a bargain).
* NEVER ITSELF — not the same id, and not the same name under another
  chain's barcode, which the comparison already treats as the same item.

The DB work is three small statements whatever the basket size: the basket's
own products (their names give the stems); the candidates, one UNION of capped
index range scans on `name_norm` prefixes; and the cheapest city price of only
the candidates that passed every other rule. Nothing is queried per item.
"""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from .cache import TTLCache
from .comparison import _STOP_TOKENS
from .store_filters import LIVE_STORES_JOIN, LIVE_STORES_WHERE

MIN_SAVING = Decimal("0.15")      # at least 15% cheaper per unit
MAX_SAVING = Decimal("0.60")      # beyond this the quantity is mislabeled
SIZE_MIN_RATIO = Decimal("0.5")   # candidate size ÷ original size
SIZE_MAX_RATIO = Decimal("2")
MIN_AVAILABILITY = 5              # branches carrying a candidate
CANDIDATES_PER_ITEM = 60          # cap per stem in the candidate query

# Substitutes only change when the nightly ETL reloads prices.
substitutes_cache = TTLCache(maxsize=512, ttl=600)

_TWO_PLACES = Decimal("0.01")
_BIDI = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_WS = re.compile(r"\s+")
_HAS_DIGIT = re.compile(r"\d")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_PACK = re.compile(r"\d+\s*[*x×X]\s*\d+")
_PACK_WORDS = ("מארז", "מאגדת", "שישיה", "שישייה", "רביעיה", "רביעייה", "שלישיה", "שלישייה")
_WORD_PUNCT = "-–,.()[]:;!?\"'׳״"

# ── units ────────────────────────────────────────────────────────
# Mass and volume share ONE family in g/ml: the feeds label liquids as גרם
# (a 1-liter soy drink arrives as 1000 גרם), so splitting them would hide most
# drinks from each other. 1 g ≈ 1 ml is close enough to compare a price per unit.
_MASS = {"גרם": 1, "גרמים": 1, "גר": 1, "ג": 1, "g": 1, "gr": 1,
         "קילוגרם": 1000, "קילוגרמים": 1000, 'ק"ג': 1000, "קג": 1000, "קילו": 1000,
         "kg": 1000}
_VOLUME = {"מיליליטר": 1, "מיליליטרים": 1, 'מ"ל': 1, "מל": 1, "ml": 1, 'סמ"ק': 1,
           "ליטר": 1000, "ליטרים": 1000, "ל": 1000, "l": 1000}
_COUNT = {"יחידות", "יחידה", "יח", "יחידו", "פריט", "פריטים"}
# A kg/liter quantity above this is already in grams/ml: the feeds send both
# '1 קילוגרם' and '1000 קילוגרם' for the same kilo.
_BIG_UNIT_MAX = Decimal("20")
_SMALL_UNIT_MIN = Decimal("5")


def _unit_key(unit_qty: str | None) -> str:
    u = (unit_qty or "").strip().lower()
    return u.replace("״", '"').replace("''", '"').replace("׳", "'").replace("'", '"')


def unit_family(unit_qty: str | None, quantity) -> tuple[str, Decimal] | None:
    """('measure', grams-or-ml) / ('units', count), or None when unusable.

    >>> unit_family('ליטר', 1)          # → ('measure', 1000)
    >>> unit_family('קילוגרם', 1000)    # already grams → ('measure', 1000)
    """
    if quantity is None:
        return None
    try:
        qty = Decimal(str(quantity))
    except ArithmeticError:
        return None
    if qty <= 0:
        return None
    key = _unit_key(unit_qty)
    factor = _MASS.get(key) or _VOLUME.get(key)
    if factor is not None:
        if factor == 1000:
            return ("measure", qty * 1000 if qty <= _BIG_UNIT_MAX else qty)
        # '1 גרמים' for a kilo of flour: a few grams/ml is a kilo or liter
        # written in the small unit's field — too ambiguous to compare.
        return ("measure", qty) if qty >= _SMALL_UNIT_MIN else None
    if key in _COUNT:
        return ("units", qty) if qty >= 1 else None
    return None


def _is_volume(unit_qty: str | None, name: str | None) -> bool:
    if _unit_key(unit_qty) in _VOLUME:
        return True
    n = _fold(name)
    return any(w in n for w in ("ליטר", 'מ"ל', " מל ", "מיליליטר"))


def unit_label(family: str, unit_qty: str | None = None, name: str | None = None) -> str:
    """The Hebrew 'per …' label of a unit price."""
    if family == "units":
        return "ליחידה"
    return "לליטר" if _is_volume(unit_qty, name) else "לק״ג"


def unit_price(price: Decimal, family: str, amount: Decimal) -> Decimal:
    """Price per liter/kg (measure) or per unit."""
    per = amount / 1000 if family == "measure" else amount
    return price / per


# ── names ────────────────────────────────────────────────────────
def _fold(name: str | None) -> str:
    """Comparable form of a name: no bidi marks, one geresh/gershayim spelling,
    collapsed spaces."""
    s = _BIDI.sub("", name or "")
    s = s.replace("״", '"').replace("׳", "'").replace("''", '"')
    return _WS.sub(" ", s).strip()


# Brands that open a name's second word ('חלב תנובה', 'קוטג׳ שטראוס'). Kept
# short on purpose: the manufacturer field catches most, this catches the
# brands whose manufacturer is a subsidiary name ('מחלבות גד', 'החברה המרכזית').
_BRANDS = {
    "תנובה", "שטראוס", "טרה", "יטבתה", "יוטבתה", "גד", "עלית", "אסם", "תלמה",
    "פרה", "דנונה", "יופלה", "מולר", "נסטלה", "שופרסל", "ויסוצקי", "פרי",
    "זוגלובק", "מאמא", "סוגת", "וילי", "אחלה", "צבר", "סנפרוסט", "מעדנות",
    "הנמל", "קוקה", "פפסי", "פריגת", "ספרינג", "נביעות", "אלפרו", "אלטרנטיב",
    "רמי", "אושר", "יוניליוור", "קנור", "היינץ", "בייגל", "מילוטל", "אנגל",
    "סנו", "פיירי", "טייד", "אריאל", "הוואי", "פינוק", "קלין",
}
# Words that say nothing about what the product is: kashrut, price-control and
# packaging notes the chains append.
_NOISE = {
    "מהדרין", "כשר", "כשרות", "בדץ", 'בד"צ', "מחיר", "מפוקח", "חדש", "חדשה",
    "לחיץ", "ארוז", "ארוזה", "שקית", "צנצנת", "קופסה", "קופסת", "גביע", "מבצע",
}


def _meaningful(word: str) -> bool:
    core = word.strip(_WORD_PUNCT)
    return len(core) >= 2 and not _HAS_DIGIT.search(core) and core not in _STOP_TOKENS


def _is_brand(word: str, manufacturer: str | None) -> bool:
    core = word.strip(_WORD_PUNCT)
    if core in _BRANDS:
        return True
    return bool(manufacturer) and core in _fold(manufacturer).split(" ")


def stem(name_norm: str | None, manufacturer: str | None = None) -> str | None:
    """The literal start of the name that says what the product IS.

    'משקה סויה מועשר בסידן' → 'משקה סויה'; 'חלב תנובה 3%' → 'חלב' (a brand in
    second place would limit the search to the same brand). A prefix of the
    name, never words picked from its middle, so the query can use the
    `name_norm` index. None when the name opens with a number or a unit.
    """
    words = _fold(name_norm).split(" ")
    out: list[str] = []
    for w in words:
        if not w or not _meaningful(w):
            break
        out.append(w.rstrip(",:;"))
        # 'ממרח בטעם' says nothing yet — 'ממרח בטעם עוגיות' does.
        if len(out) == 2 and out[1] not in _FLAVOR_LEADS:
            break
        if len(out) == 3:
            break
    if len(out) == 2 and out[1] in _FLAVOR_LEADS:
        return None
    if len(out) == 2 and _is_brand(out[1], manufacturer):
        out = out[:1]
    if not out:
        return None
    if len(out) == 1:
        word = out[0].strip(_WORD_PUNCT)
        # A lone word is checked against the brand list only — manufacturers
        # carry category words too ('תנובה חלב'), and 'חלב' alone is a fine
        # stem. Two letters is not: 'מי' (from 'מי עדן') prefixes 2,000+
        # products and took the candidate query from 0.3s to 4s.
        if word in _BRANDS or len(word) < 3:
            return None
    return " ".join(out)


def anchor(name: str | None, stem_: str, manufacturer: str | None = None) -> str | None:
    """For a one-word stem: the original's next word that says what it is.

    'יוגורט מולר קציפת מנגו' stems to 'יוגורט' (מולר is a brand), which would
    let any yogurt stand in for a mousse; its anchor 'קציפת' must then appear
    in the candidate. Numbers, units, brands and kashrut notes are skipped.
    """
    if " " in stem_:
        return None
    for w in _fold(name)[len(stem_):].split(" "):
        core = w.strip(_WORD_PUNCT)
        if not _meaningful(core) or core in _NOISE or _is_brand(core, manufacturer):
            continue
        return core
    return None


def _has_word(name: str, word: str) -> bool:
    """`word` is a word of `name`, also with an attached prefix ('והחלב')."""
    for w in name.split(" "):
        core = w.strip(_WORD_PUNCT)
        if core == word or (len(core) > 3 and core[0] in _ATTACHED and core[1:] == word):
            return True
    return False


def _starts_with_stem(name: str | None, stem_: str) -> bool:
    n = _fold(name)
    return n == stem_ or n.startswith(stem_ + " ")


def _percents(name: str | None) -> set[str]:
    return {str(Decimal(m)) for m in _PERCENT.findall(_fold(name))}


def _numbers(name: str | None) -> set[str]:
    return {str(Decimal(m)) for m in _NUMBER.findall(_fold(name))}


# Words that make a different product of the same kind: flavor, style, diet.
# 'תה ירוק נענע' is not 'תה ירוק מנגו', 'צ׳יטוס puffs' is not 'צ׳יטוס קראנץ׳'.
# Brand and sub-brand words are deliberately NOT here — swapping those is the
# point ('קפה נמס טסטר׳ס צ׳ויס' → 'קפה נמס רד מאג').
_VARIANT_WORDS = {
    # sweet flavors
    "תות", "תותים", "וניל", "שוקולד", "שוקו", "בננה", "מנגו", "לימון", "ליים",
    "אפרסק", "משמש", "דובדבן", "דובדבנים", "ענבים", "תפוח", "תפוחים", "תפוז",
    "תפוזים", "אגוזים", "אגוזי", "לוז", "קרמל", "ביסקוויט", "קפה", "מוקה",
    "בוטנים", "שקדים", "קוקוס", "פירות", "יער", "נענע", "מנטה", "גינגר",
    "קינמון", "דבש", "תמרים", "חלבה", "פיסטוק", "אוכמניות", "פטל", "רימון",
    "אננס", "אבטיח", "מלון", "פסיפלורה", "שזיף", "שזיפים", "גויאבה", "ענב",
    "אפרסמון", "צימוקים", "קרם", "נוגט", "לבן", "מריר", "חלב",
    # savory flavors
    "גבינה", "שמנת", "בצל", "ברביקיו", "גריל", "פיצה", "חריף", "פפריקה", "צילי",
    "שום", "עגבניות", "זיתים", "פלפל", "שמיר", "פטריות", "חמוץ", "חמוצה",
    "מעושן", "מתובל", "מלוח", "מלוחה", "מלח",
    # style and diet
    "מקלות", "טבעות", "כוכבים", "קוסקוס", "פופס", "puffs", "קראנץ", "קראנצ",
    "פרוס", "פרוסות", "דק", "מגורד", "מתוק", "מתוקה", "דיאט", "זירו", "לייט",
    "אורגני", "אורגנית", "מלא", "מלאה", "דגנים", "שיפון", "כוסמין", "סויה",
    "שיבולת", "עיזים", "כבשים", "פרו", "חלבון", "בריסטה", "קרמי", "תינוקות",
    "ילדים", "ספריי", "גל", "אבקה", "נוזלי", "קפסולות", "משחה", "ביסקויט",
    "פיצפוצי", "ציפס", "קוביות", "קצפת", "מרק", "סלט", "קר", "קציפת", "מוס",
}
# Prefixes that attach to a Hebrew word: 'בטעם', 'ותות', 'הלבן'.
_ATTACHED = "ובהלמש"
# The word after these names the flavor/filling whether or not the list above
# knows it: 'בטעם עוגיות' vs 'בטעם טופי', 'במילוי נוגט'.
_FLAVOR_LEADS = {"בטעם", "טעם", "במילוי", "בניחוח", "עם"}
_NEGATIONS = {"ללא", "דל", "דלת", "נטול", "נטולת"}


def _variants(name: str | None) -> set[str]:
    """The variant words of a name, and 'ללא X' / 'דל X' qualifiers."""
    words = [w.strip(_WORD_PUNCT).replace("'", "").lower() for w in _fold(name).split(" ")]
    out: set[str] = set()
    for i, w in enumerate(words):
        if w in _NEGATIONS:
            # A cut name can end on 'ללא': the word alone still says "without".
            out.add(f"{w} {words[i + 1]}" if i + 1 < len(words) else w)
            continue
        if w in _FLAVOR_LEADS and i + 1 == len(words):
            out.add(w)
        elif i and words[i - 1] in _FLAVOR_LEADS and w and not _HAS_DIGIT.search(w):
            out.add(w[1:] if w[0] in _ATTACHED and w[1:] in _VARIANT_WORDS else w)
        elif w in _VARIANT_WORDS:
            out.add(w)
        elif len(w) > 3 and w[0] in _ATTACHED and w[1:] in _VARIANT_WORDS:
            out.add(w[1:])
    return out


def _is_multipack(name: str | None) -> bool:
    n = _fold(name)
    return bool(_PACK.search(n)) or any(w in n for w in _PACK_WORDS)


# ── choice ───────────────────────────────────────────────────────
def _money(v: Decimal) -> float:
    return float(v.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP))


class _Profile:
    """What the rules need to know about an original, computed once."""

    def __init__(self, original: dict):
        self.id = original.get("id")
        self.name = _fold(original.get("name"))
        self.stem = stem(original.get("name"), original.get("manufacturer"))
        fam = None if original.get("is_weighted") else unit_family(
            original.get("unit_qty"), original.get("quantity")
        )
        self.family, self.amount = fam if fam else (None, None)
        self.percents = _percents(self.name)
        self.multipack = _is_multipack(self.name)
        self.variants = _variants(self.name)
        self.numbers = _numbers(self.name)
        self.anchor = anchor(original.get("name"), self.stem, original.get("manufacturer")) \
            if self.stem else None
        self.label = unit_label(self.family, original.get("unit_qty"), original.get("name")) \
            if self.family else None

    @property
    def usable(self) -> bool:
        return self.stem is not None and self.family is not None

    def is_twin(self, c: dict) -> bool:
        """The original itself, or the same name under another chain's barcode."""
        return c.get("id") == self.id or _fold(c.get("name")) == self.name

    def accepts(self, c: dict) -> bool:
        """Every rule but price: same kind, measure, size range and spec."""
        if not self.usable or c.get("is_weighted") or self.is_twin(c):
            return False
        name = _fold(c.get("name"))
        if not _starts_with_stem(name, self.stem):
            return False
        if self.anchor and not _has_word(name[len(self.stem):], self.anchor):
            return False
        cfam = unit_family(c.get("unit_qty"), c.get("quantity"))
        if cfam is None or cfam[0] != self.family:
            return False
        if not SIZE_MIN_RATIO <= cfam[1] / self.amount <= SIZE_MAX_RATIO:
            return False
        pct = _percents(name)
        if self.percents and pct and pct != self.percents:
            return False
        if _is_multipack(name) != self.multipack or _variants(name) != self.variants:
            return False
        # A count is often a bare 1 for a whole pack, so a unit-priced item is
        # only compared when its name states the count and the two agree.
        if self.family == "units" and (not self.numbers or _numbers(name) != self.numbers):
            return False
        return True


def choose_substitute(original: dict, original_price, candidates: list[dict]) -> dict | None:
    """The cheapest-per-unit candidate that passes every rule, or None.

    `original` and each candidate are product rows (id, name, manufacturer,
    unit_qty, quantity, is_weighted, …); each candidate also carries `price`,
    its cheapest price in the city (None when no branch there sells it).
    """
    prof = _Profile(original)
    if original_price is None or not prof.usable:
        return None
    orig_price = Decimal(str(original_price))
    if orig_price <= 0:
        return None
    orig_unit = unit_price(orig_price, prof.family, prof.amount)

    best: tuple[tuple, dict] | None = None
    for c in candidates:
        if c.get("price") is None or not prof.accepts(c):
            continue
        price = Decimal(str(c["price"]))
        if price <= 0:
            continue
        cu = unit_price(price, prof.family, unit_family(c.get("unit_qty"), c.get("quantity"))[1])
        saving = 1 - cu / orig_unit
        if saving < MIN_SAVING or saving > MAX_SAVING:
            continue
        # Ties (store brands often share a price) go to the most widely stocked.
        rank = (cu, -(c.get("availability") or 0))
        if best is None or rank < best[0]:
            best = (rank, {**c, "price": price})

    if best is None:
        return None
    (cu, _), c = best
    return {
        "product_id": original["id"],
        "substitute": {
            "id": c["id"],
            "name": (c.get("name") or "").strip(),
            "barcode": c.get("barcode"),
            "manufacturer": c.get("manufacturer"),
            "unit_of_measure": c.get("unit_of_measure"),
            "is_weighted": bool(c.get("is_weighted")),
        },
        "price": _money(c["price"]),
        "unit_price": _money(cu),
        "original_price": _money(orig_price),
        "original_unit_price": _money(orig_unit),
        "saving_pct": round(float((1 - cu / orig_unit) * 100), 1),
        "unit_label": prof.label,
    }


# ── DB ───────────────────────────────────────────────────────────
_COLUMNS = ("p.id, p.name, p.name_norm, p.barcode, p.manufacturer, p.unit_qty, "
            "p.quantity, p.unit_of_measure, p.is_weighted, p.availability")


def _like_prefix(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _spellings(stem_: str) -> list[str]:
    """The stem as the feeds may spell it: Hebrew geresh/gershayim or ASCII
    quotes ('קוטג׳' and "קוטג'") are different characters to LIKE."""
    out = [stem_]
    if "'" in stem_ or '"' in stem_:
        out.append(stem_.replace("'", "׳").replace('"', "״"))
    return out


def _fetch_originals(db: Session, ids: list[int]) -> dict[int, dict]:
    """Query 1: the basket's own products — their names give the stems."""
    rows = db.execute(
        text(f"SELECT {_COLUMNS} FROM products p WHERE p.id IN :ids").bindparams(
            bindparam("ids", expanding=True)
        ),
        {"ids": ids},
    ).mappings().all()
    return {r["id"]: dict(r) for r in rows}


def _fetch_candidates(db: Session, stems: list[str]) -> list[dict]:
    """Query 2: per stem, the most widely stocked products whose name starts
    with it — one statement, one capped `idx_products_name_norm` range scan per
    stem, so a generic stem cannot flood what follows."""
    parts = []
    params: dict = {"avail": MIN_AVAILABILITY, "cap": CANDIDATES_PER_ITEM}
    i = 0
    for st in stems:
        for spelling in _spellings(st):
            params[f"s{i}"] = _like_prefix(spelling)
            parts.append(
                f"(SELECT {_COLUMNS} FROM products p "
                f"WHERE p.name_norm LIKE :s{i} AND p.availability >= :avail "
                f"ORDER BY p.availability DESC LIMIT :cap)"
            )
            i += 1
    rows = db.execute(text(" UNION ".join(parts)), params).mappings().all()
    return [dict(r) for r in rows]


def _fetch_city_prices(db: Session, city: str, pids: list[int]) -> dict[int, Decimal]:
    """Query 3: each product's cheapest price among the city's live branches,
    built like the comparison's city price query.

    Only for the originals, their twins and the candidates that already passed
    every other rule — usually a few dozen products, not the few hundred the
    stems matched. Joining all candidates to the prices in one statement read
    either every price in the city (645K rows for Tel Aviv) or every price of
    every candidate nationwide (90K), 0.6-1s either way.
    """
    if not pids:
        return {}
    rows = db.execute(
        text(
            f"""
            SELECT pr.product_id, MIN(pr.price) AS price
            FROM stores s
            {LIVE_STORES_JOIN}
            JOIN prices pr ON pr.store_id = s.id
            WHERE s.city = :city AND pr.product_id IN :pids AND pr.price > 0
              AND {LIVE_STORES_WHERE}
            GROUP BY pr.product_id
            """
        ).bindparams(bindparam("pids", expanding=True)),
        {"city": city, "pids": pids},
    ).all()
    return {pid: price for pid, price in rows if price is not None}


def _fetch_store_prices(db: Session, store_id: int, pids: list[int]) -> dict[int, Decimal]:
    """Query 3, for one branch: each product's price at that store only.

    A swap must keep the basket buyable where the shopper is going to buy it:
    the city-wide cheapest is often a private label of another chain (Rami
    Levy's ketchup), and swapping to it left no branch with the whole basket.
    """
    if not pids:
        return {}
    rows = db.execute(
        text(
            """
            SELECT pr.product_id, MIN(pr.price) AS price
            FROM prices pr
            WHERE pr.store_id = :store_id AND pr.product_id IN :pids AND pr.price > 0
            GROUP BY pr.product_id
            """
        ).bindparams(bindparam("pids", expanding=True)),
        {"store_id": store_id, "pids": pids},
    ).all()
    return {pid: price for pid, price in rows if price is not None}


def find_substitutes(
    db: Session, city: str, product_ids: list[int], store_id: int | None = None
) -> list[dict]:
    """At most one suggestion per basket item, in basket order. Three small
    queries whatever the basket size, cached per (city, store, basket).

    Without `store_id`, prices are each product's cheapest in the city. With
    it, both the original and the candidate are priced at that branch only:
    a candidate it does not sell is never offered, and an item it has no price
    for gets no suggestion.
    """
    ids = list(dict.fromkeys(product_ids))
    if not ids:
        return []
    key = (city, store_id, tuple(sorted(ids)))
    cached = substitutes_cache.get(key)
    if cached is None:
        cached = _compute(db, city, ids, store_id)
        substitutes_cache.set(key, cached)
    by_id = {s["product_id"]: s for s in cached}
    # Copies: a caller mutating a row must not rewrite the cached answer.
    return [{**by_id[i], "substitute": dict(by_id[i]["substitute"])} for i in ids if i in by_id]


def _compute(db: Session, city: str, ids: list[int], store_id: int | None = None) -> list[dict]:
    originals = _fetch_originals(db, ids)
    profiles = {pid: _Profile(o) for pid, o in originals.items()}
    profiles = {pid: p for pid, p in profiles.items() if p.usable}
    if not profiles:
        return []
    candidates = _fetch_candidates(db, sorted({p.stem for p in profiles.values()}))

    pools: dict[int, list[dict]] = {}
    twins: dict[int, list[int]] = {}
    for pid, prof in profiles.items():
        pools[pid] = [c for c in candidates if prof.accepts(c)]
        twins[pid] = [pid] + [c["id"] for c in candidates if prof.is_twin(c)]
    if not any(pools.values()):
        return []
    wanted = {i for pid in pools if pools[pid] for i in twins[pid]}
    wanted |= {c["id"] for pool in pools.values() for c in pool}
    prices = (
        _fetch_store_prices(db, store_id, sorted(wanted))
        if store_id is not None
        else _fetch_city_prices(db, city, sorted(wanted))
    )

    out = []
    for pid in ids:
        if not pools.get(pid):
            continue
        # The baseline is the cheapest of the original and its twins, as the
        # comparison prices the item.
        base = [prices[i] for i in twins[pid] if i in prices]
        if not base:
            continue
        pool = [{**c, "price": prices.get(c["id"])} for c in pools[pid]]
        pick = choose_substitute(originals[pid], min(base), pool)
        if pick is not None:
            out.append(pick)
    return out
