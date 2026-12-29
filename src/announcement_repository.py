from urllib.parse import quote

import httpx
from postgrest.exceptions import APIError
from supabase import Client

from announcement_identity import build_announcement_url_candidates, normalize_announcement_url
from date_utils import parse_published_at


def url_batches(urls, max_bytes=5500, max_count=40):
    """Bound the encoded PostgREST filter, including quotes and separators."""
    batch = []
    size = 0
    for url in dict.fromkeys(urls):
        if not url or '"' in url or "\\" in url:
            continue
        cost = len(quote(url, safe="")) + 9
        if cost > max_bytes:
            continue
        if size + cost > max_bytes or len(batch) >= max_count:
            yield batch
            batch = []
            size = 0
        batch.append(url)
        size += cost
    if batch:
        yield batch


def prefetch_existing(supabase_client: Client, urls):
    # Cache positive exact matches only. Missing rows (including capped results)
    # still need the full alias check before any write or notification.
    cache = {}
    for batch in url_batches(urls):
        if len(batch) < 2:
            continue
        try:
            response = (
                supabase_client.table("announcements")
                .select("url")
                .in_("url", batch)
                .execute()
            )
        except (APIError, httpx.HTTPError) as exc:
            print(f"[查重] 批次查詢失敗（{type(exc).__name__}），改用逐筆確認。")
            break
        for row in response.data:
            if row["url"] in batch:
                cache[normalize_announcement_url(row["url"])] = True
    return cache


def announcement_exists(supabase_client: Client, raw_url: str, cache: dict):
    normalized_url = normalize_announcement_url(raw_url)
    if not normalized_url:
        return False

    if normalized_url in cache:
        return cache[normalized_url]

    for candidate in build_announcement_url_candidates(raw_url):
        existing = (
            supabase_client.table("announcements")
            .select("id")
            .eq("url", candidate)
            .limit(1)
            .execute()
        )
        if existing.data:
            cache[normalized_url] = True
            return True

    cache[normalized_url] = False
    return False


def upsert_announcement_for_categories(supabase_client: Client, item: dict, category_ids: list, category_labels: dict):
    for category_id in category_ids:
        supabase_client.table("announcements").upsert(
            {
                "title": item["title"],
                "url": item["url"],
                "category_id": category_id,
                "source": category_labels.get(category_id, category_id),
                "trigger_type": "menu",
                "published_at": parse_published_at(item.get("date")),
            },
            on_conflict="url,category_id",
        ).execute()
