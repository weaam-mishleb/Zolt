"""Unit tests for money rounding and the search boolean-expression builder."""
from __future__ import annotations

from decimal import Decimal

import pytest

from backend.app.services.comparison import _money
from backend.app.services.search import _boolean_expr


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, None),
        (Decimal("18"), 18.0),
        (Decimal("7.5"), 7.5),
        (Decimal("0"), 0.0),
        (Decimal("18.004"), 18.0),          # rounds down
        (Decimal("18.005"), 18.01),         # HALF_UP rounds up exactly at .005
        (Decimal("18.995"), 19.0),
        (Decimal("2.675"), 2.68),           # Decimal avoids the float 2.675 trap
        (Decimal("3.14159"), 3.14),
        (Decimal("100"), 100.0),
    ],
)
def test_money_rounds_half_up_to_two_places(value, expected):
    assert _money(value) == expected


@pytest.mark.parametrize(
    "query, expected",
    [
        ("חלב תנו", "+חלב* +תנו*"),          # each token required + prefix
        ("חלב", "+חלב*"),
        ("", ""),
        ("   ", ""),                          # whitespace only
        ("קוקה קולה", "+קוקה* +קולה*"),
        ("חלב  תנובה", "+חלב* +תנובה*"),     # collapse extra spaces
        ("חלב+", "+חלב*"),                    # boolean operator stripped
        ('"חלב"', "+חלב*"),                   # quotes stripped
        ("(במבה)", "+במבה*"),                 # parentheses stripped
    ],
)
def test_boolean_expr(query, expected):
    assert _boolean_expr(query) == expected


# ── unstocked products must not be offered ──────────────────────────────────
def test_search_sql_requires_the_product_to_be_stocked_somewhere():
    """12,690 products carry ZERO price rows (availability 0) and still matched
    autocomplete. Adding one to a basket produced an item missing from every
    branch — unbuyable, and impossible to tell apart from a genuine stock gap.

    The rows stay in the table; they just stop being offered. Asserted against the
    SQL text because all three search paths — barcode prefix, FULLTEXT, and the
    LIKE fallback — have to carry the filter, and it is the one that gets forgotten
    when a fourth is added.
    """
    import inspect

    from backend.app.services import search

    source = inspect.getsource(search)
    # once per query: barcode prefix, FULLTEXT boolean mode, LIKE fallback
    assert source.count("availability > 0") >= 3


def test_discovery_pool_requires_the_product_to_be_stocked():
    """`availability IS NOT NULL` filtered NOTHING — the column is NOT NULL
    DEFAULT 0. Ordering by availability DESC kept dead products out of the
    top-4000 pool anyway, but by side effect of the LIMIT rather than by rule."""
    import inspect

    from backend.app.services import categories

    source = inspect.getsource(categories)
    assert "availability > 0" in source
    assert "availability IS NOT NULL" not in source
