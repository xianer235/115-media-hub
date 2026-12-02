"""订阅任务的运行记录。

订阅链路每次执行都会生成一个 `run_id`（`sub-任务名-毫秒时间戳`），原先只有一堆
纯文本日志行。这里把同一次执行收成一条记录，并把每一行日志变成可按阶段/级别
筛选的事件，页面因此能按「哪次运行」而不是「哪条时间轴」来查问题。

设计约束：
- 写入失败绝不能中断订阅主流程，调用方一律包 try/except。
- 文本日志（`/app/logs/subscription.log`）保持原样，只作为兜底。
- 保留策略存在配置 `subscription_run_retention`（长期保留 / 保留最近 N 天），
  由启动时的订阅调度器每天按策略清理一次；不在每次运行收尾时清理，
  否则「长期保留」会在跑完一次任务后被悄悄删掉。
"""

import os
import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from ..db import db_connection, now_text, safe_json_dumps, safe_json_loads, sqlite_row_to_dict


SUBSCRIPTION_RUN_RETENTION_DAYS = max(1, min(365, int(os.environ.get("SUBSCRIPTION_RUN_RETENTION_DAYS", "30") or "30")))
# 运行中超过这个时长还没有收尾记录，就按「异常中断」处理（进程被杀、容器重启）。
SUBSCRIPTION_RUN_STALE_HOURS = max(1, int(os.environ.get("SUBSCRIPTION_RUN_STALE_HOURS", "3") or "3"))
SUBSCRIPTION_RUN_PAGE_LIMIT = max(1, min(100, int(os.environ.get("SUBSCRIPTION_RUN_PAGE_LIMIT", "5") or "5")))
SUBSCRIPTION_RUN_EVENT_LIMIT = max(50, min(2000, int(os.environ.get("SUBSCRIPTION_RUN_EVENT_LIMIT", "800") or "800")))
DEFAULT_RUN_RETENTION: Dict[str, Any] = {"mode": "days", "days": SUBSCRIPTION_RUN_RETENTION_DAYS}

STAGE_ORDER: Tuple[Tuple[str, str], ...] = (
    ("prepare", "准备"),
    ("search", "搜索"),
    ("calibrate", "目录校准"),
    ("import", "候选导入"),
    ("finalize", "收口"),
    ("runtime", "其他"),
)
STAGE_LABELS: Dict[str, str] = dict(STAGE_ORDER)

RUN_STATUS_LABELS: Dict[str, str] = {
    "running": "运行中",
    "completed": "执行成功",
    "failed": "执行失败",
    "cancelled": "已中断",
    "interrupted": "异常中断",
}
# 列表筛选只暴露用户关心的几类，内部状态细节留在记录里。
STATUS_FILTER_GROUPS: Dict[str, Tuple[str, ...]] = {
    "running": ("running",),
    "completed": ("completed",),
    "attention": ("failed", "cancelled", "interrupted"),
}
TRIGGER_LABELS: Dict[str, str] = {
    "manual": "手动",
    "cron": "定时",
    "seerr": "Seerr 请求",
    "notify": "外部通知",
    "retry": "重试",
    "webhook": "外部通知",
}
IMPORT_OK_EVENTS = ("subscription.import.success",)
IMPORT_FAIL_EVENTS = ("subscription.import.failed", "subscription.import.timeout")
# 「运行结束有没有拿到东西」比「执行成功/失败」更贴近用户的关心点：
# 成功的运行里大部分是「跑完了，但没新集」。列表因此以命中结果为主标签。
HIT_STATE_LABELS: Dict[str, str] = {"hit": "命中", "miss": "未命中"}
_EPISODE_SUMMARY_RE = re.compile(r"本轮新增\s*(\d+)\s*集[：:]\s*([^；;]*)")
_EPISODE_TOKEN_RE = re.compile(r"E(\d+)(?:\s*[-~－]\s*E?(\d+))?")
_HIT_TAIL_RE = re.compile(r"(?<!未)命中\s*([Ee0-9、,，\-~－\s.]+)")


def _text(value: Any) -> str:
    return str(value or "").strip()


