import argparse
import os
import sys
from datetime import date, datetime, timedelta, timezone
from time import perf_counter

from dotenv import load_dotenv
from supabase import create_client

from announcement_identity import normalize_announcement_url
from announcement_repository import find_announcement, prefetch_existing, upsert_announcement_for_categories
from config_loader import load_category_config
from date_utils import parse_published_at
from delivery import DeliveryReport
from notifier import notify_announcement_once
from preview_writer import write_category_previews
from source_runner import run_checks
from source_health import report_health, update_health


NOTIFICATION_MAX_AGE_DAYS = 10
TAIPEI_TIMEZONE = timezone(timedelta(hours=8))


def configure_output_encoding():
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def create_supabase_client():
    load_dotenv()
    supabase_url = os.environ.get("SUPABASE_URL")
    supabase_key = os.environ.get("SUPABASE_KEY")
    return create_client(supabase_url, supabase_key)


def collect_announcements(category_urls: dict, category_labels: dict, full_categories: dict):
    pending_by_url = {}
    category_previews = {category_id: [] for category_id in category_urls.keys()}
    results = run_checks(list(category_urls), category_labels, full_categories)
    for category_id, result in results.items():
        if not result.healthy:
            continue
        news_items = result.items
        category_previews[category_id] = news_items[:5]

        for item in news_items:
            normalized_url = normalize_announcement_url(item.get("url", ""))
            if not normalized_url:
                continue

            if normalized_url not in pending_by_url:
                pending_by_url[normalized_url] = {
                    "item": item,
                    "categories": set(),
                    "normalized_url": normalized_url,
                }
            pending_by_url[normalized_url]["categories"].add(category_id)

    return pending_by_url, category_previews, results


def print_scrape_summary(category_timings: list):
    if not category_timings:
        print("📊 爬取摘要：沒有分類需要爬取。")
        return

    total_seconds = sum(item[0] for item in category_timings)
    total_items = sum(item[3] for item in category_timings)
    slowest = sorted(category_timings, reverse=True)[:5]

    print(
        f"📊 爬取摘要：{len(category_timings)} 個分類，"
        f"共 {total_items} 筆候選公告，分類累計耗時 {total_seconds:.2f}s。"
    )
    print("🐢 最慢分類 Top 5：")
    for elapsed_seconds, category_id, display_name, item_count in slowest:
        print(f"   - {display_name} ({category_id})：{elapsed_seconds:.2f}s，{item_count} 筆")


def should_notify_announcement(item: dict, today: date = None) -> bool:
    parsed = parse_published_at(item.get("date"))
    if not parsed:
        return True
    published_date = date.fromisoformat(parsed[:10])

    reference_date = today or datetime.now(TAIPEI_TIMEZONE).date()
    cutoff_date = reference_date - timedelta(days=NOTIFICATION_MAX_AGE_DAYS)
    return published_date >= cutoff_date


def process_pending_announcements(
    supabase_client, pending_by_url: dict, category_labels: dict, timings=None, *, silent=False, report=None
):
    total_dispatched = 0
    existing_count = 0
    added_categories = 0
    undated_count = 0
    new_count = 0
    backfilled_old_count = 0
    timings = timings if timings is not None else {}
    started = perf_counter()
    announcement_exists_cache = prefetch_existing(
        supabase_client, (data["item"].get("url") for data in pending_by_url.values())
    )
    timings["查重"] = perf_counter() - started
    timings["寫入"] = timings["通知"] = 0

    for data in pending_by_url.values():
        item = data["item"]
        categories = sorted(data["categories"])
        category_names = [category_labels.get(category_id, category_id) for category_id in categories]

        started = perf_counter()
        existing = find_announcement(supabase_client, item.get("url", ""), announcement_exists_cache)
        timings["查重"] += perf_counter() - started
        if existing:
            existing_count += 1
            missing = [key for key in categories if key not in existing.categories]
            if missing:
                started = perf_counter()
                upsert_announcement_for_categories(
                    supabase_client, {**item, "url": existing.url}, missing, category_labels
                )
                timings["寫入"] += perf_counter() - started
                added_categories += len(missing)
            continue

        started = perf_counter()
        upsert_announcement_for_categories(supabase_client, item, categories, category_labels)
        timings["寫入"] += perf_counter() - started
        if not should_notify_announcement(item):
            backfilled_old_count += 1
            print(f"🗃️ [補登舊公告] {item['title']} ({', '.join(category_names)})")
            continue

        if parse_published_at(item.get("date")):
            new_count += 1
        else:
            undated_count += 1
        if silent:
            continue
        print(f"✨ [新公告] {item['title']} ({', '.join(category_names)})")

        started = perf_counter()
        dispatched_count = notify_announcement_once(
            supabase_client, item, categories, category_labels, report=report
        )
        timings["通知"] += perf_counter() - started
        total_dispatched += dispatched_count

    print(
        f"📬 公告處理摘要：{len(pending_by_url)} 筆唯一公告，"
        f"{existing_count} 筆已存在（補齊 {added_categories} 個分類關聯），"
        f"{new_count} 筆近期新公告，{undated_count} 筆日期未知，"
        f"{backfilled_old_count} 筆舊公告靜默補登。"
    )
    return total_dispatched


def run_sync(*, silent=False):
    configure_output_encoding()
    sync_started_at = perf_counter()
    category_urls, category_labels, full_categories = load_category_config()
    supabase_client = create_supabase_client()

    print("🚀 UniSync 開始同步...")
    mode = "靜默同步（只寫入，不推播）" if silent else "正常同步"
    print(f"執行模式：{mode}")
    started = perf_counter()
    pending_by_url, category_previews, results = collect_announcements(
        category_urls,
        category_labels,
        full_categories,
    )
    timings = {"擷取與合併": perf_counter() - started}
    print_scrape_summary([
        (result.elapsed_seconds, key, category_labels[key], len(result.items))
        for key, result in results.items()
    ])
    report_health(results, update_health(results))

    report = DeliveryReport()
    total_dispatched = process_pending_announcements(
        supabase_client,
        pending_by_url,
        category_labels,
        timings,
        silent=silent,
        report=report,
    )

    allow_empty_category_ids = {
        category_id
        for category_id, result in results.items()
        if result.status == "expected_empty"
    }
    started = perf_counter()
    preview_path = write_category_previews(
        category_previews,
        category_labels,
        allow_empty_category_ids=allow_empty_category_ids,
    )
    timings["預覽"] = perf_counter() - started
    sync_elapsed_seconds = perf_counter() - sync_started_at
    timing_summary = "、".join(f"{name} {elapsed:.2f}s" for name, elapsed in timings.items())
    print(f"各階段耗時：{timing_summary}")
    print(report.summary())
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            out.write(f"\n{mode}：{timing_summary}。共 {total_dispatched} 次推播嘗試。\n")
            out.write(f"\n{report.summary()}\n")
    print(f"📄 預覽資料已寫入：{preview_path}")
    print(f"✅ 同步完成，共觸發 {total_dispatched} 次推播，總耗時 {sync_elapsed_seconds:.2f}s。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="同步公告至 Supabase 並更新預覽")
    parser.add_argument("--silent", action="store_true", help="寫入公告但不發送任何通知")
    run_sync(silent=parser.parse_args().silent)
