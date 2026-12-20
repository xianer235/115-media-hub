import asyncio
import logging
import os
import time

from ..background import submit_background
from ..core import *  # noqa: F401,F403
from ..db import db_connection
from ..memory import release_process_memory
from ..providers.registry import get_or_none as get_provider_or_none
from .monitor import queue_monitor_job


class ResourceJobCancelledError(RuntimeError):
    pass


RESOURCE_OFFLINE_LINK_TYPES = frozenset(("magnet", "ed2k"))
RESOURCE_OFFLINE_POLL_INTERVAL_SECONDS = max(
    10,
    min(600, int(os.environ.get("RESOURCE_OFFLINE_POLL_INTERVAL_SECONDS", 30) or 30)),
)
RESOURCE_OFFLINE_POLL_MAX_SECONDS = max(
    60,
    int(os.environ.get("RESOURCE_OFFLINE_POLL_MAX_SECONDS", 43200) or 43200),
)
RESOURCE_OFFLINE_POLL_MAX_PAGES = max(
    1,
    min(20, int(os.environ.get("RESOURCE_OFFLINE_POLL_MAX_PAGES", 5) or 5)),
)


def is_resource_offline_link_type(link_type: Any) -> bool:
    return str(link_type or "").strip().lower() in RESOURCE_OFFLINE_LINK_TYPES


def build_offline_job_identity(job: Dict[str, Any]) -> Dict[str, str]:
    """从任务链接提取可用于匹配 115 离线任务的哈希与规范化 URL。"""
    link_type = str(job.get("link_type", "") or "").strip().lower()
    link_url = str(job.get("link_url", "") or "").strip()
    task_hash = ""
    if link_type == "magnet":
        task_hash = extract_magnet_hash(link_url)
    elif link_type == "ed2k":
        task_hash = extract_ed2k_hash(link_url)
    return {
        "hash": str(task_hash or "").strip(),
        "url": link_url,
    }


def _pick_submit_offline_hash(response: Any) -> str:
    if not isinstance(response, dict):
        return ""
    direct = str(response.get("info_hash", "") or "").strip()
    if direct:
        return direct
    data = response.get("data")
    if isinstance(data, dict):
        return str(data.get("info_hash", "") or "").strip()
    return ""


def _match_115_offline_task(task: Dict[str, Any], job: Dict[str, Any]) -> str:
    """返回 exact（同任务且目录一致）、folder_mismatch（同链接但在其他目录）或空串（未匹配）。"""
    extra = job.get("extra") if isinstance(job.get("extra"), dict) else {}
    candidate_hash = str(extra.get("offline_task_hash", "") or "").strip().lower()
    if not candidate_hash:
        candidate_hash = str(build_offline_job_identity(job).get("hash", "") or "").strip().lower()
    candidate_url = str(
        extra.get("offline_url", "") or job.get("link_url", "") or ""
    ).strip().lower()
    task_hash = str(task.get("info_hash", "") or "").strip().lower()
    task_url = str(task.get("url", "") or "").strip().lower()
    identity_hit = False
    if candidate_hash and task_hash and candidate_hash == task_hash:
        identity_hit = True
    elif candidate_url and task_url and candidate_url == task_url:
        identity_hit = True
    elif candidate_hash and (candidate_hash in task_hash or candidate_hash in task_url):
        identity_hit = True
    if not identity_hit:
        return ""
    job_folder_id = str(job.get("folder_id", "") or "").strip()
    task_folder_id = str(task.get("wp_path_id", "") or "").strip()
    if job_folder_id and job_folder_id != "0" and task_folder_id and job_folder_id != task_folder_id:
        return "folder_mismatch"
    return "exact"


def _format_offline_bytes(value: Any) -> str:
    size = max(0, int(value or 0))
    if size >= 1024 * 1024 * 1024:
        return f"{size / (1024 * 1024 * 1024):.1f}GB"
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f}MB"
    if size >= 1024:
        return f"{size / 1024:.1f}KB"
    return f"{size}B"


def _offline_progress_detail(
    status: int,
    percent: float,
    size: int,
    task: Dict[str, Any],
    *,
    save_only: bool = False,
) -> str:
    percent_text = f"{max(0.0, min(100.0, percent)):.0f}%"
    if status == 2:
        return (
            "115 离线下载已完成（仅保存，不生成 STRM）"
            if save_only
            else "115 离线下载已完成，正在触发文件夹监控"
        )
    if status == -1:
        return f"115 离线任务失败（{str(task.get('name') or '未知任务').strip()}）"
    if status == 1:
        size_text = ""
        if size > 0:
            downloaded = int(round(size * max(0.0, min(100.0, percent)) / 100.0))
            size_text = f" · {_format_offline_bytes(downloaded)}/{_format_offline_bytes(size)}"
        return f"115 离线下载中（{percent_text}{size_text}）"
    return f"115 离线任务等待开始（{percent_text}）"


def _list_pending_offline_jobs_for_watch() -> List[Dict[str, Any]]:
    pending: List[Dict[str, Any]] = []
    for job in list_resource_jobs(limit=500):
        if str(job.get("status", "") or "").strip().lower() != "submitted":
            continue
        if not is_resource_offline_link_type(job.get("link_type", "")):
            continue
        extra = job.get("extra") if isinstance(job.get("extra"), dict) else {}
        save_only = bool(extra.get("save_only"))
        if not save_only:
            if not job.get("auto_refresh"):
                continue
            has_monitor = bool(str(job.get("monitor_task_name", "") or "").strip())
            if not has_monitor and not bool(extra.get("quick_import_inbox")):
                continue
        if str(job.get("last_triggered_at", "") or "").strip():
            continue
        if extra.get("offline_skip_wait"):
            continue
        pending.append(job)
    return pending


def pending_offline_job_counts_by_monitor() -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for job in _list_pending_offline_jobs_for_watch():
        task_name = str(job.get("monitor_task_name", "") or "").strip()
        if task_name:
            counts[task_name] = int(counts.get(task_name, 0) or 0) + 1
    return counts


def _mark_offline_job_skip(job: Dict[str, Any], detail: str) -> None:
    job_id = max(0, int(job.get("id", 0) or 0))
    if job_id <= 0:
        return
    extra = job.get("extra") if isinstance(job.get("extra"), dict) else {}
    extra["offline_skip_wait"] = 1
    update_resource_job(job_id, extra_json=safe_json_dumps(extra), status_detail=str(detail or "").strip())


def _apply_offline_timeout(job: Dict[str, Any], now_ts: float) -> None:
    extra = job.get("extra") if isinstance(job.get("extra"), dict) else {}
    started_ts = 0.0
    try:
        started_ts = float(extra.get("offline_poll_started_ts", 0) or 0)
    except (TypeError, ValueError):
        started_ts = 0.0
    if started_ts <= 0 or now_ts - started_ts < RESOURCE_OFFLINE_POLL_MAX_SECONDS:
        return
    job_id = max(0, int(job.get("id", 0) or 0))
    resource_id = max(0, int(job.get("resource_id", 0) or 0))
    detail = (
        f"超过 {RESOURCE_OFFLINE_POLL_MAX_SECONDS} 秒未确认 115 离线任务完成，"
        "已停止等待且不自动扫描（可手动刷新或重试）"
    )
    _mark_resource_job_failed(job_id, resource_id, detail)


