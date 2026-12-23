"""Bucket the feed's messy product names into eight shoppable macro-categories.

The supermarket feed has no usable category field — what it has is a free-text
name a supplier typed, so this is keyword matching over that name, and the whole
design lives in the ORDER of the rules.

HOW A NAME IS READ
------------------
1. The FIRST WORDS usually say what a product is: "נודלס בטעם עוף" is noodles,
   "לחמניות המבורגר" is bread, "קינדר בואנו לבן" is a snack. `LEADS` looks only
   there, after a packaging word ("מארז", "שישיית") is skipped.
2. FLAVOR AND SCENT are cut out before anything else is looked at: "בטעם עוף",
   "בניחוח וניל", "עם דבש" describe a product and never decide its shelf.
3. What is left goes through `CATEGORIES`, where the FIRST MATCH WINS:

    "חלב שקדים"          contains חלב   → would land in the dairy fridge
    "נקניקיות טבעוניות"   contains נקניק → would land in the butchery

So HEALTH is evaluated before both, right after non-food. A plant-based or
gluten-free product is defined by that fact more than by what it imitates: a
shopper looking for oat milk is in the vegan aisle, not at the dairy fridge.
FROZEN comes next for the same reason, and PANTRY is last: it would otherwise
swallow rice, pasta and tins that belong elsewhere.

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


# Said of the package, not of the product: skipped to find the first real word.
_PACKAGING = re.compile(
    r"^(?:[\W_]|\d|(?:מארז|מאגדת|מיני|פחית|פחיות|בקבוק|בקבוקי|זוג|שלישיית|רביעיית|רביעית|חמישיית"
    r"|שישיית|ששיית|שישיה|שישייה|שמיניית|שמינייה|צנצנת|שקית|קופסת|חבילת|מולטיפק|מגה|חדש"
    # Makers of many kinds of food, whose name says nothing about this one.
    r"|אסם|עלית|תלמה|תנובה|טרה|שטראוס|יטבתה|נסטלה|מאסטר שף|עוף טוב|מאמא עוף|מעדנות|אנג.ל|ברמן|סוגת)\b)+"
)

# Flavor, scent, filling and side ingredients, with a second one joined by "ו".
_FLAVOR = re.compile(
    r"\b(?:ב?טעם(?: של)?|ב?טעמי|ב?ניחוח|ב?ריח|במילוי|ממולא\w*(?: ב\w+)?|מצופ\w*|בציפוי|ברוטב|בתוספת|עם)"
    r"\s+(?:(?:קרם|ריבת|חמאת|אגוזי|פירות|עוגת|מרק)\s+)?[^\s|,-]+(?:\s+ו[^\s|,-]+)*"
)


def _lead(*terms: str) -> re.Pattern:
    """Terms that decide only as the first words. "$" closes the word, and an
    apostrophe stands for a geresh of any shape, or a missing one."""
    return re.compile("|".join(
        (t[:-1] + r"\b" if t.endswith("$") else t).replace("'", "['׳`’´]?") for t in terms
    ))


# What the name opens with. Checked before anything else, FIRST MATCH WINS.
LEADS: list[tuple[str | None, re.Pattern]] = [
    # Tobacco gets no shelf: advertising it is restricted by law in Israel.
    (None, _lead(
        "סיגר", "טבק", "מרלבורו", "ווינסטון", "וינסטון", "פרלמנט", "כאמל", "קאמל", "נקסט$", "אל אם$",
        r"ל\.מ\b", "פאל מל", "אייקוס", "טרי$",
    )),
    # Names that open like another shelf's word.
    ("snacks", _lead("קרם קרקר", "פיטנס קרקר", "פינוקיות", "ממרח נוטלה", "נוטלה", "קוביות מסטיק", "קוביות ספירמינט", "ספירמינט", "מלוח$", "גרעיני חמני", "גרעיני אבטיח", "גרעיני דלעת", "פתי בר", "חמצוצ")),
    ("drinks", _lead("אקס אל", r"XL\b", "אקס-אל")),
    ("pantry", _lead("השחר העולה", "אבקת אריסה", "קרם קוקוס", "קרם קוקונט", "ספריי שמן", "תרסיס שמן", "מגבת אצות", "לחם", "לחמני")),
    ("dairy", _lead("משקה יוגורט", "אקטימל משקה", "שקיות שוקו", "קרם גבינ", "קרם פרש", "קרם ברולה")),
    ("pharm", _lead(
        "סנו$", "בדין", "ניקול", "קולגייט", "מרידול", "אורביטול", "סנסודיין", "פלמוליב", "פנטן", "דאב$",
        "כיף$", "פינוק$", "הוואי", "וניש", "פיניש", "פיירי", "ריצפז", "קוטקס", "אולוויז", "אולווייז", "לילי$",
        "קלינקס", "אריאל", "פרסיל", "ספיד סטיק", "אקס$", "ג'ילט", "ניוואה", "ד.ר פישר", "מקסימה", "טאצ", "פומפדור שמפו",
        "KH", "TNX", "XPO", "טאנקס", "סוד$", "קרליין", "קרם", "תחליב", "ג'ל$", "ספריי$", "תרסיס", "מסיר", "מטליות", "מטלית", "מגבות", "מגבת", "טישו", "מפיות", "ממחטות", "מחית תינוק",
        "משחת", "מי פה", "שטיפת פה", "מגן", "תחתונ", "כפפות", "שקיות$", "שקיות אשפה", "שקיות אוכל", "שקיות סנדוויץ", "נייר$", "נרות", "אבקת כביסה", "נוזל", "קפסולות כביסה", "קפסולות למדיח", "טבליות",
        "סימילאק", "סימילק", "מטרנה", "נוטרילון", "מחית", "גרבר", "רקסונה", "קמיל בלו", "לייף$", "מברש", "סכיני", "טמפקס",
        "מגבונ", "שמפו", "מרכך", "סבון", "אקונומיקה", "חיתול", "טיטול", "דאודורנט", "דאורדורנט", "ולווטה", "קולון$", "סנט מוריץ", "פולמוליב", "טמפונים", "טמפון", "ליידי$", r"O\.B", "K-300", "קוטל", "אבקת אריאל", "אדג'$", "תח' ", "אקוה פרש", "בלונס", "ה&ש", "האד אנד", "תחבוש", "אל סבון",
    )),
    ("health", _lead("טופו", "אלפרו", "אלטרנטיב", "קינואה", "זרעי צ'יה", "צ'יה$", "משקה סויה", "משקה שיבולת", "משקה שקדים", "סייטן", "טבעול")),
    ("frozen", _lead(
        "גלידה", "גלידת", "קרמיסימו", "טילון", "מגנום", "פיינט", "בן אנד ג", "בן &", "ארטיק", "שלגון", "קרטיב",
        "קורנטו", "סולרו", "תפוגן", "טבעות בצל", "קריספי צ'יפס", "שקית קרח", "קרח$", "קסטה", "פיצה", "ג'חנון", "מלאווח", "מלוואח", "בורקס", "שניצל", "צ'יפס תפוגן", "רביולי", "טורטליני", "ניוקי",
    )),
    ("snacks", _lead(
        "קינדר", "פררו", "מילקה", "לינדט", "לינדור", "לואקר", "בפלות", "ופל", "מנטוס", "אורביט", "טיק טק", "הריבו", "מאסט$", "אוראו",
        "קרמבו", "עד חצות", "רבע לשבע", "ערגליות", "מיקס מעורב", "קרמוגית", "פופקו", "פריכונים", "מרסי$", "רפאלו", "מלטיזרס", "ביצת הפתעה", "ביצת קינדר", "הפי היפו", "שוקלד", "סנובון", "דגדג", "טים טאם", "אפיפי", "נאצ'וס", "גריסיני", "קורני$", "טורטית", "מקלות גומי", "פסק זמן", "בזוקה", "גומי$", "סימפוניה", "חיוכים", "נישנוש", "נשנוש", "פרינגלס", "דובונים", "ביסלי", "במבה", "צ'יטוס", "ציטוס", "דוריטוס", "אפרופו",
        "תפוצ'יפס", "טעמי בייגלה", "עוגי", "עוגה", "עוגת", "עוגות", "חטיף", "חטיפי", "טבלת", "אנרג'י", "אצבעות שוקולד",
        "קראנצוס", "סקיטלס", "טופיפי", "רושן", "שוקולד", "קליק", "כיפלי", "סניידרס", "פתית שיפון", "פתית$", "בונבוני", "מרשמלו", "סוכרי", "מסטיק",
        "קרקר", "פריכיות", "וופל", "טוויקס", "סניקרס", "קיט קט", "קיטקט", "ציפס$", "לחמית",
    )),
    ("dairy", _lead(
        "יוגורט", "אקטיביה", "בננה פקק", "מלבי", "החלב", "ריץ' קצפת", "קצפת", "מנצ'גו", "גיל$", "נטורינה", "בלובנד", "מזולה", "מוקה$", "גאודה", "מעדן", "מילקי", "דנונה", "יופלה", "אקטימל", "מולר", "גמדים", "דניאלה", "דני$", "גו$", r"GO\b", "שוקו$",
        "גבינ", "קוטג", "בולגרית", "צפתית", "מוצרלה", "לאבנה", "לבנה$", "לבן$", "אשל$", "שמנת", "חמאה$", "חמאה מ", "חלב$", "ביצים", "ביצי$",
        "גד$", "פטה$", "חלומי", "יורו", "ממרח חמאה", "מרגרינה", "יוגו", "פרוסות צ.?דר", "פילגד", "קשקבל", "פרמזן", "קשיו גבינה", "נפוליאון$",
    )),
    ("pantry", _lead(
        "נודל", "שוקולית", "שקדי מרק", "עלי גפן", "פלפל שיפקה", "כרוב כבוש", "כוסמת", "גריסי", "קניידל", "לבבות דקל", "פטריות שמפינון", "מיוקטשופ", "קוקומן", "ברנפלקס", "תערובת", "טבסקו", "קוואקר", "אריסה", "ממתיק", "סיני מיניס", "סחלב", "חציל", "גוואקמולי", "כריות$", "פנקייק", "באן$", "נודלס", "מנה חמה", "מנת$", "מרק", "נמס בכוס", "קנור", "אבקת מרק", "אבקת אפי", "אבקת סוכר", "אבקת פודינג", "אבקת קקאו", "רוטב", "רטב", "פסטה", "ברילה", "אטריות", "פתיתי", "ספגטי",
        "דגני", "קורנפלקס", "פיטנס$", "גרנולה", "שוגי", "כריות נוגט", "לחמי", "לחם", "חלה$", "חלות$", "פית", "טורטי", "בגט", "באגט", "בצק", "פודינג", "אינסטנט פודינג",
        "טונה", "נתחי (?:פילה )?טונה", "סטארקיסט", "סרדינ", "חומוס", "טחינה", "סלט", "ממרח", "קונפיטור", "ריבת$", "ריבה$", "דבש$", "חמאת", "סילאן", "אורז", "קוסקוס", "קמח", "סוכר$",
        "סוכרזית", "מלח$", "שמן", "חומץ", "קטשופ", "מיונז", "חרדל", "היינץ", "הלמנס", "יכין", "זיתים", "חרוזית", r"מלפפו[ןנ]\w* (?:חמוצ|במלח|בחומץ|כבוש)", "שמרית שמרים", "שעועית", "עדשים", "אפונה", "גרגרי", "תירס", "עלי טורטיה", "וניל$", "פירורי", "קרוטונים", "רסק", "תרכיז רימונים", "סוויטאנגו", "עגבניות (?:מרוסק|קצוצ|קוביות|חתוכ|שלמות|מיובש)",
    )),
    ("drinks", _lead(
        "אייס$", "אייסקפה", "טורקי", "קורונה", "טובורג", "הייניקן", "סטלה", "קרלסברג", "גולדסטאר", "מכבי", "ויינשטפן", "תרכיז", "ויטמינצ'יק", "ארל גריי", "Fruit Water", "הגן הקסום", "אושן ספריי", "חליטת", "קברנה", "מרלו$", "ברקן", "תפוזים סחוט", "רזרב", "קפה", "נס$", "נס קפה", "נסקפה", "נמס$", "טסטר", "קפסולות", "תה$", "ויסוצקי", "מים$", "מי עדן", "נביעות", "מי נביעות", "סודה", "שוופס", "ספרינג", "פריגת", "תפוזינה", "פיוז", "פפסי",
        "קולה$", "קוקה קולה", "ספרייט", "פאנטה", "סאפה", "קריסטל", "פרימור", "סירופ", "מיץ", "נקטר", "משקה", "בירה", "יין$", "וודקה", "וויסקי", "ויסקי", "בקרדי", "ערק", "ליקר", "ג'ין", "טקילה",
        "נורדיק", "גטורייד", "פאוץ", "עלית טורקי", "סטארבקס", "מרטיני", "קאווה", "סן בנדטו", "סאן בנדטו",
    )),
    ("butchery", _lead(
        "נקניק", "פסטרמה", "סלמי", "קבנוס", "סלמון", "עוף$", "הודו$", "בשר", "כרעי", "חזה", "פרגיות", "שוקי", "כבד", "המבורגר", "קבב", "פילה", "דג$", "דגי", "סנטה",
        "זוגלובק", "טירת צבי", "יחיעם", "מאמא עוף נקניק", "פרוסות נקניק", "נורד", "קציצות", "אנטריקוט", "אנטרקוט", "צוואר", "טחון",
    )),
]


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
        "צמחוני", "ללא לקטוז", "נטול לקטוז", "דל נתרן",
        "משקה סויה", "משקה שקדים", "משקה שיבולת", "משקה אורז", "משקה קוקוס",
        # An ingredient is not a claim: a yogurt with chia is a yogurt. "קינואה"
        # and "צ'יה" count in LEADS, when they are the product.
        "טופו", "סייטן", "סופרפוד", "חלבון צמחי",
    )),
    # 2. The freezer is a section of the shop, so it beats what the item is made of.
    ("frozen", "קפואים וארוחות מהירות", _rule(
        "קפוא", "גלידה", "גלידת", "מגנום", "ארטיק", "שלגון", "קרטיב",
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
        "קפה", "נס קפה", "אספרסו", "קפסולות", r"תה\b",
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
        # Not the colours "לבן" and "צהובה": bleach and napkins come in white.
        "חלב", "גבינ", "קוטג", "יוגורט", "שמנת", "חמאה", "מעדן",
        "ביצים", "ביצה", "מוצרלה", "בולגרית", "פטה",
        "רוקפור", "קממבר", "דנונה", "יופלה", "תנובה", "טרה", "גאודה", "אמנטל",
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


# Rows a chain never cleaned up: 'שמפו פינוק לא לקלוט', 'לא פעיל'.
_DISCARDED = re.compile(r"לא לקלוט|לא פעיל|לא בשימוש|למחיקה")
_INVISIBLE = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def is_discarded(name: str | None) -> bool:
    """The chain itself marked this row as not a product."""
    return bool(_DISCARDED.search(name or ""))


def categorize(name: str | None, manufacturer: str | None = None,
               unit_of_measure: str | None = None) -> str | None:
    """The category slug, or None when nothing recognises the product.

    None is a real answer, not a failure. Roughly a third of the catalogue is
    supplier shorthand that no keyword list should pretend to understand, and a
    wrong bucket is worse than no bucket: it puts washing powder in the snack
    carousel, which is the kind of thing a shopper notices immediately.

    The manufacturer is asked only when the name says nothing: 'תנובה חלב' also
    makes frozen vegetables.
    """
    bare = _INVISIBLE.sub("", name or "").strip()
    if is_discarded(bare):
        return None
    start = _PACKAGING.sub("", bare)
    lead = next(((slug,) for slug, pattern in LEADS if pattern.match(start)), None)
    if lead and lead[0] in (None, "pharm"):
        return lead[0]
    # What it is made without outranks what it is, for food.
    if _HEALTH.search(bare):
        return "health"
    if lead:
        return lead[0]
    for part in (_FLAVOR.sub(" ", bare), " ".join(p for p in (manufacturer, unit_of_measure) if p)):
        for slug, _, pattern in CATEGORIES:
            if pattern.search(part):
                return slug
    return None


_HEALTH = next(pattern for slug, _, pattern in CATEGORIES if slug == "health")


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
                "name": _INVISIBLE.sub("", row["name"] or "").strip(),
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