def _object(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def status_label(value: str) -> str:
    return RUN_STATUS_LABELS.get(_text(value).lower(), "未知状态")


def trigger_label(value: str) -> str:
    raw = _text(value).lower()
    return TRIGGER_LABELS.get(raw, raw or "未知")


def _parse_time(value: str) -> Optional[datetime]:
    text = _text(value)
    if not text:
        return None
    try:
        return datetime.fromisoformat(text)
    except Exception:
        return None


def _serialize_run(row: Any) -> Dict[str, Any]:
    item = sqlite_row_to_dict(row)
    if not item:
        return {}
    item["result"] = safe_json_loads(item.pop("result_json", "{}"), {})
    item["status_label"] = status_label(item.get("status", ""))
    item["trigger_label"] = trigger_label(item.get("trigger", ""))
    result = item.get("result") if isinstance(item.get("result"), dict) else {}
    hit_state = _text(item.get("hit_state")).lower()
    if not hit_state:
        hit_state = _text(result.get("hit_state")).lower()
    item["hit_state"] = hit_state
    item["hit_label"] = _text(result.get("hit_label")) or HIT_STATE_LABELS.get(hit_state, "")
    item["hit_count"] = int(result.get("hit_count", 0) or 0)
    item["hit_episodes"] = _text(result.get("hit_episodes"))
    return item


def _serialize_event(row: Any) -> Dict[str, Any]:
    item = sqlite_row_to_dict(row)
    if not item:
        return {}
    item["detail"] = safe_json_loads(item.pop("detail_json", "{}"), {})
    item["stage_label"] = STAGE_LABELS.get(_text(item.get("stage")).lower(), "其他")
    return item


def start_run(
    run_id: str,
    *,
    task_name: str,
    media_type: str = "movie",
    provider: str = "",
    trigger: str = "",
    started_at: str = "",
) -> None:
    """登记一次运行。重复调用不会覆盖已有记录（日志重放/重试都安全）。"""
    normalized_id = _text(run_id)
    if not normalized_id:
        return
    now = _text(started_at) or now_text()
    with db_connection() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO subscription_runs
            (id, task_name, media_type, provider, trigger, status, started_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'running', ?, ?)
            """,
            (
                normalized_id,
                _text(task_name),
                _text(media_type) or "movie",
                _text(provider),
                _text(trigger).lower(),
                now,
                now,
            ),
        )
        conn.commit()


def append_event(
    run_id: str,
    *,
    stage: str = "",
    level: str = "info",
    event: str = "",
    title: str = "",
    detail: Optional[Dict[str, Any]] = None,
    created_at: str = "",
) -> None:
    """写一条事件。run 不存在时自动补一条最小记录，保证事件不丢。"""
    normalized_id = _text(run_id)
    if not normalized_id:
        return
    now = _text(created_at) or now_text()
    payload = _object(detail)
    with db_connection() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO subscription_runs
            (id, task_name, status, started_at, updated_at)
            VALUES (?, ?, 'running', ?, ?)
            """,
            (normalized_id, _text(payload.get("task_name")), now, now),
        )
        conn.execute(
            """
            INSERT INTO subscription_run_events (run_id, stage, level, event, title, detail_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                normalized_id,
                _text(stage).lower() or "runtime",
                _text(level).lower() or "info",
                _text(event) or "subscription.log",
                _text(title)[:2000],
                safe_json_dumps(payload),
                now,
            ),
        )
        conn.execute(
            "UPDATE subscription_runs SET event_count = event_count + 1, updated_at = ? WHERE id = ?",
            (now, normalized_id),
        )
        conn.commit()


def finish_run(
    run_id: str,
    *,
    status: str,
    summary: str = "",
    reason_code: str = "",
    error_text: str = "",
    result: Optional[Dict[str, Any]] = None,
    finished_at: str = "",
) -> None:
    normalized_id = _text(run_id)
    if not normalized_id:
        return
    now = _text(finished_at) or now_text()
    with db_connection() as conn:
        row = conn.execute(
            "SELECT started_at, result_json, media_type FROM subscription_runs WHERE id = ?",
            (normalized_id,),
        ).fetchone()
        if not row:
            return
        started = _parse_time(row[0])
        finished = _parse_time(now)
        duration_ms = 0
        if started and finished:
            duration_ms = max(0, int((finished - started).total_seconds() * 1000))
        merged_result = safe_json_loads(row[1], {})
        merged_result = merged_result if isinstance(merged_result, dict) else {}
        merged_result.update(_object(result))
        hit = _extract_hit_result(conn, normalized_id, _text(row[2]))
        merged_result.update(hit)
        # 收尾时不额外要求调用方传错误文本：直接从事件里回捞最后一条错误/原因码，
        # 这样「失败原因: xxx」那行永远能出现在列表的提示里。
        if not _text(error_text):
            error_row = conn.execute(
                "SELECT title FROM subscription_run_events WHERE run_id = ? AND level = 'error' ORDER BY id DESC LIMIT 1",
                (normalized_id,),
            ).fetchone()
            if error_row:
                error_text = _text(error_row[0])
        if not _text(reason_code):
            for detail_row in conn.execute(
                "SELECT detail_json FROM subscription_run_events WHERE run_id = ? ORDER BY id DESC LIMIT 20",
                (normalized_id,),
            ).fetchall():
                detail = safe_json_loads(detail_row[0], {})
                code = _text(detail.get("reason_code")) if isinstance(detail, dict) else ""
                if code:
                    reason_code = code
                    break
        conn.execute(
            """
            UPDATE subscription_runs
            SET status = ?, summary = ?, reason_code = ?, error_text = ?, hit_state = ?, result_json = ?,
                finished_at = ?, duration_ms = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                _text(status).lower() or "completed",
                _text(summary)[:500],
                _text(reason_code),
                _text(error_text)[:2000],
                _text(hit.get("hit_state")),
                safe_json_dumps(merged_result),
                now,
                duration_ms,
                now,
                normalized_id,
            ),
        )
        conn.commit()


