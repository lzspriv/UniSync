import sys
from pathlib import Path
from unittest.mock import Mock, patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from announcement_repository import announcement_exists, prefetch_existing, url_batches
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
    query.in_.return_value.execute.return_value.data = [{"url": first}, {"url": first}]
    query.eq.return_value.limit.return_value.execute.side_effect = [
        Mock(data=[]), Mock(data=[{"id": 91}])
    ]
    cache = prefetch_existing(client, [first, second])
    assert announcement_exists(client, first, cache)
    query.eq.assert_not_called()
    assert announcement_exists(client, second, cache)
    query.eq.assert_called_with("url", second.replace("/menu2_1/", "/news/"))


def test_bulk_request_failure_does_not_mark_rows_as_new():
    client = Mock()
    query = client.table.return_value.select.return_value
    query.in_.return_value.execute.side_effect = httpx.ReadTimeout("timeout")
    query.eq.return_value.limit.return_value.execute.return_value.data = [{"id": 5}]
    urls = ["https://example.org/a", "https://example.org/b"]
    cache = prefetch_existing(client, urls)
    assert cache == {}
    assert announcement_exists(client, urls[0], cache)


def test_bulk_hit_and_new_announcement_only_notify_for_new_item():
    client = Mock()
    query = client.table.return_value.select.return_value
    existing, new = "https://example.org/a", "https://example.org/b"
    query.in_.return_value.execute.return_value.data = [{"url": existing}]
    query.eq.return_value.limit.return_value.execute.return_value.data = []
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
    query.eq.assert_called_once_with("url", new)
    upsert.assert_called_once_with(client, pending[new]["item"], ["a", "b"], labels)
    send.assert_called_once_with(client, pending[new]["item"], ["a", "b"], labels)
