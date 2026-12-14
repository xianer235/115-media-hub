import asyncio
import hashlib
import hmac
import json
import time
import urllib.parse

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..background import submit_background
from ..core import *  # noqa: F401,F403
from ..db import retry_sqlite_locked
from ..services.monitor import (
    cancel_queued_monitor_run,
    queue_monitor_dir_scan,
    queue_monitor_job,
    retry_monitor_run,
)
from ..services.quick_import import (
    build_quick_import_config,
    is_quick_import_savepath,
    validate_quick_import_config,
)
from ..services.resource import run_resource_job
from ..services.monitor_runs import cleanup_runs, get_run_detail, list_runs

router = APIRouter()
webhook_router = APIRouter()

USERSCRIPT_WEBHOOK_SOURCE = "userscript_webhook"
WEBHOOK_SIGNATURE_TTL_SECONDS = 10 * 60
webhook_used_nonce_cache: Dict[str, int] = {}


def _error_response(exc: Exception, status_code: int = 400) -> JSONResponse:
    message = str(exc or "") or "未知错误"
    return JSONResponse(status_code=status_code, content={"ok": False, "msg": message})


def _query_int(request: Request, name: str, default: int, *, minimum: int = 0, maximum: Optional[int] = None) -> int:
    """读取整型查询参数：非法值退回默认值，而不是让路由抛 500。"""
    try:
        value = int(str(request.query_params.get(name, default) or default))
    except (TypeError, ValueError):
        return default
    value = max(minimum, value)
    return min(maximum, value) if isinstance(maximum, int) else value


def _cleanup_webhook_nonce_cache(now_ts: int) -> None:
    expire_before = now_ts - WEBHOOK_SIGNATURE_TTL_SECONDS
    for key in list(webhook_used_nonce_cache.keys()):
        if int(webhook_used_nonce_cache.get(key, 0) or 0) < expire_before:
            webhook_used_nonce_cache.pop(key, None)


def _verify_webhook_auth(request: Request, cfg: Dict[str, Any], body_text: str) -> str:
    secret = str(cfg.get("webhook_secret", "")).strip()
    if not secret:
        return ""

    token_header = str(request.headers.get("X-Webhook-Token", "") or "").strip()
    if token_header:
        if hmac.compare_digest(token_header, secret):
            return ""
        return "X-Webhook-Token 校验失败"

    ts_text = str(request.headers.get("X-Webhook-Ts", "") or "").strip()
    nonce = str(request.headers.get("X-Webhook-Nonce", "") or "").strip()
    sign = str(request.headers.get("X-Webhook-Sign", "") or "").strip().lower()
    if not ts_text or not nonce or not sign:
        return "缺少签名头（X-Webhook-Ts / X-Webhook-Nonce / X-Webhook-Sign）"
    if not re.fullmatch(r"\d{10,13}", ts_text):
        return "X-Webhook-Ts 格式不正确"
    if not re.fullmatch(r"[0-9a-f]{64}", sign):
        return "X-Webhook-Sign 格式不正确"

    ts_value = int(ts_text)
    ts_seconds = ts_value // 1000 if ts_value > 10**11 else ts_value
    now_ts = int(time.time())
    if abs(now_ts - ts_seconds) > WEBHOOK_SIGNATURE_TTL_SECONDS:
        return "Webhook 签名已过期"

    nonce_key = f"{ts_text}:{nonce}"
    _cleanup_webhook_nonce_cache(now_ts)
    if nonce_key in webhook_used_nonce_cache:
        return "Webhook 签名已被使用：同一份签名被重复提交（客户端重试或重复点击）"

    signature_base = f"{ts_text}.{nonce}.{body_text}"
    expected_sign = hmac.new(secret.encode("utf-8"), signature_base.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_sign, sign):
        return "Webhook 签名校验失败"

    webhook_used_nonce_cache[nonce_key] = now_ts
    return ""


def _extract_magnet_link(payload: Dict[str, Any]) -> str:
    for key in ("magnet", "link_url", "url", "link"):
        link = str(payload.get(key, "") or "").strip()
        if link and detect_resource_link_type(link) == "magnet":
            return link
    return ""