def sweep_stale_runs() -> int:
    """把长期停在 running 的记录收成「异常中断」，避免列表里永远转圈。"""
    threshold = (datetime.now() - timedelta(hours=SUBSCRIPTION_RUN_STALE_HOURS)).isoformat(timespec="seconds")
    now = now_text()
    with db_connection() as conn:
        cursor = conn.execute(
            """
            UPDATE subscription_runs
            SET status = 'interrupted',
                summary = CASE WHEN summary = '' THEN '运行未正常收尾，已按异常中断处理' ELSE summary END,
                finished_at = CASE WHEN finished_at = '' THEN ? ELSE finished_at END,
                updated_at = ?
            WHERE status = 'running' AND started_at <> '' AND started_at < ?
            """,
            (now, now, threshold),
        )
        conn.commit()
        return max(0, int(cursor.rowcount or 0))


def backfill_hit_states(limit: int = 200) -> int:
    """给「命中结果」上线前的老记录补一次判断，避免历史记录仍显示成执行成功。"""
    with db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, media_type FROM subscription_runs
            WHERE hit_state = '' AND status <> 'running'
            ORDER BY started_at DESC
            LIMIT ?
            """,
            (max(1, int(limit or 200)),),
        ).fetchall()
        if not rows:
            return 0
        for run_id, media_type in rows:
            hit = _extract_hit_result(conn, str(run_id), _text(media_type))
            existing = conn.execute("SELECT result_json FROM subscription_runs WHERE id = ?", (run_id,)).fetchone()
            merged = safe_json_loads(existing[0], {}) if existing else {}
            merged = merged if isinstance(merged, dict) else {}
            merged.update(hit)
            conn.execute(
                "UPDATE subscription_runs SET hit_state = ?, result_json = ? WHERE id = ?",
                (_text(hit.get("hit_state")), safe_json_dumps(merged), run_id),
            )
        conn.commit()
        return len(rows)


def normalize_retention(value: Any, *, default_mode: str = "days") -> Dict[str, Any]:
    """把配置里的保留策略归一成 `{"mode": "longterm"|"days", "days": N}`。

    缺省（配置还没写过 / 老库）沿用旧行为：保留最近 N 天。
    """
    item = value if isinstance(value, dict) else {}
    mode = _text(item.get("mode")).lower()
    if mode not in {"days", "longterm"}:
        mode = "longterm" if default_mode == "longterm" else "days"
    try:
        days = max(1, min(3650, int(item.get("days", SUBSCRIPTION_RUN_RETENTION_DAYS) or SUBSCRIPTION_RUN_RETENTION_DAYS)))
    except (TypeError, ValueError):
        days = SUBSCRIPTION_RUN_RETENTION_DAYS
    return {"mode": "days" if mode == "days" else "longterm", "days": days}


def retention_policy() -> Dict[str, Any]:
    """读当前保留策略。配置不可用（测试 / 首次启动）时回落到环境变量默认值。"""
    try:
        from ..core import get_config

        cfg = get_config()
    except Exception:
        return dict(DEFAULT_RUN_RETENTION)
    if not isinstance(cfg, dict):
        return dict(DEFAULT_RUN_RETENTION)
    return normalize_retention(cfg.get("subscription_run_retention"))


def _delete_run_ids(run_ids: List[str], *, preview: bool) -> Dict[str, Any]:
    if preview or not run_ids:
        return {"count": len(run_ids), "deleted": 0}
    placeholders = ",".join("?" for _ in run_ids)
    with db_connection() as conn:
        conn.execute(f"DELETE FROM subscription_run_events WHERE run_id IN ({placeholders})", tuple(run_ids))
        conn.execute(f"DELETE FROM subscription_runs WHERE id IN ({placeholders})", tuple(run_ids))
        conn.commit()
    return {"count": len(run_ids), "deleted": len(run_ids)}


def cleanup_runs(
    *,
    scope: str,
    days: int = 0,
    preview: bool = False,
    task_name: str = "",
) -> Dict[str, Any]:
    """按范围清理已结束的运行记录。

    - `expired`：保留最近 `days` 天，更早的已结束记录删除（按保留策略自动执行）。
    - `all_finished`：删掉全部已结束记录（需用户二次确认）。
    运行中的记录一律保留：事件流还在写，删了会留下孤儿事件。
    """
    normalized_scope = _text(scope).lower()
    if normalized_scope not in {"expired", "all_finished"}:
        raise ValueError("不支持的运行记录清理范围")
    retention_days = max(0, int(days or 0))
    if normalized_scope == "expired" and retention_days < 1:
        raise ValueError("清理过期记录时必须指定保留天数")
    clauses = ["status <> 'running'"]
    values: List[Any] = []
    normalized_task = _text(task_name)
    if normalized_task:
        clauses.append("task_name = ?")
        values.append(normalized_task)
    if normalized_scope == "expired":
        cutoff = (datetime.now() - timedelta(days=retention_days)).isoformat(timespec="seconds")
        # 用 started_at 判断过期：异常中断的记录会在扫描时才补 finished_at（= 当前时间），
        # 按 finished_at 判断会让一条 40 天前的老记录永远清不掉。
        clauses.append("started_at <> '' AND started_at < ?")
        values.append(cutoff)
    sweep_stale_runs()
    with db_connection() as conn:
        run_ids = [
            str(row[0] or "")
            for row in conn.execute(
                f"SELECT id FROM subscription_runs WHERE {' AND '.join(clauses)}",
                tuple(values),
            ).fetchall()
        ]
    return _delete_run_ids(run_ids, preview=preview)


def cleanup_old_runs(days: Optional[int] = None) -> int:
    """兼容旧调用：不传天数时按当前保留策略执行（长期保留则什么也不做）。"""
    if days is None:
        policy = retention_policy()
        if policy.get("mode") != "days":
            return 0
        keep_days = int(policy.get("days", SUBSCRIPTION_RUN_RETENTION_DAYS) or SUBSCRIPTION_RUN_RETENTION_DAYS)
    else:
        keep_days = max(1, int(days))
    return int(cleanup_runs(scope="expired", days=keep_days).get("deleted", 0))


def _build_filters(
    *,
    task_name: str = "",
    status: str = "",
    trigger: str = "",
    since: str = "",
    until: str = "",
    keyword: str = "",
) -> Tuple[List[str], List[Any]]:
    clauses: List[str] = []
    values: List[Any] = []
    task = _text(task_name)
    if task:
        clauses.append("task_name = ?")
        values.append(task)
    status_group = STATUS_FILTER_GROUPS.get(_text(status).lower())
    if status_group:
        clauses.append(f"status IN ({','.join('?' for _ in status_group)})")
        values.extend(status_group)
    elif _text(status).lower() == "hit":
        clauses.append("hit_state = 'hit'")
    elif _text(status).lower() == "miss":
        # 只把「正常跑完但没拿到东西」算未命中；失败/中断另有「需处理」筛选。
        clauses.append("(status = 'completed' AND hit_state = 'miss')")
    trigger_value = _text(trigger).lower()
    if trigger_value:
        clauses.append("trigger = ?")
        values.append(trigger_value)
    since_text = _text(since)
    if since_text:
        clauses.append("started_at >= ?")
        values.append(since_text)
    until_text = _text(until)
    if until_text:
        clauses.append("started_at <= ?")
        values.append(until_text)
    keyword_text = _text(keyword)
    if keyword_text:
        like = f"%{keyword_text}%"
        clauses.append("(task_name LIKE ? OR summary LIKE ? OR error_text LIKE ? OR id IN (SELECT run_id FROM subscription_run_events WHERE title LIKE ?))")
        values.extend([like, like, like, like])
    return clauses, values


def list_runs(
    *,
    task_name: str = "",
    status: str = "",
    trigger: str = "",
    since: str = "",
    until: str = "",
    keyword: str = "",
    cursor: str = "",
    limit: int = SUBSCRIPTION_RUN_PAGE_LIMIT,
    retention: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """按开始时间倒序列出运行，keyset 分页（新记录插入不会导致翻页错行）。"""
    sweep_stale_runs()
    backfill_hit_states()
    normalized_limit = max(1, min(100, int(limit or SUBSCRIPTION_RUN_PAGE_LIMIT)))
    clauses, values = _build_filters(
        task_name=task_name,
        status=status,
        trigger=trigger,
        since=since,
        until=until,
        keyword=keyword,
    )
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    cursor_started, cursor_id = "", ""
    cursor_text = _text(cursor)
    if cursor_text:
        parts = cursor_text.split("|", 1)
        if len(parts) == 2:
            cursor_started, cursor_id = parts[0], parts[1]
    page_clauses = list(clauses)
    page_values = list(values)
    if cursor_started and cursor_id:
        page_clauses.append("(started_at < ? OR (started_at = ? AND id < ?))")
        page_values.extend([cursor_started, cursor_started, cursor_id])
    page_where = f"WHERE {' AND '.join(page_clauses)}" if page_clauses else ""

    with db_connection() as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM subscription_runs
            {page_where}
            ORDER BY started_at DESC, id DESC
            LIMIT ?
            """,
            tuple(page_values + [normalized_limit + 1]),
        ).fetchall()
        runs = [_serialize_run(row) for row in rows[:normalized_limit]]
        has_more = len(rows) > normalized_limit

        stats_row = conn.execute(
            f"""
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed,
                   SUM(CASE WHEN status = 'completed' AND hit_state = 'hit' THEN 1 ELSE 0 END) AS hit,
                   SUM(CASE WHEN status = 'completed' AND hit_state = 'miss' THEN 1 ELSE 0 END) AS miss,
                   SUM(CASE WHEN status IN ('failed', 'cancelled', 'interrupted') THEN 1 ELSE 0 END) AS attention,
                   SUM(CASE WHEN status = 'running' THEN 1 ELSE 0 END) AS running
            FROM subscription_runs
            {where_sql}
            """,
            tuple(values),
        ).fetchone()

        counters: Dict[str, Dict[str, int]] = {}
        if runs:
            ids = [run.get("id") for run in runs if run.get("id")]
            placeholders = ",".join("?" for _ in ids)
            for row in conn.execute(
                f"""
                SELECT run_id,
                       SUM(CASE WHEN event IN ({','.join('?' for _ in IMPORT_OK_EVENTS)}) THEN 1 ELSE 0 END) AS imported,
                       SUM(CASE WHEN event IN ({','.join('?' for _ in IMPORT_FAIL_EVENTS)}) THEN 1 ELSE 0 END) AS failed
                FROM subscription_run_events
                WHERE run_id IN ({placeholders})
                GROUP BY run_id
                """,
                tuple(list(IMPORT_OK_EVENTS) + list(IMPORT_FAIL_EVENTS) + ids),
            ).fetchall():
                counters[str(row[0])] = {"imported": int(row[1] or 0), "failed": int(row[2] or 0)}
            for run in runs:
                run["counters"] = counters.get(run.get("id", ""), {"imported": 0, "failed": 0})

        next_cursor = ""
        if has_more and runs:
            last = runs[-1]
            next_cursor = f"{last.get('started_at', '')}|{last.get('id', '')}"

    policy = normalize_retention(retention) if retention is not None else dict(DEFAULT_RUN_RETENTION)
    return {
        "ok": True,
        "runs": runs,
        "has_more": has_more,
        "next_cursor": next_cursor,
        "total": int((stats_row["total"] if stats_row else 0) or 0),
        "stats": {
            "completed": int((stats_row["completed"] if stats_row else 0) or 0),
            "hit": int((stats_row["hit"] if stats_row else 0) or 0),
            "miss": int((stats_row["miss"] if stats_row else 0) or 0),
            "attention": int((stats_row["attention"] if stats_row else 0) or 0),
            "running": int((stats_row["running"] if stats_row else 0) or 0),
        },
        "retention": policy,
        "retention_days": int(policy.get("days", SUBSCRIPTION_RUN_RETENTION_DAYS) or SUBSCRIPTION_RUN_RETENTION_DAYS),
    }


