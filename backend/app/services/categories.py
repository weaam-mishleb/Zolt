"""Bucket the feed's messy product names into eight shoppable macro-categories.

The supermarket feed has no usable category field — what it has is a free-text
name a supplier typed, so this is keyword matching over that name, and the whole
design lives in the ORDER of the rules.

WHY ORDER IS THE WHOLE THING
----------------------------
The categories overlap in Hebrew by construction:

    "חלב שקדים"          contains חלב   → would land in the dairy fridge
    "נקניקיות טבעוניות"   contains נקניק → would land in the butchery
    "שוקולד ללא גלוטן"    contains שוקולד → would land in snacks
    "פיצה קפואה"          contains פיצה  → both frozen and pantry look plausible
    "בירה ללא אלכוהול"    contains בירה  → drinks, correctly

So HEALTH is evaluated FIRST. A plant-based or gluten-free product is defined by
that fact more than by what it imitates — a shopper looking for oat milk is
shopping the vegan aisle, not the dairy fridge. FROZEN comes next for the same
reason: frozen pizza is a freezer purchase before it is a pastry.

Everything after that is ordered from most specific to most general, and PANTRY is
deliberately last: it is the "dry goods" bucket that would otherwise swallow rice,
pasta and tins that belong elsewhere.

Each rule is a single compiled alternation. Adding a keyword is a one-line change;
adding a CATEGORY means deciding where in this list it wins, which is the part that
needs thought.
"""
from __future__ import annotations

import re
import threading

from sqlalchemy import text
from sqlalchemy.orm import Session

from .cache import TTLCache


def _rule(*terms: str) -> re.Pattern:
    """Compile terms into one alternation, each anchored at its START.

    The leading \\b is the fix for a bug that reached production data: "נוטלה"
    contains "טלה" (lamb), so Nutella was filed under the butchery. Hebrew letters
    are word characters, so the boundary fails inside a longer word — which is
    exactly what we want — while the UNanchored end keeps prefixes working, so
    "גבינ" still catches גבינה and גבינת.
    """
    return re.compile(r"\b(?:" + "|".join(terms) + ")")


