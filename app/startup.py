import asyncio
import logging
import os
import time
from datetime import datetime

from .core import *  # noqa: F401,F403
from .background import start_background_runtime, stop_background_runtime, submit_background
from .memory import release_process_memory
from .services.monitor import queue_monitor_job, retry_pending_manual_rescans
from .services.monitor_changes import (
    cleanup_completed_monitor_change_events,
    recover_monitor_change_events,
    queue_ready_monitor_change_tasks,
)
from .services.resource import (
    is_resource_offline_link_type,
    offline_completion_watcher,
    pending_offline_job_counts_by_monitor,
    poll_offline_resource_jobs_once,
    schedule_resource_job_refresh,
)
from .services.sign115 import refresh_sign115_status, run_sign115_job
from .services.subscription import queue_subscription_job
from .services.subscription_runs import (
    cleanup_runs as cleanup_subscription_runs,
    normalize_retention as normalize_subscription_run_retention,
)
from .services.scraper import requeue_scraper_jobs_on_startup
from .services.cross_copy_jobs import (
    apply_cross_copy_runtime_config,
    requeue_cross_copy_jobs_on_startup,
    cleanup_temp_files_on_startup,
    cross_copy_temp_cleanup_watcher,
    prune_cross_copy_job_history,
)
from .services.monitor_runs import (
    cleanup_runs,
    reconcile_waiting_runs,
    recover_interrupted_runs,
    repair_change_event_owners,
    settle_deferred_runs,
)
from .services.subscription_offline_cleanup import (
    run_subscription_offline_staging_cleanup_once,
    subscription_offline_staging_cleanup_watcher,
)
from .services.cross_copy_staging_cleanup import (
    cross_copy_staging_cleanup_watcher,
)
from .services.subscription_cross_copy_organize import (
    cross_copy_organize_watcher,
)
from .services.subscription_cross_copy_progress import (
    cross_copy_progress_watcher,
)
from .services.jys_inventory import jys_inventory_watcher


MEMORY_HOUSEKEEPING_INTERVAL_SECONDS = max(
    60,
    min(3600, int(os.environ.get("MEMORY_HOUSEKEEPING_INTERVAL_SECONDS", 300) or 300)),
)


def _run_prune_step(callback) -> Dict[str, Any]:
    try:
        result = callback()
        return result if isinstance(result, dict) else {"removed": int(result or 0)}
    except Exception as exc:
        return {"error": str(exc)[:180]}


async def _run_inbox_cron_import(task_name: str = "") -> None:
    """接收夹定时整理：只登记请求，实际整理在工作线程里串行执行。"""
    try:
        from .services.quick_import import notify_quick_import

        notify_quick_import("cron", task_name=task_name)
    except Exception:
        logging.exception("接收夹定时整理失败")


def _subscription_finished_should_stop(task: dict, task_name: str) -> bool:
    """TMDB 说完结时，是否真的可以停掉自动查询。

    TMDB 的 status 偶尔会提前标成 Ended（或季集数记着 14、资源只出到 13），
    直接停掉会让最后一集永远补不上。这里只在「本盘确实还差集」时放行继续查：
    读一次状态库，已知集数 > 0 且小于 TMDB 记录的总集数 → 不停。
    读不到状态（新任务）或已经追平 → 按 TMDB 的结论停。
    """
    try:
        if str((task or {}).get("media_type", "movie") or "movie").strip().lower() != "tv":
            return True
        state = load_subscription_task_state(task_name, "tv")
        known_total = resolve_subscription_tv_total_episodes(
            task,
            state_total=max(0, int(state.get("total_episodes", 0) or 0)),
        )
        last_episode = max(0, int(state.get("last_episode", 0) or 0))
    except Exception:
        return True
    if known_total <= 0 or last_episode <= 0:
        return True
    return last_episode >= known_total


