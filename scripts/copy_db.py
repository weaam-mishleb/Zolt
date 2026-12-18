"""Copy every row from one Zolt database into another whose schema already exists.

Built for moving the demo dataset off a local MySQL into a hosted one (TiDB Cloud
Starter, the free host that does not expire). Not a mysqldump because:

  · a dump carries MySQL's CREATE TABLE text, and the target may not accept all
    of it verbatim (FULLTEXT, generated-column expressions). The schema is the
    target's business — apply it with `python -m scripts.init_db` first, which
    is the same path production uses;
  · one dump replay is one huge stream; TiDB caps a transaction's size and its
    duration (30 minutes on Starter). Here every batch commits on its own, so a
    dropped connection costs one batch, and re-running resumes: rows already
    there are skipped (INSERT IGNORE on the primary/unique keys).

Generated columns (products.name_norm) are left for the target to compute.
Tables go parents-first, so foreign keys hold without being switched off.

Usage:
    export DATABASE_URL='mysql://…target…'          # same variable the app reads
    python -m scripts.copy_db --source 'mysql://zolt:…@127.0.0.1:3307/zolt'
    python -m scripts.copy_db --source … --dry-run   # counts only, writes nothing
"""
from __future__ import annotations

import argparse
import sys
import time

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine

# Runtime state, not data: the ETL job log would show the target an ETL it never ran.
SKIP_TABLES = {"etl_jobs"}


def _tables_parents_first(conn: Connection) -> list[str]:
    tables = [
        r[0]
        for r in conn.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE' "
                "ORDER BY table_name"
            )
        )
    ]
    parents: dict[str, set[str]] = {t: set() for t in tables}
    for child, parent in conn.execute(
        text(
            "SELECT table_name, referenced_table_name FROM information_schema.key_column_usage "
            "WHERE table_schema = DATABASE() AND referenced_table_name IS NOT NULL"
        )
    ):
        if child in parents and parent != child:
            parents[child].add(parent)

    ordered: list[str] = []
    while parents:
        ready = sorted(t for t, ps in parents.items() if not ps - set(ordered))
        if not ready:  # a cycle — not in this schema, but never loop forever
            ready = sorted(parents)
        for t in ready:
            ordered.append(t)
            del parents[t]
    return [t for t in ordered if t not in SKIP_TABLES]


def _copyable_columns(conn: Connection, table: str) -> list[str]:
    """Every column except generated ones (the target computes those itself)."""
    return [
        r[0]
        for r in conn.execute(
            text(
                "SELECT column_name, extra FROM information_schema.columns "
                "WHERE table_schema = DATABASE() AND table_name = :t "
                "ORDER BY ordinal_position"
            ),
            {"t": table},
        )
        if "STORED GENERATED" not in (r[1] or "").upper()
        and "VIRTUAL GENERATED" not in (r[1] or "").upper()
    ]


def _count(conn: Connection, table: str) -> int:
    return conn.execute(text(f"SELECT COUNT(*) FROM `{table}`")).scalar_one()


def copy_table(src: Engine, dst: Engine, table: str, batch: int) -> tuple[int, int]:
    with src.connect() as s, dst.connect() as d:
        src_cols = _copyable_columns(s, table)
        dst_cols = set(_copyable_columns(d, table))
        cols = [c for c in src_cols if c in dst_cols]
        if not cols:
            print(f"  ! {table}: no shared columns — is the target schema applied?")
            return 0, 0
        col_list = ", ".join(f"`{c}`" for c in cols)
        insert = text(
            f"INSERT IGNORE INTO `{table}` ({col_list}) VALUES "
            f"({', '.join(f':{c}' for c in cols)})"
        )
        total = _count(s, table)
        copied = 0
        t0 = time.monotonic()
        # Streamed: the source is read once, front to back, without holding the
        # whole table in memory (prices is millions of rows).
        result = s.execution_options(stream_results=True, max_row_buffer=batch).execute(
            text(f"SELECT {col_list} FROM `{table}`")
        )
        for chunk in result.mappings().partitions(batch):
            d.execute(insert, [dict(r) for r in chunk])
            d.commit()
            copied += len(chunk)
            if total > batch:
                rate = copied / max(time.monotonic() - t0, 1e-6)
                print(f"    {table}: {copied:,}/{total:,}  ({rate:,.0f} rows/s)", end="\r", flush=True)
        if total > batch:
            print()
        return total, _count(d, table)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--source", required=True, help="source DB URL (mysql://…)")
    p.add_argument("--batch-size", type=int, default=2000)
    p.add_argument("--tables", nargs="*", help="only these tables (default: all)")
    p.add_argument("--dry-run", action="store_true", help="print row counts and exit")
    args = p.parse_args()

    # The target goes through the app's own engine, so it gets exactly the TLS
    # and timeout handling the API will use against the same host.
    from backend.app.db import engine as dst

    src = create_engine(args.source.replace("mysql://", "mysql+pymysql://", 1)
                        if args.source.startswith("mysql://") else args.source)
    if src.url.render_as_string() == dst.url.render_as_string():
        sys.exit("source and target are the same database — refusing.")

    with src.connect() as s:
        tables = _tables_parents_first(s)
    if args.tables:
        tables = [t for t in tables if t in set(args.tables)]

    print(f"source: {src.url.host}:{src.url.port}/{src.url.database}")
    print(f"target: {dst.url.host}:{dst.url.port}/{dst.url.database}")
    print(f"tables (parents first): {', '.join(tables)}")
    if args.dry_run:
        with src.connect() as s:
            for t in tables:
                print(f"  {t:<20} {_count(s, t):>12,}")
        return

    t0 = time.monotonic()
    short = []
    for t in tables:
        want, have = copy_table(src, dst, t, args.batch_size)
        flag = "✓" if have >= want else "✗"
        if have < want:
            short.append(t)
        print(f"  {flag} {t:<20} source={want:>10,}  target={have:>10,}")
    print(f"elapsed: {time.monotonic() - t0:,.0f}s")
    if short:
        sys.exit(f"incomplete: {', '.join(short)} — re-run to resume (existing rows are skipped)")
    print("✅ copy complete")


if __name__ == "__main__":
    main()
