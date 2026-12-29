"""Shared health reporting for the read-only checker and production scraper."""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit

from requests import exceptions as http


HEALTH_PATH = Path(__file__).resolve().parents[1] / "source-health.json"
HEALTHY = {"ok", "expected_empty"}
STATUS_NAMES = {
    "ok": "取得公告",
    "expected_empty": "確認空白",
    "unexpected_empty": "未預期空白",
    "http_error": "HTTP 錯誤",
    "tls_error": "憑證或 TLS 錯誤",
    "timeout": "連線逾時",
    "network_error": "網路錯誤",
    "parse_error": "解析失敗",
    "invalid": "欄位異常",
    "error": "其他異常",
}


class EmptyResult(list):
    """Keep the parsers' list interface while distinguishing failures from an empty page."""

    def __init__(self, status, reason=""):
        super().__init__()
        self.status = status
        self.reason = reason


def http_failure(code):
    return EmptyResult("http_error", f"HTTP {code}")


def exception_result(exc):
    # Never store arbitrary exception text, response bodies or query strings in reports.
    if isinstance(exc, http.SSLError):
        reason = "TLS 驗證失敗"
        for marker, description in (
            ("Fingerprints did not match", "憑證指紋不符"),
            ("certificate has expired", "憑證已過期"),
            ("unable to get local issuer certificate", "無法驗證簽發者"),
        ):
            if marker in str(exc):
                reason = description
                break
        return EmptyResult("tls_error", reason)
    if isinstance(exc, http.Timeout):
        status = "timeout"
    elif isinstance(exc, http.HTTPError) and exc.response is not None:
        return http_failure(exc.response.status_code)
    elif isinstance(exc, (ValueError, KeyError, TypeError, AttributeError, IndexError)):
        status = "parse_error"
    elif isinstance(exc, http.RequestException):
        status = "network_error"
    else:
        status = "error"
    return EmptyResult(status, type(exc).__name__)


def empty_html(soup, selectors):
    marker = selectors.get("empty_selector")
    if marker and soup.select_one(marker):
        return EmptyResult("expected_empty")
    return EmptyResult("parse_error", "找不到公告或已確認的空列表")


def validate_items(items):
    problems = []
    for index, item in enumerate(items, 1):
        if not str(item.get("title") or "").strip():
            problems.append(f"item {index}: missing title")
        url = urlsplit(str(item.get("url") or ""))
        if url.scheme not in ("http", "https") or not url.hostname:
            problems.append(f"item {index}: invalid URL")
        if not str(item.get("date") or "").strip():
            problems.append(f"item {index}: missing date")
    return problems


def classify_status(items, problems, allow_empty):
    if problems:
        return "invalid"
    if items:
        return "ok"
    if isinstance(items, EmptyResult) and items.status != "expected_empty":
        return items.status
    return "expected_empty" if allow_empty else "unexpected_empty"


@dataclass
class CategoryResult:
    items: list
    status: str
    error: str
    elapsed_seconds: float

    @property
    def healthy(self):
        return self.status in HEALTHY


def check_source(meta, label, fetcher):
    start = perf_counter()
    try:
        items = fetcher(meta["url"], label, meta.get("selectors"))
        problems = validate_items(items)
        status = classify_status(items, problems, meta.get("allowEmpty", False))
        error = "; ".join(problems) or getattr(items, "reason", "")
        if status == "unexpected_empty":
            error = "來源回傳空白，未設定允許空白"
    except Exception as exc:
        items = exception_result(exc)
        status, error = items.status, items.reason
    return CategoryResult(items, status, error, round(perf_counter() - start, 3))


def update_health(results, path=HEALTH_PATH):
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    state = {}
    for key, result in results.items():
        old = previous.get(key, {})
        state[key] = {
            "status": result.status,
            "error": result.error,
            "checked_at": now,
            "last_success": now if result.healthy else old.get("last_success"),
            "consecutive_failures": 0 if result.healthy else old.get("consecutive_failures", 0) + 1,
            "item_count": len(result.items),
        }
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return state


def report_health(results, state=None):
    counts = Counter(result.status for result in results.values())
    summary = "、".join(f"{label} {counts[key]}" for key, label in STATUS_NAMES.items() if counts[key])
    print(f"來源健康：{summary}")
    destination = os.environ.get("GITHUB_STEP_SUMMARY")
    if not destination:
        return
    with open(destination, "a", encoding="utf-8") as out:
        out.write(f"## 公告來源健康（{len(results)} 個分類）\n\n{summary}\n\n")
        if any(not result.healthy for result in results.values()):
            out.write("| 分類 ID | 狀態 | 原因 | 連續失敗 | 最後成功 (UTC) |\n|---|---|---|---:|---|\n")
            for key, result in results.items():
                if result.healthy:
                    continue
                history = (state or {}).get(key, {})
                out.write(
                    f"| `{key}` | {STATUS_NAMES[result.status]} | {result.error[:120]} | "
                    f"{history.get('consecutive_failures', '-')} | {history.get('last_success') or '-'} |\n"
                )
