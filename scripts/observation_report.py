"""Read-only report for the seven days following the PR #5 Pages deployment."""

from collections import Counter
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import json
import os
import re
import subprocess


REPO = "lzspriv/UniSync"
BASE = "2606e1c9cc2a97cc623674ca00b3cc804fd7d674"
TAIPEI = timezone(timedelta(hours=8))
START = datetime(2026, 12, 29, 22, 32, 47, tzinfo=TAIPEI)
END = START + timedelta(days=7)
# Last successful scheduled build before deployment (#52431271322), not the manual seed.
PREVIOUS = datetime(2026, 12, 29, 10, 50, 6, tzinfo=TAIPEI)
CHANNELS = ("Discord", "Telegram")
METRICS = ("接受", "失敗", "結果不明", "重試")
COMMIT = re.compile(r"\[main ([a-f0-9]{7,40})\] chore: update category previews and health \[skip ci\]")


def read(*args):
    # Do not echo raw job logs, CLI error output or untrusted API responses.
    return subprocess.run(args, capture_output=True, check=True, timeout=45).stdout.decode("utf-8-sig")


def api(path, *options):
    return read("gh", "api", f"repos/{REPO}/{path}", *options)


def runs_until(stop):
    path = ("actions/workflows/scrape.yml/runs?branch=main&event=schedule&per_page=100"
            f"&created={START.astimezone(timezone.utc):%Y-%m-%dT%H:%M:%SZ}..{stop.astimezone(timezone.utc):%Y-%m-%dT%H:%M:%SZ}")
    pages = json.loads(api(path, "--paginate", "--slurp"))
    runs = {r["id"]: r for page in pages for r in page["workflow_runs"]}
    if len(runs) != pages[0]["total_count"]:
        raise RuntimeError("排程紀錄分頁不完整，請重跑報告。")
    return [r for r in runs.values() if r["event"] == "schedule" and r["head_branch"] == "main"
            and START <= datetime.fromisoformat(r["created_at"]) < stop]


@lru_cache(maxsize=4)
def config(sha):
    return json.loads(read("git", "show", f"{sha}:config/university-config.json"))["categories"]


def parse_log(log):
    commits = COMMIT.findall(log)
    snapshot = commits[-1] if commits else None
    protected = re.search(r"預覽保護：(\d+) 個分類", log)
    preserved = int(protected[1]) if protected else (0 if "同步完成，共觸發" in log else None)
    delivery = {}
    for channel in CHANNELS:
        match = re.search(channel + "：" + "、".join(key + r" (\d+)" for key in METRICS), log)
        if match:
            delivery[channel] = Counter(dict(zip(METRICS, map(int, match.groups()))))
    errors = re.search(r"訂閱查詢異常 (\d+) 次", log)
    return snapshot, preserved, delivery, int(errors[1]) if errors else None


def timed_out(job):
    if job["conclusion"] == "timed_out":
        return True
    check_id = int(job["check_run_url"].split("/")[-1])
    annotations = json.loads(api(f"check-runs/{check_id}/annotations?per_page=100"))
    return any("maximum execution time" in a["message"] for a in annotations)


def percent(n, total):
    return f"{n}/{total}（{n / total:.1%}）" if total else "待驗收"


def names(ids):
    return "、".join(sorted(key for key in ids if re.fullmatch(r"[\w-]+", key))) or "無"