async def _apply_offline_task_state(job: Dict[str, Any], task: Dict[str, Any]) -> None:
    job_id = max(0, int(job.get("id", 0) or 0))
    if job_id <= 0:
        return
    resource_id = max(0, int(job.get("resource_id", 0) or 0))
    status = int(task.get("status", 0) or 0)
    percent = float(task.get("percent", 0) or 0)
    size = max(0, int(task.get("size", 0) or 0))
    extra = job.get("extra") if isinstance(job.get("extra"), dict) else {}
    save_only = bool(extra.get("save_only"))

    if status == 2:
        _offline_progress_write_state.pop(job_id, None)
        extra.update(
            {
                "offline_status": 2,
                "offline_percent": 100.0,
                "offline_downloaded": size,
                "offline_total": size,
            }
        )
        if save_only:
            # 仅保存：不绑定监控任务，也不生成 STRM；离线完成即收口，不再触发刷新。
            update_resource_job(
                job_id,
                extra_json=safe_json_dumps(extra),
                status="completed",
                status_detail="115 离线下载已完成（仅保存，不生成 STRM）",
                last_triggered_at=now_text(),
                finished_at=now_text(),
            )
            if resource_id > 0:
                try:
                    with db_connection() as conn:
                        update_resource_item_status(conn, resource_id, "completed")
                        conn.commit()
                except Exception:
                    logging.warning("failed to mark save-only resource item completed: resource=%s", resource_id)
            return
        completion_detail = (
            "115 离线下载已完成，正在触发接收夹整理"
            if bool(extra.get("quick_import_inbox"))
            else "115 离线下载已完成，正在触发文件夹监控"
        )
        update_resource_job(
            job_id,
            extra_json=safe_json_dumps(extra),
            status_detail=completion_detail,
        )
        offline_folder_hint = ""
        try:
            cfg = get_config()
            provider = get_provider_or_none("115")
            cookie = provider.get_cookie(cfg) if provider else ""
            offline_folder_hint = await asyncio.to_thread(
                resolve_offline_download_folder_hint,
                provider,
                cookie,
                str(job.get("folder_id", "") or "").strip(),
                str(task.get("name", "") or "").strip(),
            )
        except Exception:
            offline_folder_hint = ""
        job_extra = job.get("extra") if isinstance(job.get("extra"), dict) else {}
        if bool(job_extra.get("quick_import_inbox")):
            # 落点在接收夹：登记一次整理请求（整理在工作线程里串行执行），
            # 不再触发监控刷新，也不阻塞离线轮询。
            from . import quick_import as quick_import_service

            offline_inbox_task_name = str(
                job.get("inbox_task_name", "") or job_extra.get("inbox_task_name", "") or ""
            ).strip()
            try:
                quick_import_service.notify_quick_import(
                    "offline",
                    source_ref=f"resource:{job_id}",
                    task_name=offline_inbox_task_name,
                )
            except Exception as exc:
                _mark_resource_job_failed(job_id, resource_id, f"115 已完成，但快捷导入失败：{exc}")
                return
            update_resource_job(
                job_id,
                status="completed",
                status_detail="115 离线下载已完成，已登记接收夹整理（后台串行执行）",
                last_triggered_at=now_text(),
                finished_at=now_text(),
            )
            return
        try:
            if offline_folder_hint:
                await trigger_resource_job_refresh(
                    job_id,
                    reason="auto",
                    offline_folder_name=offline_folder_hint,
                )
            else:
                await trigger_resource_job_refresh(job_id, reason="auto")
        except Exception as exc:
            _mark_resource_job_failed(job_id, resource_id, f"115 已完成，但触发监控失败：{exc}")
        return

    if status == -1:
        _offline_progress_write_state.pop(job_id, None)
        _mark_resource_job_failed(
            job_id,
            resource_id,
            _offline_progress_detail(status, percent, size, task, save_only=save_only),
        )
        return

    now_ts = time.time()
    last_percent, last_written_ts = _offline_progress_write_state.get(job_id, (None, 0.0))
    percent_changed = last_percent is None or abs(percent - float(last_percent)) >= 1.0
    interval_elapsed = now_ts - float(last_written_ts or 0) >= 60
    if not (percent_changed or interval_elapsed):
        return
    _offline_progress_write_state[job_id] = (percent, now_ts)
    downloaded = int(round(size * max(0.0, min(100.0, percent)) / 100.0)) if size > 0 else 0
    extra.update(
        {
            "offline_status": status,
            "offline_percent": max(0.0, min(100.0, percent)),
            "offline_downloaded": downloaded,
            "offline_total": size,
        }
    )
    update_resource_job(
        job_id,
        extra_json=safe_json_dumps(extra),
        status_detail=_offline_progress_detail(status, percent, size, task, save_only=save_only),
    )


_offline_watch_running = False
_offline_progress_write_state: Dict[int, Tuple[float, float]] = {}


async def poll_offline_resource_jobs_once() -> None:
    """单轮：查询 115 离线任务列表，按状态推进等待中的磁力/电驴任务。"""
    global _offline_watch_running
    if _offline_watch_running:
        return
    _offline_watch_running = True
    try:
        jobs = _list_pending_offline_jobs_for_watch()
        active_job_ids = {max(0, int(job.get("id", 0) or 0)) for job in jobs}
        for stale_job_id in list(_offline_progress_write_state.keys()):
            if stale_job_id not in active_job_ids:
                _offline_progress_write_state.pop(stale_job_id, None)
        if not jobs:
            return
        cfg = get_config()
        provider = get_provider_or_none("115")
        if not provider or not provider.supports_offline:
            return
        cookie = provider.get_cookie(cfg)
        if not cookie:
            return
        query = getattr(provider, "query_offline_tasks", None)
        if not query:
            return

        now_ts = time.time()
        eligible: List[Dict[str, Any]] = []
        for job in jobs:
            extra = job.get("extra") if isinstance(job.get("extra"), dict) else {}
            started_ts = 0.0
            try:
                started_ts = float(extra.get("offline_poll_started_ts", 0) or 0)
            except (TypeError, ValueError):
                started_ts = 0.0
            delay_seconds = max(0, int(job.get("refresh_delay_seconds", 0) or 0))
            if started_ts > 0 and delay_seconds > 0 and now_ts < started_ts + delay_seconds:
                continue
            eligible.append(job)
        if not eligible:
            return

        matched_tasks: Dict[int, Dict[str, Any]] = {}
        matched_jobs: Set[int] = set()
        page = 1
        page_count = 1
        while page <= page_count and page <= RESOURCE_OFFLINE_POLL_MAX_PAGES:
            try:
                result = await asyncio.wait_for(asyncio.to_thread(query, cookie, page), timeout=60)
            except Exception:
                break
            result_dict = result if isinstance(result, dict) else {}
            tasks = result_dict.get("tasks") or []
            page_count = max(1, min(20, int(result_dict.get("page_count", page_count) or 1)))
            for job in eligible:
                job_id = max(0, int(job.get("id", 0) or 0))
                if job_id in matched_jobs:
                    continue
                for task in tasks:
                    if not isinstance(task, dict):
                        continue
                    match = _match_115_offline_task(task, job)
                    if match == "folder_mismatch":
                        _mark_offline_job_skip(
                            job,
                            "在 115 找到同链接任务，但目标目录不同（可能已存在于其他目录），"
                            "不自动等待与扫描；可手动触发刷新",
                        )
                        matched_jobs.add(job_id)
                        break
                    if match == "exact":
                        matched_tasks[job_id] = task
                        matched_jobs.add(job_id)
                        break
            if len(matched_jobs) >= len(eligible):
                break
            page += 1

        for job in eligible:
            job_id = max(0, int(job.get("id", 0) or 0))
            task = matched_tasks.get(job_id)
            if task:
                await _apply_offline_task_state(job, task)
            else:
                _apply_offline_timeout(job, now_ts)
    finally:
        _offline_watch_running = False


async def offline_completion_watcher() -> None:
    await asyncio.sleep(5)
    while True:
        try:
            await poll_offline_resource_jobs_once()
        except Exception as exc:
            logging.warning("offline completion watcher poll failed: %s", exc)
        await asyncio.sleep(RESOURCE_OFFLINE_POLL_INTERVAL_SECONDS)


def _get_resource_offline_provider(job: Dict[str, Any], cfg: Dict[str, Any]):
    extra = job.get("extra") if isinstance(job.get("extra"), dict) else safe_json_loads(job.get("extra_json"), {})
    provider_name = str(
        extra.get("offline_provider", "")
        or extra.get("magnet_provider", "")
        or normalize_magnet_provider((cfg or {}).get("default_magnet_provider", "115"))
    ).strip().lower()
    provider = get_provider_or_none(provider_name)
    if not provider:
        raise RuntimeError("离线下载网盘配置无效")
    if not provider.supports_offline:
        raise RuntimeError(f"{provider.label} 暂不支持离线下载")
    return provider


