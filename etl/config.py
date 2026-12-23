"""ETL configuration: data location, supported chains, batch sizes."""
from __future__ import annotations

import csv
import json
from pathlib import Path

# Project root (Zolt/) and the local unzipped Kaggle dataset.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = PROJECT_ROOT / "archive"

# chain slug -> Hebrew display name, loaded from etl/chains.json so the file is
# the single source of truth: the GitHub Actions matrix and the loaders read the
# same list, and adding a chain never means editing Python.
#
# The numeric chain_id is read from the feed files themselves; the ids below are
# kept only for sanity logging.
_CHAINS_FILE = Path(__file__).with_name("chains.json")


def _load_chains() -> dict[str, str]:
    try:
        data = json.loads(_CHAINS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # Never let a missing or malformed config file break an import — fall
        # back to the three chains the project started with.
        return {"shufersal": "שופרסל", "rami_levy": "רמי לוי", "osher_ad": "אושר עד"}
    return {
        c["slug"]: c.get("name", c["slug"])
        for c in data.get("chains", [])
        if c.get("slug") and c.get("enabled", True)
    }


CHAINS: dict[str, str] = _load_chains()


# chain_id -> the name to SHOW, overriding whatever `chainname` the feed sends.
#
# Keyed on the numeric chain_id, not on the name it is replacing. The name is the
# thing we already know to be unstable — it is free text a supplier types, and a
# key that has to match it exactly is the same trap that left "דלית אל כרמל"
# aliased while the data spelled it "דליית אל כרמל", so the alias never fired and
# nothing reported it. The chain_id is an assigned barcode prefix and does not
# drift.
def _load_display_names() -> dict[str, str]:
    try:
        data = json.loads(_CHAINS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {
        str(k).strip(): str(v).strip()
        for k, v in (data.get("display_names") or {}).items()
        if k and v
    }


CHAIN_DISPLAY_NAMES: dict[str, str] = _load_display_names()
CHAIN_IDS: dict[str, str] = {
    "shufersal": "7290027600007",
    "rami_levy": "7290058140886",
    "osher_ad": "7290103152017",
}

# Upsert batch size and streaming chunk size. Batch size is small (250) so each
# multi-row INSERT clears a high-latency WAN / cloud proxy quickly; for a very
# distant or flaky DB drop it further with `--batch-size 100`.
# Chunk size is kept modest so peak RAM stays low (stdlib csv streaming).
BATCH_SIZE = 250
CHUNK_SIZE = 5_000

# Promotion headers and links are narrow rows compared with products/prices.
# A full catalogue can produce close to one million promotion_items for ONE
# chain, so 250-row transactions spend most of their time on WAN round trips.
# Keep the conservative global batch for the other loaders, but let promotions
# fill a bounded 5,000-row executemany.  At Railway's 64 MiB
# max_allowed_packet this stays comfortably below the packet limit even for
# the wider promotion-header statement.
PROMOTION_WRITE_BATCH_SIZE = 5_000

# The feed is "grouped": only the first row of each store block carries the
# chain/store identity columns; the rest are blank. These columns are
# forward-filled (carried down) before normalization. Per-product columns
# (itemcode, itemname, itemprice, ...) are intentionally NOT in this set.
GROUP_FILL_COLS = (
    "found_folder",
    "file_name",
    "chainid",
    "chainname",
    "subchainid",
    "subchainname",
    "storeid",
    "bikoretno",
    "lastupdatedate",
    "lastupdatetime",
)


def store_file(data_dir: Path, slug: str) -> Path:
    return data_dir / f"store_file_{slug}.csv"


def price_file(data_dir: Path, slug: str, full: bool = False) -> Path:
    name = f"price_full_file_{slug}.csv" if full else f"price_file_{slug}.csv"
    return data_dir / name


def promo_file(data_dir: Path, slug: str, full: bool = False) -> Path:
    name = f"promo_full_file_{slug}.csv" if full else f"promo_file_{slug}.csv"
    return data_dir / name


def chain_id_for(slug: str, data_dir: Path) -> str | None:
    """Read the numeric chain id from the chain's own files.

    The DB keys chains by the feed's numeric id, not by our slug, so the files are
    the only authoritative bridge between the two. The store file comes first; on
    a day it is not published the price files carry the same id. Lives here rather than in one
    caller because both `scripts.dq_check` and `etl.canonical` need it to turn a
    matrix slug into something they can filter the database on.
    """
    csv.field_size_limit(10**9)
    for path in (
        store_file(data_dir, slug),
        price_file(data_dir, slug, full=True),
        price_file(data_dir, slug),
    ):
        if not path.exists():
            continue
        with open(path, newline="", encoding="utf-8-sig", errors="replace") as fh:
            for row in csv.DictReader(fh):
                cid = (row.get("chainid") or "").strip()
                # City Market's price file opens with a row whose id is all zeros.
                if cid.strip("0") and cid.lower() not in {"none", "null"}:
                    return cid
    return None