def _monitor_task_relative_path(cfg: Dict[str, Any], task: Dict[str, Any]) -> str:
    """任务路径（挂载前缀形式）转成 115 根目录相对路径，用于和脚本 savepath 对齐。"""
    remote = normalize_remote_path(str(task.get("scan_path", "") or "").strip())
    if not remote or remote == "/":
        return ""
    try:
        _provider, relative = resolve_provider_relative_path(cfg, remote, expected_provider="115")
    except Exception:
        return ""
    return normalize_relative_path(relative)


async def _handle_inbox_webhook(
    cfg: Dict[str, Any],
    task: Dict[str, Any],
    payload: Dict[str, Any],
    *,
    savepath: str,
) -> JSONResponse:
    """接收夹任务的 webhook：只接磁力，落点必须落在接收夹内（含其子目录）。"""
    config_error = validate_quick_import_config(cfg, task)
    if config_error:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "msg": f"接收夹任务不可用：{config_error}"},
        )

    conf = build_quick_import_config(cfg, task)
    inbox_rel = str(conf.get("inbox_rel", "") or "").strip()
    if savepath:
        if not is_quick_import_savepath(cfg, savepath, task):
            return JSONResponse(
                status_code=400,
                content={
                    "ok": False,
                    "msg": f"savepath 必须落在接收夹 {inbox_rel or '(未配置)'} 内，当前为 {savepath}；留空则默认落到接收夹",
                },
            )
        target_savepath = savepath
    else:
        target_savepath = inbox_rel

    task_name = str(task.get("name", "") or "").strip()
    return await _create_userscript_magnet_job(
        cfg,
        payload,
        savepath=target_savepath,
        monitor_task_name="",
        log_label=task_name or "接收夹",
        task_delay_seconds=max(0, int(task.get("delay_seconds", 0) or 0)),
        extra={
            "webhook_task_name": task_name,
            "webhook_target": "inbox",
            "quick_import_inbox": 1,
            "inbox_task_name": task_name,
        },
    )


async def _create_userscript_magnet_job(
    cfg: Dict[str, Any],
    payload: Dict[str, Any],
    *,
    savepath: str,
    monitor_task_name: str,
    log_label: str,
    task_delay_seconds: int = 0,
    extra: Optional[Dict[str, Any]] = None,
    auto_refresh: bool = True,
    savepath_missing_msg: str = "",
) -> JSONResponse:
    """按用户脚本 webhook 的入参创建一个磁力离线任务。

    ``/webhook/{task_name}``（绑定监控任务）、``/webhook/quick-import``（接收夹快捷导入）
    与 ``/webhook/save``（仅保存，不刷新不生成 STRM）共用这段逻辑：去重口径、日志与响应结构
    保持一致；``auto_refresh`` 为 False 时只等待离线完成并标记完成。
    """
    normalized_savepath = normalize_relative_path(savepath)
    if not normalized_savepath:
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "msg": savepath_missing_msg
                or "磁力任务缺少 savepath：普通监控任务必须填该任务目录内的保存路径；接收夹任务可以留空（留空即默认落到接收夹）",
            },
        )
    cookie_115 = str(cfg.get("cookie_115", "")).strip()
    if not cookie_115:
        return JSONResponse(status_code=400, content={"ok": False, "msg": "请先在参数配置中填写 115 Cookie"})

    magnet_link = _extract_magnet_link(payload)
    if not magnet_link:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "msg": "该地址只接受磁力链接（magnet:?xt=...）"},
        )

    title = str(payload.get("title", "") or "").strip()
    sharetitle = normalize_relative_path(payload.get("sharetitle", ""))
    refresh_target_type = str(payload.get("refresh_target_type", "") or "").strip() or "file"
    parsed_delay = 0
    try:
        parsed_delay = max(0, int(payload.get("delayTime", 0) or 0))
    except Exception:
        parsed_delay = 0
    refresh_delay_seconds = (
        parsed_delay if parsed_delay > 0 else max(0, int(task_delay_seconds or 0))
    ) if auto_refresh else 0
    resource_title = _resolve_magnet_title(payload, magnet_link)
    resource = sanitize_resource_job_input(
        {
            "source_type": "webhook",
            "source_name": "userscript",
            "channel_name": "",
            "title": resource_title,
            "raw_text": f"{resource_title}\n{magnet_link}",
            "link_url": magnet_link,
            "link_type": "magnet",
            "message_url": "",
            "extra": {},
        }
    )
    normalized_inbox_task_name = str((extra or {}).get("inbox_task_name", "") or "").strip()
    existing = find_existing_resource_job(resource, normalized_savepath, normalized_inbox_task_name)
    if existing:
        existing_status = str(existing.get("status", "")).strip().lower()
        if existing_status == "completed":
            msg = "该磁力已添加过。若需重新导入，请先清空“已完成导入记录”后再试。"
        else:
            msg = "该磁力已在处理中，请勿重复提交。"
        return JSONResponse(
            status_code=409,
            content={
                "ok": False,
                "msg": msg,
                "job_id": existing.get("id", 0),
                "status": existing_status,
            },
        )

    job_extra: Dict[str, Any] = {
        "job_source": USERSCRIPT_WEBHOOK_SOURCE,
        "refresh_target_type": refresh_target_type,
    }
    if extra:
        job_extra.update(extra)
    job_id = create_resource_job(
        resource,
        {
            "folder_id": "",
            "savepath": normalized_savepath,
            "sharetitle": sharetitle,
            "monitor_task_name": monitor_task_name,
            "inbox_task_name": normalized_inbox_task_name,
            "refresh_delay_seconds": refresh_delay_seconds,
            "auto_refresh": bool(auto_refresh),
            "extra": job_extra,
        },
    )
    submit_background(run_resource_job, job_id, label="resource-webhook-magnet")
    await write_monitor_log(
        f"Webhook 磁力任务已创建: {log_label} | job=#{job_id} | savepath={normalized_savepath} | delay={refresh_delay_seconds}s"
        + ("" if auto_refresh else " | 仅保存不生成 STRM"),
        "info",
    )
    if title:
        await write_monitor_log(f"Webhook 磁力标题：{title}", "info")
    return JSONResponse(
        content={
            "ok": True,
            "mode": "magnet",
            "job_id": job_id,
            "task_name": monitor_task_name,
            "savepath": normalized_savepath,
            "title": resource_title,
            "auto_refresh": bool(auto_refresh),
        }
    )