def _mark_resource_job_failed(job_id: int, resource_id: int, detail: str) -> None:
    fail_detail = str(detail or "资源导入失败").strip() or "资源导入失败"
    update_resource_job(job_id, status="failed", status_detail=fail_detail, finished_at=now_text())
    if resource_id > 0:
        with db_connection() as conn:
            update_resource_item_status(conn, resource_id, "failed")
            conn.commit()


def _build_retry_resource_from_job(job: Dict[str, Any]) -> Dict[str, Any]:
    payload = job if isinstance(job, dict) else {}
    resource_id = max(0, int(payload.get("resource_id", 0) or 0))
    resource = get_resource_item(resource_id) if resource_id > 0 else {}
    if resource and str(resource.get("link_url", "")).strip():
        return resource
    extra = payload.get("extra") if isinstance(payload.get("extra"), dict) else {}
    snapshot = payload.get("_snapshot") if isinstance(payload.get("_snapshot"), dict) else {}
    source_extra = {}
    for key in ("source_url", "source_resource_title", "source_page_title"):
        value = str(snapshot.get(key, "") or extra.get(key, "") or "").strip()
        if value:
            source_extra[key] = value
    return {
        "id": resource_id,
        "title": str(payload.get("title", "") or "").strip() or f"资源#{resource_id or '--'}",
        "link_url": str(payload.get("link_url", "") or "").strip(),
        "link_type": str(payload.get("link_type", "") or "").strip(),
        "message_url": str(
            payload.get("message_url", "")
            or snapshot.get("message_url", "")
            or snapshot.get("source_url", "")
            or ""
        ).strip(),
        "source_post_id": str(payload.get("source_post_id", "") or "").strip(),
        "extra": {
            "source_post_id": str(payload.get("source_post_id", "") or "").strip(),
            "receive_code": str(extra.get("receive_code", "") or "").strip(),
            **source_extra,
        },
    }


def _get_share_receive_provider_by_link_type(link_type: str):
    try:
        from ..providers.registry import get_by_link_type as _registry_get_by_link_type

        provider = _registry_get_by_link_type(link_type)
        if provider and provider.supports_share_receive:
            return provider
    except Exception:
        return None
    return None


def _build_resource_job_selected_entries(selection: Dict[str, Any]) -> List[Dict[str, Any]]:
    normalized = normalize_share_selection_meta(selection or {})
    entries = normalized.get("selected_entries", []) if isinstance(normalized.get("selected_entries"), list) else []
    if entries:
        return [entry for entry in entries if isinstance(entry, dict)]
    selected_ids = normalized.get("selected_ids", []) if isinstance(normalized.get("selected_ids"), list) else []
    return [{"id": str(entry_id).strip()} for entry_id in selected_ids if str(entry_id or "").strip()]


def _submit_provider_share_receive_job(
    provider: Any,
    cookie: str,
    link_url: str,
    raw_text: str,
    folder_id: str,
    receive_code: str,
    selection: Dict[str, Any],
) -> Dict[str, Any]:
    selected_entries = _build_resource_job_selected_entries(selection)
    selected_ids = [
        str(entry.get("id", "")).strip()
        for entry in selected_entries
        if isinstance(entry, dict) and str(entry.get("id", "")).strip()
    ]
    share_payload = provider.resolve_share_payload(cookie, link_url, raw_text, receive_code)
    receive_payload = provider.prepare_share_receive(cookie, share_payload, folder_id)
    receive_payload["url"] = str(share_payload.get("url", "") or link_url).strip()
    receive_payload["raw_text"] = raw_text
    receive_payload["receive_code"] = str(share_payload.get("receive_code", "") or receive_code).strip()
    receive_payload["target_cid"] = folder_id
    receive_payload["selected_ids"] = selected_ids
    receive_payload["selected_entries"] = selected_entries

    if not selected_entries:
        snapshot = provider.list_share_entries(cookie, share_payload, "0", 0, 200)
        snapshot_entries = snapshot.get("entries", []) if isinstance(snapshot.get("entries"), list) else []
        selected_entries = [entry for entry in snapshot_entries if isinstance(entry, dict)]
        selected_ids = [
            str(entry.get("id", "")).strip()
            for entry in selected_entries
            if str(entry.get("id", "")).strip()
        ]
        receive_payload["selected_ids"] = selected_ids
        receive_payload["selected_entries"] = selected_entries
        if selected_ids:
            receive_payload["selection"] = merge_share_selection_meta(
                receive_payload.get("selection", {}),
                {
                    "selected_ids": selected_ids,
                    "selected_entries": selected_entries,
                    "share_root_title": str(snapshot.get("share_title", "") or "").strip(),
                },
            )

    return provider.submit_share_receive(cookie, receive_payload, selected_entries)


# 落地等待按片轮询：片越短取消越灵敏；每片不低于 5 秒，因为
# wait_quark_share_save_task 内部对 timeout 有 5 秒下限，传更小的值没意义。
RESOURCE_SHARE_LANDING_POLL_CHUNK_SECONDS = 15


def _share_landing_expected_keys(expected: Any) -> List[Dict[str, Any]]:
    """把「勾选了哪些条目」整理成比对用的键：名字 + 大小 + 是否文件夹。"""
    keys: List[Dict[str, Any]] = []
    for entry in expected if isinstance(expected, list) else []:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name", "") or "").strip()
        if not name:
            continue
        try:
            size = max(0, int(entry.get("size", 0) or 0))
        except (TypeError, ValueError):
            size = 0
        keys.append({"name": name, "size": size, "is_dir": bool(entry.get("is_dir", False))})
    return keys


async def _share_landing_seen_in_target(
    provider: Any,
    cookie: str,
    target_cid: str,
    expected: Any,
) -> bool:
    """查一次目标目录，确认勾选的条目是否真的出现了。

    任务查询超时不等于没落地（任务状态接口也会抽风），所以超时前拿目录做一次实锤。
    大小只在两边都知道时比对：文件夹的 size 常常是 0。
    """
    wanted = _share_landing_expected_keys(expected)
    normalized_cid = str(target_cid or "").strip()
    if not wanted or not normalized_cid:
        return False
    try:
        listed = await asyncio.to_thread(provider.list_entries, cookie, normalized_cid)
    except Exception:
        return False
    offered: Dict[Tuple[str, bool], int] = {}
    for item in listed if isinstance(listed, list) else []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "") or "").strip()
        if not name:
            continue
        try:
            size = max(0, int(item.get("size", 0) or 0))
        except (TypeError, ValueError):
            size = 0
        offered[(name, bool(item.get("is_dir", False)))] = size
    for item in wanted:
        key = (item["name"], bool(item["is_dir"]))
        if key not in offered:
            return False
        actual_size = offered[key]
        if int(item["size"] or 0) > 0 and actual_size > 0 and actual_size != int(item["size"]):
            return False
    return True


