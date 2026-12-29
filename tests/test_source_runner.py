import sys
from pathlib import Path
from threading import Barrier, Lock
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from main import collect_announcements
from scraper_http import create_request_session, host_sessions
from source_runner import run_checks


def test_hosts_run_concurrently_but_merge_in_configuration_order(monkeypatch):
    urls = {
        "first": "https://a.example/news",
        "second": "https://b.example/news",
        "third": "https://a.example/other",
    }
    labels = {k: k for k in urls}
    categories = {k: {"url": v} for k, v in urls.items()}
    called = []
    gate = Barrier(2, timeout=3)
    lock = Lock()

    def fetch(url, label, selectors):
        with lock:
            called.append(label)
        if label != "third":
            gate.wait()
        return [{"title": label, "date": "2026-12-18", "url": "https://a.example/post"}]

    monkeypatch.setattr("source_runner.fetch_university_announcements", fetch)
    monkeypatch.setattr("source_runner.MIN_INTERVAL", 0)
    pending, previews, results = collect_announcements(urls, labels, categories)
    assert list(results) == list(urls)
    assert called[-1] == "third"
    assert previews["second"][0]["title"] == "second"
    assert list(pending) == ["https://a.example/post"]
    merged = pending["https://a.example/post"]
    assert merged["item"]["title"] == "first"
    assert merged["categories"] == set(urls)


def test_shared_list_downloaded_once_but_selectors_remain_independent():
    url = "https://example.org/list"
    labels = {"a": "A", "b": "B"}
    categories = {
        k: {"url": url, "selectors": {"article": "." + k, "title_link": "a"}}
        for k in labels
    }
    page = Mock(status_code=200, text="""
        <div class="a"><a href="/1">First</a></div>
        <div class="b"><a href="/2">Second</a></div>""")
    with (patch("requests.Session.get", return_value=page) as get,
          patch("source_runner.MIN_INTERVAL", 0)):
        results = run_checks(list(labels), labels, categories)
        assert get.call_count == 1
        assert [r.items[0]["title"] for r in results.values()] == ["First", "Second"]
        run_checks(list(labels), labels, categories)
        assert get.call_count == 2


def test_do_not_cache_errors_or_parameterized_api_pages():
    url = "https://example.org/list"
    responses = [Mock(status_code=code) for code in (503, 200, 200, 200)]
    with host_sessions({url}), patch("requests.Session.get", side_effect=responses) as get:
        session = create_request_session(url)
        assert session.get(url).status_code == 503
        assert session.get(url).status_code == 200
        assert session.get(url, params={"tab": 1}) is responses[2]
        assert session.get(url, params={"tab": 2}) is responses[3]
        assert create_request_session(url) is session
        assert create_request_session(url, {"verify_ssl": False}) is not session
        assert get.call_count == 4