def prune_runtime_memory_caches() -> Dict[str, Any]:
    cfg = get_config()
    detail: Dict[str, Any] = {
        "core": _run_prune_step(lambda: prune_core_runtime_memory_caches(cfg)),
    }

    from .providers.pan115 import prune_115_list_cache
    from .providers.quark import prune_quark_share_memory_caches
    from .providers.tmdb import prune_tmdb_runtime_cache
    from .routes.pages import prune_page_runtime_caches
    from .routes.resource import prune_resource_image_cache
    from .routes.strm import prune_strm_runtime_caches
    from .services.notify import prune_notify_runtime_caches

    detail["pan115"] = _run_prune_step(prune_115_list_cache)
    detail["quark"] = _run_prune_step(prune_quark_share_memory_caches)
    detail["tmdb"] = _run_prune_step(lambda: prune_tmdb_runtime_cache(cfg))
    detail["pages"] = _run_prune_step(prune_page_runtime_caches)
    detail["resource_image"] = _run_prune_step(prune_resource_image_cache)
    detail["strm"] = _run_prune_step(prune_strm_runtime_caches)
    detail["notify"] = _run_prune_step(prune_notify_runtime_caches)
    return detail


@app.on_event("startup")
async def startup() -> None:
    bind_ui_event_loop()
    start_background_runtime()
    ensure_db()
    try:
        # 设置页保存的跨盘复制并发（全局任务数 / 单任务下载并行）在重启后也要生效
        apply_cross_copy_runtime_config(get_config())
    except Exception:
        logging.exception("Failed to apply cross-copy runtime concurrency config on startup")
    recover_interrupted_runs()
    try:
        if cleanup_legacy_tree_config_file():
            await write_log("已清理 settings.json 中的旧目录树配置字段（trees/sync_mode/check_hash/cron_hour/last_hash）", "info")
    except Exception:
        pass
    # Reconcile mutations left between the remote operation and local STRM
    # processing before normal schedulers start issuing scans.
    recover_monitor_change_events(cfg=get_config())
    reconcile_waiting_runs()
    try:
        resettled = settle_deferred_runs()
        if resettled.get("change") or resettled.get("inbox"):
            logging.info(
                "Resettled %s change runs and %s inbox runs whose follow-up sync finished later",
                resettled.get("change", 0),
                resettled.get("inbox", 0),
            )
    except Exception:
        logging.exception("Failed to resettle runs whose follow-up sync finished later")
    try:
        repaired = repair_change_event_owners()
        if repaired:
            logging.info("Repaired %s monitor change events without a run owner", repaired)
    except Exception:
        logging.exception("Failed to repair monitor change event owners")
    try:
        requeue_scraper_jobs_on_startup()
    except Exception:
        logging.exception("Failed to requeue scraper jobs on startup")
    try:
        requeue_cross_copy_jobs_on_startup()
    except Exception:
        logging.exception("Failed to requeue cross-copy jobs on startup")
    try:
        # 上次被杀时留下的半截临时文件没人认领，启动时扫一遍
        cleanup_temp_files_on_startup()
    except Exception:
        logging.exception("Failed to clean cross-copy temp files on startup")
    try:
        # 任务记录兜底裁剪：手动清空之外的第二道闸，防止表无限增长
        prune_cross_copy_job_history()
    except Exception:
        logging.exception("Failed to prune cross-copy job history on startup")
    os.makedirs(LOG_DIR, exist_ok=True)
    restore_runtime_logs_from_files()

    for job in list_resource_jobs(limit=200):
        job_extra = job.get("extra") if isinstance(job.get("extra"), dict) else {}
        save_only = bool(job_extra.get("save_only"))
        if job.get("status") == "submitted" and (job.get("auto_refresh") or save_only) and not str(job.get("last_triggered_at", "")).strip():
            if is_resource_offline_link_type(job.get("link_type", "")):
                submit_background(poll_offline_resource_jobs_once, label="offline-watch-recover")
            elif job.get("auto_refresh"):
                submit_background(schedule_resource_job_refresh, int(job["id"]), label="resource-refresh-recover")
    submit_background(refresh_sign115_status, force_remote=False, trigger="startup", label="sign115-startup-status")

    last_monitor_run_cleanup_day = ""

    async def monitor_scheduler() -> None:
        nonlocal last_monitor_run_cleanup_day
        await asyncio.sleep(5)
        while True:
            now = time.time()
            cfg = get_config()
            retention = cfg.get("monitor_run_retention") if isinstance(cfg.get("monitor_run_retention"), dict) else {}
            cleanup_day = datetime.now().date().isoformat()
            if retention.get("mode") == "days" and cleanup_day != last_monitor_run_cleanup_day:
                try:
                    await asyncio.to_thread(cleanup_runs, scope="expired", days=max(1, int(retention.get("days", 30) or 30)))
                except Exception:
                    logging.exception("Failed to clean expired monitor runs")
                last_monitor_run_cleanup_day = cleanup_day
            prev_next_runs = dict(monitor_next_run)
            tasks = cfg.get("monitor_tasks", [])
            active_names = {task.get("name", "") for task in tasks if task.get("name")}
            has_cron_task = any(
                int(task.get("cron_minutes", 0) or 0) > 0 for task in tasks if task.get("name")
            )
            pending_offline_counts = (
                pending_offline_job_counts_by_monitor() if has_cron_task else {}
            )

            for dead_name in list(monitor_last_run.keys()):
                if dead_name not in active_names:
                    monitor_last_run.pop(dead_name, None)
                    monitor_next_run.pop(dead_name, None)

            for task in tasks:
                name = task.get("name", "")
                cron_minutes = int(task.get("cron_minutes", 0) or 0)
                if not name:
                    continue
                if task.get("enabled") is False:
                    # 任务被显式停用：不跑定时（手动运行仍然可用，方便排查）。
                    monitor_next_run.pop(name, None)
                    continue
                if cron_minutes <= 0:
                    monitor_next_run.pop(name, None)
                    continue
                is_inbox = normalize_task_type(task.get("task_type")) == MONITOR_TASK_TYPE_INBOX

                if name not in monitor_last_run:
                    monitor_last_run[name] = now
                next_ts = monitor_last_run[name] + (cron_minutes * 60)
                monitor_next_run[name] = datetime.fromtimestamp(next_ts).strftime("%H:%M:%S")
                if now >= next_ts:
                    if is_inbox:
                        # 接收夹任务的“定时执行”= 周期整理并分发一次（手动拖进接收夹的文件也能被收拾）。
                        monitor_last_run[name] = now
                        asyncio.create_task(_run_inbox_cron_import(name))
                    elif pending_offline_counts.get(name, 0) > 0:
                        monitor_last_run[name] = now
                        monitor_next_run[name] = datetime.fromtimestamp(
                            now + (cron_minutes * 60)
                        ).strftime("%H:%M:%S")
                        await write_monitor_log(
                            f"存在 {pending_offline_counts[name]} 个未完成的 115 离线导入任务，"
                            "本次定时扫描顺延至下载完成后自动触发",
                            "warn",
                        )
                    else:
                        queue_monitor_job(name, "cron")
            queue_ready_monitor_change_tasks(cfg=cfg)
            try:
                retried = retry_pending_manual_rescans(cfg)
                if retried.get("queued"):
                    logging.info("Queued %s pending auto-rescan directories", retried.get("queued"))
            except Exception:
                logging.exception("Failed to retry pending auto-rescan directories")
            if monitor_next_run != prev_next_runs:
                schedule_ui_state_push(0)
            await asyncio.sleep(5)

    last_subscription_run_cleanup_day = ""

    async def subscription_scheduler() -> None:
        nonlocal last_subscription_run_cleanup_day
        await asyncio.sleep(5)
        while True:
            now_dt = datetime.now()
            now_ts = now_dt.timestamp()
            cfg = get_config()
            # 运行记录保留策略：mode=days 时每天清一次过期记录；longterm 什么都不删。
            retention = normalize_subscription_run_retention(cfg.get("subscription_run_retention"))
            cleanup_day = now_dt.date().isoformat()
            if retention.get("mode") == "days" and cleanup_day != last_subscription_run_cleanup_day:
                try:
                    await asyncio.to_thread(
                        cleanup_subscription_runs,
                        scope="expired",
                        days=max(1, int(retention.get("days", 30) or 30)),
                    )
                except Exception:
                    logging.exception("Failed to clean expired subscription runs")
                last_subscription_run_cleanup_day = cleanup_day
            prev_next_runs = dict(subscription_next_run)
            tasks = [normalize_subscription_task(task or {}) for task in cfg.get("subscription_tasks", []) or []]
            active_names = {task.get("name", "") for task in tasks if task.get("name")}

            for dead_name in list(subscription_last_run.keys()):
                if dead_name not in active_names:
                    subscription_last_run.pop(dead_name, None)
                    subscription_next_run.pop(dead_name, None)
                    subscription_cooldown_until.pop(dead_name, None)

            for task in tasks:
                name = str(task.get("name", "")).strip()
                if not name:
                    continue
                if not task.get("enabled", True):
                    subscription_next_run.pop(name, None)
                    subscription_cooldown_until.pop(name, None)
                    continue

                # 已完结只认 TMDB 的明确标记（集数追平不算）：停止自动查询，手动运行仍可用。
                # 例外：TMDB 标记完结但本盘还差集（TMDB 集数落后 / 资源晚出），继续按间隔
                # 查询，否则最后一集会永远补不上（2026-11-25 用户实测 14 集只到 13 集）。
                if is_subscription_task_finished(task) and _subscription_finished_should_stop(task, name):
                    subscription_next_run.pop(name, None)
                    subscription_cooldown_until.pop(name, None)
                    continue

                window_meta = compute_subscription_schedule_window_meta(
                    weekdays=task.get("schedule_weekdays", []),
                    start_time=task.get("schedule_start_time", "00:00"),
                    end_time=task.get("schedule_end_time", "23:59"),
                    now=now_dt,
                )
                if not bool(window_meta.get("valid", False)):
                    subscription_next_run.pop(name, None)
                    subscription_cooldown_until.pop(name, None)
                    continue

                interval_minutes = normalize_subscription_schedule_interval_minutes(
                    task.get("schedule_interval_minutes", 120),
                    fallback=120,
                )
                interval_seconds = max(60, interval_minutes * 60)
                cooldown_mode = normalize_subscription_hit_cooldown_mode(task.get("hit_cooldown_mode", ""))
                if cooldown_mode == "off":
                    subscription_cooldown_until[name] = 0.0

                if name not in subscription_last_run:
                    state = load_subscription_task_state(name, task.get("media_type", "movie"))
                    last_run_at = parse_resource_datetime_to_timestamp(str(state.get("last_run_at", "") or "").strip())
                    subscription_last_run[name] = last_run_at if last_run_at > 0 else 0.0
                    last_hit_ts = parse_resource_datetime_to_timestamp(
                        str(state.get("last_success_at", "") or "").strip()
                    )
                    subscription_cooldown_until[name] = compute_subscription_cooldown_until(
                        now_ts=now_ts,
                        last_hit_ts=last_hit_ts,
                        task=task,
                    )

                if bool(window_meta.get("in_window", False)):
                    previous_run_ts = float(subscription_last_run.get(name, 0.0) or 0.0)
                    due_ts = compute_subscription_next_due_ts(
                        now_ts=now_ts,
                        last_run_ts=previous_run_ts,
                        interval_seconds=interval_seconds,
                        cooldown_until=float(subscription_cooldown_until.get(name, 0.0) or 0.0),
                    )
                    if now_ts >= due_ts and cooldown_mode != "off":
                        # 只有真正到期时才读一次库（每个间隔最多一次主键查询）：
                        # 上一轮命中会把 last_success_at 推后，冷却终点要跟着顺延。
                        state = load_subscription_task_state(name, task.get("media_type", "movie"))
                        last_hit_ts = parse_resource_datetime_to_timestamp(
                            str(state.get("last_success_at", "") or "").strip()
                        )
                        refreshed_until = compute_subscription_cooldown_until(
                            now_ts=now_ts,
                            last_hit_ts=last_hit_ts,
                            task=task,
                        )
                        subscription_cooldown_until[name] = refreshed_until
                        due_ts = compute_subscription_next_due_ts(
                            now_ts=now_ts,
                            last_run_ts=previous_run_ts,
                            interval_seconds=interval_seconds,
                            cooldown_until=refreshed_until,
                        )
                    if now_ts >= due_ts:
                        queue_subscription_job(name, "cron")
                        # 乐观占位：任务可能要排在其它任务之后才真正开始，
                        # 否则这期间每 5 秒都会重复判定到期、重复读库。
                        subscription_last_run[name] = now_ts
                        due_ts = now_ts + interval_seconds

                    display_ts = due_ts
                    active_end = window_meta.get("active_end")
                    active_end_ts = active_end.timestamp() if isinstance(active_end, datetime) else 0.0
                    if active_end_ts > 0 and due_ts >= active_end_ts:
                        next_window_start = window_meta.get("next_window_start")
                        if isinstance(next_window_start, datetime):
                            display_ts = max(due_ts, next_window_start.timestamp())
                    if display_ts > 0:
                        subscription_next_run[name] = format_subscription_schedule_next_run(
                            datetime.fromtimestamp(display_ts)
                        )
                    else:
                        subscription_next_run.pop(name, None)
                    continue

                next_window_start = window_meta.get("next_window_start")
                if isinstance(next_window_start, datetime):
                    subscription_next_run[name] = format_subscription_schedule_next_run(next_window_start)
                else:
                    subscription_next_run.pop(name, None)

            if subscription_next_run != prev_next_runs:
                schedule_ui_state_push(0)
            await asyncio.sleep(5)

    async def sign115_scheduler() -> None:
        await asyncio.sleep(8)
        while True:
            cfg = get_config()
            enabled = bool(cfg.get("sign115_enabled", False))
            cron_time = normalize_sign115_cron_time(cfg.get("sign115_cron_time", "09:00"))
            hour, minute = [int(part) for part in cron_time.split(":", 1)]
            now = datetime.now()
            today = now.strftime("%Y-%m-%d")
            scheduled_today = now.replace(hour=hour, minute=minute, second=0, microsecond=0)

            if enabled and str(cfg.get("cookie_115", "")).strip():
                if sign115_runtime.get("last_auto_date", "") != today and now >= scheduled_today:
                    sign115_runtime["last_auto_date"] = today
                    submit_background(run_sign115_job, "cron", label="sign115-cron")
            await asyncio.sleep(20)

    async def memory_housekeeper() -> None:
        await asyncio.sleep(MEMORY_HOUSEKEEPING_INTERVAL_SECONDS)
        while True:
            await asyncio.to_thread(prune_runtime_memory_caches)
            await asyncio.to_thread(cleanup_completed_monitor_change_events)
            await asyncio.to_thread(release_process_memory, "runtime-housekeeping")
            await asyncio.sleep(MEMORY_HOUSEKEEPING_INTERVAL_SECONDS)

    async def resource_jobs_housekeeper() -> None:
        await asyncio.sleep(5)
        while True:
            await asyncio.to_thread(_run_prune_step, prune_resource_jobs_if_due)
            await asyncio.sleep(RESOURCE_JOB_PRUNE_INTERVAL_SECONDS)

    asyncio.create_task(monitor_scheduler())
    asyncio.create_task(offline_completion_watcher())
    asyncio.create_task(subscription_offline_staging_cleanup_watcher())
    asyncio.create_task(cross_copy_staging_cleanup_watcher())
    asyncio.create_task(cross_copy_organize_watcher())
    asyncio.create_task(cross_copy_progress_watcher())
    asyncio.create_task(cross_copy_temp_cleanup_watcher())
    asyncio.create_task(jys_inventory_watcher())
    asyncio.create_task(subscription_scheduler())
    asyncio.create_task(sign115_scheduler())
    asyncio.create_task(memory_housekeeper())
    asyncio.create_task(resource_jobs_housekeeper())


@app.on_event("shutdown")
async def shutdown_background_runtime() -> None:
    stop_background_runtime()
