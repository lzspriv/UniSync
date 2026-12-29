import json
import sys
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from requests import exceptions as http

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from scraper import fetch_university_announcements
from preview_writer import write_category_previews
from source_health import check_source, report_health, update_health
from scripts.refresh_category_previews import refresh_previews


META = {"url": "https://example.edu/news", "allowEmpty": True,
        "selectors": {"empty_selector": ".confirmed-empty"}}


def check(response):
    with patch("scrapers.html_cards.create_request_session") as session:
        session.return_value.get.return_value = response
        return check_source(META, "測試", fetch_university_announcements)


def test_only_a_confirmed_empty_page_is_healthy():
    assert check(Mock(status_code=200, text='<p class="confirmed-empty"></p>')).status == "expected_empty"
    assert check(Mock(status_code=200, text="<main>Maintenance</main>")).status == "parse_error"
    assert check(Mock(status_code=404)).status == "http_error"
    assert check(Mock(status_code=200, text='<article>broken</article>')).status == "parse_error"


@pytest.mark.parametrize(("exception", "expected"), [
    (http.SSLError, "tls_error"),
    (http.ConnectTimeout, "timeout"),
    (http.ConnectionError, "network_error"),
    (ValueError, "parse_error"),
    (RuntimeError, "error"),
])
def test_error_types_do_not_leak_request_details(exception, expected):
    result = check_source(META, "測試", Mock(side_effect=exception("private detail")))
    assert result.status == expected
    assert "private detail" not in result.error


def test_expired_certificate_preserves_reason_without_private_details():
    exc = http.SSLError("private detail: certificate has expired")
    result = check_source(META, "測試", Mock(side_effect=exc))
    assert result.status == "tls_error"
    assert result.error == "憑證已過期"


def test_failure_history_and_recovery(tmp_path, monkeypatch):
    path = tmp_path / "health.json"
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    success = check(Mock(status_code=200, text='<p class="confirmed-empty"></p>'))
    failure = check(Mock(status_code=503))
    first = update_health({"news": success}, path)
    update_health({"news": failure}, path)
    state = update_health({"news": failure}, path)
    assert state["news"]["last_success"] == first["news"]["last_success"]
    assert state["news"]["consecutive_failures"] == 2
    report_health({"news": failure}, state)
    assert "HTTP 503 | 2" in summary.read_text(encoding="utf-8")
    recovered = update_health({"news": success}, path)
    assert recovered["news"]["consecutive_failures"] == 0
    assert not recovered["news"]["error"]


def test_manual_refresh_preserves_allowed_empty_when_http_fails():
    original = {"news": {"announcements": [{"title": "Yesterday"}]}}
    with patch("scrapers.html_cards.create_request_session") as session:
        session.return_value.get.return_value = Mock(status_code=404)
        previews, results = refresh_previews(["news"], {}, {"news": META}, original)
    assert previews == original
    assert results[0][1] == "http_error"


@pytest.mark.parametrize(("data", "status"), [
    ({"highlights": []}, "expected_empty"),
    ({}, "parse_error"),
    ({"highlights": [{}]}, "parse_error"),
])
def test_only_an_explicit_empty_oia_list_is_healthy(data, status):
    payload = {"props": {"pageProps": {"pageData": {"pta16Data": data}}}}
    html = f'<script id="__NEXT_DATA__">{json.dumps(payload)}</script>'
    with patch("scrapers.oia_next_data.create_request_session") as session:
        session.return_value.get.return_value = Mock(status_code=200, text=html)
        result = check_source(
            {**META, "selectors": {"parser": "oia_next_data"}}, "測試", fetch_university_announcements
        )
    assert result.status == status


def test_sync_preserves_old_preview_on_allowed_empty_failure(tmp_path, monkeypatch):
    import main

    preview = tmp_path / "previews.json"
    health = tmp_path / "source-health.json"
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    previous = [{"title": "Latest known announcement"}]
    preview.write_text(json.dumps({"news": {"announcements": previous}}), encoding="utf-8")
    with (patch.object(main, "create_supabase_client"),
          patch.object(main, "load_category_config", return_value=(
              {"news": META["url"]}, {"news": "測試"}, {"news": META})),
          patch("scrapers.html_cards.create_request_session") as session,
          patch.object(main, "update_health", lambda results: update_health(results, health)),
          patch.object(main, "write_category_previews",
                       lambda *args, **kwargs: write_category_previews(*args, output_path=preview, **kwargs)),
          patch.object(main, "notify_announcement_once") as send):
        session.return_value.get.return_value = Mock(status_code=404)
        main.run_sync()
        assert json.loads(preview.read_text(encoding="utf-8"))["news"]["announcements"] == previous
        state = json.loads(health.read_text(encoding="utf-8"))["news"]
        assert state["status"] == "http_error" and state["last_success"] is None
        report = summary.read_text(encoding="utf-8")
        assert "HTTP 404" in report and "沿用舊預覽：1" in report
        assert "擷取與合併" in report and "0 次推播嘗試" in report
        assert "Discord：接受 0" in report and "Telegram：接受 0" in report
        send.assert_not_called()
