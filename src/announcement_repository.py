from dataclasses import dataclass, field
from urllib.parse import quote

import httpx
from postgrest.exceptions import APIError
from supabase import Client

from announcement_identity import build_announcement_url_candidates, normalize_announcement_url
from date_utils import parse_published_at


@dataclass
class StoredAnnouncement:
    url: str
    categories: set[str] = field(default_factory=set)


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
                .select("url,category_id")
                .in_("url", batch)
                .execute()
            )
        except (APIError, httpx.HTTPError) as exc:
            print(f"[查重] 批次查詢失敗（{type(exc).__name__}），改用逐筆確認。")
            break
        for row in response.data:
            if row["url"] in batch:
                key = normalize_announcement_url(row["url"])
                stored = cache.setdefault(key, StoredAnnouncement(row["url"]))
                stored.categories.add(row["category_id"])
    return cache


def find_announcement(supabase_client: Client, raw_url: str, cache: dict) -> StoredAnnouncement | None:
    normalized_url = normalize_announcement_url(raw_url)
    if not normalized_url:
        return None

    if normalized_url in cache:
        return cache[normalized_url]

    for candidate in build_announcement_url_candidates(raw_url):
        existing = (
            supabase_client.table("announcements")
            .select("category_id")
            .eq("url", candidate)
            .execute()
        )
        if existing.data:
            stored = StoredAnnouncement(candidate, {row["category_id"] for row in existing.data})
            cache[normalized_url] = stored
            return stored

    cache[normalized_url] = None
    return None


def upsert_announcement_for_categories(supabase_client: Client, item: dict, category_ids: list, category_labels: dict):
    published_at = parse_published_at(item.get("date"))
    rows = [
        {
            "title": item["title"],
            "url": item["url"],
            "category_id": category_id,
            "source": category_labels.get(category_id, category_id),
            "trigger_type": "menu",
            "published_at": published_at,
        }
        for category_id in category_ids
    ]
    # A capped lookup may have omitted an existing tag. Never overwrite that row.
    supabase_client.table("announcements").upsert(
        rows, on_conflict="url,category_id", ignore_duplicates=True,
    ).execute()
