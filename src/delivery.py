"""Bounded retries for a single outgoing message; keep only anonymous totals."""

import logging
import math
from collections import Counter
from dataclasses import dataclass, field
from time import sleep

import requests


MAX_RETRY_SECONDS = 5


@dataclass
class DeliveryReport:
    results: Counter = field(default_factory=Counter)
    lookup_errors: int = 0

    def summary(self):
        parts = []
        for channel in ("Discord", "Telegram"):
            counts = self.results
            parts.append(
                f"{channel}：接受 {counts[channel, 'accepted']}、失敗 {counts[channel, 'failed']}、"
                f"結果不明 {counts[channel, 'unknown']}、重試 {counts[channel, 'retry']}"
            )
        return "；".join(parts) + f"；訂閱查詢異常 {self.lookup_errors} 次。"


def _retry_delay(response, data):
    # Respect both platforms' delay hints; never shorten a requested wait.
    delays = [1.0]
    params = data.get("parameters")
    values = [response.headers.get("Retry-After"), data.get("retry_after")]
    if isinstance(params, dict):
        values.append(params.get("retry_after"))
    for value in values:
        if value is None:
            continue
        try:
            seconds = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        if not math.isfinite(seconds) or not 0 <= seconds <= MAX_RETRY_SECONDS:
            return None
        delays.append(seconds)
    return max(delays)


def _post_once(channel, endpoint, payload, timeout):
    try:
        response = requests.post(endpoint, json=payload, timeout=timeout, allow_redirects=False)
    except requests.ConnectTimeout:
        return "failed", "ConnectTimeout", 1
    except requests.RequestException as exc:
        # A read timeout or disconnect may happen after the platform accepted the POST.
        return "unknown", type(exc).__name__, None

    status = response.status_code
    detail = f"HTTP {status}"
    data = {}
    if channel == "Telegram" or status == 429:
        try:
            body = response.json()
            if isinstance(body, dict):
                data = body
        except ValueError:
            pass
    if status == 429 or (channel == "Telegram" and data.get("error_code") == 429):
        return "failed", "429", _retry_delay(response, data)
    if 200 <= status < 300:
        if channel == "Discord" or data.get("ok") is True:
            return "accepted", detail, None
        if data.get("ok") is False:
            return "failed", "ok=false", None
    if 400 <= status < 500 and status != 408:
        return "failed", detail, None
    return "unknown", detail, None


def post_notification(channel, endpoint, payload, timeout, report=None):
    outcome, detail, delay = _post_once(channel, endpoint, payload, timeout)
    if delay is not None:
        if report is not None:
            report.results[channel, "retry"] += 1
        logging.warning("%s 通知暫時失敗（%s），%.2f 秒後重試一次", channel, detail, delay)
        sleep(delay)
        outcome, detail, _ = _post_once(channel, endpoint, payload, timeout)

    if report is not None:
        report.results[channel, outcome] += 1
    if outcome != "accepted":
        label = "失敗" if outcome == "failed" else "結果不明"
        logging.warning("%s 通知%s（%s）", channel, label, detail)
    return outcome == "accepted"