def _delete_monitor_runtime_records(task_name: str) -> None:
    def delete_records() -> None:
        conn = open_db()
        try:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM monitor_files WHERE task_name = ?", (task_name,))
            cursor.execute("DELETE FROM monitor_dirs WHERE task_name = ?", (task_name,))
            conn.commit()
        finally:
            conn.close()

    retry_sqlite_locked(delete_records)


def _resolve_magnet_title(payload: Dict[str, Any], magnet_link: str) -> str:
    title = normalize_resource_title(str(payload.get("title", "") or "").strip())
    if title:
        return title
    try:
        parsed = urllib.parse.urlparse(magnet_link)
        name = urllib.parse.parse_qs(parsed.query).get("dn", [""])[0]
        parsed_title = normalize_resource_title(urllib.parse.unquote_plus(str(name or "")))
        if parsed_title:
            return parsed_title
    except Exception:
        pass
    return "磁力离线任务"


def _build_userscript_job_counts(jobs: List[Dict[str, Any]]) -> Dict[str, int]:
    statuses = [str(job.get("status", "") or "").strip().lower() for job in jobs]
    return {
        "total": len(jobs),
        "active": sum(1 for status in statuses if status in ("pending", "running", "submitted")),
        "submitted": sum(1 for status in statuses if status == "submitted"),
        "completed": sum(1 for status in statuses if status == "completed"),
        "failed": sum(1 for status in statuses if status == "failed"),
    }


@router.get("/monitor/userscript/jobs")
async def list_monitor_userscript_jobs(request: Request) -> Dict[str, Any]:
    limit = max(1, min(int(request.query_params.get("limit", 60) or 60), 120))
    jobs = list_resource_jobs_by_source(
        USERSCRIPT_WEBHOOK_SOURCE,
        limit=limit,
        scan_limit=max(200, limit * 5),
    )
    return {
        "ok": True,
        "jobs": jobs,
        "counts": _build_userscript_job_counts(jobs),
    }


@router.get("/monitor/status")
async def get_monitor_status(request: Request) -> Dict[str, Any]:
    compact = request.query_params.get("compact") == "1"
    return build_monitor_status_payload(compact=compact)


