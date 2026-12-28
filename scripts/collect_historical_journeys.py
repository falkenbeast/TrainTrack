import argparse
from pathlib import Path
import re
import sys


PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import SessionLocal, dispose_engine  # noqa: E402
from app.services.historical_collection_service import (  # noqa: E402
    collect_historical_date_range,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Collect historical NTES train journeys into TrainTrack PostgreSQL.",
    )
    parser.add_argument(
        "--train",
        required=True,
        help="4-6 digit Indian Railways train number (e.g. 12301).",
    )
    parser.add_argument(
        "--start",
        required=True,
        help="Start journey date in YYYY-MM-DD format.",
    )
    parser.add_argument(
        "--end",
        required=True,
        help="End journey date in YYYY-MM-DD format.",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=5.0,
        help="Delay in seconds between NTES requests (default: 5.0).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Inspect which dates would be scraped without querying NTES or writing to DB.",
    )
    parser.add_argument(
        "--refresh-incomplete",
        action="store_true",
        help="Re-scrape existing journeys that are not yet COMPLETED or CANCELLED.",
    )
    return parser


def _print_progress(item: dict, counts: dict) -> None:
    print(
        f"[{item['train_number']}] {item['journey_date']} -> {item['status']} "
        f"(collected={counts['collected']}, already_collected={counts['already_collected']}, "
        f"unavailable={counts['no_data_available'] + counts['source_unavailable']}, "
        f"failed={counts['failed']})"
    )


def main() -> int:
    args = _build_parser().parse_args()
    train_number = args.train.strip()
    if not re.fullmatch(r"\d{4,6}", train_number):
        print("Error: --train must be a valid 4-6 digit train number.", file=sys.stderr)
        return 2

    db = SessionLocal()
    try:
        summary = collect_historical_date_range(
            db,
            train_number=train_number,
            start_date=args.start,
            end_date=args.end,
            delay_seconds=args.delay,
            dry_run=args.dry_run,
            refresh_incomplete=args.refresh_incomplete,
            progress_callback=_print_progress,
        )
    except ValueError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    finally:
        db.close()
        dispose_engine()

    counts = summary["counts"]
    print("\n=== Historical Collection Summary ===")
    print(f"Train:             {summary['train_number']}")
    print(f"Date range:        {summary['start_date']} to {summary['end_date']}")
    print(f"Dry run:           {summary['dry_run']}")
    print(f"Interrupted:       {summary['interrupted']}")
    print(f"Collected:         {counts['collected']}")
    print(f"Already collected: {counts['already_collected']}")
    print(f"Unavailable:       {counts['no_data_available'] + counts['source_unavailable']}")
    print(f"Failed:            {counts['failed']}")
    return 0 if not summary["interrupted"] else 130


if __name__ == "__main__":
    raise SystemExit(main())
