import sys
from pathlib import Path
from unittest.mock import Mock, patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from announcement_repository import find_announcement, prefetch_existing, url_batches
from main import process_pending_announcements


def test_bounded_batches_skip_ambiguous_urls_and_deduplicate():
    base = "https://example.org/"
    a, b = base + "a", base + "b"
    urls = [a, b, a, base + "中" * 700, base + 'a"b', base + "a\\b"]
    assert list(url_batches(urls, max_count=1)) == [[a], [b]]
    assert list(url_batches(urls, max_bytes=60)) == [[a], [b]]
    assert list(url_batches([a], max_bytes=38)) == [[a]]
    assert list(url_batches([a], max_bytes=37)) == []


def test_capped_batch_still_checks_alias_before_notifying():
    client = Mock()
    query = client.table.return_value.select.return_value
    first = "https://example.org/post/"
    second = "https://www.gismee.ntnu.edu.tw/zh_tw/menu2_1/test-123"
    query.in_.return_value.execute.return_value.data = [{"url": first, "category_id": "a"}, {"url": first, "category_id": "b"}]
    query.eq.return_value.execute.side_effect = [
        Mock(data=[]), Mock(data=[{"category_id": "a"}])
    ]
    cache = prefetch_existing(client, [first, second])
    assert find_announcement(client, first, cache).categories == {"a", "b"}
    query.eq.assert_not_called()
    assert find_announcement(client, second, cache)
    query.eq.assert_called_with("url", second.replace("/menu2_1/", "/news/"))


def test_bulk_request_failure_does_not_mark_rows_as_new():
    client = Mock()
    query = client.table.return_value.select.return_value
    query.in_.return_value.execute.side_effect = httpx.ReadTimeout("timeout")
    query.eq.return_value.execute.return_value.data = [{"category_id": "b"}]
    urls = ["https://example.org/a", "https://example.org/b"]
    cache = prefetch_existing(client, urls)
    assert cache == {}
    assert find_announcement(client, urls[0], cache)


def test_bulk_hit_and_new_announcement_only_notify_for_new_item():
    client = Mock()
    query = client.table.return_value.select.return_value
    existing, new = "https://example.org/a", "https://example.org/b"
    query.in_.return_value.execute.return_value.data = [
        {"url": existing, "category_id": cat} for cat in ("a", "b")
    ]
    query.eq.return_value.execute.return_value.data = []
    pending = {
        url: {"item": {"url": url, "title": url, "date": "未知日期"}, "categories": {"b", "a"}}
        for url in [existing, new]
    }
    labels = {"a": "A", "b": "B"}
    times = {}
    with (patch("main.notify_announcement_once", return_value=2) as send,
          patch("main.upsert_announcement_for_categories") as upsert):
        assert process_pending_announcements(client, pending, labels, times) == 2
    assert set(times) == {"查重", "寫入", "通知"}
    assert [call.args for call in query.eq.call_args_list] == [("url", new), ("url", new + "/")]
    upsert.assert_called_once_with(client, pending[new]["item"], ["a", "b"], labels)
    send.assert_called_once_with(client, pending[new]["item"], ["a", "b"], labels, report=None)


def test_second_round_adds_missing_category_to_original_url_without_replay():
    client = Mock()
    table = client.table.return_value
    query = table.select.return_value
    original = "https://www.gismee.ntnu.edu.tw/zh_tw/news/article-123"
    alias = original.replace("/news/", "/menu2_1/")
    item = {"url": alias, "title": "公告", "date": "未知日期"}
    pending = {original: {"item": item, "categories": {"a", "b"}}}
    query.eq.return_value.execute.side_effect = [
        Mock(data=[]), Mock(data=[{"category_id": "a"}]),
        Mock(data=[]), Mock(data=[{"category_id": "a"}, {"category_id": "b"}]),
    ]
    with patch("main.notify_announcement_once") as send:
        for _ in range(2):
            assert process_pending_announcements(client, pending, {"a": "A", "b": "B"}) == 0
        send.assert_not_called()
    table.upsert.assert_called_once_with(
        [{"url": original, "title": "公告", "category_id": "b", "source": "B",
          "published_at": None, "trigger_type": "menu"}],
        on_conflict="url,category_id", ignore_duplicates=True,
    )
    assert item["url"] == alias


def test_batch_backfill_when_only_the_new_category_is_visible():
    client = Mock()
    table = client.table.return_value
    query = table.select.return_value
    a, b = "https://example.org/a", "https://example.org/b"
    query.in_.return_value.execute.return_value.data = [
        {"url": a, "category_id": "a"}, {"url": b, "category_id": "b"}
    ]
    pending = {url: {"item": {"url": url, "title": "公告"}, "categories": {"b"}} for url in (a, b)}
    with patch("main.notify_announcement_once") as send:
        assert process_pending_announcements(client, pending, {}) == 0
        send.assert_not_called()
    query.eq.assert_not_called()
    table.upsert.assert_called_once()
    assert [(row["url"], row["category_id"]) for row in table.upsert.call_args.args[0]] == [(a, "b")]