# Evaluated top to bottom, FIRST MATCH WINS. The order is the design.
CATEGORIES: list[tuple[str, str, re.Pattern]] = [
    # 1. Defined by what they ARE, not what they imitate. Oat milk is a vegan
    #    purchase before it is a dairy one.
    #
    #    "ללא סוכר" used to be on this list and was removed: it is a claim about
    #    one ingredient, not about what the product is, so it failed the rule
    #    above. Measured over the 226,775 stocked products, 419 of the 2,951
    #    health matches (14%) got here on that term ALONE — apple sauce, lemon
    #    wafers, wholemeal biscuits, sweet chilli sauce, Schweppes mojito. They
    #    now land where they belong (pantry 198, snacks 183, dairy 21,
    #    drinks 13), and the shelf keeps 2,532 genuine matches, far more than
    #    the 50 it shows.
    ("health", "טבעוני, ללא גלוטן ובריאות", _rule(
        "טבעונ", "ללא גלוטן", "נטול גלוטן", "אורגני", "ויגן", "וויגן",
        "ללא לקטוז", "נטול לקטוז", "דל נתרן",
        "משקה סויה", "משקה שקדים", "משקה שיבולת", "משקה אורז", "משקה קוקוס",
        "טופו", "סייטן", "קינואה", "צ.יה", "סופרפוד", "חלבון צמחי",
    )),
    # 2. The freezer is a section of the shop, so it beats what the item is made of.
    ("frozen", "קפואים וארוחות מהירות", _rule(
        "קפוא", "גלידה", "ארטיק", "שלגון", "קרטיב",
        "שניצל", "פיצה", "מלאווח", "ג.חנון", "לזניה", "ניוקי",
        "ארוחה מוכנה", "מוכן לאכילה", "במיקרוגל",
    )),
    # 3. Non-food. Nothing else should ever claim these.
    ("pharm", "פארם, תינוקות וניקיון", _rule(
        "נייר טואלט", "מגבונ", "חיתול", "טיטול", "האגיס", "פמפרס",
        "ניקוי", "אקונומיקה", "כביסה", "מרכך", "סבון", "שמפו",
        "משחת שיניים", "מברשת שיניים", "דאודורנט", "תחבוש", "טמפון",
        "נוזל כלים", "ספוג", "שקיות אשפה", "מטהר", "חיטוי", "אלכוג.ל",
        "מטרנה", "סימילק", "נאפי", "לילדים ותינוקות",
    )),
    # 4. BEFORE dairy/pantry/butchery. Snacks are named after the flavour they
    #    imitate — "תפוצ'יפס שמנת ובצל" matched שמנת and landed in the dairy
    #    fridge; "פרה קראנצ קקאו" matched קקאו and landed in the pantry.
    ("snacks", "חטיפים ופינוקים", _rule(
        # "תפוצ.יפס" is listed in full ON PURPOSE. The \b anchor means "צ.יפס"
        # no longer matches inside it — צ is preceded by ו — which is the same
        # rule that stops נוטלה matching טלה. Compound brand names have to be
        # spelled out rather than relied on as substrings.
        "חטיף", "במבה", "ביסלי", "תפוצ.יפס", "צ.יפס", "דוריטוס", "אפרופו", "צ.יטוס",
        "פרה קראנצ", "קראנצ",
        "שוקולד", "ממתק", "סוכרי", "מסטיק", "טופי", "וופל", "וופר",
        "עוגי", "ביסקוויט", "קרקר", "פריכיות", "בייגלה", "אוראו", "נוטלה",
        "עוגה", "עוגת", "קרואסון", "רוגלך", "מארז מתוק",
        "פופקורן", "בוטנים", "פיסטוק", "גרעינים", "קליק", "פסק זמן",
    )),
    ("drinks", "בר משקאות ואלכוהול", _rule(
        "מים מינרל", "סודה", "קולה", "ספרייט", "פאנטה", "שוופס",
        "מיץ", "נקטר", "משקה", "שתייה", "אנרגיה", "איזוטוני", "פריגת",
        "בירה", "יין", "וודקה", "ויסקי", "ערק", "טקילה", "רום", "ליקר", "אלכוהול",
        "קפה", "נס קפה", "אספרסו", "קפסולות", "תה ",
    )),
    ("butchery", "קצביה ודגים", _rule(
        # Short roots need BOTH anchors or they match inside ordinary words:
        # "בקרטון" (in a carton) contains בקר, "עגלה" contains עגל. Same failure
        # as נוטלה/טלה and דגני/דג — it is the recurring shape of this taxonomy.
        "בשר", r"בקר\b", r"עגל\b", r"טלה\b", r"כבש\b", "עוף", "הודו", "פרגית",
        "כרעי", "שוקיים", "חזה עוף", "אנטרקוט", "סינטה", "פילה", "אסאדו",
        "צלעות", "שווארמה", "קבב", "המבורגר", "נקניק",
        # "דג" needs BOTH anchors: the leading \b lets it match at a word start,
        # which is exactly where "דגני בוקר" begins — cereal was landing in the
        # butchery. Two letters is too short to be safe unanchored either side.
        r"דג\b", "דגים", "סלמון", "אמנון", "בורי", "לברק", "דניס", "מושט", "קצבי",
    )),
    ("dairy", "מקרר החלב", _rule(
        "חלב", "גבינ", "קוטג", "יוגורט", "לבן", "אשל", "שמנת", "חמאה", "מעדן",
        "ביצים", "ביצה", "מוצרלה", "צהובה", "בולגרית", "פטה", "לברנה",
        "רוקפור", "קממבר", "דנונה", "יופלה", "תנובה", "טרה",
    )),
    # LAST: the dry-goods bucket would otherwise swallow half the shop.
    ("pantry", "מזווה ובישול", _rule(
        "אורז", "פסטה", "ספגטי", "נודלס", "קוסקוס", "בורגול", "עדשים",
        "חומוס", "שעועית", "קמח", "סוכר", "מלח", "תבלין",
        "שמן", "זית", "חומץ", "רוטב", "קטשופ", "מיונז", "חרדל", "טחינה",
        "שימור", "רסק", "תירס", "אפונה",
        "קורנפלקס", "דגני בוקר", "גרנולה", "ריבה", "דבש", "ממרח",
        "אבקת אפייה", "שמרים", "וניל", "קקאו", "פירורי לחם",
        "לחם", "פיתה", "לחמני", "בגט", "חלה", "טוסט",
    )),
]


