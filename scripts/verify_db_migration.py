#!/usr/bin/env python3
"""
Repeatable read-only PostgreSQL/PostGIS migration verification script.

Compares a source database baseline JSON (or live source URL) against a
destination database URL across:
  - public table names
  - row counts for every public table
  - Alembic revision
  - installed PostgreSQL extensions
  - database size
  - spatial GiST indexes
  - foreign-key constraint count

Usage:
  python scripts/verify_db_migration.py --baseline baseline.json --target-url "postgresql+psycopg://..."
  python scripts/verify_db_migration.py --write-baseline baseline.json --source-url "postgresql+psycopg://..."

Never prints database URLs or credentials.
Exits with code 0 on exact match, 1 on any mismatch.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from sqlalchemy import create_engine, text


def collect_snapshot(db_url: str) -> dict[str, Any]:
    engine = create_engine(db_url, pool_pre_ping=True, connect_args={"connect_timeout": 10})
    try:
        with engine.connect() as conn:
            tables = [
                r[0]
                for r in conn.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")
                ).all()
            ]
            row_counts = {
                t: int(conn.execute(text(f'SELECT COUNT(*) FROM public."{t}"')).scalar_one())
                for t in tables
            }
            extensions = [
                {"name": r[0], "version": r[1]}
                for r in conn.execute(
                    text("SELECT extname, extversion FROM pg_extension ORDER BY extname")
                ).all()
            ]
            spatial_indexes = sorted(
                f"{r[0]}.{r[1]}"
                for r in conn.execute(
                    text(
                        "SELECT tablename, indexname FROM pg_indexes "
                        "WHERE schemaname='public' AND indexdef ILIKE '%USING gist%' "
                        "ORDER BY tablename, indexname"
                    )
                ).all()
            )
            alembic_rev = (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
            )
            fk_count = int(
                conn.execute(
                    text(
                        "SELECT COUNT(*) FROM information_schema.table_constraints "
                        "WHERE constraint_schema='public' AND constraint_type='FOREIGN KEY'"
                    )
                ).scalar_one()
            )
            db_size = conn.execute(
                text("SELECT pg_size_pretty(pg_database_size(current_database()))")
            ).scalar_one()
            db_size_bytes = int(
                conn.execute(
                    text("SELECT pg_database_size(current_database())")
                ).scalar_one()
            )
            return {
                "table_count": len(tables),
                "tables": tables,
                "row_counts": row_counts,
                "alembic_version": alembic_rev,
                "extensions": extensions,
                "spatial_index_count": len(spatial_indexes),
                "spatial_indexes": spatial_indexes,
                "fk_count": fk_count,
                "db_size": db_size,
                "db_size_bytes": db_size_bytes,
            }
    finally:
        engine.dispose()


def compare_snapshots(src: dict[str, Any], dst: dict[str, Any]) -> list[str]:
    mismatches: list[str] = []

    if src["tables"] != dst["tables"]:
        missing = sorted(set(src["tables"]) - set(dst["tables"]))
        extra = sorted(set(dst["tables"]) - set(src["tables"]))
        mismatches.append(f"Table list mismatch (missing={missing}, extra={extra})")

    for table, expected in src["row_counts"].items():
        actual = dst["row_counts"].get(table)
        if actual != expected:
            mismatches.append(f"Row count mismatch for '{table}': source={expected}, target={actual}")

    if src["alembic_version"] != dst["alembic_version"]:
        mismatches.append(
            f"Alembic version mismatch: source={src['alembic_version']}, target={dst['alembic_version']}"
        )

    src_exts = {e["name"] for e in src["extensions"]}
    dst_exts = {e["name"] for e in dst["extensions"]}
    if src_exts - dst_exts:
        mismatches.append(f"Missing extensions on target: {sorted(src_exts - dst_exts)}")

    if src["spatial_indexes"] != dst["spatial_indexes"]:
        missing_idx = sorted(set(src["spatial_indexes"]) - set(dst["spatial_indexes"]))
        extra_idx = sorted(set(dst["spatial_indexes"]) - set(src["spatial_indexes"]))
        mismatches.append(f"Spatial GiST index mismatch (missing={missing_idx}, extra={extra_idx})")

    if src["fk_count"] != dst["fk_count"]:
        mismatches.append(f"Foreign key count mismatch: source={src['fk_count']}, target={dst['fk_count']}")

    return mismatches


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify TrainTrack PostgreSQL/PostGIS migration integrity.")
    parser.add_argument("--source-url", help="Source SQLAlchemy DB URL")
    parser.add_argument("--target-url", help="Target SQLAlchemy DB URL")
    parser.add_argument("--baseline", help="Read baseline JSON instead of --source-url")
    parser.add_argument("--write-baseline", help="Write source snapshot JSON and exit")
    args = parser.parse_args()

    if args.write_baseline:
        if not args.source_url:
            print("ERROR: --source-url required with --write-baseline", file=sys.stderr)
            return 2
        snap = collect_snapshot(args.source_url)
        with open(args.write_baseline, "w", encoding="utf-8") as fh:
            json.dump(snap, fh, indent=2)
        print(f"Baseline written: tables={snap['table_count']}, spatial_indexes={snap['spatial_index_count']}, alembic={snap['alembic_version']}")
        return 0

    if not args.target_url or (not args.source_url and not args.baseline):
        print("ERROR: Provide --target-url and either --source-url or --baseline", file=sys.stderr)
        return 2

    if args.baseline:
        with open(args.baseline, "r", encoding="utf-8") as fh:
            src = json.load(fh)
    else:
        src = collect_snapshot(args.source_url)

    dst = collect_snapshot(args.target_url)
    mismatches = compare_snapshots(src, dst)

    summary = {
        "status": "PASS" if not mismatches else "FAIL",
        "source_size": src["db_size"],
        "target_size": dst["db_size"],
        "tables_checked": len(src["tables"]),
        "spatial_indexes_source": src["spatial_index_count"],
        "spatial_indexes_target": dst["spatial_index_count"],
        "fk_count_source": src["fk_count"],
        "fk_count_target": dst["fk_count"],
        "alembic_source": src["alembic_version"],
        "alembic_target": dst["alembic_version"],
        "mismatches": mismatches,
    }
    print(json.dumps(summary, indent=2))
    return 0 if not mismatches else 1


if __name__ == "__main__":
    raise SystemExit(main())
