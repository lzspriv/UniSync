from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from time import perf_counter, sleep
from urllib.parse import urlsplit

from scraper import fetch_university_announcements
from scraper_http import host_sessions
from source_health import check_source


DEFAULT_WORKERS = 3
MIN_INTERVAL = 0.3


def group_categories(category_ids, categories):
    grouped = defaultdict(list)
    for key in category_ids:
        grouped[urlsplit(categories[key]["url"]).hostname].append(key)
    return list(grouped.values())


def _check_group(keys, labels, categories):
    counts = Counter(categories[key]["url"] for key in keys)
    results = {}
    with host_sessions({url for url, count in counts.items() if count > 1}):
        next_start = 0
        for key in keys:
            remaining = next_start - perf_counter()
            if remaining > 0:
                sleep(remaining)
            next_start = perf_counter() + MIN_INTERVAL
            results[key] = check_source(categories[key], labels[key], fetch_university_announcements)
    return results


def run_checks(category_ids, labels, categories, workers=DEFAULT_WORKERS):
    results = {}
    groups = group_categories(category_ids, categories)
    # Start larger groups early so a single slow site is less likely to hold up the end.
    groups.sort(key=len, reverse=True)
    with ThreadPoolExecutor(max_workers=max(1, min(workers, DEFAULT_WORKERS))) as executor:
        futures = [executor.submit(_check_group, group, labels, categories) for group in groups]
        for future in as_completed(futures):
            for key, result in future.result().items():
                results[key] = result
                if not result.healthy:
                    print(f"[異常] {labels[key]} ({key})：{result.error}")
                if len(results) % 50 == 0:
                    print(f"已檢查 {len(results)}/{len(category_ids)} 個分類")

    # The first category supplies the title and URL for duplicate announcements.
    return {key: results[key] for key in category_ids}