async def _wait_share_receive_landing(
    *,
    provider: Any,
    cookie: str,
    bundle: Any,
    target_cid: str,
    expected: Any,
    total_timeout: float,
    ensure_not_cancelled: Any = None,
) -> Dict[str, Any]:
    """等「分享转存」的文件真正落到目标目录。

    夸克的 save 接口只提交异步任务，文件要过几秒（整目录分享可能几十秒）才出现；
    以前提交完立刻标「已完成」，用户去翻目录是空的，只能当成失败。这里等到任务
    确认完成；查询超时前再查一次目标目录，避免任务接口抽风导致误判。

    115 这类同步接口没有 wait_share_save，直接返回「不需要等」，行为不变。
    """
    wait_fn = getattr(provider, "wait_share_save", None)
    if not callable(wait_fn):
        return {"supported": False, "confirmed": True, "skipped": True, "reason": "sync_provider"}
    budget = max(0.05, float(total_timeout or 0))
    chunk_cap = max(0.05, float(RESOURCE_SHARE_LANDING_POLL_CHUNK_SECONDS or 15))
    started = time.monotonic()
    deadline = started + budget
    last_status = 0
    last_reason = ""
    while True:
        if callable(ensure_not_cancelled):
            ensure_not_cancelled("等待转存落地")
        remaining = deadline - time.monotonic()
        chunk = min(chunk_cap, max(0.05, remaining))
        try:
            outcome = await asyncio.wait_for(
                asyncio.to_thread(wait_fn, cookie, bundle, chunk),
                timeout=chunk + 5,
            )
        except asyncio.TimeoutError:
            outcome = {"ok": False, "status": 0, "reason": "查询转存任务超时"}
        except Exception as exc:  # noqa: BLE001 - 查询失败不该把导入直接判失败
            outcome = {"ok": False, "status": 0, "reason": str(exc)}
        payload = outcome if isinstance(outcome, dict) else {}
        last_status = int(payload.get("status", 0) or 0)
        last_reason = str(payload.get("reason", "") or "").strip()
        elapsed = round(time.monotonic() - started, 1)
        if bool(payload.get("ambiguous")):
            # 网盘没给任务 id，查不到状态：改成「隔一段查一次目标目录」。
            # 既不能当成功（目录可能还是空的），也不能空转（每次都立即返回）。
            if await _share_landing_seen_in_target(provider, cookie, target_cid, expected):
                return {
                    "supported": True,
                    "confirmed": True,
                    "skipped": False,
                    "status": last_status,
                    "elapsed": elapsed,
                    "reason": last_reason,
                    "directory_confirmed": True,
                }
            if time.monotonic() >= deadline:
                break
            await asyncio.sleep(min(chunk, max(0.05, deadline - time.monotonic())))
            continue
        if bool(payload.get("ok")):
            return {
                "supported": True,
                "confirmed": True,
                "skipped": False,
                "status": last_status,
                "elapsed": elapsed,
                "reason": last_reason,
            }
        if last_status == 3:
            # 转存任务报失败时，目录里可能已经有部分文件落地（夸克的 status==3
            # 常是「某个文件失败」而非整批失败）。先复核目标目录再决定，避免把
            # 已经转存进来的文件误判成「整体失败」，用户重试后在目录里堆出重复。
            if await _share_landing_seen_in_target(provider, cookie, target_cid, expected):
                return {
                    "supported": True,
                    "confirmed": True,
                    "skipped": False,
                    "status": last_status,
                    "elapsed": elapsed,
                    "reason": last_reason,
                    "directory_confirmed": True,
                }
            return {
                "supported": True,
                "confirmed": False,
                "failed": True,
                "skipped": False,
                "status": last_status,
                "elapsed": elapsed,
                "reason": last_reason or "对方网盘转存任务失败",
            }
        if time.monotonic() >= deadline:
            break
    elapsed = round(time.monotonic() - started, 1)
    if await _share_landing_seen_in_target(provider, cookie, target_cid, expected):
        return {
            "supported": True,
            "confirmed": True,
            "skipped": False,
            "status": last_status,
            "elapsed": elapsed,
            "reason": last_reason,
            "directory_confirmed": True,
        }
    return {
        "supported": True,
        "confirmed": False,
        "skipped": False,
        "status": last_status,
        "elapsed": elapsed,
        "reason": last_reason or "等待落地超时",
    }


async def cancel_resource_job(job_id: int, reason: str = "manual") -> Dict[str, Any]:
    job = get_resource_job(job_id, include_private=True)
    if not job:
        raise RuntimeError("资源任务不存在")
    status = str(job.get("status", "") or "").strip().lower()
    if status == "completed":
        raise RuntimeError("任务已完成，无需取消")

    with resource_job_lock:
        resource_job_cancel_requested.add(job_id)
        resource_refresh_pending.discard(job_id)
        resource_id = max(0, int(job.get("resource_id", 0) or 0))
        running_now = job_id in resource_job_running
    if status == "failed":
        return {"ok": True, "status": "already_failed", "running": running_now}

    detail = "已手动取消导入任务"
    if running_now:
        detail = "已手动取消导入任务，等待当前步骤结束"
    if str(reason or "").strip() and str(reason).strip().lower() != "manual":
        detail += f"（{reason}）"
    _mark_resource_job_failed(job_id, resource_id, detail)
    # 跨盘保存任务：取消导入时一并取消还没跑完的跨盘复制任务，别让后台继续搬文件。
    job_extra = job.get("extra") if isinstance(job.get("extra"), dict) else {}
    cross_copy_ids = job_extra.get("cross_copy_job_ids") if isinstance(job_extra.get("cross_copy_job_ids"), list) else []
    if cross_copy_ids:
        try:
            from . import cross_copy_jobs as cross_copy_jobs_service

            for cc_job_id in cross_copy_ids:
                try:
                    cross_copy_jobs_service.cancel_cross_copy_job(int(cc_job_id))
                except Exception:
                    continue
        except Exception:
            logging.warning("failed to cancel linked cross-copy jobs for resource job %s", job_id)
    return {"ok": True, "status": "cancelled", "running": running_now}


async def retry_resource_job(job_id: int, reason: str = "manual") -> Dict[str, Any]:
    job = get_resource_job(job_id, include_private=True)
    if not job:
        raise RuntimeError("资源任务不存在")
    status = str(job.get("status", "") or "").strip().lower()
    if status in ("pending", "running", "submitted"):
        if job_id in resource_job_running:  # GIL protects single set membership check
            raise RuntimeError("任务仍在执行，请先取消后再重试")
        await cancel_resource_job(job_id, reason="retry")

    resource = _build_retry_resource_from_job(job)
    if not str(resource.get("link_url", "")).strip():
        raise RuntimeError("原任务缺少可导入链接，无法重试")

    link_type = resolve_resource_link_type(resource.get("link_type", ""), resource.get("link_url", ""))
    job_extra = job.get("extra") if isinstance(job.get("extra"), dict) else {}
    payload = {
        "folder_id": str(job.get("folder_id", "") or "").strip(),
        "savepath": normalize_relative_path(job.get("savepath", "")),
        "sharetitle": normalize_relative_path(job.get("sharetitle", "")),
        "monitor_task_name": str(job.get("monitor_task_name", "") or "").strip(),
        "refresh_delay_seconds": max(0, int(job.get("refresh_delay_seconds", 0) or 0)),
        "auto_refresh": bool(job.get("auto_refresh")),
        "extra": {},
    }
    for key in (
        "job_source",
        "webhook_task_name",
        "refresh_target_type",
        "offline_provider",
        "offline_provider_label",
        "magnet_provider",
        "magnet_provider_label",
        "source_url",
        "source_resource_title",
        "source_page_title",
        "cross_copy_target_provider",
        "cross_copy_target_label",
    ):
        value = str(job_extra.get(key, "") or "").strip()
        if value:
            payload["extra"][key] = value
    if not payload["extra"]:
        payload.pop("extra", None)
    if not payload["savepath"]:
        raise RuntimeError("原任务保存路径为空，无法重试")
    if _get_share_receive_provider_by_link_type(link_type):
        payload["share_selection"] = normalize_share_selection_meta(job_extra)
        snapshot = job.get("_snapshot", {}) if isinstance(job.get("_snapshot"), dict) else {}
        receive_code = normalize_receive_code(
            str(snapshot.get("receive_code", "") or job_extra.get("receive_code", "")).strip()
        )
        if receive_code:
            payload["receive_code"] = receive_code

    new_job_id = create_resource_job(resource, payload)
    if status == "failed":
        update_resource_job(job_id, status_detail=f"已创建重试任务 #{new_job_id}（{reason}）")
    resource_job_cancel_requested.discard(new_job_id)
    submit_background(run_resource_job, new_job_id, label="resource-job-retry")
    return {"ok": True, "job_id": new_job_id}


