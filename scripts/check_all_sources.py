import argparse
import json
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "src"
CONFIG_PATH = ROOT / "config" / "university-config.json"
PREVIEW_PATH = ROOT / "category-previews.json"

sys.path.insert(0, str(SRC_DIR))

from config_loader import load_category_config  # noqa: E402
from scraper import fetch_university_announcements  # noqa: E402
from source_health import (  # noqa: E402
    HEALTHY, check_source, classify_status, report_health, validate_items,
)


def load_preview_counts(path=PREVIEW_PATH):
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as input_file:
        previews = json.load(input_file)
    return {
        category_id: len(preview.get("announcements", []))
        for category_id, preview in previews.items()
    }


def group_categories(category_ids, categories):
    grouped = defaultdict(list)
    for category_id in category_ids:
        host = urlparse(categories[category_id].get("url", "")).netloc.lower()
        grouped[host].append(category_id)
    return list(grouped.values())


def result_row(category_id, result, labels, categories, preview_counts):
    meta = categories[category_id]
    url = meta["url"]
    first = result.items[0] if result.items else None
    return {
        "category_id": category_id,
        "label": labels.get(category_id, category_id),
        "domain": urlparse(url).netloc.lower(),
        "url": url,
        "parser": (meta.get("selectors") or {}).get("parser", "html_cards"),
        "status": result.status,
        "item_count": len(result.items),
        "previous_preview_count": preview_counts.get(category_id, 0),
        "elapsed_seconds": result.elapsed_seconds,
        "error": result.error,
        "sample": {key: first.get(key, "") for key in ("title", "url", "date")} if first else None,
    }


def check_group(category_ids, labels, categories):
    return {
        key: check_source(categories[key], labels[key], fetch_university_announcements)
        for key in category_ids
    }


def parse_args():
    parser = argparse.ArgumentParser(description="Check configured announcement sources without DB writes.")
    parser.add_argument("--category-id", action="append", dest="category_ids")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--retry-empty", type=int, default=0)
    parser.add_argument("--output", type=Path)
    return parser.parse_args()


def run_checks(category_ids, labels, categories, workers):
    results = {}
    groups = group_categories(category_ids, categories)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
        futures = [executor.submit(check_group, group, labels, categories) for group in groups]
        for future in as_completed(futures):
            for key, result in future.result().items():
                results[key] = result
                if result.status != "ok":
                    print(f"[{result.status.upper()}] {labels[key]} ({key}): {result.error}")
                if len(results) % 50 == 0:
                    print(f"Checked {len(results)}/{len(category_ids)} categories...")
    return {key: results[key] for key in category_ids}


def main():
    args = parse_args()
    _, labels, categories = load_category_config(CONFIG_PATH)
    category_ids = args.category_ids or list(categories)
    unknown_ids = [category_id for category_id in category_ids if category_id not in categories]
    if unknown_ids:
        raise SystemExit(f"Unknown category IDs: {', '.join(unknown_ids)}")

    preview_counts = load_preview_counts()
    started = perf_counter()
    results = run_checks(category_ids, labels, categories, args.workers)
    for _ in range(max(0, args.retry_empty)):
        retry_ids = [
            key for key, result in results.items()
            if result.status in {"parse_error", "unexpected_empty", "timeout", "network_error"}
        ]
        if not retry_ids:
            break
        results.update(run_checks(retry_ids, labels, categories, args.workers))

    elapsed = round(perf_counter() - started, 3)
    counts = Counter(result.status for result in results.values())
    report_health(results)
    print(f"耗時 {elapsed}s")
    if args.output:
        payload = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "summary": dict(counts),
            "elapsed_seconds": elapsed,
            "results": [
                result_row(key, result, labels, categories, preview_counts)
                for key, result in results.items()
            ],
        }
        args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Report written to {args.output}")

    return int(bool(counts.keys() - HEALTHY))


if __name__ == "__main__":
    raise SystemExit(main())
