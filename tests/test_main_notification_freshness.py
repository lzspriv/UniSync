import sys
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from announcement_repository import StoredAnnouncement
from date_utils import parse_published_at
from main import process_pending_announcements, should_notify_announcement


class NotificationFreshnessTests(unittest.TestCase):
    def test_notifies_announcements_within_ten_days(self):
        self.assertTrue(
            should_notify_announcement(
                {"date": "2026-08-01"},
                today=date(2026, 8, 11),
            )
        )

    def test_suppresses_announcements_older_than_ten_days(self):
        self.assertFalse(
            should_notify_announcement(
                {"date": "2026-07-31"},
                today=date(2026, 8, 11),
            )
        )

    def test_pin_does_not_bypass_publication_date(self):
        today = date(2026, 8, 11)
        self.assertTrue(should_notify_announcement({"date": "2026-08-11", "is_pinned": True}, today))
        self.assertFalse(should_notify_announcement({"date": "2026/07/31", "is_pinned": True}, today))

    def test_keeps_unknown_and_unparseable_dates_eligible(self):
        self.assertTrue(should_notify_announcement({"date": "未知日期"}))
        self.assertTrue(should_notify_announcement({"date": "not-a-date"}))
        self.assertIsNone(parse_published_at("not-a-date"))

    @patch("main.notify_announcement_once")
    @patch("main.upsert_announcement_for_categories")
    @patch("main.find_announcement")
    @patch("main.prefetch_existing", return_value={})
    def test_silent_sync_seeds_without_sending_or_replaying(
        self, _prefetch, _exists, upsert, notify
    ):
        client = Mock()
        labels = {"news": "最新消息"}
        pending = {}
        for index, published in enumerate((date.today().isoformat(), "未知日期", "2020-01-01")):
            url = f"https://example.edu.tw/{index}"
            pending[url] = {
                "item": {"url": url, "title": "公告", "date": published},
                "categories": {"news"},
            }
        _exists.side_effect = [None] * 3 + [StoredAnnouncement(url, {"news"}) for url in pending] + [None]
        self.assertEqual(process_pending_announcements(client, pending, labels, silent=True), 0)
        self.assertEqual(upsert.call_count, 3)
        notify.assert_not_called()

        url = "https://example.edu.tw/new"
        item = {"url": url, "title": "下輪新公告", "date": date.today().isoformat()}
        pending[url] = {"item": item, "categories": {"news"}}
        notify.return_value = 1
        self.assertEqual(process_pending_announcements(client, pending, labels), 1)
        self.assertEqual(upsert.call_count, 4)
        notify.assert_called_once_with(client, item, ["news"], labels, report=None)

    @patch("main.notify_announcement_once")
    @patch("main.upsert_announcement_for_categories")
    @patch("main.find_announcement", return_value=None)
    def test_old_announcements_are_backfilled_without_notification(
        self,
        _find_announcement,
        upsert_announcement,
        notify_announcement,
    ):
        item = {
            "title": "舊公告",
            "url": "https://example.edu.tw/old",
            "date": "2024-08-28",
        }
        pending = {
            item["url"]: {
                "item": item,
                "categories": {"example_news"},
            }
        }

        dispatched = process_pending_announcements(
            Mock(),
            pending,
            {"example_news": "測試單位-最新消息"},
        )

        self.assertEqual(dispatched, 0)
        upsert_announcement.assert_called_once()
        notify_announcement.assert_not_called()


if __name__ == "__main__":
    unittest.main()