# Slug → Hebrew name, for the API response and the UI headers.
CATEGORY_NAMES: dict[str, str] = {slug: label for slug, label, _ in CATEGORIES}
CATEGORY_ORDER: list[str] = [slug for slug, _, _ in CATEGORIES]


def categorize(name: str | None, manufacturer: str | None = None,
               unit_of_measure: str | None = None) -> str | None:
    """First matching category slug, or None when nothing recognises the product.

    None is a real answer, not a failure. Roughly a third of the catalogue is
    supplier shorthand that no keyword list should pretend to understand, and a
    wrong bucket is worse than no bucket — it puts washing powder in the snack
    carousel, which is the kind of thing a shopper notices immediately.
    """
    haystack = " ".join(part for part in (name, manufacturer, unit_of_measure) if part)
    if not haystack.strip():
        return None
    for slug, _, pattern in CATEGORIES:
        if pattern.search(haystack):
            return slug
    return None


# Widely-stocked products first: `availability` is how many branches carry an item,
# it is already indexed for search ranking, and it is the best proxy we have for
# "a shopper would recognise this". Discovery is a shop window, not a catalogue.
_TOP_PRODUCTS = text(
    """
    SELECT id, name, barcode, manufacturer, unit_of_measure, is_weighted, availability
    FROM products
    -- `availability > 0`, not `IS NOT NULL`: the column is NOT NULL DEFAULT 0, so
    -- the old test filtered nothing at all. Ordering by availability DESC already
    -- keeps dead products out of the top-4000 pool today, but that is a side
    -- effect of the LIMIT rather than a rule — this makes it one.
    WHERE availability > 0 AND name IS NOT NULL AND name <> ''
    ORDER BY availability DESC
    LIMIT :pool
    """
)


# The shelves are the same for every visitor and change once a night, but sorting
# the pool costs about a second of CPU on the production instance, so doing it per
# visit put ten simultaneous visitors in a queue of over ten seconds.
MAX_PER_CATEGORY = 50        # the most either endpoint may ask for
_shelves_cache = TTLCache(maxsize=1, ttl=600)
_build_lock = threading.Lock()


def discovery(db: Session, *, per_category: int = 12) -> list[dict]:
    """The eight carousels, each with its most widely-stocked products."""
    shelves = _shelves_cache.get("all")
    if shelves is None:
        # One caller builds and the rest wait for it, rather than all building.
        with _build_lock:
            shelves = _shelves_cache.get("all")
            if shelves is None:
                shelves = _build_shelves(db)
                if shelves:      # an empty catalogue is mid-load; do not keep it
                    _shelves_cache.set("all", shelves)
    return [
        {**shelf, "products": [dict(p) for p in shelf["products"][:per_category]]}
        for shelf in shelves
    ]


def _build_shelves(db: Session, *, pool: int = 4000) -> list[dict]:
    """Sort the most widely-stocked products into shelves of MAX_PER_CATEGORY.

    One indexed query, then categorisation in Python. The alternative — eight
    REGEXP queries over 237k rows — makes MySQL scan the table once per category
    and cannot use the availability index, and this endpoint sits on the landing
    page where it is the first thing anyone waits for.

    `pool` bounds that work: the 4,000 most-stocked products comfortably fill
    the twelve slots per category the landing page shows, and enlarging it only adds rarer items nobody is
    being shown anyway.
    """
    rows = db.execute(_TOP_PRODUCTS, {"pool": pool}).mappings().all()

    buckets: dict[str, list[dict]] = {slug: [] for slug in CATEGORY_ORDER}
    for row in rows:
        slug = categorize(row["name"], row["manufacturer"], row["unit_of_measure"])
        if slug is None or len(buckets[slug]) >= MAX_PER_CATEGORY:
            continue
        buckets[slug].append(
            {
                "id": row["id"],
                "name": (row["name"] or "").strip(),
                "barcode": row["barcode"],
                "manufacturer": row["manufacturer"],
                "unit_of_measure": row["unit_of_measure"],
                "is_weighted": row["is_weighted"],
                "availability": row["availability"],
            }
        )

    # Empty categories are dropped rather than rendered as an empty shelf, which
    # would look like a loading bug on the landing page.
    return [
        {"slug": slug, "title": CATEGORY_NAMES[slug], "products": buckets[slug]}
        for slug in CATEGORY_ORDER
        if buckets[slug]
    ]