@router.get("/monitor/runs")
async def get_monitor_runs(request: Request) -> Dict[str, Any]:
    try:
        return {
            "ok": True,
            **list_runs(
                limit=_query_int(request, "limit", 10, minimum=1, maximum=100),
                cursor=str(request.query_params.get("cursor", "") or ""),
                task_name=str(request.query_params.get("task_name", "") or ""),
                source=str(request.query_params.get("source", "") or ""),
                status=str(request.query_params.get("status", "") or ""),
                run_kind=str(request.query_params.get("run_kind", "") or ""),
                source_group=str(request.query_params.get("source_group", "") or ""),
                status_group=str(request.query_params.get("status_group", "") or ""),
            ),
        }
    except Exception as exc:
        return _error_response(exc)


@router.get("/monitor/runs/{run_id}")
async def get_monitor_run_detail(run_id: str, request: Request) -> Dict[str, Any]:
    try:
        detail = get_run_detail(
            run_id,
            category=str(request.query_params.get("category", "") or ""),
            offset=_query_int(request, "offset", 0, minimum=0),
            limit=_query_int(request, "limit", 50, minimum=1, maximum=100),
        )
    except Exception as exc:
        return _error_response(exc)
    if not detail:
        return JSONResponse(status_code=404, content={"ok": False, "msg": "运行记录不存在"})
    return {"ok": True, **detail}


@router.post("/monitor/runs/{run_id}/retry")
async def retry_monitor_run_endpoint(run_id: str) -> Dict[str, Any]:
    result = await asyncio.to_thread(retry_monitor_run, run_id)
    if not result.get("ok"):
        return JSONResponse(status_code=400, content=result)
    return result


@router.post("/monitor/runs/{run_id}/cancel")
async def cancel_monitor_run_endpoint(run_id: str) -> Dict[str, Any]:
    result = await asyncio.to_thread(cancel_queued_monitor_run, run_id)
    if not result.get("ok"):
        return JSONResponse(status_code=400, content=result)
    return result


@router.post("/monitor/runs/retention")
async def save_monitor_run_retention(request: Request) -> Dict[str, Any]:
    data = await request.json()
    mode = str(data.get("mode", "longterm") or "longterm").strip().lower()
    try:
        days = max(1, min(3650, int(data.get("days", 30) or 30)))
    except (TypeError, ValueError):
        days = 30
    cfg = get_config()
    cfg["monitor_run_retention"] = {"mode": "days" if mode == "days" else "longterm", "days": days}
    save_config(cfg)
    return {"ok": True, "retention": cfg["monitor_run_retention"]}


@router.post("/monitor/runs/cleanup")
async def cleanup_monitor_runs(request: Request) -> Dict[str, Any]:
    data = await request.json()
    preview = bool(data.get("preview", False))
    scope = str(data.get("scope", "expired") or "expired").strip().lower()
    task_name = str(data.get("task_name", "") or "").strip()
    try:
        days = max(0, int(data.get("days", 0) or 0))
    except (TypeError, ValueError):
        days = 0
    try:
        return {"ok": True, **cleanup_runs(scope=scope, days=days, preview=preview, task_name=task_name)}
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"ok": False, "msg": str(exc)})


@router.get("/monitor/manual-required")
async def get_manual_required_monitor_endpoint(request: Request) -> Dict[str, Any]:
    task_name = str(request.query_params.get("task_name", "") or "").strip()
    if not task_name:
        return {"ok": False, "items": [], "count": 0, "msg": "缺少任务名称"}
    try:
        from ..services.monitor_changes import get_manual_required_monitor_scopes

        items = await asyncio.to_thread(get_manual_required_monitor_scopes, task_name)
        return {"ok": True, "task_name": task_name, "items": items, "count": len(items)}
    except Exception as exc:
        return {"ok": False, "items": [], "count": 0, "msg": str(exc)}


@router.get("/monitor/logs/tasks")
async def get_monitor_log_tasks(request: Request) -> Dict[str, Any]:
    offset = max(0, int(request.query_params.get("offset", 0) or 0))
    limit = max(1, min(10, int(request.query_params.get("limit", MONITOR_UI_RECENT_TASK_LOG_LIMIT) or MONITOR_UI_RECENT_TASK_LOG_LIMIT)))
    page = build_monitor_log_segment_page(offset=offset, limit=limit, source="file")
    return {
        "ok": True,
        "segments": page["segments"],
        "total": page["total"],
        "offset": page["offset"],
        "limit": page["limit"],
        "has_more": page["has_more"],
        "next_offset": page["next_offset"],
    }


