"""The live-branch rule is applied wherever branches reach a shopper."""
import inspect

from backend.app.services import comparison, search, store_filters


def test_be_pharm_is_excluded():
    assert ("7290027600007", "5") in store_filters.EXCLUDED_SUB_CHAINS
    assert "NOT (s.chain_id = '7290027600007' AND s.sub_chain_id = '5')" in store_filters.LIVE_STORES_WHERE


def test_a_chain_never_stamped_keeps_all_its_branches():
    # Data loaded before last_seen_at existed must not vanish.
    assert "chain_load.latest IS NULL" in store_filters.LIVE_STORES_WHERE


def test_comparison_and_city_list_use_the_rule():
    for fn in (comparison.compare_basket if hasattr(comparison, "compare_basket") else comparison,
               search.list_cities):
        src = inspect.getsource(fn)
        assert "LIVE_STORES_JOIN" in src and "LIVE_STORES_WHERE" in src


def test_wolt_test_venue_is_excluded():
    assert ("7290058249350", "0", "38") in store_filters.EXCLUDED_STORES
    assert "s.store_code = '38'" in store_filters.LIVE_STORES_WHERE
