"""Run a FULLTEXT query — or learn that this database cannot, and say so once.

Search and the basket comparison both try `MATCH ... AGAINST` first and fall
back to LIKE. That fallback used to trigger only when FULLTEXT returned no
rows. On a database that does not implement FULLTEXT at all the query does not
return nothing — it RAISES, and every search and every comparison became a 500.

That is not hypothetical for this app. The free host it can live on is TiDB
Cloud Starter (Aiven retired its free MySQL in December 2026, Railway's credit
does not cover an always-on MySQL), and TiDB offers FULLTEXT only as a preview,
only in some regions. So the first failure is classified:

  · a connection-class error (dropped link, timeout, deadlock) is transient and
    is re-raised — it says nothing about what the database supports;
  · anything else coming back from a fixed, read-only FULLTEXT statement means
    "this engine cannot run this", so FULLTEXT is switched off for the life of
    the process and callers take their LIKE path, which returns the same rows
    by substring. Ranking is slightly worse; nothing breaks.

On real MySQL the first FULLTEXT query succeeds and this module is a no-op.
"""
from __future__ import annotations

import logging

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

# None until the first FULLTEXT query has run, then True or False for good.
_available: bool | None = None

# MySQL/TiDB codes that describe the CONNECTION, not the statement. These must
# propagate: treating a dropped link as "no FULLTEXT here" would quietly
# downgrade search for the rest of the process over one network hiccup.
_TRANSIENT = {
    1040,  # too many connections
    1053,  # server shutdown in progress
    1205,  # lock wait timeout
    1213,  # deadlock
    2002, 2003,  # can't connect
    2006,  # server has gone away
    2013,  # lost connection during query
}


def _error_code(err: DBAPIError) -> int | None:
    args = getattr(err.orig, "args", None) or ()
    return args[0] if args and isinstance(args[0], int) else None


def fetch(db: Session, stmt, params: dict):
    """Execute a FULLTEXT statement and return its rows, or None if unsupported.

    None means "take your LIKE path". An empty list still means FULLTEXT ran
    and matched nothing, which callers already handle.
    """
    global _available
    if _available is False:
        return None
    try:
        rows = db.execute(stmt, params).mappings().all()
    except DBAPIError as err:
        if _error_code(err) in _TRANSIENT:
            raise
        # The failed statement can leave the session needing a rollback before
        # it will run the LIKE query. These are reads, so nothing is lost.
        db.rollback()
        _available = False
        log.warning(
            "FULLTEXT unavailable on this database — using LIKE from now on (%s)",
            err.orig,
        )
        return None
    _available = True
    return rows


def reset() -> None:
    """Forget what was learned. For tests."""
    global _available
    _available = None