async def run_offline_resource_job_batch(
    job_ids: List[int],
    *,
    provider_name: str,
    savepath: str,
    create_folder: bool,
    folder_id: str = "",
) -> None:
    normalized_job_ids = [max(0, int(job_id or 0)) for job_id in (job_ids or [])]
    normalized_job_ids = [job_id for job_id in normalized_job_ids if job_id > 0]
    if not normalized_job_ids:
        return
    try:
        cfg = get_config()
        provider = get_provider_or_none(str(provider_name or "").strip().lower())
        if not provider or not provider.supports_offline:
            raise RuntimeError("离线下载网盘配置无效")
        cookie = provider.get_cookie(cfg)
        if not cookie:
            raise RuntimeError(f"请先在参数配置中填写 {provider.label} 认证信息")

        target_folder_id = str(folder_id or "").strip()
        if not target_folder_id:
            prepare_folder = provider.ensure_folder_id_by_path if create_folder else provider.resolve_folder_id_by_path
            target_folder_id = await asyncio.wait_for(
                asyncio.to_thread(prepare_folder, cookie, normalize_relative_path(savepath)),
                timeout=min(max(10, int(RESOURCE_IMPORT_TIMEOUT_SECONDS or 90)), 60),
            )
            target_folder_id = str(target_folder_id or "").strip()
        if not target_folder_id:
            raise RuntimeError("未获取到目标文件夹 ID")

        for job_id in normalized_job_ids:
            update_resource_job(
                job_id,
                folder_id=target_folder_id,
                status="pending",
                status_detail=f"目标目录已准备，等待提交到 {provider.label}",
            )
        for job_id in normalized_job_ids:
            await run_resource_job(job_id)
    except Exception as exc:
        detail = f"批量目标目录准备失败：{exc}"
        for job_id in normalized_job_ids:
            job = get_resource_job(job_id, include_private=True)
            resource_id = max(0, int((job or {}).get("resource_id", 0) or 0))
            _mark_resource_job_failed(job_id, resource_id, detail)


async def _run_quick_import_after_delay(delay_seconds: int, task_name: str = "") -> None:
    """按导入任务配置的延迟等待后登记一次接收夹整理（分享转存落盘需要一点时间时用）。"""
    wait_seconds = max(0, int(delay_seconds or 0))
    if wait_seconds > 0:
        await asyncio.sleep(wait_seconds)
    from . import quick_import as quick_import_service

    try:
        quick_import_service.notify_quick_import("import", task_name=str(task_name or "").strip())
    except Exception as exc:
        logging.warning("quick import after import finished failed: %s", exc)


async def trigger_resource_job_refresh(
    job_id: int,
    reason: str = "manual",
    *,
    offline_folder_name: str = "",
) -> Dict[str, Any]:
    job = get_resource_job(job_id, include_private=True)
    if not job:
        raise RuntimeError("资源任务不存在")
    if not job.get("monitor_task_name"):
        raise RuntimeError("未绑定文件夹监控任务")
    if str(job.get("last_triggered_at", "")).strip():
        return {"ok": True, "status": "already"}
    cfg = get_config()
    if not any(task.get("name") == job.get("monitor_task_name") for task in cfg.get("monitor_tasks", [])):
        raise RuntimeError("绑定的文件夹监控任务已不存在")

    payload = {
        "savepath": job.get("savepath", ""),
        "sharetitle": job.get("sharetitle", ""),
        "title": job.get("title", ""),
    }
    job_extra = job.get("extra") if isinstance(job.get("extra"), dict) else safe_json_loads(job.get("extra_json"), {})
    if (
        str(reason or "").strip().lower() == "auto"
        and str(job.get("job_source", "") or job_extra.get("job_source", "") or "").strip() == "subscription_auto"
    ):
        subscription_run_id = str(job_extra.get("subscription_run_id", "") or "").strip()
        if subscription_run_id:
            payload["subscription_run_id"] = subscription_run_id
            subscription_task_name = str(job_extra.get("subscription_task_name", "") or "").strip()
            if subscription_task_name:
                payload["subscription_task_name"] = subscription_task_name
    refresh_target_type = str(job.get("refresh_target_type", "") or "").strip()
    if refresh_target_type:
        payload["refresh_target_type"] = refresh_target_type
    offline_folder = normalize_relative_path(str(offline_folder_name or "").strip())
    if offline_folder and not payload["sharetitle"]:
        # 磁力/电驴多文件种子会按种子名建文件夹：把实际下载文件夹作为精确刷新子目录，
        # 避免 savepath 等于监控根目录时退化成全任务扫描。
        payload["sharetitle"] = offline_folder
        payload["refresh_target_type"] = "folder"
    status = queue_monitor_job(str(job["monitor_task_name"]).strip(), "resource", payload)
    update_resource_job(
        job_id,
        status="completed",
        status_detail=f"已触发监控任务：{job['monitor_task_name']} ({status}) [{reason}]",
        last_triggered_at=now_text(),
        finished_at=now_text(),
    )
    resource_id = int(job.get("resource_id", 0) or 0)
    if resource_id > 0:
        with db_connection() as conn:
            update_resource_item_status(conn, resource_id, "completed")
            conn.commit()
    return {"ok": True, "status": status}


def resolve_offline_download_folder_hint(
    provider: Any,
    cookie: str,
    folder_id: str,
    task_name: str,
) -> str:
    """离线任务完成后，按种子名在保存目录里定位实际下载文件夹（无则返回空）。"""
    normalized_name = str(task_name or "").strip()
    if not normalized_name or not provider or not cookie:
        return ""
    normalized_folder_id = str(folder_id or "0").strip() or "0"
    try:
        entries = provider.list_entries(cookie, normalized_folder_id)
    except Exception:
        return ""
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        if bool(entry.get("is_dir", False)) and str(entry.get("name", "") or "").strip() == normalized_name:
            return normalized_name
    return ""


async def schedule_resource_job_refresh(job_id: int) -> None:
    with resource_job_lock:
        if job_id in resource_refresh_pending:
            return
        resource_refresh_pending.add(job_id)
    try:
        job = get_resource_job(job_id, include_private=True)
        if not job or not job.get("auto_refresh"):
            return
        delay_seconds = max(0, int(job.get("refresh_delay_seconds", 0) or 0))
        if delay_seconds > 0:
            await asyncio.sleep(delay_seconds)
        fresh_job = get_resource_job(job_id, include_private=True)
        if not fresh_job or str(fresh_job.get("last_triggered_at", "")).strip():
            return
        try:
            await trigger_resource_job_refresh(job_id, reason="auto")
        except Exception as exc:
            update_resource_job(job_id, status="failed", status_detail=str(exc), finished_at=now_text())
    finally:
        with resource_job_lock:
            resource_refresh_pending.discard(job_id)


