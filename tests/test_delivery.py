import sys
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from delivery import DeliveryReport, post_notification
from notifier import notify_announcement_once


ITEM = {"title": "AI 實習機會", "url": "https://example.org/post", "date": "未知日期"}
LABELS = {"a": "學院-消息", "b": "學系-徵才"}
PROFILE = {
    "discord_webhook": "https://example.org/mock-discord",
    "telegram_bot_token": "mock-token",
    "telegram_chat_id": "mock-chat",
    "keywords": ["AI", "實習", "ai"],
}


def response(status, body=None, headers=None):
    result = Mock(status_code=status, headers=headers or {})
    result.json.return_value = body
    return result


def subscribers(*, subscribed=True, keywords=PROFILE["keywords"]):
    client = Mock()
    query = client.from_.return_value.select.return_value
    query.eq.return_value.execute.return_value.data = [{"user_id": "test"}] if subscribed else []
    query.in_.return_value.execute.return_value.data = [PROFILE]
    query.execute.return_value.data = [{**PROFILE, "keywords": keywords}]
    return client


@pytest.mark.parametrize(("subscribed", "keywords", "count"), [
    (True, [], 2),
    (False, ["實習"], 2),
    (False, ["徵才"], 2),
    (False, ["學費"], 0),
    (False, [], 0),
])
def test_category_only_keyword_only_and_unsubscribed(subscribed, keywords, count):
    client = subscribers(subscribed=subscribed, keywords=keywords)
    report = DeliveryReport()
    with patch("delivery.requests.post", side_effect=[response(204), response(200, {"ok": True})]) as post:
        assert notify_announcement_once(client, ITEM, ["a", "b"], LABELS, report=report) == count
    assert post.call_count == count
    assert report.results.total() == count
    assert report.results["Discord", "accepted"] == report.results["Telegram", "accepted"] == count // 2


def test_only_rate_limited_target_retried_after_dual_match(caplog):
    report = DeliveryReport()
    replies = [
        response(204),
        response(429, {"parameters": {"retry_after": 2}}),
        response(200, {"ok": True}),
    ]
    with patch("delivery.requests.post", side_effect=replies) as post, patch("delivery.sleep") as wait:
        assert notify_announcement_once(subscribers(), ITEM, ["a", "b"], LABELS, report=report) == 2
    wait.assert_called_once_with(2)
    discord, telegram, retry = post.call_args_list
    assert telegram == retry and discord != telegram
    fields = discord.kwargs["json"]["embeds"][0]["fields"]
    assert [field["value"] for field in fields] == ["學院-消息\n學系-徵才", "`AI` `實習`"]
    assert "<code>AI</code> <code>實習</code>" in telegram.kwargs["json"]["text"]
    assert report.results == {
        ("Discord", "accepted"): 1, ("Telegram", "accepted"): 1, ("Telegram", "retry"): 1,
    }
    for value in ("mock-token", "mock-chat", "mock-discord"):
        assert value not in report.summary() + caplog.text


@pytest.mark.parametrize(("first", "outcome"), [
    (response(400), "failed"),
    (response(403), "failed"),
    (response(429, {"retry_after": 30}), "failed"),
    (response(429, headers={"Retry-After": "nan"}), "failed"),
    (response(503), "unknown"),
    (response(302), "unknown"),
    (requests.ReadTimeout("mock-discord"), "unknown"),
])
def test_failure_or_ambiguous_post_does_not_retry_or_block_other_target(first, outcome, caplog):
    report = DeliveryReport()
    with patch("delivery.requests.post", side_effect=[first, response(200, {"ok": True})]) as post:
        assert notify_announcement_once(subscribers(), ITEM, ["a", "b"], LABELS, report=report) == 2
    assert post.call_count == 2
    assert report.results == {("Discord", outcome): 1, ("Telegram", "accepted"): 1}
    assert "mock-discord" not in caplog.text


@pytest.mark.parametrize(("first", "delay"), [
    (requests.ConnectTimeout(), 1),
    (response(429, {"retry_after": 1.5}, headers={"Retry-After": "3"}), 3),
])
def test_retry_is_bounded_and_only_final_outcome_counted(first, delay):
    report = DeliveryReport()
    with patch("delivery.requests.post", side_effect=[first, response(429)]) as post, patch("delivery.sleep") as wait:
        assert not post_notification("Discord", "https://example.org/", {}, 5, report)
    wait.assert_called_once_with(delay)
    assert post.call_count == 2
    assert report.results == {("Discord", "retry"): 1, ("Discord", "failed"): 1}


def test_same_channel_targets_are_isolated():
    client = subscribers(subscribed=False)
    client.from_.return_value.select.return_value.execute.return_value.data = [
        {"discord_webhook": target, "keywords": ["AI"]} for target in ("one", "two")
    ]
    report = DeliveryReport()
    with patch("delivery.requests.post", side_effect=[response(204), response(429), response(204)]) as post, \
            patch("delivery.sleep"):
        assert notify_announcement_once(client, ITEM, ["a"], LABELS, report=report) == 2
    assert [call.args[0] for call in post.call_args_list] == ["one", "two", "two"]
    assert report.results == {("Discord", "accepted"): 2, ("Discord", "retry"): 1}


def test_telegram_needs_explicit_acceptance():
    report = DeliveryReport()
    with patch("delivery.requests.post", side_effect=[response(200, {"ok": False}), response(200)]):
        for _ in range(2):
            assert not post_notification("Telegram", "https://example.org/", {}, 5, report)
    assert report.results == {("Telegram", "failed"): 1, ("Telegram", "unknown"): 1}


def test_lookup_error_is_distinct_from_no_subscribers(caplog):
    client = subscribers(keywords=[])
    client.from_.return_value.select.return_value.eq.return_value.execute.side_effect = RuntimeError("mock-chat")
    report = DeliveryReport()
    with patch("delivery.requests.post") as post:
        assert notify_announcement_once(client, ITEM, ["a"], LABELS, report=report) == 0
        post.assert_not_called()
    assert report.lookup_errors == 1
    assert "mock-chat" not in caplog.text