@router.post("/monitor/logs/clear")
async def clear_monitor_logs(request: Request) -> Dict[str, Any]:
    line = f"{format_log_time(True)} 监控日志已清空"
    entry = {"text": line, "level": "info"}
    monitor_status["logs"] = [entry]
    monitor_status["log_segment_total"] = 0
    monitor_status["log_segments"] = build_monitor_log_segments_from_entries([entry])
    await asyncio.to_thread(clear_log_file, MONITOR_LOG_PATH, line)
    schedule_ui_state_push(0)
    return {"ok": True}


@router.post("/monitor/save")
async def save_monitor_tasks(request: Request) -> Dict[str, Any]:
    data = await request.json()
    cfg = get_config()
    tasks = data.get("tasks", [])
    normalized = []
    names = set()
    for raw_task in tasks:
        task = normalize_task(raw_task)
        if not task["name"]:
            continue
        if task["name"] in names:
            return JSONResponse(status_code=400, content={"ok": False, "msg": f"任务名重复: {task['name']}"})
        names.add(task["name"])
        normalized.append(task)
    # 类型不可改 + 漏传接收夹时沿用当前配置（与 /save_settings 共用同一套收口）。
    cfg["monitor_tasks"] = finalize_monitor_tasks_for_save(cfg.get("monitor_tasks", []) or [], normalized)
    save_config(cfg)
    alive = {task["name"] for task in normalized}
    for dead_name in list(monitor_last_run.keys()):
        if dead_name not in alive:
            monitor_last_run.pop(dead_name, None)
            monitor_next_run.pop(dead_name, None)
    schedule_ui_state_push(0)
    return {"ok": True, "tasks": normalized}


@router.post("/monitor/start")
async def start_monitor(request: Request) -> Dict[str, Any]:
    data = await request.json()
    task_name = str(data.get("name", "")).strip()
    cfg = get_config()
    task = next((task for task in cfg["monitor_tasks"] if task["name"] == task_name), None)
    if not task:
        return JSONResponse(status_code=404, content={"ok": False, "msg": "任务不存在"})
    if normalize_task_type(task.get("task_type")) == MONITOR_TASK_TYPE_INBOX:
        # 接收夹任务没有“扫描”语义：登记一次整理请求。正在执行时预约下一轮，
        # 不阻塞请求，也不会丢掉任何触发。
        from ..services.quick_import import notify_quick_import

        result = notify_quick_import("manual", task_name=task_name)
        return {"ok": True, "status": str(result.get("summary", "") or ""), "result": result}
    status = queue_monitor_job(task_name, "manual")
    return {"ok": True, "status": status}


@router.post("/monitor/scan")
async def scan_monitor_dir(request: Request) -> Dict[str, Any]:
    data = await request.json()
    provider = str(data.get("provider", "115") or "115").strip()
    raw_paths = data.get("paths")
    if not isinstance(raw_paths, list) or not raw_paths:
        return JSONResponse(status_code=400, content={"ok": False, "msg": "缺少扫描目录列表 paths"})
    try:
        result = await asyncio.to_thread(queue_monitor_dir_scan, get_config(), provider, raw_paths)
    except ValueError as exc:
        return JSONResponse(status_code=404, content={"ok": False, "msg": str(exc)})
    except Exception as exc:
        return _error_response(exc)
    return result