async def _run_resource_cross_copy_save(
    *,
    job: Dict[str, Any],
    job_id: int,
    resource_id: int,
    resource: Dict[str, Any],
    share_provider: Any,
    provider_cookie: str,
    share_url: str,
    receive_code: str,
    job_extra: Dict[str, Any],
    job_selection: Dict[str, Any],
    target_provider: Any,
    target_cookie: str,
    folder_id: str,
    target_label: str,
    ensure_not_cancelled: Any = None,
) -> None:
    """分享跨盘保存：先转存到源网盘中转目录，再创建跨盘复制任务搬到目标网盘。

    目前支持夸克、阿里云盘作为源盘（两者都走网页会话的分享转存接口；
    115 分享直接转存即可，不需要中转）。中转目录按资源任务单独建
    （``跨盘中转/资源转存-<job_id>``），不与订阅补源共用，
    这样用户勾了哪些条目就只转存哪些，复制完由跨盘任务删掉对应中转副本。
    资源任务本身先落 ``submitted``，等全部跨盘复制任务结束后由 ``cross_copy_jobs``
    统一回写完成 / 失败。
    """
    from . import cross_copy_jobs as cross_copy_jobs_service
    from . import subscription_cross_copy as subscription_cross_copy_service

    source_label = str(getattr(share_provider, "label", "") or share_provider.name).strip()
    if str(getattr(share_provider, "name", "") or "").strip().lower() not in ("quark", "aliyun"):
        raise RuntimeError(f"{source_label} 分享暂不支持跨盘保存")
    savepath = str(job.get("savepath", "") or "").strip()
    selected_entries = [
        entry
        for entry in (job_selection.get("selected_entries") or [])
        if isinstance(entry, dict)
        and str(entry.get("id", "") or "").strip()
        and str(entry.get("name", "") or "").strip()
    ]
    staging_rel_path = f"{subscription_cross_copy_service.CROSS_COPY_STAGING_ROOT}/资源转存-{job_id}"
    if callable(ensure_not_cancelled):
        ensure_not_cancelled("中转转存前")

    try:
        staged = await asyncio.to_thread(
            subscription_cross_copy_service._stage_share_to_quark,
            share_provider,
            provider_cookie,
            share_url,
            receive_code,
            staging_rel_path,
            share_payload=None,
            selected_entries=selected_entries or None,
        )
    except Exception as exc:  # noqa: BLE001 - 统一翻成用户能懂的失败原因
        raise RuntimeError(f"{source_label}中转转存失败：{exc}") from exc

    if callable(ensure_not_cancelled):
        ensure_not_cancelled("中转转存后")

    staged_items: List[Dict[str, Any]] = []
    if isinstance(staged, dict):
        for key in ("folders", "files"):
            for item in staged.get(key) or []:
                if (
                    isinstance(item, dict)
                    and str(item.get("id", "") or "").strip()
                    and str(item.get("name", "") or "").strip()
                ):
                    staged_items.append(item)
    if not staged_items:
        raise RuntimeError(f"转存到{source_label}中转后没有可复制的条目")

    title_base = str(job.get("title", "") or resource.get("title", "") or "").strip() or f"资源导入 #{job_id}"
    cross_copy_ids: List[int] = []
    for item in staged_items:
        name = str(item.get("name", "") or "").strip()
        is_dir = bool(item.get("is_dir", False))
        try:
            size = max(0, int(item.get("size", 0) or 0))
        except (TypeError, ValueError):
            size = 0
        try:
            cc_job_id = cross_copy_jobs_service.create_cross_copy_job(
                title=f"{title_base} / {name}" if len(staged_items) > 1 else title_base,
                source_provider=share_provider.name,
                target_provider=target_provider.name,
                source_file_id=str(item.get("id", "") or "").strip(),
                target_dir_id=str(folder_id or "").strip(),
                target_savepath=savepath,
                source_path=f"/{staging_rel_path}/{name}",
                filename=name,
                file_size=size,
                source_mode="save_first",
                source_share_url=share_url,
                origin="resource_share",
                origin_ref=f"resource:{job_id}",
                source_is_dir=is_dir,
            )
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"创建跨盘复制任务失败：{exc}") from exc
        cross_copy_ids.append(cc_job_id)

    monitor_task_name = str(job.get("monitor_task_name", "") or "").strip()
    quick_import_inbox = bool(job_extra.get("quick_import_inbox"))
    ids_text = "、".join(f"#{item}" for item in cross_copy_ids[:5])
    if len(cross_copy_ids) > 5:
        ids_text += f" 等 {len(cross_copy_ids)} 个"
    detail = f"已转存到{source_label}中转，正在跨盘复制到{target_label}（跨盘复制任务 {ids_text}）"
    if monitor_task_name:
        detail += f"；复制完成后触发监控任务（{monitor_task_name}）"
    elif quick_import_inbox:
        detail += "；复制完成后自动整理接收夹"
    else:
        detail += "；未纳入文件夹监控，不会自动生成 STRM"

    merged_extra = merge_json_object(
        job_extra if isinstance(job_extra, dict) else {},
        {
            "cross_copy_target_provider": target_provider.name,
            "cross_copy_target_label": target_label,
            "cross_copy_job_ids": cross_copy_ids,
            "cross_copy_staging_path": staging_rel_path,
            "cross_copy_staging_folder_id": str((staged or {}).get("folder_id", "") or ""),
        },
    )
    update_resource_job(
        job_id,
        status="submitted",
        status_detail=detail,
        extra_json=safe_json_dumps(merged_extra),
        response_json=safe_json_dumps(
            {
                "cross_copy": True,
                "target_provider": target_provider.name,
                "staging_path": staging_rel_path,
                "cross_copy_job_ids": cross_copy_ids,
                "items": [
                    {
                        "id": str(item.get("id", "") or ""),
                        "name": str(item.get("name", "") or ""),
                        "is_dir": bool(item.get("is_dir", False)),
                    }
                    for item in staged_items
                ],
                "skipped": (staged or {}).get("skipped", []) if isinstance(staged, dict) else [],
            }
        ),
    )
    if resource_id > 0:
        with db_connection() as conn:
            update_resource_item_status(conn, resource_id, "submitted")
            conn.commit()
    # 先把资源任务落到 submitted 并写好跨盘任务清单，再入队执行：
    # 否则第一个跨盘任务可能在我们写状态前就跑完，回写时看不到 submitted 而跳过。
    for cc_job_id in cross_copy_ids:
        cross_copy_jobs_service.submit_cross_copy_job(cc_job_id)


