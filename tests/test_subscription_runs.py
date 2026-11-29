"""订阅运行记录（app/services/subscription_runs.py）测试。

覆盖：一次运行从「订阅开始」到「订阅结束」的收尾字段、列表筛选与 keyset 分页、
详情阶段时间线、保留期清理，以及「无筛选条件不允许清库」的保护。
"""

import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta

from app import db
from app.services import subscription_runs as runs


CONTEXT = {"task_name": "凡人修仙传", "provider": "115", "media_type": "tv", "trigger": "cron"}


class SubscriptionRunsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wb_sub_runs_test_")
        self.original_db_path = db.DB_PATH
        self.original_db_ensured = db._DB_ENSURED
        db.DB_PATH = os.path.join(self.tmp, "data.db")
        db._DB_ENSURED = False

    def tearDown(self):
        db.DB_PATH = self.original_db_path
        db._DB_ENSURED = self.original_db_ensured
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _log(self, text, level="info", event="subscription.log", stage="runtime", reason="", at=None, run_id="run-1"):
        runs.record_log_line(
            run_id=run_id,
            text=text,
            level=level,
            event=event,
            stage=stage,
            reason_code=reason,
            title=text,
            context=CONTEXT,
            created_at=at or datetime.now().isoformat(timespec="seconds"),
        )

    def _finished_run(self, run_id="run-1", started=None, finished=None):
        started = started or "2026-11-30T03:00:00"
        finished = finished or "2026-11-30T03:05:00"
        self._log(
            "━━━━━━━━━━【订阅开始 | 凡人修仙传 | 定时触发】━━━━━━━━━━",
            level="task-divider",
            event="subscription.run.start",
            stage="lifecycle",
            at=started,
            run_id=run_id,
        )
        self._log("搜索完成 | 命中 3 条候选", stage="search", at="2026-11-30T03:01:00", run_id=run_id)
        self._log(
            "导入成功 | S01E05 已入库",
            event="subscription.import.success",
            stage="import",
            at="2026-11-30T03:02:00",
            run_id=run_id,
        )
        self._log(
            "导入失败 | S01E06 链接失效",
            level="error",
            event="subscription.import.failed",
            stage="import",
            reason="import_failed",
            at="2026-11-30T03:03:00",
            run_id=run_id,
        )
        self._log(
            "━━━━━━━━━━【订阅结束 | 凡人修仙传 | 执行失败】━━━━━━━━━━",
            level="task-divider",
            event="subscription.run.finish",
            stage="lifecycle",
            at=finished,
            run_id=run_id,
        )

    def test_finished_run_keeps_status_duration_and_error(self):
        self._finished_run()
        page = runs.list_runs(limit=10)
        self.assertEqual(page["total"], 1)
        run = page["runs"][0]
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["status_label"], "执行失败")
        self.assertEqual(run["task_name"], "凡人修仙传")
        self.assertEqual(run["duration_ms"], 5 * 60 * 1000)
        self.assertIn("链接失效", run["error_text"])
        self.assertEqual(run["reason_code"], "import_failed")
        self.assertEqual(run["counters"], {"imported": 1, "failed": 1})

    def test_detail_timeline_and_counters(self):
        self._finished_run()
        detail = runs.get_run_detail("run-1")
        self.assertEqual(detail["counters"]["imported"], 1)
        self.assertEqual(detail["counters"]["failed"], 1)
        self.assertEqual(detail["counters"]["errors"], 1)
        labels = [item["label"] for item in detail["timeline"]]
        self.assertIn("搜索", labels)
        self.assertIn("候选导入", labels)
        self.assertEqual(detail["event_total"], 5)
        self.assertFalse(detail["event_truncated"])

    def test_list_filters(self):
        self._finished_run()
        self.assertEqual(runs.list_runs(task_name="凡人修仙传")["total"], 1)
        self.assertEqual(runs.list_runs(task_name="别的剧")["total"], 0)
        self.assertEqual(runs.list_runs(status="attention")["total"], 1)
        self.assertEqual(runs.list_runs(status="completed")["total"], 0)
        self.assertEqual(runs.list_runs(keyword="链接失效")["total"], 1)
        self.assertEqual(runs.list_runs(keyword="完全不存在的内容")["total"], 0)

    def test_keyset_pagination(self):
        self._finished_run(run_id="run-a", started="2026-11-30T03:00:00", finished="2026-11-30T03:01:00")
        self._finished_run(run_id="run-b", started="2026-11-30T04:00:00", finished="2026-11-30T04:01:00")
        first = runs.list_runs(limit=1)
        self.assertEqual([item["id"] for item in first["runs"]], ["run-b"])
        self.assertTrue(first["has_more"])
        second = runs.list_runs(limit=1, cursor=first["next_cursor"])
        self.assertEqual([item["id"] for item in second["runs"]], ["run-a"])
        self.assertFalse(second["has_more"])

    def test_stale_running_run_is_swept(self):
        old = (datetime.now() - timedelta(hours=5)).isoformat(timespec="seconds")
        self._log(
            "━━━━━━━━━━【订阅开始 | 凡人修仙传 | 定时触发】━━━━━━━━━━",
            level="task-divider",
            event="subscription.run.start",
            stage="lifecycle",
            at=old,
        )
        page = runs.list_runs(limit=10)
        self.assertEqual(page["runs"][0]["status"], "interrupted")

    def test_retention_cleanup_removes_old_runs(self):
        self._finished_run()
        runs.cleanup_old_runs(days=1)
        old_start = (datetime.now() - timedelta(days=40)).isoformat(timespec="seconds")
        self._log(
            "━━━━━━━━━━【订阅开始 | 凡人修仙传 | 定时触发】━━━━━━━━━━",
            level="task-divider",
            event="subscription.run.start",
            stage="lifecycle",
            at=old_start,
            run_id="run-old",
        )
        deleted = runs.cleanup_old_runs(days=30)
        self.assertEqual(deleted, 1)
        self.assertEqual(runs.list_runs(limit=10)["total"], 1)

    def test_delete_requires_scope(self):
        self._finished_run()
        self.assertEqual(runs.delete_runs(), 0)
        self.assertEqual(runs.list_runs(limit=10)["total"], 1)
        self.assertEqual(runs.delete_runs(scope="finished"), 1)
        self.assertEqual(runs.list_runs(limit=10)["total"], 0)

    def test_event_increment(self):
        self._finished_run()
        events = runs.get_run_detail("run-1")["events"]
        last_id = events[0]["id"]
        page = runs.list_run_events("run-1", after_id=last_id)
        self.assertEqual(len(page["events"]), len(events) - 1)
        self.assertEqual(page["run_status"], "failed")

    def _completed_run(self, run_id="run-ok", summary_line="", success_lines=None, media_type="tv", at="2026-11-30T05:00:00"):
        context = dict(CONTEXT, media_type=media_type)
        runs.record_log_line(
            run_id=run_id,
            text="━━━━━━━━━━【订阅开始 | 凡人修仙传 | 定时触发】━━━━━━━━━━",
            level="task-divider",
            event="subscription.run.start",
            stage="lifecycle",
            reason_code="",
            title="订阅开始",
            context=context,
            created_at=at,
        )
        for index, line in enumerate(success_lines or []):
            runs.record_log_line(
                run_id=run_id,
                text=line,
                level="success",
                event="subscription.import.success",
                stage="import",
                reason_code="import_success",
                title=line,
                context=context,
                created_at=at,
            )
        if summary_line:
            runs.record_log_line(
                run_id=run_id,
                text=summary_line,
                level="success",
                event="subscription.import.summary",
                stage="finalize",
                reason_code="",
                title=summary_line,
                context=context,
                created_at=at,
            )
        runs.record_log_line(
            run_id=run_id,
            text="━━━━━━━━━━【订阅结束 | 凡人修仙传 | 执行成功】━━━━━━━━━━",
            level="task-divider",
            event="subscription.run.finish",
            stage="lifecycle",
            reason_code="",
            title="订阅结束",
            context=context,
            created_at=at,
        )

    def test_completed_tv_run_records_hit_episodes(self):
        self._completed_run(summary_line="导入汇总：本轮新增 3 集：E1-E3；当前进度 E5 / 12")
        run = runs.list_runs(limit=10)["runs"][0]
        self.assertEqual(run["status"], "completed")
        self.assertEqual(run["hit_state"], "hit")
        self.assertEqual(run["hit_label"], "命中 E1-E3")
        self.assertEqual(run["hit_count"], 3)
        self.assertEqual(run["hit_episodes"], "E1-E3")

    def test_completed_tv_run_without_new_episodes_is_miss(self):
        self._completed_run(summary_line="导入汇总：本轮未确认新增集数；当前进度 E5 / 12")
        page = runs.list_runs(limit=10)
        run = page["runs"][0]
        self.assertEqual(run["status"], "completed")
        self.assertEqual(run["hit_state"], "miss")
        self.assertEqual(run["hit_label"], "未命中")
        self.assertEqual(page["stats"]["miss"], 1)
        self.assertEqual(page["stats"]["hit"], 0)
        self.assertEqual(runs.list_runs(status="miss")["total"], 1)
        self.assertEqual(runs.list_runs(status="hit")["total"], 0)

    def test_hit_filter_and_stats(self):
        self._completed_run(summary_line="导入汇总：本轮新增 2 集：E7-E8；当前进度 E8 / 12")
        self._completed_run(run_id="run-miss", summary_line="导入汇总：本轮未确认新增集数；当前进度 E8 / 12")
        page = runs.list_runs(limit=10)
        self.assertEqual(page["stats"]["hit"], 1)
        self.assertEqual(page["stats"]["miss"], 1)
        self.assertEqual(runs.list_runs(status="hit")["total"], 1)
        self.assertEqual(runs.list_runs(status="miss")["total"], 1)

    def test_movie_hit_counts_imported_items(self):
        self._completed_run(
            media_type="movie",
            success_lines=["候选资源 #1 导入成功：沙丘 2（评分 88）"],
        )
        run = runs.list_runs(limit=10)["runs"][0]
        self.assertEqual(run["hit_state"], "hit")
        self.assertEqual(run["hit_label"], "命中")
        self.assertEqual(run["hit_count"], 1)

    def test_tv_hit_falls_back_to_import_success_lines(self):
        # 没有「导入汇总」行时，从「候选资源 #x 导入成功：…，命中 E1、E2」里回收集号。
        self._completed_run(
            success_lines=["候选资源 #1 导入成功：凡人修仙传（评分 91），命中 E1、E2，文件：a.mkv"],
        )
        run = runs.list_runs(limit=10)["runs"][0]
        self.assertEqual(run["hit_state"], "hit")
        self.assertEqual(run["hit_label"], "命中 E1-E2")
        self.assertEqual(run["hit_count"], 2)

    def test_backfill_fills_runs_created_before_hit_state(self):
        self._completed_run(summary_line="导入汇总：本轮新增 1 集：E9；当前进度 E9 / 12")
        with db.db_connection() as conn:
            conn.execute("UPDATE subscription_runs SET hit_state = '', result_json = '{}'")
            conn.commit()
        run = runs.list_runs(limit=10)["runs"][0]
        self.assertEqual(run["hit_state"], "hit")
        self.assertEqual(run["hit_label"], "命中 E9")

    def test_delete_single_run_keeps_others(self):
        self._completed_run(summary_line="导入汇总：本轮新增 1 集：E9；当前进度 E9 / 12")
        self._completed_run(run_id="run-other", summary_line="导入汇总：本轮未确认新增集数；当前进度 E9 / 12")
        self.assertEqual(runs.delete_runs(run_id="run-ok"), 1)
        page = runs.list_runs(limit=10)
        self.assertEqual(page["total"], 1)
        self.assertEqual(page["runs"][0]["id"], "run-other")
        # 事件一起删掉，不留孤儿。
        with db.db_connection() as conn:
            left = conn.execute(
                "SELECT COUNT(*) FROM subscription_run_events WHERE run_id = ?", ("run-ok",)
            ).fetchone()
        self.assertEqual(int(left[0]), 0)

    def test_running_run_cannot_be_deleted_by_id(self):
        self._log(
            "━━━━━━━━━━【订阅开始 | 凡人修仙传 | 定时触发】━━━━━━━━━━",
            level="task-divider",
            event="subscription.run.start",
            stage="lifecycle",
        )
        self.assertEqual(runs.delete_runs(run_id="run-1"), 0)
        self.assertEqual(runs.list_runs(limit=10)["total"], 1)


if __name__ == "__main__":
    unittest.main()
