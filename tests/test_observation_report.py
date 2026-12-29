import json
from datetime import timedelta
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import observation_report as obs


def run(i, **fields):
    return dict({
        "id": i, "created_at": (obs.START + timedelta(hours=i)).isoformat(),
        "event": "schedule", "head_branch": "main", "head_sha": obs.BASE,
    }, **fields)


def test_only_original_window_and_scheduled_main_with_pagination():
    pages = [
        {"total_count": 5, "workflow_runs": [run(0), run(1, event="workflow_dispatch")]},
        {"total_count": 5, "workflow_runs": [run(2, head_branch="dev"), run(167), run(168)]},
    ]
    with patch.object(obs, "api", return_value=json.dumps(pages)) as api:
        assert obs.runs_until(obs.END) == [run(0), run(167)]
    assert "--paginate" in api.call_args.args


def test_empty_period_is_not_a_pass():
    with patch.object(obs, "runs_until", return_value=[]), patch.object(obs, "config", return_value={}):
        result = obs.report(obs.END + timedelta(days=1))
    assert "預期 168 輪，實際啟動 0" in result
    assert "排程與來源：待驗收" in result
    assert "Telegram：尚無紀錄" in result


def test_week_counts_only_first_attempt_and_correct_output_snapshots():
    baseline = {str(i): {"url": str(i)} for i in range(768)}
    state = {key: {"status": "ok"} for key in baseline}
    for i in range(38):
        state[str(i)] = {"status": "parse_error"}
    state["50"] = {"status": "expected_empty"}
    log = (
        "private-log-sample\n預覽保護：2 個分類本次沒有資料\n"
        "Discord：接受 3、失敗 1、結果不明 0、重試 1；"
        "Telegram：接受 2、失敗 0、結果不明 1、重試 0；訂閱查詢異常 0 次。\n"
        "[main 123abcd] chore: update category previews and health [skip ci]\n"
    )

    def api(path):
        if "annotations" in path:
            return '[{"message": "The job has exceeded the maximum execution time of 45m0s"}]'
        if path.endswith("logs"):
            return log
        assert path.endswith("/attempts/1/jobs")
        i = int(path.split("/")[2])
        job = {"name": "build", "id": i, "completed_at": run(i)["created_at"],
               "check_run_url": "https://example.org/check-runs/1",
               "conclusion": "cancelled" if i == 5 else "success"}
        return json.dumps({"jobs": [job]})

    with (patch.object(obs, "runs_until", return_value=[run(i) for i in range(168)]),
          patch.object(obs, "api", side_effect=api),
          patch.object(obs, "config", return_value=baseline),
          patch.object(obs, "read", return_value=json.dumps(state)) as read):
        result = obs.report(obs.END)
    assert "167/168（99.4%）" in result and "逾時 1 輪" in result
    assert "167/167（100.0%）" in result
    assert "最長未更新 11:42:41" in result
    assert "排程與來源：未達標" in result
    assert "Discord：接受 501、失敗 167" in result
    assert "合計 334 個分類次" in result
    assert "private-log-sample" not in result
    assert read.call_args.args == ("git", "show", "123abcd:source-health.json")


def test_missing_evidence_and_pending_jobs_are_flagged():
    jobs = [{"name": "build", "id": 1, "completed_at": run(2)["created_at"], "conclusion": "success"}]
    with (patch.object(obs, "runs_until", return_value=[run(1), run(3)]),
          patch.object(obs, "config", return_value={}),
          patch.object(obs, "api", side_effect=[json.dumps({"jobs": jobs}), "no log", '{"jobs": []}'])):
        result = obs.report(obs.END)
    assert "尚未結算 1 輪" in result
    assert "可核對 0/1" in result and "排程與來源：待驗收" in result
    assert "6 days, 22:00:00" in result


def test_log_without_protection_means_zero_only_for_a_completed_sync():
    assert obs.parse_log("同步完成，共觸發 0 次推播")[1] == 0
    assert obs.parse_log("")[1] is None