def _build_stage_timeline(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """把事件按阶段聚成时间线。耗时是「该阶段首末事件的时间差」，只用于定位慢在哪。"""
    buckets: Dict[str, Dict[str, Any]] = {}
    for item in events:
        stage = _text(item.get("stage")).lower() or "runtime"
        bucket = buckets.setdefault(
            stage,
            {"stage": stage, "count": 0, "first_at": "", "last_at": "", "errors": 0, "warnings": 0},
        )
        bucket["count"] += 1
        created = _text(item.get("created_at"))
        if created and (not bucket["first_at"] or created < bucket["first_at"]):
            bucket["first_at"] = created
        if created and created > bucket["last_at"]:
            bucket["last_at"] = created
        if _text(item.get("level")) == "error":
            bucket["errors"] += 1
        elif _text(item.get("level")) == "warn":
            bucket["warnings"] += 1

    timeline: List[Dict[str, Any]] = []
    consumed: set = set()
    for stage_key, label in STAGE_ORDER:
        if stage_key == "runtime":
            continue
        bucket = buckets.get(stage_key)
        if not bucket:
            continue
        consumed.add(stage_key)
        timeline.append(_serialize_stage_bucket(stage_key, label, bucket))
    # 未登记的阶段（如 lifecycle）合并进「其他」，避免时间线静默丢事件。
    rest = [bucket for key, bucket in buckets.items() if key not in consumed]
    if rest:
        merged = {
            "count": sum(item["count"] for item in rest),
            "errors": sum(item["errors"] for item in rest),
            "warnings": sum(item["warnings"] for item in rest),
            "first_at": min((item["first_at"] for item in rest if item["first_at"]), default=""),
            "last_at": max((item["last_at"] for item in rest if item["last_at"]), default=""),
        }
        timeline.append(_serialize_stage_bucket("runtime", STAGE_LABELS["runtime"], merged))
    return timeline


def _serialize_stage_bucket(stage_key: str, label: str, bucket: Dict[str, Any]) -> Dict[str, Any]:
    first = _parse_time(bucket.get("first_at", ""))
    last = _parse_time(bucket.get("last_at", ""))
    duration_ms = 0
    if first and last:
        duration_ms = max(0, int((last - first).total_seconds() * 1000))
    return {
        "stage": stage_key,
        "label": label,
        "count": int(bucket.get("count", 0) or 0),
        "errors": int(bucket.get("errors", 0) or 0),
        "warnings": int(bucket.get("warnings", 0) or 0),
        "first_at": _text(bucket.get("first_at")),
        "last_at": _text(bucket.get("last_at")),
        "duration_ms": duration_ms,
    }


def get_run_detail(run_id: str, *, event_limit: int = SUBSCRIPTION_RUN_EVENT_LIMIT) -> Dict[str, Any]:
    normalized_id = _text(run_id)
    if not normalized_id:
        raise ValueError("运行 ID 不能为空")
    with db_connection() as conn:
        row = conn.execute("SELECT * FROM subscription_runs WHERE id = ?", (normalized_id,)).fetchone()
        if not row:
            raise KeyError(normalized_id)
        run = _serialize_run(row)
        event_rows = conn.execute(
            """
            SELECT * FROM subscription_run_events
            WHERE run_id = ?
            ORDER BY id ASC
            LIMIT ?
            """,
            (normalized_id, max(1, int(event_limit or SUBSCRIPTION_RUN_EVENT_LIMIT))),
        ).fetchall()
        events = [_serialize_event(item) for item in event_rows]
        total_events = conn.execute(
            "SELECT COUNT(*) FROM subscription_run_events WHERE run_id = ?",
            (normalized_id,),
        ).fetchone()
    counters = {
        "imported": sum(1 for item in events if _text(item.get("event")) in IMPORT_OK_EVENTS),
        "failed": sum(1 for item in events if _text(item.get("event")) in IMPORT_FAIL_EVENTS),
        "errors": sum(1 for item in events if _text(item.get("level")) == "error"),
        "warnings": sum(1 for item in events if _text(item.get("level")) == "warn"),
    }
    return {
        "ok": True,
        "run": run,
        "counters": counters,
        "timeline": _build_stage_timeline(events),
        "events": events,
        "event_total": int((total_events[0] if total_events else 0) or 0),
        "event_truncated": int((total_events[0] if total_events else 0) or 0) > len(events),
    }


def list_run_events(run_id: str, *, after_id: int = 0, limit: int = 200) -> Dict[str, Any]:
    normalized_id = _text(run_id)
    if not normalized_id:
        raise ValueError("运行 ID 不能为空")
    normalized_limit = max(1, min(500, int(limit or 200)))
    with db_connection() as conn:
        rows = conn.execute(
            """
            SELECT * FROM subscription_run_events
            WHERE run_id = ? AND id > ?
            ORDER BY id ASC
            LIMIT ?
            """,
            (normalized_id, max(0, int(after_id or 0)), normalized_limit),
        ).fetchall()
        status_row = conn.execute(
            "SELECT status, summary, finished_at, duration_ms, event_count FROM subscription_runs WHERE id = ?",
            (normalized_id,),
        ).fetchone()
    events = [_serialize_event(row) for row in rows]
    return {
        "ok": True,
        "events": events,
        "next_after_id": int(events[-1]["id"]) if events else int(after_id or 0),
        "run_status": _text(status_row["status"]) if status_row else "",
        "run_summary": _text(status_row["summary"]) if status_row else "",
        "run_finished_at": _text(status_row["finished_at"]) if status_row else "",
        "run_duration_ms": int((status_row["duration_ms"] if status_row else 0) or 0),
        "event_count": int((status_row["event_count"] if status_row else 0) or 0),
    }


def record_log_line(
    *,
    run_id: str,
    text: str,
    level: str,
    event: str,
    stage: str,
    reason_code: str,
    title: str,
    context: Optional[Dict[str, Any]] = None,
    created_at: str = "",
) -> None:
    """把一条订阅日志登记成运行事件。

    `write_subscription_log` 是订阅链路的唯一日志出口，所以这里能拿到全部上下文：
    「订阅开始」建运行、「订阅结束」收尾，其余行按阶段/级别落成事件。
    """
    normalized_id = _text(run_id)
    if not normalized_id:
        return
    ctx = _object(context)
    now = _text(created_at) or now_text()
    if _text(event) == "subscription.run.start":
        start_run(
            normalized_id,
            task_name=_text(ctx.get("task_name")),
            media_type=_text(ctx.get("media_type")),
            provider=_text(ctx.get("provider")),
            trigger=_text(ctx.get("trigger")),
            started_at=now,
        )
    append_event(
        normalized_id,
        stage=stage,
        level=level,
        event=event,
        title=title,
        detail={
            "task_name": _text(ctx.get("task_name")),
            "provider": _text(ctx.get("provider")),
            "media_type": _text(ctx.get("media_type")),
            "trigger": _text(ctx.get("trigger")),
            "stage": stage,
            "reason_code": reason_code,
            "text": _text(text),
        },
        created_at=now,
    )
    if _text(event) == "subscription.run.finish":
        finish_run(
            normalized_id,
            status=_resolve_finish_status(text),
            summary=_resolve_finish_summary(text),
            reason_code=reason_code,
            finished_at=now,
        )


def _parse_episode_ranges(text: str) -> List[int]:
    values: List[int] = []
    for match in _EPISODE_TOKEN_RE.finditer(_text(text)):
        start = int(match.group(1) or 0)
        end = int(match.group(2) or 0)
        if start <= 0:
            continue
        if end >= start and end - start <= 500:
            values.extend(range(start, end + 1))
        else:
            values.append(start)
    return values


def _format_episode_ranges(episodes: List[int]) -> str:
    ordered = sorted({int(value) for value in episodes if int(value or 0) > 0})
    if not ordered:
        return ""
    ranges: List[Tuple[int, int]] = []
    start = previous = ordered[0]
    for episode in ordered[1:]:
        if episode == previous + 1:
            previous = episode
            continue
        ranges.append((start, previous))
        start = previous = episode
    ranges.append((start, previous))
    return "、".join(f"E{first}" if first == last else f"E{first}-E{last}" for first, last in ranges)


def _extract_hit_result(conn: Any, run_id: str, media_type: str) -> Dict[str, Any]:
    """从这次运行的事件里还原「有没有拿到东西、拿到哪几集」。

    数据来源只有两行日志：`导入汇总：本轮新增 N 集：E1-E3`（剧集）和
    `候选资源 #x 导入成功：…，命中 E1、E2`（单个候选）。没有这两行就是没命中。
    """
    summary_text = ""
    success_texts: List[str] = []
    for row in conn.execute(
        """
        SELECT event, title FROM subscription_run_events
        WHERE run_id = ? AND event IN ('subscription.import.summary', 'subscription.import.success')
        ORDER BY id ASC
        """,
        (run_id,),
    ).fetchall():
        event = _text(row[0])
        text = _text(row[1])
        if event == "subscription.import.summary":
            summary_text = text
        else:
            success_texts.append(text)

    episodes: List[int] = []
    declared_count = 0
    match = _EPISODE_SUMMARY_RE.search(summary_text) if summary_text else None
    if match:
        declared_count = max(0, int(match.group(1) or 0))
        episodes = _parse_episode_ranges(match.group(2))
    if not episodes:
        for text in success_texts:
            tail = _HIT_TAIL_RE.search(text)
            if tail:
                episodes.extend(_parse_episode_ranges(tail.group(1)))
    episodes = sorted({value for value in episodes if value > 0})

    if _text(media_type).lower() == "tv":
        if episodes:
            episode_text = _format_episode_ranges(episodes)
            return {
                "hit_state": "hit",
                "hit_count": len(episodes),
                "hit_episodes": episode_text,
                "hit_label": f"命中 {episode_text}",
            }
        if declared_count > 0:
            return {
                "hit_state": "hit",
                "hit_count": declared_count,
                "hit_episodes": "",
                "hit_label": f"命中 {declared_count} 集",
            }
    elif success_texts:
        count = len(success_texts)
        return {
            "hit_state": "hit",
            "hit_count": count,
            "hit_episodes": "",
            "hit_label": f"命中 {count} 部" if count > 1 else "命中",
        }
    return {"hit_state": "miss", "hit_count": 0, "hit_episodes": "", "hit_label": "未命中"}


def _resolve_finish_status(text: str) -> str:
    # 只看「订阅结束 | 任务名 | 状态」里的状态段：任务名里带「失败」二字不能误判。
    label = _resolve_finish_summary(text) or _text(text)
    if "执行成功" in label:
        return "completed"
    if "已中断" in label or "中断" in label:
        return "cancelled"
    if "执行失败" in label or "失败" in label:
        return "failed"
    return "completed"


def _resolve_finish_summary(text: str) -> str:
    match = re.search(r"订阅结束\s*\|[^|]*\|\s*([^】]+)】", _text(text))
    if match:
        return _text(match.group(1))
    return ""


def delete_runs(*, before: str = "", task_name: str = "", scope: str = "", run_id: str = "") -> int:
    """删除运行记录。页面上的「清空」只影响记录表，不动文本日志。

    scope='finished' 只删已结束的记录（运行中的保留），供页面的「清空记录」使用；
    run_id 精确删一条，同样跳过运行中的记录——否则事件流还在写，会留下没有归属的孤儿事件。
    """
    clauses: List[str] = []
    values: List[Any] = []
    before_text = _text(before)
    if before_text:
        clauses.append("started_at < ?")
        values.append(before_text)
    task = _text(task_name)
    if task:
        clauses.append("task_name = ?")
        values.append(task)
    target_id = _text(run_id)
    if target_id:
        clauses.append("id = ?")
        values.append(target_id)
        clauses.append("status <> 'running'")
    if _text(scope).lower() == "finished":
        clauses.append("status <> 'running'")
    if not clauses:
        # 没有任何条件时不允许清库：必须显式指定时间、任务或 scope。
        return 0
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db_connection() as conn:
        ids = [str(row[0]) for row in conn.execute(f"SELECT id FROM subscription_runs {where_sql}", tuple(values)).fetchall()]
        if not ids:
            return 0
        placeholders = ",".join("?" for _ in ids)
        conn.execute(f"DELETE FROM subscription_run_events WHERE run_id IN ({placeholders})", tuple(ids))
        conn.execute(f"DELETE FROM subscription_runs WHERE id IN ({placeholders})", tuple(ids))
        conn.commit()
        return len(ids)