@router.post("/monitor/stop")
async def stop_monitor(request: Request) -> Dict[str, Any]:
    data = await request.json()
    task_name = str(data.get("name", "")).strip()
    cfg = get_config()
    target_task = next((task for task in cfg["monitor_tasks"] if task["name"] == task_name), None)
    if target_task and normalize_task_type(target_task.get("task_type")) == MONITOR_TASK_TYPE_INBOX:
        # 接收夹任务没有“中断扫描”的概念：这里请求中断当前整理（下一条目开始前生效）。
        from ..services.quick_import import request_quick_import_cancel

        if not request_quick_import_cancel(task_name):
            return {"ok": False, "status": "idle", "cleared": 0}
        await write_monitor_log(f"{task_name} · 已请求中断接收夹整理", "warn")
        return {"ok": True, "status": "stopping", "cleared": 0}
    with monitor_queue_lock:
        queued_before = len(monitor_queue)
        monitor_queue[:] = [item for item in monitor_queue if item.get("task_name") != task_name]
        cleared_queued = max(0, queued_before - len(monitor_queue))
        if cleared_queued > 0:
            monitor_status["queued"] = [item["task_name"] for item in monitor_queue]
    if cleared_queued > 0:
        schedule_ui_state_push(0)

    if monitor_status["running"] and monitor_status["current_task"] == task_name:
        monitor_control["cancel"] = True
        status = "stopping_and_cleared" if cleared_queued > 0 else "stopping"
        return {"ok": True, "status": status, "cleared": cleared_queued}

    if cleared_queued > 0:
        return {"ok": True, "status": "cleared", "cleared": cleared_queued}
    return {"ok": False, "status": "idle", "cleared": 0}


@router.post("/monitor/delete")
async def delete_monitor(request: Request) -> Dict[str, Any]:
    data = await request.json()
    task_name = str(data.get("name", "")).strip()
    cfg = get_config()
    target_task = next((task for task in cfg["monitor_tasks"] if task["name"] == task_name), None)
    if target_task and normalize_task_type(target_task.get("task_type")) == MONITOR_TASK_TYPE_INBOX:
        # 接收夹是内置的固定槽位：删了会被配置归一化立刻补回来，所以直接挡下来。
        return JSONResponse(
            status_code=400,
            content={"ok": False, "msg": "接收夹任务是内置的，不能删除；不想用时把「启用本任务」关掉即可"},
        )
    before = len(cfg["monitor_tasks"])
    cfg["monitor_tasks"] = [task for task in cfg["monitor_tasks"] if task["name"] != task_name]
    if len(cfg["monitor_tasks"]) == before:
        return JSONResponse(status_code=404, content={"ok": False, "msg": "任务不存在"})
    save_config(cfg)
    with monitor_queue_lock:
        monitor_queue[:] = [item for item in monitor_queue if item["task_name"] != task_name]
        monitor_status["queued"] = [item["task_name"] for item in monitor_queue]
    monitor_last_run.pop(task_name, None)
    monitor_next_run.pop(task_name, None)

    await asyncio.to_thread(_delete_monitor_runtime_records, task_name)
    schedule_ui_state_push(0)
    return {"ok": True}


@webhook_router.post("/webhook/save")
async def webhook_save_only(request: Request) -> JSONResponse:
    """油猴脚本「仅保存」模式：只把磁力离线到 115，不绑定监控任务，也不生成 STRM。

    必须注册在 ``/webhook/{task_name}`` 之前，否则 ``save`` 会被当成监控任务名。
    """
    body_bytes = await request.body()
    body_text = body_bytes.decode("utf-8", errors="replace")
    if not body_text.strip():
        return JSONResponse(status_code=400, content={"ok": False, "msg": "请求体不能为空"})
    try:
        payload = json.loads(body_text)
    except Exception:
        return JSONResponse(status_code=400, content={"ok": False, "msg": "请求体必须是 JSON"})
    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content={"ok": False, "msg": "请求体必须是 JSON 对象"})

    cfg = get_config()
    verify_error = _verify_webhook_auth(request, cfg, body_text)
    if verify_error:
        await write_monitor_log(f"Webhook 仅保存校验失败: {verify_error}", "warn")
        return JSONResponse(status_code=401, content={"ok": False, "msg": verify_error})

    savepath = normalize_userscript_savepath(cfg, payload.get("savepath", ""))
    return await _create_userscript_magnet_job(
        cfg,
        payload,
        savepath=savepath,
        monitor_task_name="",
        log_label="仅保存",
        task_delay_seconds=0,
        auto_refresh=False,
        savepath_missing_msg="仅保存模式必须填写 115 目标保存路径（savepath）",
        extra={
            "webhook_task_name": str(payload.get("task_name", "") or "").strip(),
            "webhook_target": "save_only",
            "save_only": 1,
        },
    )