async def run_resource_job(job_id: int) -> None:
    with resource_job_lock:
        if job_id in resource_job_running:
            return
        resource_job_running.add(job_id)
    try:
        job = get_resource_job(job_id, include_private=True)
        if not job:
            return
        resource_id = int(job.get("resource_id", 0) or 0)
        resource = get_resource_item(resource_id) if resource_id > 0 else {}
        job_snapshot = job.get("_snapshot", {}) if isinstance(job.get("_snapshot"), dict) else {}
        import_timeout_seconds = max(10, int(RESOURCE_IMPORT_TIMEOUT_SECONDS or 90))

        def ensure_not_cancelled(stage: str = "") -> None:
            if job_id not in resource_job_cancel_requested:
                return
            detail = "导入任务已取消"
            if stage:
                detail = f"{detail}（{stage}）"
            _mark_resource_job_failed(job_id, resource_id, detail)
            raise ResourceJobCancelledError(detail)

        ensure_not_cancelled("启动前")

        link_type = resolve_resource_link_type(job.get("link_type", ""), job.get("link_url", ""))
        share_provider = _get_share_receive_provider_by_link_type(link_type)
        is_share_receive_link = bool(share_provider)
        is_offline_link = is_resource_offline_link_type(link_type)
        if not is_offline_link and not is_share_receive_link:
            raise RuntimeError("当前仅支持离线下载和已启用网盘的分享转存")
        cfg = get_config()
        provider_cookie = ""
        provider_label = "115"
        mp = None  # provider instance for offline tasks
        cross_copy_target = None
        cross_copy_target_cookie = ""
        initial_extra = safe_json_loads(job.get("extra_json"), {})
        if is_share_receive_link:
            provider_label = str(getattr(share_provider, "label", "") or share_provider.name).strip()
            enabled_map = cfg.get("provider_enabled", {}) if isinstance(cfg.get("provider_enabled", {}), dict) else {}
            if not bool(enabled_map.get(share_provider.name, share_provider.name in ("115", "quark"))):
                raise RuntimeError(f"{provider_label} 未启用")
            provider_cookie = share_provider.get_cookie(cfg)
            cross_copy_target_name = str(
                (initial_extra if isinstance(initial_extra, dict) else {}).get("cross_copy_target_provider", "") or ""
            ).strip().lower()
            if cross_copy_target_name and cross_copy_target_name != share_provider.name:
                if share_provider.name not in ("quark", "aliyun"):
                    raise RuntimeError(f"{provider_label} 分享暂不支持跨盘保存")
                cross_copy_target = get_provider_or_none(cross_copy_target_name)
                if cross_copy_target is None:
                    raise RuntimeError("目标网盘不存在")
                if not bool(getattr(cross_copy_target, "supports_upload", False)):
                    raise RuntimeError(
                        f"{getattr(cross_copy_target, 'label', cross_copy_target_name) or '目标网盘'} 暂不支持作为跨盘保存目标"
                    )
                if not bool(enabled_map.get(cross_copy_target.name, cross_copy_target.name in ("115", "quark"))):
                    raise RuntimeError(
                        f"{getattr(cross_copy_target, 'label', cross_copy_target.name) or cross_copy_target.name} 未启用"
                    )
                cross_copy_target_cookie = cross_copy_target.get_cookie(cfg)
                if not cross_copy_target_cookie:
                    raise RuntimeError(
                        f"请先在参数配置中填写 {getattr(cross_copy_target, 'label', cross_copy_target.name) or cross_copy_target.name} 认证信息"
                    )
        elif is_offline_link:
            mp = _get_resource_offline_provider(job, cfg)
            provider_cookie = mp.get_cookie(cfg)
            provider_label = mp.label
            if not provider_cookie:
                raise RuntimeError(f"请先在参数配置中填写 {provider_label} 认证信息")
        if not provider_cookie and not is_share_receive_link:
            raise RuntimeError(f"请先在参数配置中填写 {provider_label} 认证信息")

        folder_resolve_label = (
            str(getattr(cross_copy_target, "label", "") or cross_copy_target.name).strip()
            if cross_copy_target is not None
            else provider_label
        )
        folder_id = str(job.get("folder_id", "") or "").strip()
        if not folder_id or folder_id == "0":
            update_resource_job(
                job_id,
                status="running",
                status_detail=f"正在解析{folder_resolve_label}保存路径",
                started_at=now_text(),
            )
            try:
                if is_offline_link:
                    folder_id = await asyncio.wait_for(
                        asyncio.to_thread(
                            mp.resolve_folder_id_by_path,
                            provider_cookie,
                            str(job.get("savepath", "") or "").strip(),
                        ),
                        timeout=min(import_timeout_seconds, 60),
                    )
                elif cross_copy_target is not None:
                    folder_id = await asyncio.wait_for(
                        asyncio.to_thread(
                            cross_copy_target.resolve_folder_id_by_path,
                            cross_copy_target_cookie,
                            str(job.get("savepath", "") or "").strip(),
                        ),
                        timeout=min(import_timeout_seconds, 60),
                    )
                else:
                    folder_id = await asyncio.wait_for(
                        asyncio.to_thread(
                            share_provider.resolve_folder_id_by_path,
                            provider_cookie,
                            str(job.get("savepath", "") or "").strip(),
                        ),
                        timeout=min(import_timeout_seconds, 60),
                    )
            except asyncio.TimeoutError as exc:
                raise RuntimeError(f"保存路径解析超时（>{min(import_timeout_seconds, 60)} 秒）") from exc
            except Exception as exc:
                raise RuntimeError(f"保存路径无效：{exc}") from exc
            folder_id = str(folder_id or "").strip() or "0"
            job["folder_id"] = folder_id
            update_resource_job(job_id, folder_id=folder_id)

        submit_detail = (
            f"正在转存到 {provider_label} 中转，随后复制到 {folder_resolve_label}"
            if cross_copy_target is not None
            else f"正在提交到 {provider_label}"
        )
        update_resource_job(
            job_id,
            status="running",
            status_detail=submit_detail,
            started_at=now_text(),
        )
        if resource_id > 0:
            with db_connection() as conn:
                update_resource_item_status(conn, resource_id, "importing")
                conn.commit()
        ensure_not_cancelled("提交前")

        if cross_copy_target is not None:
            cross_copy_extra = initial_extra if isinstance(initial_extra, dict) else {}
            cross_copy_receive_code = normalize_receive_code(
                str(job_snapshot.get("receive_code", "") or cross_copy_extra.get("receive_code", "")).strip()
            )
            cross_copy_share_url = apply_share_receive_code_to_url(
                str(job.get("link_url", "")).strip(),
                cross_copy_receive_code,
            )
            await _run_resource_cross_copy_save(
                job=job,
                job_id=job_id,
                resource_id=resource_id,
                resource=resource or {},
                share_provider=share_provider,
                provider_cookie=provider_cookie,
                share_url=cross_copy_share_url,
                receive_code=cross_copy_receive_code,
                job_extra=cross_copy_extra,
                job_selection=normalize_share_selection_meta(cross_copy_extra),
                target_provider=cross_copy_target,
                target_cookie=cross_copy_target_cookie,
                folder_id=folder_id,
                target_label=folder_resolve_label,
                ensure_not_cancelled=ensure_not_cancelled,
            )
            return

        duplicate_offline = False
        if is_offline_link:
            try:
                response = await asyncio.wait_for(
                    asyncio.to_thread(
                        mp.submit_offline_task,
                        provider_cookie,
                        str(job.get("link_url", "")).strip(),
                        str(job.get("folder_id", "")).strip(),
                    ),
                    timeout=import_timeout_seconds,
                )
            except asyncio.TimeoutError as exc:
                raise RuntimeError(f"提交到 {provider_label} 超时（>{import_timeout_seconds} 秒）") from exc
            detail = str(response.get("error_msg", "") or response.get("message", "")).strip() or f"{provider_label} 已接收离线任务"
            duplicate_offline = int(response.get("errcode", 0) or 0) == 10008
        else:
            job_extra = safe_json_loads(job.get("extra_json"), {})
            job_selection = normalize_share_selection_meta(job_extra)
            receive_code = normalize_receive_code(
                str(job_snapshot.get("receive_code", "") or job_extra.get("receive_code", "")).strip()
            )
            share_url = apply_share_receive_code_to_url(
                str(job.get("link_url", "")).strip(),
                receive_code,
            )
            try:
                response_bundle = await asyncio.wait_for(
                    asyncio.to_thread(
                        _submit_provider_share_receive_job,
                        share_provider,
                        provider_cookie,
                        share_url,
                        str((resource or {}).get("raw_text", "") or ""),
                        str(job.get("folder_id", "")).strip(),
                        receive_code,
                        job_selection,
                    ),
                    timeout=import_timeout_seconds,
                )
            except asyncio.TimeoutError as exc:
                raise RuntimeError(f"提交到 {provider_label} 超时（>{import_timeout_seconds} 秒）") from exc
            response = response_bundle.get("response", response_bundle) if isinstance(response_bundle, dict) else {}
            resolved_selection = merge_share_selection_meta(job_selection, response_bundle.get("selection", {}))
            detail = (
                str(response.get("error", "")).strip()
                or str(response.get("message", "")).strip()
                or str(response.get("msg", "")).strip()
                or f"{provider_label} 已接收转存任务"
            )
            if bool(response_bundle.get("duplicate_receive", False)):
                detail = f"{detail}（已按幂等结果处理）"

            resource_title_rel = normalize_relative_path(job.get("title", "") or resource.get("title", ""))
            current_sharetitle = normalize_relative_path(job.get("sharetitle", ""))
            auto_sharetitle = normalize_relative_path(resolved_selection.get("auto_sharetitle", ""))
            if auto_sharetitle and (not current_sharetitle or current_sharetitle == resource_title_rel):
                job["sharetitle"] = auto_sharetitle
            if resolved_selection:
                merged_extra = merge_json_object(job_extra, resolved_selection)
                if job_snapshot:
                    merged_extra["snapshot"] = job_snapshot
                job["extra_json"] = safe_json_dumps(merged_extra)
        ensure_not_cancelled("提交后")

        # 第二段预算：等文件真的落地。必须放在上面那个 90s 提交超时之外——
        # wait_for 超时不会杀掉线程，嵌套进来就会被掐断，产生「报失败但其实转存成功」。
        landing: Dict[str, Any] = {"supported": False, "confirmed": True, "skipped": True}
        if is_share_receive_link and not is_offline_link:
            landing_timeout = max(10, int(RESOURCE_SHARE_LANDING_TIMEOUT_SECONDS or 120))
            if callable(getattr(share_provider, "wait_share_save", None)):
                update_resource_job(
                    job_id,
                    status="running",
                    status_detail=f"{provider_label} 已受理转存，等待文件落地（最长 {landing_timeout} 秒）",
                )
            landing = await _wait_share_receive_landing(
                provider=share_provider,
                cookie=provider_cookie,
                bundle=response_bundle,
                target_cid=folder_id,
                expected=resolved_selection.get("selected_entries"),
                total_timeout=landing_timeout,
                ensure_not_cancelled=ensure_not_cancelled,
            )
            if landing.get("failed"):
                # 夸克明确报失败：走统一失败收口，别让它显示成完成
                raise RuntimeError(
                    f"{provider_label} 转存失败：{landing.get('reason') or '对方返回失败'}"
                )

        if is_offline_link:
            identity = build_offline_job_identity(job)
            offline_extra = safe_json_loads(job.get("extra_json"), {})
            merged_offline_extra = merge_json_object(
                offline_extra,
                {
                    "offline_task_hash": str(identity.get("hash", "") or "").strip(),
                    "offline_url": str(identity.get("url", "") or "").strip(),
                    "offline_poll_started_at": now_text(),
                    "offline_poll_started_ts": time.time(),
                    "offline_skip_wait": 1 if duplicate_offline else 0,
                },
            )
            submitted_hash = _pick_submit_offline_hash(response)
            if submitted_hash:
                merged_offline_extra["offline_task_hash"] = submitted_hash
            job["extra_json"] = safe_json_dumps(merged_offline_extra)

        if is_share_receive_link and not bool(getattr(share_provider, "supports_monitor", False)):
            detail = f"{detail}；{provider_label} 不联动文件夹监控，导入后不会自动刷新"
            if bool(landing.get("supported")) and not bool(landing.get("confirmed")):
                # 没确认落地就别宣称完成：标「待刷新」，用户看到的是实话
                next_status = "submitted"
                detail = (
                    f"{detail}；已提交，等待 {landing.get('elapsed', 0)} 秒未确认落地，"
                    "文件可能稍后出现在目录"
                )
            else:
                next_status = "completed"
                if bool(landing.get("supported")):
                    landed_note = "已在目标目录确认落地" if landing.get("directory_confirmed") else "已确认落地"
                    detail = f"{detail}；{landed_note}（{landing.get('elapsed', 0)} 秒）"
        else:
            monitor_task_name = str(job.get("monitor_task_name", "") or "").strip()
            auto_refresh_enabled = bool(job.get("auto_refresh"))
            job_extra = job.get("extra") if isinstance(job.get("extra"), dict) else {}
            quick_import_inbox = bool(job_extra.get("quick_import_inbox"))
            save_only = bool(job_extra.get("save_only"))
            if monitor_task_name:
                delay_seconds = max(0, int(job.get("refresh_delay_seconds", 0) or 0))
                if is_offline_link and duplicate_offline:
                    refresh_text = "离线任务已存在，可手动刷新"
                elif is_offline_link and auto_refresh_enabled:
                    refresh_text = "离线完成后自动刷新"
                elif auto_refresh_enabled:
                    refresh_text = (
                        f"{delay_seconds} 秒后自动刷新"
                        if delay_seconds > 0
                        else "提交后自动刷新"
                    )
                else:
                    refresh_text = "已匹配监控任务，待手动刷新"
                detail = f"{detail}；{refresh_text}（{monitor_task_name}）"
            elif quick_import_inbox:
                if is_offline_link and auto_refresh_enabled:
                    import_text = "保存到接收夹：离线完成后自动整理分发，再由监控任务生成 STRM"
                elif auto_refresh_enabled:
                    import_text = "保存到接收夹：导入完成后自动整理分发"
                else:
                    import_text = "保存到接收夹：待手动整理分发"
                detail = f"{detail}；{import_text}"
            elif save_only:
                if is_offline_link and duplicate_offline:
                    save_text = "115 已有相同离线任务，不重复提交（仅保存，不生成 STRM）"
                elif is_offline_link:
                    save_text = "仅保存到 115：离线完成后标记完成，不刷新监控、不生成 STRM"
                else:
                    save_text = "仅保存：不刷新监控、不生成 STRM"
                detail = f"{detail}；{save_text}"
            else:
                detail = f"{detail}；未纳入文件夹监控，不会自动生成 STRM"

            if monitor_task_name or quick_import_inbox:
                next_status = "submitted"
            elif save_only:
                next_status = "completed" if (not is_offline_link or duplicate_offline) else "submitted"
            else:
                next_status = "completed"

        update_fields = {
            "status": next_status,
            "status_detail": detail,
            "response_json": safe_json_dumps(response),
        }
        if next_status == "completed":
            update_fields["finished_at"] = now_text()
        if is_share_receive_link:
            update_fields["extra_json"] = job.get("extra_json", safe_json_dumps({}))
            if bool(landing.get("supported")):
                # 落地等待的诊断挂在任务扩展字段里，排查时不用翻日志
                update_fields["extra_json"] = safe_json_dumps(
                    merge_json_object(
                        safe_json_loads(update_fields["extra_json"], {}),
                        {"share_landing": {key: landing.get(key) for key in (
                            "confirmed",
                            "failed",
                            "skipped",
                            "status",
                            "elapsed",
                            "reason",
                            "directory_confirmed",
                        )}},
                    )
                )
            if str(job.get("sharetitle", "")).strip():
                update_fields["sharetitle"] = str(job.get("sharetitle", "")).strip()
        elif is_offline_link:
            update_fields["extra_json"] = job.get("extra_json", safe_json_dumps({}))
        ensure_not_cancelled("状态写回前")
        update_resource_job(job_id, **update_fields)
        if resource_id > 0:
            with db_connection() as conn:
                update_resource_item_status(conn, resource_id, next_status)
                conn.commit()

        job_extra_for_trigger = job.get("extra") if isinstance(job.get("extra"), dict) else {}
        if bool(job_extra_for_trigger.get("quick_import_inbox")) and not is_offline_link:
            # 落点在接收夹：交给快捷导入（后台执行，不阻塞导入任务收尾）。
            from . import quick_import as quick_import_service

            inbox_task_name = str(
                job.get("inbox_task_name", "") or job_extra_for_trigger.get("inbox_task_name", "") or ""
            ).strip()
            delay_seconds = max(0, int(job.get("refresh_delay_seconds", 0) or 0))
            if delay_seconds > 0:
                submit_background(
                    _run_quick_import_after_delay,
                    delay_seconds,
                    inbox_task_name,
                    label="quick-import-delayed",
                )
            else:
                submit_background(
                    lambda: quick_import_service.notify_quick_import("import", task_name=inbox_task_name),
                    label="quick-import",
                )
        elif (
            (not is_share_receive_link or bool(getattr(share_provider, "supports_monitor", False)))
            and bool(job.get("auto_refresh"))
            and (
                str(job.get("monitor_task_name", "")).strip()
                or bool(job_extra_for_trigger.get("quick_import_inbox"))
            )
        ):
            if is_offline_link and duplicate_offline:
                pass
            elif is_offline_link:
                submit_background(poll_offline_resource_jobs_once, label="offline-watch-kick")
            else:
                submit_background(schedule_resource_job_refresh, job_id, label="resource-auto-refresh")
        elif (
            is_offline_link
            and not duplicate_offline
            and bool(job_extra_for_trigger.get("save_only"))
        ):
            # 仅保存：离线任务提交后立即催一次轮询，完成后由离线观察收口。
            submit_background(poll_offline_resource_jobs_once, label="offline-watch-kick")
    except ResourceJobCancelledError:
        pass
    except Exception as exc:
        failed_job = get_resource_job(job_id, include_private=True)
        failed_resource_id = int((failed_job or {}).get("resource_id", 0) or 0)
        _mark_resource_job_failed(job_id, failed_resource_id, str(exc))
    finally:
        with resource_job_lock:
            resource_job_running.discard(job_id)
            resource_job_cancel_requested.discard(job_id)
        release_process_memory(f"resource-job:{job_id}", force=True)