def report(now):
    stop = min(now, END).replace(microsecond=0)
    runs = runs_until(stop)
    baseline = config(BASE)
    completed = 0
    successes = 0
    timeouts = 0
    checked = 0
    passing = 0
    preserved = []
    lookups = []
    totals = {ch: Counter() for ch in CHANNELS}
    deliveries = Counter()
    gaps = [PREVIOUS]
    failures = Counter()
    changes = set()
    unavailable = []
    incomplete = []
    for run in runs:
        rid = run["id"]
        link = f"[{rid}](https://github.com/{REPO}/actions/runs/{rid})"
        # Always inspect attempt 1 so a manual re-run cannot erase a cancellation.
        jobs = json.loads(api(f"actions/runs/{rid}/attempts/1/jobs"))["jobs"]
        job = next((j for j in jobs if j["name"] == "build"), None)
        if not job or not job["completed_at"]:
            incomplete.append(link)
            continue
        completed += 1
        if job["conclusion"] != "success":
            timeout = timed_out(job)
            timeouts += int(timeout)
            unavailable.append(link + ("（逾時）" if timeout else "（未成功）"))
            continue
        successes += 1
        finished = datetime.fromisoformat(job["completed_at"])
        if finished <= stop:
            gaps.append(finished)
        try:
            log = api(f"actions/jobs/{job['id']}/logs")
            snapshot, count, delivery, errors = parse_log(log)
            if count is not None:
                preserved.append(count)
            if errors is not None:
                lookups.append(errors)
            for ch, counts in delivery.items():
                deliveries[ch] += 1
                totals[ch].update(counts)
            if not snapshot:
                incomplete.append(link)
                continue
            # A run's head SHA is the input, not the health commit produced by that run.
            state = json.loads(read("git", "show", f"{snapshot}:source-health.json"))
            current = config(run["head_sha"])
            changes.update(current.keys() ^ baseline.keys())
            replaced = {k for k in current.keys() & baseline.keys() if current[k]["url"] != baseline[k]["url"]}
            changes.update(replaced)
            bad = {k for k in baseline if k in replaced or k not in current
                   or state.get(k, {}).get("status") not in {"ok", "expected_empty"}}
            failures.update(bad)
            checked += 1
            passing += int(len(baseline) - len(bad) >= 730)
            if count is None or errors is None or len(delivery) != len(CHANNELS):
                incomplete.append(link)
        except (subprocess.SubprocessError, ValueError, KeyError):
            incomplete.append(link)

    gaps.append(stop)
    gaps.sort()
    start, finish = max(zip(gaps, gaps[1:]), key=lambda pair: pair[1] - pair[0])
    elapsed = finish - start
    first_slot = START.replace(minute=0, second=0) + timedelta(hours=1)
    expected = sum(first_slot + timedelta(hours=i) < stop for i in range(168))
    pending = len(runs) - completed
    complete = now >= END and completed and not pending
    healthy = (successes >= completed * .95 and not timeouts and elapsed <= timedelta(hours=6)
               and successes and passing >= successes * .95)
    result = "待驗收" if not complete or incomplete else ("達標" if healthy else "未達標")
    repeated = [f"{k}（{n} 輪）" for k, n in failures.most_common() if n >= 2]
    lines = [
        "# UniSync 七天觀察" + ("（進行中）" if now < END else "（結算）"),
        f"台北時間 {START:%Y-%m-%d %H:%M:%S} 至 {stop.astimezone(TAIPEI):%Y-%m-%d %H:%M:%S}，不含結束時間。",
        f"**排程與來源：{result}**。只計 main 的首次定時執行，排除手動補跑。",
        f"- 每小時整點預期 {expected} 輪，實際啟動 {len(runs)} 輪，尚未結算 {pending} 輪。",
        f"- 成功率 {percent(successes, completed)}（目標 ≥95%），逾時 {timeouts} 輪（目標 0）。",
        f"- 最長未更新 {elapsed}（目標 ≤6 小時）：{start.astimezone(TAIPEI):%m-%d %H:%M:%S} 至 "
        f"{finish.astimezone(TAIPEI):%m-%d %H:%M:%S}，包含觀察前最後一次成功及結尾。",
        f"- 原 {len(baseline)} 個分類中可用至少 730 個：{percent(passing, checked)}（目標 ≥95%），"
        f"可核對 {checked}/{successes} 個成功輪次。",
        f"- 重複不可用：{'、'.join(repeated) or '無紀錄'}。增刪或換網址的 ID：{names(changes)}。",
        f"- 沿用舊預覽合計 {sum(preserved)} 個分類次（有資料 {len(preserved)}/{successes} 輪）。",
        f"- 訂閱查詢異常 {sum(lookups)} 次（有資料 {len(lookups)}/{successes} 輪）。",
    ]
    for ch in CHANNELS:
        counts = "、".join(f"{key} {totals[ch][key]}" for key in METRICS)
        if not deliveries[ch]:
            counts = "尚無紀錄"
        lines.append(f"- {ch}：{counts}（有資料 {deliveries[ch]}/{successes} 輪）。")
    if unavailable:
        lines.append("- 未成功：" + "、".join(unavailable))
    if incomplete:
        lines.append("- 尚未完成或證據不全：" + "、".join(incomplete))
    lines.append("\n推播統計只涵蓋有完整摘要的成功輪次。未取得紀錄不代表零異常。Google 登入與實際收件另行驗收。")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    summary = report(datetime.now(timezone.utc))
    print(summary)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            out.write(summary)