@webhook_router.post("/webhook/{task_name}")
async def webhook(task_name: str, request: Request) -> JSONResponse:
    body_bytes = await request.body()
    body_text = body_bytes.decode("utf-8", errors="replace")
    if not body_text.strip():
        return JSONResponse(status_code=400, content={"ok": False, "msg": "请求体不能为空"})
    try:
        payload = json.loads(body_text)
    except Exception:
        return JSONResponse(status_code=400, content={"ok": False, "msg": "请求体必须是 JSON"})
    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content={"ok": False, "msg": "请求体必须是 JSON 对象"})

    cfg = get_config()
    task = next((task for task in cfg["monitor_tasks"] if task["name"] == task_name), None)
    if not task:
        return JSONResponse(status_code=404, content={"ok": False, "msg": "未找到对应监控任务"})
    if normalize_task_type(task.get("task_type")) == MONITOR_TASK_TYPE_INBOX:
        inbox_provider = normalize_mount_provider(task.get("provider", "")) or MONITOR_INBOX_DEFAULT_PROVIDER
        if inbox_provider != MONITOR_INBOX_DEFAULT_PROVIDER:
            # 脚本上报的 savepath 按 115 根目录解析：挂到别的网盘上会指错目录，所以直接拒掉而不是当成该盘路径用。
            return JSONResponse(
                status_code=400,
                content={
                    "ok": False,
                    "msg": "Webhook 只支持 115 网盘的接收夹（脚本上报的保存路径按 115 根目录解析）；这个接收夹请用面板的「立即整理并分发」或定时执行",
                },
            )
    if not task.get("webhook_enabled"):
        return JSONResponse(status_code=400, content={"ok": False, "msg": "该任务未开启 webhook"})
    if normalize_task_type(task.get("task_type")) == MONITOR_TASK_TYPE_SCAN and task.get("enabled") is False:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "msg": "该任务已停用：停用后不会由 webhook / 定时 / 变更自动触发，请先启用（或手动运行）"},
        )

    verify_error = _verify_webhook_auth(request, cfg, body_text)
    if verify_error:
        await write_monitor_log(f"Webhook 校验失败: {task_name} | {verify_error}", "warn")
        return JSONResponse(status_code=401, content={"ok": False, "msg": verify_error})

    title = str(payload.get("title", "") or "").strip()
    # 脚本里的保存路径统一按「115 根目录相对路径」解析：照抄面板的 /115/xxx 也能对上。
    savepath = normalize_userscript_savepath(cfg, payload.get("savepath", ""))
    sharetitle = normalize_relative_path(payload.get("sharetitle", ""))
    refresh_target_type = str(payload.get("refresh_target_type", "") or "").strip()
    magnet_link = _extract_magnet_link(payload)

    if normalize_task_type(task.get("task_type")) == MONITOR_TASK_TYPE_INBOX:
        return await _handle_inbox_webhook(cfg, task, payload, savepath=savepath)

    task_rel = _monitor_task_relative_path(cfg, task)
    if savepath and task_rel and not is_relative_path_within(savepath, task_rel):
        # 旧版对超出监控目录的 savepath 不报错，会静默下到别处；这里改成直接挡下来，并写清怎么改。
        hint = (
            "；磁力必须指定保存路径，请改成任务目录内的路径"
            if magnet_link
            else "；如果只是想触发刷新、不需要指定下载目录，可以不传 savepath"
        )
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "msg": f"savepath 必须落在任务「{task_name}」的目录 {task_rel} 内，当前为 {savepath}{hint}",
            },
        )

    if magnet_link:
        return await _create_userscript_magnet_job(
            cfg,
            payload,
            savepath=savepath,
            monitor_task_name=task_name,
            log_label=task_name,
            task_delay_seconds=max(0, int(task.get("delay_seconds", 0) or 0)),
            extra={"webhook_task_name": task_name},
        )

    queue_monitor_job(task_name, "webhook", payload)
    await write_monitor_log(
        f"Webhook 入队: {task_name} | savepath={savepath or '(未传)'} | sharetitle={sharetitle or '(空)'} | type={refresh_target_type or '(未传)'} | delayTime={payload.get('delayTime', 0)}",
        "info",
    )
    if title:
        await write_monitor_log(f"转存内容：{title}", "info")
    return JSONResponse(content=payload)
