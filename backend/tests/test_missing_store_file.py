"""A day without a store file must not cost a chain its prices.

Rami Levy and Osher Ad published prices but no store file for days, and the
nightly load skipped them whole, so the site kept showing old prices. Their
branches were in the database all along.
"""
from __future__ import annotations

import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest
import yaml

from etl import run as run_mod
from etl.config import chain_id_for

CID = "7290058140886"
PRICES = (
    "chainid,storeid,itemcode,itemname,itemprice\n"
    f"{CID},001,7290000000017,חלב,5.90\n"
    f"{CID},002,7290000000017,חלב,6.10\n"
)


class _Loader:
    """Stands in for a TiDB loader whose database already holds `saved`."""

    is_tidb = True

    def __init__(self, saved):
        self.saved, self.prices, self.seen = saved, [], set()

    def upsert_stores(self, rows): assert rows == []
    def load_store_map(self): return self.saved
    def changed_products(self, rows): return rows
    def changed_prices(self, rows): return rows
    def upsert_products(self, rows): pass
    def load_product_ids(self, barcodes): return {b: i for i, b in enumerate(barcodes, 1)}
    def upsert_prices(self, rows): self.prices += rows
    def refresh_availability(self, ids): pass
    def mark_stores_seen(self, ids): self.seen |= set(ids)
    def record_price_history(self, stores, products): return 0


def _load(tmp_path, saved):
    (tmp_path / "price_full_file_rami_levy.csv").write_text(PRICES, encoding="utf-8")
    loader = _Loader(saved)
    stores = run_mod.load_stores(tmp_path, ["rami_levy"], loader)
    run_mod.load_prices(tmp_path, ["rami_levy"], loader, stores, full=True, chunksize=100,
                        limit_rows=None, stats=Counter())
    return loader


def test_prices_load_against_the_saved_branches(tmp_path):
    loader = _load(tmp_path, {(CID, "1"): 11, (CID, "2"): 12})
    assert [(p["store_id"], float(p["price"])) for p in loader.prices] == [(11, 5.9), (12, 6.1)]
    assert loader.seen == {11, 12}


def test_matching_no_saved_branch_fails_loudly(tmp_path):
    """The data-quality gate would count the old prices and pass."""
    with pytest.raises(RuntimeError, match="no store file"):
        _load(tmp_path, {("another-chain", "1"): 11})


def test_chain_id_comes_from_the_price_file(tmp_path):
    (tmp_path / "price_full_file_x.csv").write_text(
        f"chainid,storeid\n0000000000000,1\n,2\n{CID},3\n", encoding="utf-8")
    assert chain_id_for("x", tmp_path) == CID


# ── the workflow's download step, run for real with a stand-in for Kaggle ───
def _download_step(tmp_path, published: dict[str, str]):
    steps = yaml.safe_load(Path(".github/workflows/etl-matrix.yml").read_text("utf-8"))["jobs"]["load"]["steps"]
    script = next(s["run"] for s in steps if s.get("name", "").startswith("Download"))
    script = script.replace("${{ github.sha }}", "abc")
    assert "${{" not in script
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "__init__.py").write_text("")
    (tmp_path / "scripts" / "kaggle_fetch.py").write_text(
        "import sys, pathlib\n"
        f"files = {published!r}\n"
        "name = sys.argv[sys.argv.index('--file') + 1]\n"
        "if name not in files: sys.exit(3)\n"
        "pathlib.Path('archive', name).write_text(files[name])\n", encoding="utf-8")
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "python").symlink_to(sys.executable)
    env = {"PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "CHAIN": "x", "FULL": "true",
           "LOAD_PROMOTIONS": "true", "KAGGLE_DATASET": "d",
           "GITHUB_ENV": str(tmp_path / "env"), "GITHUB_STEP_SUMMARY": str(tmp_path / "summary")}
    done = subprocess.run(["bash", "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True)
    skipped = (tmp_path / "env").exists() and "SKIP_CHAIN=true" in (tmp_path / "env").read_text()
    return done, skipped


@pytest.mark.parametrize(
    "published, code, skipped",
    [
        ({"store_file_x.csv": "s", "price_full_file_x.csv": "p"}, 0, False),
        ({"price_full_file_x.csv": "p"}, 0, False),              # the fix
        ({"store_file_x.csv": "s"}, 0, True),
        ({}, 0, True),
        ({"price_full_file_x.csv": ""}, 1, False),               # half a download
        ({"store_file_x.csv": "", "price_full_file_x.csv": "p"}, 1, False),
    ],
)
def test_only_a_missing_price_file_skips_the_chain(tmp_path, published, code, skipped):
    done, was_skipped = _download_step(tmp_path, published)
    assert (done.returncode, was_skipped) == (code, skipped), done.stdout + done.stderr
    if code == 0 and not skipped:
        assert ("no store file today" in done.stdout) == ("store_file_x.csv" not in published)
