import os
import re
import secrets
import unicodedata
import uuid
import logging
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Set, Tuple

from ..core import *  # noqa: F401,F403
from ..db import db_connection
from ..providers.pan115 import (
    _115_RENAME_WAIT_SECONDS,
    invalidate_115_entries_cache,
    list_115_entries_payload,
    rename_115_entries,
    resolve_115_entry_by_name,
    resolve_115_folder_id_by_path,
    resolve_115_folder_path,
    search_115_entries,
    wait_115_writes_landed,
)
from ..providers.registry import get_or_none as get_provider_or_none, list_enabled as list_enabled_providers
from ..media_tags import media_tag_labels, parse_media_tags, remove_media_tags
from ..services.subscription_episode import (
    _extract_numeric_episode_from_filename,
    _extract_subscription_season_from_name,
    _extract_task_episodes_from_file_entry,
)


def _prepare_scraper_monitor_sync(
    provider: str,
    operation: str,
    entries: List[Dict[str, Any]],
    *,
    source_action: str,
    dedupe_key: str,
    monitor_run_id: str = "",
) -> Dict[str, Any]:
    """Create a durable monitor event before a 115 mutation.

    Importing lazily keeps the provider/browser module usable without making the
    monitor service part of its import graph during application bootstrap.
    """
    from .monitor_changes import prepare_monitor_change_events

    return prepare_monitor_change_events(
        provider=provider,
        operation=operation,
        entries=entries,
        source_action=source_action,
        dedupe_key=dedupe_key,
        monitor_run_id=monitor_run_id,
        cfg=get_config(),
    )


def _finish_scraper_monitor_sync(
    prepared: Dict[str, Any],
    *,
    succeeded: bool,
    error: str = "",
) -> Dict[str, Any]:
    from .monitor_changes import confirm_monitor_change_events

    return confirm_monitor_change_events(prepared, succeeded=succeeded, error=error)


def _update_scraper_monitor_sync(
    prepared: Dict[str, Any],
    entries: List[Dict[str, Any]],
) -> Dict[str, Any]:
    from .monitor_changes import update_monitor_change_event_snapshots

    return update_monitor_change_event_snapshots(prepared, entries)


def _direct_monitor_change_key(action: str, request_id: str = "") -> str:
    token = str(request_id or "").strip() or uuid.uuid4().hex
    return f"scraper:direct:{str(action or '').strip()}:{token}"


def _scraper_snapshot_is_dir(entry: Dict[str, Any]) -> bool:
    value = entry.get("is_dir", False)
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _select_requested_monitor_snapshots(
    entries: Optional[List[Dict[str, Any]]],
    entry_ids: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Bind client snapshots to explicit mutation IDs without positional guesses."""
    requested_ids: List[str] = []
    requested_id_set: Set[str] = set()
    for value in entry_ids or []:
        entry_id = str(value or "").strip()
        if not entry_id or entry_id in requested_id_set:
            continue
        requested_ids.append(entry_id)
        requested_id_set.add(entry_id)

    snapshots_by_id: Dict[str, Dict[str, Any]] = {}
    for raw_entry in entries or []:
        if not isinstance(raw_entry, dict):
            continue
        is_dir = _scraper_snapshot_is_dir(raw_entry)
        entry_id = str(
            raw_entry.get("id", "")
            or (raw_entry.get("cid", "") if is_dir else raw_entry.get("fid", ""))
            or ""
        ).strip()
        if not entry_id or entry_id in snapshots_by_id:
            continue
        if requested_id_set and entry_id not in requested_id_set:
            continue
        snapshots_by_id[entry_id] = {
            **raw_entry,
            "id": entry_id,
            "is_dir": is_dir,
        }

    if requested_ids:
        return [snapshots_by_id[entry_id] for entry_id in requested_ids if entry_id in snapshots_by_id]
    return list(snapshots_by_id.values())


def _build_transfer_monitor_snapshots(
    provider: str,
    entries: Optional[List[Dict[str, Any]]],
    target_parent_path: Optional[str],
    target_parent_id: str = "",
    *,
    operation: str = "move",
    entry_ids: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    if str(provider or "").strip().lower() != "115" or not isinstance(entries, list) or target_parent_path is None:
        return []
    target_path = normalize_relative_path(target_parent_path)
    snapshots: List[Dict[str, Any]] = []
    selected_entries = _select_requested_monitor_snapshots(entries, entry_ids)
    for source in selected_entries:
        old_path = normalize_relative_path(str(source.get("path", "") or ""))
        name = str(source.get("name", "") or basename(old_path)).strip()
        if not old_path or not name:
            continue
        is_dir = bool(source.get("is_dir"))
        entry_id = str(source.get("id", "") or "").strip()
        source_id = str(source.get("cid", "") or (source.get("id", "") if is_dir else "") or "").strip()
        if is_dir and not source_id:
            source_id = entry_id
        normalized_operation = str(operation or "").strip().lower()
        snapshots.append(
            {
                **source,
                "id": entry_id,
                "old_path": old_path,
                "new_path": join_relative_path(target_path, name),
                "old_parent_id": str(source.get("parent_id", "") or "").strip(),
                "new_parent_id": str(target_parent_id or "").strip(),
                "old_cid": source_id,
                "new_cid": source_id if is_dir and provider == "115" and normalized_operation == "move" else "",
            }
        )
    return snapshots


def _extract_copy_destination_cids(
    result: Dict[str, Any],
    snapshots: List[Dict[str, Any]],
    *,
    target_parent_id: str = "",
    request_id: str = "",
) -> List[Dict[str, Any]]:
    """Read only explicit destination IDs returned by the copy operation.

    115 response shapes vary between endpoints.  This accepts explicit copied
    entry records and single-folder destination IDs, while rejecting source
    IDs and parent CIDs.  If the response does not identify the new folder, the
    event remains without ``new_cid`` and the bounded worker retains it as a
    failed event instead of traversing by path.
    """
    directory_snapshots = [item for item in snapshots if isinstance(item, dict) and bool(item.get("is_dir"))]
    if not directory_snapshots or not isinstance(result, dict):
        return []
    globally_rejected_ids = {
        str(target_parent_id or "").strip(),
        str(request_id or "").strip(),
        "",
        "0",
    }

    explicit_list_keys = {
        "new_cids",
        "copied_cids",
        "destination_cids",
        "new_folder_cids",
        "new_folder_ids",
    }

    def build_explicit_list_updates(value: Any) -> List[Dict[str, Any]]:
        if not isinstance(value, list) or len(value) != len(directory_snapshots):
            return []
        normalized_cids = [str(item or "").strip() for item in value]
        if not normalized_cids or any(not cid or cid == "0" for cid in normalized_cids):
            return []
        if len(set(normalized_cids)) != len(normalized_cids):
            return []
        updates: List[Dict[str, Any]] = []
        for snapshot, destination_cid in zip(directory_snapshots, normalized_cids):
            rejected_ids = {
                str(snapshot.get("id", "") or "").strip(),
                str(snapshot.get("old_cid", "") or "").strip(),
                str(snapshot.get("old_parent_id", "") or "").strip(),
                str(snapshot.get("new_parent_id", "") or "").strip(),
                *globally_rejected_ids,
            }
            if destination_cid in rejected_ids:
                return []
            updates.append(
                {
                    "id": str(snapshot.get("id", "") or "").strip(),
                    "old_path": str(snapshot.get("old_path", "") or ""),
                    "new_path": str(snapshot.get("new_path", "") or ""),
                    "new_cid": destination_cid,
                }
            )
        return updates

    def find_explicit_destination_list(value: Any) -> List[Dict[str, Any]]:
        if isinstance(value, dict):
            for key, child in value.items():
                if str(key or "").strip().lower() in explicit_list_keys:
                    updates = build_explicit_list_updates(child)
                    if updates:
                        return updates
                nested = find_explicit_destination_list(child)
                if nested:
                    return nested
        elif isinstance(value, list):
            for child in value:
                nested = find_explicit_destination_list(child)
                if nested:
                    return nested
        return []

    explicit_updates = find_explicit_destination_list(result)
    if explicit_updates:
        return explicit_updates

    roots: List[Any] = []
    root_keys = (
        "copied_entries",
        "new_entries",
        "copied_entry_ids",
        "new_entry_ids",
        "data",
    )
    for key in root_keys:
        if key in result:
            roots.append(result.get(key))
    response = result.get("response")
    if isinstance(response, dict):
        for key in root_keys:
            if key in response:
                roots.append(response.get(key))

    source_keys = ("source_id", "source_cid", "old_id", "old_cid", "origin_id", "from_id")
    destination_keys = (
        "new_cid",
        "destination_cid",
        "dest_cid",
        "copied_cid",
        "new_folder_id",
        "folder_id",
        "new_id",
        "destination_id",
        "dest_id",
        "cid",
        "file_id",
        "id",
    )
    candidates: List[Dict[str, str]] = []

    def collect(value: Any, source_hint: str = "") -> None:
        if isinstance(value, list):
            for child in value:
                collect(child, source_hint)
            return
        if not isinstance(value, dict):
            scalar = str(value or "").strip()
            if source_hint and scalar:
                candidates.append({"source_id": source_hint, "name": "", "cid": scalar})
            return

        source_id = next(
            (str(value.get(key, "") or "").strip() for key in source_keys if str(value.get(key, "") or "").strip()),
            source_hint,
        )
        name = str(value.get("name", "") or value.get("file_name", "") or "").strip()
        destination_id = next(
            (
                str(value.get(key, "") or "").strip()
                for key in destination_keys
                if str(value.get(key, "") or "").strip() and str(value.get(key, "") or "").strip() != "0"
            ),
            "",
        )
        if destination_id:
            candidates.append({"source_id": source_id, "name": name, "cid": destination_id})
        for key, child in value.items():
            key_text = str(key or "").strip()
            next_source_hint = key_text if key_text and any(
                key_text == str(item.get("id", "") or "").strip() for item in directory_snapshots
            ) else source_id
            if isinstance(child, (dict, list)) or next_source_hint:
                collect(child, next_source_hint)

    for root in roots:
        collect(root)

    updates: List[Dict[str, Any]] = []
    used_cids: Set[str] = set()
    for snapshot in directory_snapshots:
        source_id = str(snapshot.get("id", "") or snapshot.get("old_cid", "") or "").strip()
        source_name = str(snapshot.get("name", "") or "").strip()
        rejected_ids = {
            source_id,
            str(snapshot.get("old_cid", "") or "").strip(),
            str(snapshot.get("old_parent_id", "") or "").strip(),
            str(snapshot.get("new_parent_id", "") or "").strip(),
            *globally_rejected_ids,
        }
        matching = [
            candidate
            for candidate in candidates
            if (
                (source_id and candidate.get("source_id") == source_id)
                or (source_name and candidate.get("name") == source_name)
            )
            and candidate.get("cid") not in rejected_ids
            and candidate.get("cid") not in used_cids
        ]
        if not matching and len(directory_snapshots) == 1:
            matching = [
                candidate
                for candidate in candidates
                if candidate.get("cid") not in rejected_ids and candidate.get("cid") not in used_cids
            ]
        unique_cids = sorted({str(candidate.get("cid", "") or "").strip() for candidate in matching if str(candidate.get("cid", "") or "").strip()})
        if len(unique_cids) != 1:
            continue
        destination_cid = unique_cids[0]
        used_cids.add(destination_cid)
        updates.append(
            {
                "id": source_id,
                "old_path": str(snapshot.get("old_path", "") or ""),
                "new_path": str(snapshot.get("new_path", "") or ""),
                "new_cid": destination_cid,
            }
        )
    return updates


SCRAPER_JOB_LIMIT_DEFAULT = 10
SCRAPER_SCAN_MAX_DIRS = 80
SCRAPER_SCAN_MAX_ENTRIES = 1200
SCRAPER_BATCH_RENAME_CHUNK_SIZE = 100
SCRAPER_BATCH_MOVE_CHUNK_SIZE = 100
SCRAPER_NAME_LOOKUP_PAGE_SIZE = 1000
SCRAPER_NAME_LOOKUP_MAX_PAGES = 80
SCRAPER_JOB_ACTIVE_STATUSES = ("pending", "running", "rollback_running")
SCRAPER_GENERIC_CATEGORY_KEYS = {
    "movie",
    "movies",
    "film",
    "films",
    "tv",
    "tvshow",
    "tvshows",
    "series",
    "show",
    "shows",
    "anime",
    "animation",
    "animations",
    "cartoon",
    "cartoons",
    "documentary",
    "documentaries",
    "variety",
    "media",
    "video",
    "videos",
    "resource",
    "resources",
    "download",
    "downloads",
    "sorted",
    "scraped",
    "collection",
    "collections",
    "4k",
    "8k",
    "1080p",
    "2160p",
    "720p",
    "480p",
    "电影",
    "影片",
    "影视",
    "影視",
    "电影小库",
    "电影库",
    "影视库",
    "影視庫",
    "媒体库",
    "媒體庫",
    "剧库",
    "劇庫",
    "资源库",
    "資源庫",
    "动漫库",
    "動漫庫",
    "电影大全",
    "影视大全",
    "影視大全",
    "剧集库",
    "劇集庫",
    "电视剧",
    "剧集",
    "剧",
    "美剧",
    "日剧",
    "韩剧",
    "国剧",
    "港剧",
    "动漫",
    "动画",
    "動畫",
    "番剧",
    "新番",
    "综艺",
    "紀錄片",
    "纪录片",
    "纪录",
    "紀錄",
    "资源",
    "資源",
    "下载",
    "下載",
    "媒体",
    "视频",
    "影片库",
    "片库",
    "已整理",
    "已刮削",
    "已命名",
    "整理",
    "刮削",
    "高清",
    "蓝光",
    "藍光",
}
SCRAPER_TRAILING_RELEASE_TOKENS = {
    "nf",
    "netflix",
    "amzn",
    "amazon",
    "dsnp",
    "disney",
    "hulu",
    "atvp",
    "apple",
    "max",
    "hbo",
    "paramount",
    "peacock",
}




def normalize_scraper_provider(value: Any) -> str:
    name = str(value or "").strip().lower()
    if not name:
        return ""
    p = get_provider_or_none(name)
    if p and p.supports_folder_browse:
        return p.name
    return ""


def get_scraper_provider_label(provider: str) -> str:
    normalized = normalize_scraper_provider(provider)
    p = get_provider_or_none(normalized) if normalized else None
    return str(getattr(p, "label", "") or normalized or provider or "网盘")


def normalize_scraper_job_clear_scope(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if normalized in ("failed", "fail", "error"):
        return "failed"
    if normalized in ("rollback", "rolled_back", "rollback_only"):
        return "rollback"
    return "completed"


def _get_provider_cookie(provider: str, cfg: Optional[Dict[str, Any]] = None) -> str:
    active_cfg = cfg or get_config()
    p = get_provider_or_none(normalize_scraper_provider(provider))
    if not p:
        return ""
    return p.get_cookie(active_cfg)


def _build_scraper_operations(provider: str) -> Dict[str, bool]:
    normalized = normalize_scraper_provider(provider)
    p = get_provider_or_none(normalized)
    browse_supported = bool(p and p.supports_folder_browse)
    rename_supported = bool(p and p.supports_rename)
    move_supported = bool(p and p.supports_move)
    copy_supported = bool(p and p.supports_copy)
    delete_supported = bool(p and p.supports_delete)
    share_supported = bool(p and p.supports_share_create)
    scrape_supported = bool(browse_supported and rename_supported and move_supported)
    return {
        "browse": browse_supported,
        "create_folder": browse_supported,
        "rename": rename_supported,
        "copy": copy_supported,
        "move": move_supported,
        "delete": delete_supported,
        "share": share_supported,
        "scrape": scrape_supported,
        "rollback": scrape_supported,
    }


def _build_share_options(provider: str) -> Dict[str, Any]:
    """把网盘支持的分享档位交给前端，避免前端硬编码各家枚举。"""
    p = get_provider_or_none(normalize_scraper_provider(provider))
    if not p or not getattr(p, "supports_share_create", False):
        return {"expire_days": [], "code_length": 0, "custom_code": False, "allow_no_code": False}
    return {
        "expire_days": [int(day) for day in getattr(p, "share_expire_days", [])],
        "code_length": int(getattr(p, "share_code_length", 4) or 4),
        "custom_code": bool(getattr(p, "share_custom_code", False)),
        "allow_no_code": bool(getattr(p, "share_allow_no_code", False)),
    }


def build_scraper_providers_payload(cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    active_cfg = cfg or get_config()
    providers = []
    for p in list_enabled_providers(active_cfg):
        if not p.supports_folder_browse:
            continue
        provider = normalize_scraper_provider(p.name)
        if not provider:
            continue
        providers.append(
            {
                "provider": provider,
                "label": p.label,
                "configured": bool(p.is_configured(active_cfg)),
                "operations": _build_scraper_operations(provider),
                "share_options": _build_share_options(provider),
            }
        )
    return {"ok": True, "providers": providers}


def _require_scraper_operation(provider: str, operation: str, label: str = "") -> None:
    normalized = normalize_scraper_provider(provider)
    operations = _build_scraper_operations(normalized)
    if not operations.get(operation):
        provider_label = get_scraper_provider_label(normalized)
        operation_label = label or operation
        raise RuntimeError(f"{provider_label} 暂不支持刮削{operation_label}")


def _require_provider_cookie(provider: str) -> str:
    normalized = normalize_scraper_provider(provider)
    if not normalized:
        raise RuntimeError("网盘类型无效")
    cookie = _get_provider_cookie(normalized)
    if not cookie:
        raise RuntimeError(f"请先配置 {get_scraper_provider_label(normalized)} 认证信息")
    return cookie


def _list_provider_entries_payload(
    provider: str,
    cookie: str,
    cid: str = "0",
    *,
    folders_only: bool = False,
    offset: int = 0,
    limit: int = 0,
) -> Dict[str, Any]:
    target_id = str(cid or "0").strip() or "0"
    p = get_provider_or_none(provider)
    if not p:
        raise RuntimeError("网盘类型无效")
    if provider == "115":
        return list_115_entries_payload(
            cookie,
            target_id,
            folders_only=folders_only,
            offset=offset,
            limit=limit,
        )
    return p.list_entries_payload(cookie, target_id, folders_only=folders_only)


def _create_provider_folder(provider: str, cookie: str, cid: str, name: str) -> Dict[str, Any]:
    p = get_provider_or_none(provider)
    if not p:
        raise RuntimeError("网盘类型无效")
    return p.create_folder(cookie, cid, name)


def _rename_provider_entry(provider: str, cookie: str, entry_id: str, new_name: str, parent_id: str = "") -> Dict[str, Any]:
    _require_scraper_operation(provider, "rename", "重命名")
    p = get_provider_or_none(provider)
    return p.rename_entry(cookie, entry_id, new_name, parent_id)


def _rename_provider_entries(
    provider: str,
    cookie: str,
    renames: Dict[str, str],
    parent_id: str = "",
    *,
    verify_landing: bool = True,
) -> Dict[str, Any]:
    """批量重命名（115 官方 batch_rename 一次传多个；其他网盘逐条回退）。

    返回里带 ``landing``：115 写操作是排队的，只有回验到新名字 / 新父目录才算真的落地，
    调用方据此决定要不要把监控同步事件按"成功"收尾。
    """
    _require_scraper_operation(provider, "rename", "重命名")
    normalized = normalize_scraper_provider(provider)
    normalized_renames: Dict[str, str] = {}
    for raw_id, raw_name in (renames or {}).items():
        entry_id = str(raw_id or "").strip()
        name = str(raw_name or "").strip()
        if entry_id and name:
            normalized_renames[entry_id] = name
    if not normalized_renames:
        raise RuntimeError("重命名条目不能为空")
    if normalized == "115":
        result = dict(rename_115_entries(cookie, normalized_renames, parent_cid=parent_id) or {})
        if verify_landing:
            result["landing"] = _await_provider_writes_landed(
                provider,
                cookie,
                [
                    {
                        "id": entry_id,
                        "parent_id": str(parent_id or "").strip(),
                        "name": name,
                        "source_parent_id": str(parent_id or "").strip(),
                    }
                    for entry_id, name in normalized_renames.items()
                ],
                kind="rename",
            )
        return result
    responses = []
    for entry_id, name in normalized_renames.items():
        responses.append(_rename_provider_entry(provider, cookie, entry_id, name, parent_id))
    return {"renames": normalized_renames, "responses": responses}


def _move_provider_entries(
    provider: str,
    cookie: str,
    entry_ids: List[str],
    target_id: str,
    source_id: str = "",
    *,
    verify_landing: bool = True,
) -> Dict[str, Any]:
    """移动条目；115 额外等它真正落地（progress + 父目录回验）。

    ``verify_landing=False`` 只给失败恢复 / 回滚这类"尽力而为"的路径用，避免拖慢救援。
    """
    _require_scraper_operation(provider, "move", "移动")
    p = get_provider_or_none(provider)
    result = dict(p.move_entries(cookie, entry_ids, target_id, source_id) or {})
    if verify_landing:
        result["landing"] = _await_provider_writes_landed(
            provider,
            cookie,
            [
                {
                    "id": str(entry_id or "").strip(),
                    "parent_id": str(target_id or "").strip(),
                    "source_parent_id": str(source_id or "").strip(),
                }
                for entry_id in (entry_ids or [])
                if str(entry_id or "").strip()
            ],
            move_proid=str(result.get("move_proid", "") or ""),
            kind="move",
        )
    return result


def _copy_provider_entries(provider: str, cookie: str, entry_ids: List[str], target_id: str, source_id: str = "") -> Dict[str, Any]:
    _require_scraper_operation(provider, "copy", "复制")
    p = get_provider_or_none(provider)
    return p.copy_entries(cookie, entry_ids, target_id, source_id)


def _delete_provider_entries(provider: str, cookie: str, entry_ids: List[str], parent_id: str = "") -> Dict[str, Any]:
    _require_scraper_operation(provider, "delete", "删除")
    p = get_provider_or_none(provider)
    return p.delete_entries(cookie, entry_ids, parent_id)


def _invalidate_provider_parent(provider: str, parent_id: str = "") -> None:
    if provider == "115":
        invalidate_115_entries_cache(parent_id)


_LANDING_LANDED_RESULT: Dict[str, Any] = {
    "status": "landed",
    "pending_ids": [],
    "unknown_ids": [],
    "progress_status": "skipped",
    "waited_seconds": 0.0,
    "attempts": 0,
}


def _await_provider_writes_landed(
    provider: str,
    cookie: str,
    expects: List[Dict[str, Any]],
    *,
    move_proid: str = "",
    kind: str = "move",
) -> Dict[str, Any]:
    """等 115 写操作真正落地（先看移动任务进度，再逐条回验父目录 / 名字）。

    只有 115 需要；其他网盘接口是同步的，直接返回"已落地"。
    确认超时 / 查不出来不是搬运失败——由调用方决定按成功收尾还是走 needs_reconcile 兜底。
    """
    normalized = normalize_scraper_provider(provider)
    checkable = [
        item
        for item in (expects or [])
        if isinstance(item, dict) and str(item.get("id", "") or "").strip()
    ]
    if normalized != "115" or not checkable:
        return dict(_LANDING_LANDED_RESULT)
    kind_label = "改名" if kind == "rename" else "移动"
    try:
        return wait_115_writes_landed(
            cookie,
            checkable,
            move_proid=str(move_proid or "").strip(),
            timeout_seconds=_115_RENAME_WAIT_SECONDS if kind == "rename" else None,
            label=f"115 {kind_label}",
        )
    except Exception as exc:
        logging.info("115 %s 落地确认失败（不影响搬运结果）：%s", kind_label, str(exc)[:120])
        return {
            **_LANDING_LANDED_RESULT,
            "status": "unknown",
            "unknown_ids": [str(item.get("id", "") or "").strip() for item in checkable],
            "progress_status": "error",
        }


def _landing_pending_detail(landing: Optional[Dict[str, Any]]) -> str:
    """未确认落地时的说明文字；返回空串表示可以按成功收尾。"""
    if not isinstance(landing, dict):
        return ""
    pending_ids = [str(value) for value in (landing.get("pending_ids") or []) if str(value or "").strip()]
    if not pending_ids:
        return ""
    waited = int(float(landing.get("waited_seconds", 0) or 0))
    progress = str(landing.get("progress_status", "") or "")
    tail = f"，进度={progress}" if progress and progress != "skipped" else ""
    return f"已提交给 115，但等待 {waited} 秒仍未确认落地（{len(pending_ids)} 项{tail}）"


def _merge_scraper_landing_results(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    """把多阶段写操作各自的 landing 合并成一份（批量整理收尾判断用）。"""
    pending: List[str] = []
    unknown: List[str] = []
    waited = 0.0
    progress_statuses: List[str] = []
    for result in results or []:
        landing = result.get("landing") if isinstance(result, dict) else {}
        if not isinstance(landing, dict) or not landing:
            continue
        pending.extend(str(value) for value in (landing.get("pending_ids") or []) if str(value or "").strip())
        unknown.extend(str(value) for value in (landing.get("unknown_ids") or []) if str(value or "").strip())
        waited = max(waited, float(landing.get("waited_seconds", 0) or 0))
        status = str(landing.get("progress_status", "") or "").strip()
        if status:
            progress_statuses.append(status)
    return {
        "status": "pending" if pending else ("unknown" if unknown else "landed"),
        "pending_ids": list(dict.fromkeys(pending)),
        "unknown_ids": list(dict.fromkeys(unknown)),
        "progress_status": ",".join(dict.fromkeys(progress_statuses)),
        "waited_seconds": waited,
        "attempts": len(results or []),
    }


def _finish_scraper_syncs_with_landing(
    prepared_syncs: List[Dict[str, Any]],
    landing: Optional[Dict[str, Any]],
) -> None:
    """按"是否确认落地"收尾监控同步事件：落地按成功，否则交给 needs_reconcile 兜底。"""
    detail = _landing_pending_detail(landing)
    for prepared_sync in prepared_syncs or []:
        if detail:
            _finish_scraper_monitor_sync(prepared_sync, succeeded=False, error=detail)
        else:
            _finish_scraper_monitor_sync(prepared_sync, succeeded=True)


def _compact_scraper_entry(entry: Dict[str, Any], parent_id: str = "", parent_path: str = "") -> Dict[str, Any]:
    item = entry if isinstance(entry, dict) else {}
    is_dir = bool(item.get("is_dir"))
    entry_id = str(item.get("id", "") or "").strip()
    name = str(item.get("name", "") or "").strip()
    if not entry_id or not name:
        return {}
    effective_parent = str(item.get("parent_id", "") or parent_id or "0").strip() or "0"
    effective_parent_path = normalize_relative_path(str(item.get("parent_path", "") or parent_path or "").strip())
    path = normalize_relative_path(str(item.get("path", "") or "").strip()) or normalize_relative_path(join_relative_path(effective_parent_path, name))
    payload: Dict[str, Any] = {
        "id": entry_id,
        "name": name,
        "is_dir": is_dir,
        "size": parse_int(item.get("size") or 0),
        "parent_id": effective_parent,
        "parent_path": effective_parent_path,
        "path": path,
        "modified_at": str(item.get("modified_at", "") or "").strip(),
    }
    if is_dir:
        payload["cid"] = str(item.get("cid", "") or entry_id).strip() or entry_id
    else:
        payload["fid"] = str(item.get("fid", "") or entry_id).strip() or entry_id
    return payload


def _scraper_entry_path(entry: Dict[str, Any]) -> str:
    item = entry if isinstance(entry, dict) else {}
    path = normalize_relative_path(str(item.get("path", "") or "").strip())
    if path:
        return path
    parent_path = normalize_relative_path(str(item.get("parent_path", "") or "").strip())
    name = str(item.get("name", "") or "").strip()
    return normalize_relative_path(join_relative_path(parent_path, name))


def _scraper_path_depth(path: str) -> int:
    normalized = normalize_relative_path(str(path or "").strip())
    return len([part for part in normalized.split("/") if part])


def _is_scraper_path_descendant(path: str, ancestor_path: str) -> bool:
    normalized_path = normalize_relative_path(str(path or "").strip())
    normalized_ancestor = normalize_relative_path(str(ancestor_path or "").strip())
    if not normalized_path or not normalized_ancestor:
        return False
    return normalized_path == normalized_ancestor or normalized_path.startswith(f"{normalized_ancestor}/")


def _normalize_scraper_selected_entries(selected: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    candidates: List[Dict[str, Any]] = []
    for raw in selected or []:
        item = raw if isinstance(raw, dict) else {}
        entry = _compact_scraper_entry(
            item,
            str(item.get("parent_id", "") or "0"),
            normalize_relative_path(str(item.get("parent_path", "") or "")),
        )
        if not entry:
            continue
        entry["path"] = _scraper_entry_path(entry)
        candidates.append(entry)

    if not candidates:
        return []

    candidates.sort(
        key=lambda item: (
            _scraper_path_depth(str(item.get("path", "") or "")),
            0 if item.get("is_dir") else 1,
            str(item.get("path", "") or "").lower(),
            str(item.get("id", "") or ""),
        )
    )
    normalized: List[Dict[str, Any]] = []
    seen_ids: Set[str] = set()
    seen_paths: Set[str] = set()
    for entry in candidates:
        entry_id = str(entry.get("id", "") or "").strip()
        entry_path = _scraper_entry_path(entry)
        if not entry_id or not entry_path:
            continue
        if entry_id in seen_ids or entry_path in seen_paths:
            continue
        if any(existing.get("is_dir") and _is_scraper_path_descendant(entry_path, str(existing.get("path", "") or "")) for existing in normalized):
            continue
        normalized.append(entry)
        seen_ids.add(entry_id)
        seen_paths.add(entry_path)
    return normalized


def list_scraper_entries(
    provider: str,
    cid: str = "0",
    force_refresh: bool = False,
    search: str = "",
    offset: int = 0,
    limit: int = 0,
) -> Dict[str, Any]:
    normalized = normalize_scraper_provider(provider)
    cookie = _require_provider_cookie(normalized)
    target_id = str(cid or "0").strip() or "0"
    if force_refresh:
        _invalidate_provider_parent(normalized, target_id)
    keyword = str(search or "").strip()
    search_source = "local"
    if normalized == "115" and keyword:
        try:
            payload = search_115_entries(
                cookie,
                target_id,
                keyword,
                offset=max(0, int(offset or 0)),
                limit=max(20, min(int(limit or 300), 1000)),
            )
            search_source = "official"
        except Exception:
            # 官方搜索不可用时退回分页列表 + 本地过滤，保证搜索功能仍可用。
            payload = _list_provider_entries_payload(
                normalized,
                cookie,
                target_id,
                folders_only=False,
                offset=max(0, int(offset or 0)),
                limit=max(20, min(int(limit or 300), 1000)),
            )
            search_source = "local"
    else:
        payload = _list_provider_entries_payload(
            normalized,
            cookie,
            target_id,
            folders_only=False,
            offset=max(0, int(offset or 0)),
            limit=max(20, min(int(limit or 300), 1000)),
        )
    raw_entries = payload.get("entries", []) if isinstance(payload, dict) else []
    entries = []
    for raw_item in raw_entries:
        compact = _compact_scraper_entry(raw_item, "" if search_source == "official" else target_id)
        if compact:
            entries.append(compact)
    if search_source == "official":
        # 官方搜索命中网盘任意位置，不能把结果当成当前目录的子项补全路径。
        for raw_item, entry in zip(raw_entries, entries):
            entry["search_result"] = True
            raw_path = str((raw_item if isinstance(raw_item, dict) else {}).get("path", "") or "").strip()
            entry["path_unknown"] = not raw_path
            real_parent = str(entry.get("parent_id", "") or "").strip()
            if not real_parent or real_parent == "0":
                entry["parent_id"] = ""
                entry["parent_path"] = ""
            if not raw_path:
                entry["path"] = str(entry.get("name", "") or "")
    if keyword and search_source == "local":
        lower_keyword = keyword.lower()
        entries = [item for item in entries if lower_keyword in str(item.get("name", "")).lower()]
    summary = payload.get("summary", {}) if isinstance(payload, dict) and isinstance(payload.get("summary"), dict) else {}
    return {
        "ok": True,
        "provider": normalized,
        "cid": target_id,
        "entries": entries,
        "count": parse_int(payload.get("count", len(entries)), default=len(entries)),
        "offset": max(0, parse_int(payload.get("offset", offset), default=0)),
        "next_offset": parse_int(payload.get("next_offset", offset + len(entries)), default=offset + len(entries)),
        "has_more": bool(payload.get("has_more", False)),
        "entries_complete": bool(payload.get("entries_complete", False)),
        "search": bool(keyword),
        "search_source": search_source,
        "summary": {
            "folder_count": max(0, parse_int(summary.get("folder_count", 0), 0)),
            "file_count": max(0, parse_int(summary.get("file_count", 0), 0)),
        },
    }


def resolve_scraper_path_entry(provider: str, path: str) -> Dict[str, Any]:
    """把人类可读路径解析成 115 的刮削条目（id/parent_id/name/is_dir/path）。

    仅支持 115：父目录复用现有分页解析 ``resolve_115_folder_id_by_path``，
    叶子条目复用分页查找 ``resolve_115_entry_by_name``，避免大目录漏匹配。
    返回的条目可直接作为 rename/move/copy/delete 的 ``entries`` 快照，
    保证监控同步事件链不丢失。
    """
    normalized = normalize_scraper_provider(provider)
    if normalized != "115":
        raise RuntimeError(f"路径操作当前仅支持 115，{normalized} 请改用 entry_id/entry_ids 参数")
    cfg = get_config()
    cookie = str(cfg.get("cookie_115", "") or "").strip()
    if not cookie:
        raise RuntimeError("115 Cookie 未配置")
    normalized_path = normalize_relative_path(str(path or "").strip())
    if not normalized_path:
        raise RuntimeError("路径无效")
    leaf_name = str(os.path.basename(normalized_path) or "").strip()
    if not leaf_name:
        raise RuntimeError("路径必须包含文件名或目录名")
    parent_rel = normalize_relative_path(os.path.dirname(normalized_path))
    parent_cid = resolve_115_folder_id_by_path(cookie, parent_rel) if parent_rel else "0"
    matched = resolve_115_entry_by_name(cookie, parent_cid, leaf_name)
    entry = _compact_scraper_entry(matched, parent_cid) if matched else {}
    if not entry:
        raise RuntimeError(f"未找到文件/目录: {normalized_path}")
    entry["path"] = normalized_path
    return entry


def resolve_scraper_folder_path(provider: str, cid: str) -> Dict[str, Any]:
    """按目录 id 返回网盘真实相对路径（目前仅 115 提供祖先链查询）。

    用于 115 官方搜索结果命中网盘任意位置时，进入该目录后恢复真实路径栏；
    其它网盘没有该能力时返回空路径，前端保持“根目录 / 该文件夹”的兜底显示。
    """
    normalized = normalize_scraper_provider(provider)
    target_id = str(cid or "0").strip() or "0"
    if normalized != "115":
        return {"ok": True, "provider": normalized, "cid": target_id, "path": "", "ancestors": []}
    cookie = _require_provider_cookie(normalized)
    resolved = resolve_115_folder_path(cookie, target_id)
    return {
        "ok": True,
        "provider": normalized,
        "cid": str(resolved.get("cid", "") or target_id).strip() or target_id,
        "path": str(resolved.get("path", "") or "").strip(),
        "ancestors": resolved.get("ancestors") or [],
    }


def resolve_scraper_dest_folder_id(provider: str, dest: str) -> str:
    """解析 move/copy 的目标目录路径为目标网盘内的目录 ID。

    115 走分页版 ``resolve_115_folder_id_by_path``（大目录不漏匹配）；其他网盘走
    provider 自己的 ``resolve_folder_id_by_path``，按名字逐层向下找，找不到会抛出
    带完整路径的错误。接收夹挂在非 115 网盘时，分发目标就是走这条分支。
    """
    normalized = normalize_scraper_provider(provider)
    normalized_dest = normalize_relative_path(str(dest or "").strip())
    if not normalized_dest:
        raise RuntimeError("目标路径无效")
    cookie = _require_provider_cookie(normalized)
    if normalized == "115":
        return resolve_115_folder_id_by_path(cookie, normalized_dest)
    p = get_provider_or_none(normalized)
    if not p:
        raise RuntimeError("网盘类型无效")
    resolved = str(p.resolve_folder_id_by_path(cookie, normalized_dest) or "").strip()
    if not resolved:
        raise RuntimeError(f"未找到目标目录：{normalized_dest}")
    return resolved


def _resolve_scraper_selected_paths(
    provider: str,
    selected: Optional[List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    """把只带 ``path`` 的条目解析成带 id/name 的条目（仅 115 支持路径）。"""
    normalized: List[Dict[str, Any]] = []
    for raw in selected or []:
        item = raw if isinstance(raw, dict) else {}
        entry_id = str(item.get("id", "") or "").strip()
        entry_path = str(item.get("path", "") or "").strip()
        if not entry_id and entry_path:
            resolved = resolve_scraper_path_entry(provider, entry_path)
            if resolved:
                item = {**item, **resolved}
        normalized.append(item)
    return normalized


def create_scraper_folder(
    provider: str,
    cid: str,
    name: str,
    parent_path: Optional[str] = None,
    request_id: str = "",
) -> Dict[str, Any]:
    normalized = normalize_scraper_provider(provider)
    cookie = _require_provider_cookie(normalized)
    parent_id = str(cid or "0").strip() or "0"
    folder_name = str(name or "").strip()
    normalized_parent_path = normalize_relative_path(str(parent_path or "").strip())
    prepared = _prepare_scraper_monitor_sync(
        normalized,
        "create",
        [
            {
                "id": "",
                "name": folder_name,
                "path": join_relative_path(normalized_parent_path, folder_name),
                "new_path": join_relative_path(normalized_parent_path, folder_name),
                "new_parent_id": parent_id,
                "is_dir": True,
            }
        ]
        if normalized == "115" and parent_path is not None
        else [],
        source_action="scraper:folder:create",
        dedupe_key=_direct_monitor_change_key("folder-create", request_id),
    )
    try:
        folder = _create_provider_folder(normalized, cookie, parent_id, folder_name)
    except Exception as exc:
        _finish_scraper_monitor_sync(prepared, succeeded=False, error=str(exc))
        raise
    _invalidate_provider_parent(normalized, parent_id)
    if normalized == "115" and isinstance(folder, dict):
        folder_id = str(
            folder.get("id", "")
            or folder.get("cid", "")
            or folder.get("folder_id", "")
            or ""
        ).strip()
        if folder_id and folder_id != parent_id:
            _update_scraper_monitor_sync(
                prepared,
                [
                    {
                        "new_path": join_relative_path(normalized_parent_path, folder_name),
                        "new_parent_id": parent_id,
                        "new_cid": folder_id,
                    }
                ],
            )
    monitor_sync = _finish_scraper_monitor_sync(prepared, succeeded=True)
    return {"ok": True, "provider": normalized, "cid": parent_id, "folder": folder, "monitor_sync": monitor_sync}


def rename_scraper_entry(
    provider: str,
    entry_id: str,
    parent_id: str,
    name: str,
    entry: Optional[Dict[str, Any]] = None,
    request_id: str = "",
) -> Dict[str, Any]:
    normalized = normalize_scraper_provider(provider)
    cookie = _require_provider_cookie(normalized)
    matched_entries = _select_requested_monitor_snapshots(
        [entry] if isinstance(entry, dict) else [],
        [entry_id],
    )
    source_entry = matched_entries[0] if matched_entries else {}
    old_path = normalize_relative_path(str(source_entry.get("path", "") or ""))
    new_path = normalize_relative_path(join_relative_path(os.path.dirname(old_path), str(name or "").strip())) if old_path else ""
    prepared = _prepare_scraper_monitor_sync(
        normalized,
        "rename",
        [
            {
                **source_entry,
                "id": str(source_entry.get("id", "") or entry_id),
                "path": old_path,
                "old_path": old_path,
                "new_path": new_path,
                "old_parent_id": str(source_entry.get("parent_id", "") or parent_id).strip(),
                "new_parent_id": str(source_entry.get("parent_id", "") or parent_id).strip(),
                "old_cid": str(source_entry.get("cid", "") or (entry_id if bool(source_entry.get("is_dir")) else "")).strip(),
                "new_cid": str(source_entry.get("cid", "") or (entry_id if bool(source_entry.get("is_dir")) else "")).strip(),
                "name": str(source_entry.get("name", "") or ""),
            }
        ]
        if normalized == "115" and old_path and new_path
        else [],
        source_action="scraper:entry:rename",
        dedupe_key=_direct_monitor_change_key("rename", request_id),
    )
    try:
        result = _rename_provider_entry(normalized, cookie, entry_id, name, parent_id)
    except Exception as exc:
        _finish_scraper_monitor_sync(prepared, succeeded=False, error=str(exc))
        raise
    _invalidate_provider_parent(normalized, parent_id)
    landing = _await_provider_writes_landed(
        normalized,
        cookie,
        [
            {
                "id": str(entry_id or "").strip(),
                "parent_id": str(parent_id or "").strip(),
                "name": str(name or "").strip(),
                "source_parent_id": str(parent_id or "").strip(),
            }
        ],
        kind="rename",
    )
    pending_detail = _landing_pending_detail(landing)
    if pending_detail:
        monitor_sync = _finish_scraper_monitor_sync(prepared, succeeded=False, error=pending_detail)
    else:
        monitor_sync = _finish_scraper_monitor_sync(prepared, succeeded=True)
    return {
        "ok": True,
        "provider": normalized,
        "entry": result,
        "monitor_sync": monitor_sync,
        "landing": landing,
    }


def check_scraper_folder_rename_warning(provider: str, old_path: str, new_path: str) -> Dict[str, Any]:
    normalized = normalize_scraper_provider(provider) or "115"
    normalized_old_path = normalize_relative_path(str(old_path or "").strip())
    normalized_new_path = normalize_relative_path(str(new_path or "").strip())
    if not normalized_old_path or not normalized_new_path:
        raise RuntimeError("文件夹路径无效")
    warning = _collect_scraper_subscription_rename_warning(normalized, normalized_old_path, normalized_new_path)
    return {
        "ok": True,
        "provider": normalized,
        "old_path": normalized_old_path,
        "new_path": normalized_new_path,
        "warning": warning,
    }


def move_scraper_entries(
    provider: str,
    entry_ids: List[str],
    target_cid: str,
    source_cid: str = "",
    entries: Optional[List[Dict[str, Any]]] = None,
    target_parent_path: Optional[str] = None,
    request_id: str = "",
    source_action: str = "",
    monitor_run_id: str = "",
) -> Dict[str, Any]:
    normalized = normalize_scraper_provider(provider)
    cookie = _require_provider_cookie(normalized)
    snapshots = _build_transfer_monitor_snapshots(
        normalized,
        entries,
        target_parent_path,
        target_parent_id=target_cid,
        operation="move",
        entry_ids=entry_ids,
    )
    prepared = _prepare_scraper_monitor_sync(
        normalized,
        "move",
        snapshots,
        # 默认仍是用户直接移动；快捷导入等"系统自己搬的"传入 scraper-job: 前缀，
        # 复用监控侧既有守卫，避免刚整理完又被目标监控任务二次自动刮削。
        source_action=str(source_action or "").strip() or "scraper:entry:move",
        dedupe_key=_direct_monitor_change_key("move", request_id),
        monitor_run_id=str(monitor_run_id or "").strip(),
    )
    try:
        result = _move_provider_entries(normalized, cookie, entry_ids, target_cid, source_cid)
    except Exception as exc:
        _finish_scraper_monitor_sync(prepared, succeeded=False, error=str(exc))
        raise
    _invalidate_provider_parent(normalized, source_cid)
    _invalidate_provider_parent(normalized, target_cid)
    landing = result.get("landing") if isinstance(result, dict) else {}
    pending_detail = _landing_pending_detail(landing)
    if pending_detail:
        # 115 收下了请求但还没落地：事件留给 needs_reconcile 兜底补扫，别当成"搬完了"。
        monitor_sync = _finish_scraper_monitor_sync(prepared, succeeded=False, error=pending_detail)
    else:
        monitor_sync = _finish_scraper_monitor_sync(prepared, succeeded=True)
    return {
        "ok": True,
        "provider": normalized,
        "result": result,
        "monitor_sync": monitor_sync,
        "landing": landing,
    }


def copy_scraper_entries(
    provider: str,
    entry_ids: List[str],
    target_cid: str,
    source_cid: str = "",
    entries: Optional[List[Dict[str, Any]]] = None,
    target_parent_path: Optional[str] = None,
    request_id: str = "",
) -> Dict[str, Any]:
    normalized = normalize_scraper_provider(provider)
    cookie = _require_provider_cookie(normalized)
    snapshots = _build_transfer_monitor_snapshots(
        normalized,
        entries,
        target_parent_path,
        target_parent_id=target_cid,
        operation="copy",
        entry_ids=entry_ids,
    )
    prepared = _prepare_scraper_monitor_sync(
        normalized,
        "copy",
        snapshots,
        source_action="scraper:entry:copy",
        dedupe_key=_direct_monitor_change_key("copy", request_id),
    )
    try:
        result = _copy_provider_entries(normalized, cookie, entry_ids, target_cid, source_cid)
    except Exception as exc:
        _finish_scraper_monitor_sync(prepared, succeeded=False, error=str(exc))
        raise
    _invalidate_provider_parent(normalized, target_cid)
    if normalized == "115":
        copy_updates = _extract_copy_destination_cids(
            result,
            snapshots,
            target_parent_id=target_cid,
            request_id=request_id,
        )
        if copy_updates:
            _update_scraper_monitor_sync(prepared, copy_updates)
    monitor_sync = _finish_scraper_monitor_sync(prepared, succeeded=True)
    return {"ok": True, "provider": normalized, "result": result, "monitor_sync": monitor_sync}


def delete_scraper_entries(
    provider: str,
    entry_ids: List[str],
    parent_id: str = "",
    entries: Optional[List[Dict[str, Any]]] = None,
    request_id: str = "",
) -> Dict[str, Any]:
    normalized = normalize_scraper_provider(provider)
    cookie = _require_provider_cookie(normalized)
    selected_entries = _select_requested_monitor_snapshots(entries, entry_ids)
    snapshots = (
        [
            {
                **item,
                "old_parent_id": str(item.get("parent_id", "") or parent_id).strip(),
            }
            for item in selected_entries
            if isinstance(item, dict) and str(item.get("path", "") or "").strip()
        ]
        if normalized == "115"
        else []
    )
    prepared = _prepare_scraper_monitor_sync(
        normalized,
        "delete",
        snapshots,
        source_action="scraper:entry:delete",
        dedupe_key=_direct_monitor_change_key("delete", request_id),
    )
    try:
        result = _delete_provider_entries(normalized, cookie, entry_ids, parent_id)
    except Exception as exc:
        _finish_scraper_monitor_sync(prepared, succeeded=False, error=str(exc))
        raise
    _invalidate_provider_parent(normalized, parent_id)
    monitor_sync = _finish_scraper_monitor_sync(prepared, succeeded=True)
    return {"ok": True, "provider": normalized, "result": result, "monitor_sync": monitor_sync}


SCRAPER_SHARE_MAX_ENTRIES = 100
# 提取码字符集：去掉 0/O/1/I/l 这类易混字符，避免对方输错。
_SCRAPER_SHARE_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def normalize_share_code_mode(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in ("custom", "manual", "fixed"):
        return "custom"
    if text in ("none", "off", "no", "public"):
        return "none"
    return "random"


def generate_share_code(length: int = 4) -> str:
    size = max(3, min(8, int(length or 4)))
    return "".join(secrets.choice(_SCRAPER_SHARE_CODE_ALPHABET) for _ in range(size))


def create_scraper_share(
    provider: str,
    entry_ids: List[str],
    *,
    expire_days: int = 7,
    code_mode: str = "random",
    custom_code: str = "",
) -> Dict[str, Any]:
    """把勾选的条目打包成一个分享链接。

    只读操作：不改文件、不删源，也不产生监控 / STRM 同步事件。
    ``code_mode``：``random`` 后端生成随机提取码；``custom`` 用用户指定码；
    ``none`` 不要提取码（仅当网盘支持，115 不支持）。
    """
    normalized = normalize_scraper_provider(provider)
    if not normalized:
        raise RuntimeError("网盘类型无效")
    p = get_provider_or_none(normalized)
    if not p:
        raise RuntimeError("网盘类型无效")
    if not getattr(p, "supports_share_create", False):
        provider_label = get_scraper_provider_label(normalized)
        raise RuntimeError(f"{provider_label} 暂不支持创建分享")
    cookie = _require_provider_cookie(normalized)
    ids = [str(item or "").strip() for item in (entry_ids or []) if str(item or "").strip()]
    if not ids:
        raise RuntimeError("请选择要分享的文件")
    if len(ids) > SCRAPER_SHARE_MAX_ENTRIES:
        raise RuntimeError(f"一次最多分享 {SCRAPER_SHARE_MAX_ENTRIES} 个条目")
    options = _build_share_options(normalized)
    allowed_days = options.get("expire_days") or []
    try:
        days = int(expire_days)
    except Exception as exc:
        raise RuntimeError("分享有效期无效") from exc
    if allowed_days and days not in allowed_days:
        raise RuntimeError(f"{get_scraper_provider_label(normalized)} 的分享有效期不支持 {days} 天")
    mode = normalize_share_code_mode(code_mode)
    code_length = int(options.get("code_length") or 4)
    if mode == "custom":
        if not options.get("custom_code"):
            raise RuntimeError(f"{get_scraper_provider_label(normalized)} 不支持自定义提取码")
        receive_code = str(custom_code or "").strip().upper()
        if len(receive_code) != code_length or not receive_code.isalnum():
            raise RuntimeError(f"提取码需要 {code_length} 位字母或数字")
    elif mode == "none":
        if not options.get("allow_no_code"):
            raise RuntimeError(f"{get_scraper_provider_label(normalized)} 的分享必须带提取码")
        receive_code = ""
    else:
        receive_code = generate_share_code(code_length)
    result = p.create_share(cookie, ids, expire_days=days, receive_code=receive_code)
    payload = result if isinstance(result, dict) else {}
    return {
        "ok": True,
        "provider": normalized,
        "share_url": str(payload.get("share_url", "") or "").strip(),
        "receive_code": str(payload.get("receive_code", "") or "").strip().upper(),
        "expires_at": int(payload.get("expires_at") or 0),
        "expire_days": days,
        "entry_count": len(ids),
    }


# === 分享前的影视信息嗅探（只读） ===
# 网盘不允许自定义分享标题（115 的 updateshare 拒绝 share_title，夸克创建时的 title 被忽略），
# 所以「带影视信息」只能体现在弹窗展示和复制文案里，这里只负责猜片名 / 年份 / 类型 / 集数。
SCRAPER_SHARE_SCAN_MAX_DIRS = 40
SCRAPER_SHARE_SCAN_MAX_FILES = 3000
SCRAPER_SHARE_SCAN_MAX_DEPTH = 2
_SCRAPER_SHARE_SEASON_RE = re.compile(r"(?:season\s*0*(\d{1,2})|第\s*(\d{1,2})\s*季)", re.IGNORECASE)
_SCRAPER_SHARE_VIDEO_SUFFIXES = {
    ".mp4", ".mkv", ".avi", ".ts", ".m2ts", ".mov", ".wmv",
    ".flv", ".rmvb", ".webm", ".mpg", ".mpeg", ".iso", ".strm",
}


def _scraper_share_season_number(value: str) -> int:
    matched = _SCRAPER_SHARE_SEASON_RE.search(str(value or ""))
    if not matched:
        return 0
    for group in matched.groups():
        if group:
            try:
                return max(0, int(group))
            except Exception:
                return 0
    return 0


def _scraper_share_episode_number(name: str) -> int:
    """从文件名取集号：SxxEyy / 第N集 / EPxx 优先，认不出来再退回通用数字集号解析。"""
    text = str(name or "").strip()
    if not text:
        return 0
    stem = _strip_extension(text)
    for pattern, group in (
        (RESOURCE_SEASON_EPISODE_REGEX, 2),
        (RESOURCE_EPISODE_ONLY_REGEX, 1),
        (RESOURCE_EPISODE_CODE_REGEX, 1),
    ):
        matched = pattern.search(stem)
        if not matched:
            continue
        try:
            return max(0, int(matched.group(group)))
        except Exception:
            continue
    cn_matched = RESOURCE_EPISODE_ONLY_CN_REGEX.search(stem)
    if cn_matched:
        value = _scraper_cn_number(cn_matched.group(1))
        if value > 0:
            return value
    try:
        return max(0, int(_extract_numeric_episode_from_filename(text) or 0))
    except Exception:
        return 0


def _scan_scraper_share_episodes(provider: str, entries: List[Dict[str, Any]]) -> Dict[str, Any]:
    """按实际文件数集数：文件夹最多扫 2 层（剧目录 → Season NN → 文件），有上限防御。"""
    p = get_provider_or_none(normalize_scraper_provider(provider))
    if not p:
        return {"episodes": [], "video_count": 0, "seasons": [], "truncated": False, "scanned_dirs": 0}
    cookie = _require_provider_cookie(provider)
    episodes: Set[int] = set()
    seasons: Set[int] = set()
    video_count = 0
    scanned_dirs = 0
    dirs_left = SCRAPER_SHARE_SCAN_MAX_DIRS
    files_left = SCRAPER_SHARE_SCAN_MAX_FILES
    truncated = False
    queue: List[Tuple[str, int]] = []

    for entry in entries:
        item = entry if isinstance(entry, dict) else {}
        entry_id = str(item.get("id", "") or "").strip()
        if not entry_id:
            continue
        name = str(item.get("path") or item.get("name") or "").strip()
        if not item.get("is_dir"):
            if os.path.splitext(name)[1].lower() in _SCRAPER_SHARE_VIDEO_SUFFIXES:
                video_count += 1
                episode = _scraper_share_episode_number(name)
                if episode > 0:
                    episodes.add(episode)
            continue
        season = _scraper_share_season_number(name)
        if season:
            seasons.add(season)
        queue.append((entry_id, 1))

    while queue:
        cid, depth = queue.pop(0)
        if dirs_left <= 0:
            truncated = True
            break
        dirs_left -= 1
        scanned_dirs += 1
        try:
            items = p.list_entries(cookie, cid)
        except Exception:
            truncated = True
            continue
        for item in items or []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if item.get("is_dir"):
                season = _scraper_share_season_number(name)
                if season:
                    seasons.add(season)
                child_id = str(item.get("id", "") or "").strip()
                if child_id and depth < SCRAPER_SHARE_SCAN_MAX_DEPTH and dirs_left > 0:
                    queue.append((child_id, depth + 1))
                continue
            if os.path.splitext(name)[1].lower() not in _SCRAPER_SHARE_VIDEO_SUFFIXES:
                continue
            if files_left <= 0:
                truncated = True
                break
            files_left -= 1
            video_count += 1
            episode = _scraper_share_episode_number(name)
            if episode > 0:
                episodes.add(episode)

    ordered = sorted(episodes)
    missing: List[int] = []
    if ordered:
        present = set(ordered)
        missing = [number for number in range(1, ordered[-1] + 1) if number not in present][:20]
    return {
        "episodes": ordered,
        "missing": missing,
        "seasons": sorted(seasons),
        "video_count": video_count,
        "scanned_dirs": scanned_dirs,
        "truncated": truncated,
    }


def inspect_scraper_share_media(provider: str, entries: List[Dict[str, Any]]) -> Dict[str, Any]:
    """分享弹窗打开「影视信息」时的嗅探：猜片名 / 年份 / 类型 + 实扫集数（只读，不改任何文件）。"""
    normalized = normalize_scraper_provider(provider)
    if not normalized:
        raise RuntimeError("网盘类型无效")
    picked = [item for item in (entries or []) if isinstance(item, dict)]
    if not picked:
        raise RuntimeError("请选择要分享的条目")
    guessed = identify_scraper_media({"provider": normalized, "entries": picked})
    names = [str(item.get("path") or item.get("name") or "").strip() for item in picked]
    tmdb_marker = ""
    for name in names:
        tmdb_marker = _scraper_folder_tmdb_marker(name)
        if tmdb_marker:
            break
    scan = _scan_scraper_share_episodes(normalized, picked)
    # 光看目录名很难判类型（「光阴之外 (2025)」不带 SxxEyy），所以以实扫结果为准：
    # 有季目录、或数出 ≥2 个集号，就当电视剧。
    is_tv = (
        str(guessed.get("media_type", "")) == "tv"
        or bool(scan.get("seasons"))
        or len(scan.get("episodes") or []) >= 2
    )
    return {
        "ok": True,
        "provider": normalized,
        "query": str(guessed.get("query") or "").strip(),
        "year": str(guessed.get("year") or "").strip(),
        "media_type": "tv" if is_tv else "movie",
        "tmdb_id": parse_int(tmdb_marker, default=0),
        "episode_count": len(scan.get("episodes") or []),
        "episodes": scan.get("episodes") or [],
        "missing": scan.get("missing") or [],
        "seasons": scan.get("seasons") or [],
        "video_count": int(scan.get("video_count") or 0),
        "truncated": bool(scan.get("truncated")),
        "entry_count": len(picked),
    }


def _strip_extension(name: str) -> str:
    text = str(name or "").strip()
    stem, ext = os.path.splitext(text)
    suffix = str(ext or "").lstrip(".")
    # 只有像真实扩展名的后缀（纯字母数字、长度 1-5）才裁剪；
    # 文件夹名/发布组括号里的 ".BZ]"、".GG" 等不能被误判为扩展名。
    if suffix and suffix.isalnum() and 1 <= len(suffix) <= 5 and stem:
        return stem
    return text


def _is_scraper_excluded_archive(name: str) -> bool:
    return os.path.splitext(str(name or "").strip())[1].lower() in {".zip", ".rar"}


def _normalize_scraper_keyword_compact(value: str) -> str:
    text = unicodedata.normalize("NFKC", str(value or "").strip()).lower()
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", text)


def _trim_scraper_trailing_noise_tokens(value: str) -> str:
    tokens = str(value or "").strip().split()
    while len(tokens) >= 3 and tokens[-1].lower() in (
        SCRAPER_TRAILING_RELEASE_TOKENS | {"h", "x", "片源", "原盘", "全集", "完结", "连载"}
    ):
        tokens.pop()
    while tokens and any(fragment == tokens[-1] for fragment in _scraper_cn_ad_site_matches(tokens[-1])):
        tokens.pop()
    return " ".join(tokens)


def _is_scraper_release_group_token(value: str) -> bool:
    """判断 token 是否像发布组名：全大写可含数字（ADDICTION/YTS.MX/D-Z0N3），
    或小写后跟大写（NORDiC/ADDiCTiON/XviD）。"""
    token = str(value or "").strip()
    if not token or len(token) > 24:
        return False
    compact = re.sub(r"[._\s-]+", "", token)
    if len(compact) < 2 or len(compact) > 24 or not re.search(r"[A-Za-z]", compact):
        return False
    if re.fullmatch(r"[A-Z0-9]+", compact):
        return True
    return bool(re.search(r"[a-z][A-Z]", token))


def _trim_scraper_trailing_release_group(value: str) -> str:
    tokens = str(value or "").strip().split()
    while len(tokens) >= 2 and _is_scraper_release_group_token(tokens[-1]):
        tokens.pop()
    return " ".join(tokens).strip(" -_.")


SCRAPER_SITE_TLD_PATTERN = r"(?:com|org|net|tv|me|cc|xyz|site|top|club|io|co|info|biz)"

# 常见中文发布站点词条（不依赖具体网址）：网址不同也能命中。
SCRAPER_CN_AD_SITE_PHRASES = (
    "高清剧集网", "高清电影网", "高清影视网", "免费影视网", "免费电影网",
    "免费高清网", "电影天堂", "影视天堂", "剧集天堂", "电视剧天堂",
    "影视资源网", "资源分享网", "电影首发站", "首发电影网", "最新影视",
    "天天影视", "极速影视", "飞速影视", "星辰影视", "樱花影视", "在线影视",
)

_SCRAPER_CN_AD_PHRASE_ALT = "|".join(re.escape(phrase) for phrase in SCRAPER_CN_AD_SITE_PHRASES)

_SCRAPER_CN_AD_PHRASE_RE = re.compile(
    rf"(?i)(?:{_SCRAPER_CN_AD_PHRASE_ALT})"
    rf"\s*(?:www[\s.]*[a-z0-9.-]+)?"
    rf"\s*(?:发布|首发|分享|出品|压制|制作|整理|更新)?"
)

_SCRAPER_CN_AD_SITE_ACTION_RE = re.compile(
    rf"(?i)[一-龥A-Za-z0-9]{{2,12}}?(?:网|站|论坛|社区|吧|组)"
    rf"\s*(?:www[\s.]*[a-z0-9.-]+)?"
    rf"\s*(?:发布|首发|分享|出品|压制|制作|整理|更新)"
)

# 常见“发布页 / 官网 / 推广话术”（不依赖具体网址）：站点广告图几乎都带这些词。
# 这份词表同时给文件名清理（噪声词）和广告文件识别用，避免两处口径不一致。
SCRAPER_CN_AD_PROMO_PHRASES = (
    "全网首发", "独家首发", "地址发布页", "发布地址", "永久地址", "备用地址",
    "最新地址", "官网地址", "防走丢", "收藏本站", "最新网址", "发布页",
    # 长词在前，短词在后，避免 “官网” 抢先匹配掉 “官方网站 / 官方网址”。
    "官方网站", "官方网址", "官网", "请访问", "访问网站", "更多剧集", "更多电影",
    "更多资源", "更多精彩", "免费下载", "在线观看",
    # 站点引流整句：真实案例是文件名/文件夹名整段只有这句推广话术，没有任何片名。
    # 2026-11-26 补 “更多高品质资源请访问”：站点把 “无水印” 去掉后，
    # 只剩 “高品质资源” 命中，残留的 “更多” 让整句判断漏掉（真实案例见下方 `_is_scraper_promotional_only`）。
    "更多无水印高品质资源请访问", "更多高品质资源请访问",
    "无水印高品质资源", "高品质资源", "更多高品质资源", "更多优质资源",
    "无水印高清资源", "更多高清资源", "高清资源", "更多无水印",
    "最新域名", "备用域名", "永久域名", "更换域名", "备用网址", "永久网址",
    # 社交引流 / 版权声明式水印：词形明确，不会出现在正常片名里。
    "扫码关注", "关注公众号", "微信公众号", "二维码", "加入群聊",
    "仅供学习", "仅供交流", "请勿传播", "收集于网络", "资源来源于网络",
)

_SCRAPER_CN_AD_PROMO_RE = re.compile(
    "|".join(re.escape(phrase) for phrase in SCRAPER_CN_AD_PROMO_PHRASES)
)

# 常见附属信息短语（不是片名的一部分）：字幕/水印/版本/音轨/资源渠道等。
SCRAPER_COMMON_NOISE_PHRASES = (
    "无字片源", "无字幕版", "无字幕", "无水印", "无广告", "无删减", "未删减", "未删节",
    "完整版", "加长版", "剧场版", "导演剪辑版", "重制版", "修复版", "高清修复版", "4k修复版",
    "国配版", "国语版", "国语配音", "国语音轨", "粤语版", "双音轨", "多音轨", "中英双语", "国粤双语",
    "特效中字", "内嵌中字", "外挂字幕", "简体中字", "繁体中字",
    "中文字幕", "中文配音", "中文音轨", "中文版",
    "提取码", "磁力链接", "种子下载", "网盘下载", "百度网盘", "夸克网盘", "阿里云盘", "天翼云盘", "城通网盘",
) + SCRAPER_CN_AD_PROMO_PHRASES

_SCRAPER_COMMON_NOISE_RE = re.compile(
    "|".join(re.escape(phrase) for phrase in SCRAPER_COMMON_NOISE_PHRASES),
    re.IGNORECASE,
)

# 只在词边界出现的独立噪声词：不能按子串全局替换（会误伤“我的中文老师”这类真实片名），
# 只清理作为独立 token 出现的“中文/国语”（如 片名.中文.1080p、片名[国语]）。
SCRAPER_STANDALONE_NOISE_WORDS = ("中文", "国语")
_SCRAPER_STANDALONE_NOISE_KEYS = frozenset(
    _normalize_scraper_keyword_compact(word) for word in SCRAPER_STANDALONE_NOISE_WORDS
)
_SCRAPER_STANDALONE_NOISE_RE = re.compile(
    "(?<![\u4e00-\u9fff])(?:"
    + "|".join(re.escape(word) for word in SCRAPER_STANDALONE_NOISE_WORDS)
    + ")(?![\u4e00-\u9fff])"
)

_NOISE_RULES_CACHE: Dict[Tuple[Tuple[str, ...], Tuple[str, ...]], Tuple[re.Pattern, re.Pattern, frozenset]] = {}


def _normalize_scraper_noise_items(value: Any) -> Tuple[str, ...]:
    if isinstance(value, str):
        raw_items = re.split(r"[\r\n,]+", value)
    elif isinstance(value, (list, tuple)):
        raw_items = value
    else:
        raw_items = []
    normalized: List[str] = []
    seen: Set[str] = set()
    for raw in raw_items:
        item = str(raw or "").strip()
        if not item or item in seen:
            continue
        seen.add(item)
        normalized.append(item)
    return tuple(normalized)


def _get_scraper_noise_rules() -> Tuple[re.Pattern, re.Pattern, frozenset]:
    """返回（复合词正则、独立词正则、独立词 key 集合），内置词表 + 设置里的自定义词。"""
    try:
        cfg = get_config()
    except Exception:
        # 配置存储不可用时（如单测环境、启动早期）回退到内置词表，行为与旧版一致。
        cfg = {}
    custom_phrases = _normalize_scraper_noise_items(cfg.get("scraper_noise_phrases") or [])
    custom_words = _normalize_scraper_noise_items(cfg.get("scraper_standalone_noise_words") or [])
    cache_key = (custom_phrases, custom_words)
    cached = _NOISE_RULES_CACHE.get(cache_key)
    if cached is not None:
        return cached
    phrases = tuple(SCRAPER_COMMON_NOISE_PHRASES) + custom_phrases
    words = tuple(SCRAPER_STANDALONE_NOISE_WORDS) + custom_words
    common_re = re.compile("|".join(re.escape(phrase) for phrase in phrases), re.IGNORECASE)
    standalone_re = re.compile(
        "(?<![\u4e00-\u9fff])(?:"
        + "|".join(re.escape(word) for word in words)
        + ")(?![\u4e00-\u9fff])"
    )
    standalone_keys = frozenset(_normalize_scraper_keyword_compact(word) for word in words)
    rules = (common_re, standalone_re, standalone_keys)
    _NOISE_RULES_CACHE[cache_key] = rules
    return rules


def _scraper_cn_ad_site_matches(value: str) -> List[str]:
    text = str(value or "")
    if not text:
        return []
    matches: List[str] = []
    seen: Set[str] = set()
    for pattern in (_SCRAPER_CN_AD_PHRASE_RE, _SCRAPER_CN_AD_SITE_ACTION_RE):
        for matched in pattern.finditer(text):
            fragment = str(matched.group(0) or "").strip()
            if fragment and fragment not in seen:
                seen.add(fragment)
                matches.append(fragment)
    return matches


def _strip_scraper_cn_ad_phrases(value: str, *, leading_only: bool = False) -> str:
    text = str(value or "")
    matches = _scraper_cn_ad_site_matches(text)
    if leading_only:
        stripped = text.lstrip()
        for fragment in matches:
            if stripped.startswith(fragment):
                return stripped[len(fragment):].lstrip()
        return text
    for fragment in matches:
        text = text.replace(fragment, " ")
    return re.sub(r"\s+", " ", text).strip(" -_.")


# 网盘/下载工具给重名文件追加的序号与副本标记：判断“整段都是广告词”时要忽略这些残留。
_SCRAPER_AD_NAME_RESIDUE_RE = re.compile(
    r"[\[\(（【]\s*(?:copy|复件|副本|复制|\d{1,3})\s*[\]\)）】]"
    r"|(?:复件|副本|复制)"
    r"|(?<![a-z0-9])copy(?![a-z])",
    re.IGNORECASE,
)

# 判断“整段都是广告词”时，裸域名同样属于广告残留（真实案例：推广话术里夹 www.Butailing.com）。
_SCRAPER_AD_NAME_DOMAIN_RE = re.compile(
    r"(?i)(?:[a-z0-9][a-z0-9-]*\.)+" + SCRAPER_SITE_TLD_PATTERN + r"\b"
)

# 推广整句里没被词表吃掉的连接字（“更多高清资源请访问” → 词表只吃到“高清资源”/“请访问”，
# 剩下一个“更多”）。这些字单独留着不构成片名，判定时一并忽略；
# 词表是白名单匹配，只有先命中推广词才会走到这里，不会把正常片名里的同字误判。
_SCRAPER_AD_NAME_FILLER_RE = re.compile(r"更多|请|访问|收藏|本站|获取|免费|下载|观看")

# 广告文件“能不能自动删”的体积门槛（30MB，2026-11-26 定）：
# 识别广告只看名字；执行删除前再看体积——纯推广话术命名、体积却超过 30MB 的视频
# 可能是被站点改名的大体积正片，只跳过不删，留给人工确认。
SCRAPER_AD_VIDEO_MAX_BYTES = 30 * 1024 * 1024


def _strip_scraper_compound_extensions(value: str) -> str:
    """剥掉叠在名字后面的已知后缀链（`.mkv` / `.mkv.strm` / `.mp4.DOC`），只剥已知后缀。"""
    text = str(value or "").strip()
    while True:
        stem, ext = os.path.splitext(text)
        if not stem or ext.lower() not in SCRAPER_STRIPPABLE_EXTENSIONS:
            return text
        text = stem


def _is_scraper_promotional_only(value: str) -> bool:
    """名字是否“只由广告推广话术组成”（去掉话术、网址、序号、括号后没有任何片名残留）。

    站点引流会把广告文件伪装成 .mkv/.mp4 并直接用推广整句命名
    （真实案例：`【更多无水印高品质资源请访问 】【更多无水印高品质资源请访问 】.mkv`，
    同一份话术还会配 `.mp4` / `.DOC`，本地 STRM 侧则是 `.mkv.strm`）。
    这类名字没有任何可用来识别影片的信息，只有判成广告，才不会把广告当成正片整理进媒体库。
    """
    stem = _strip_scraper_compound_extensions(value)
    text = unicodedata.normalize("NFKC", stem).strip()
    if not text:
        return False
    # 必须先命中明确的广告/推广词，避免把“只有年份”之类的正常短名误判成广告。
    if not (_SCRAPER_CN_AD_PROMO_RE.search(text) or _scraper_cn_ad_site_matches(text)):
        return False
    common_re, _, _ = _get_scraper_noise_rules()
    residue = common_re.sub(" ", text)
    residue = _SCRAPER_EMBEDDED_AD_URL_RE.sub(" ", residue)
    residue = _SCRAPER_AD_NAME_DOMAIN_RE.sub(" ", residue)
    residue = _SCRAPER_AD_NAME_RESIDUE_RE.sub(" ", residue)
    residue = _SCRAPER_AD_NAME_FILLER_RE.sub(" ", residue)
    residue = re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]+", " ", residue)
    # 允许残留一个连接字，但片名至少要有 2 个字才算正常名字。
    return len(_normalize_scraper_keyword_compact(residue)) <= 1


def _strip_scraper_site_prefix(text: str) -> str:
    """去除开头的发布站点前缀：高清剧集网发布 / www.UIndex.org - / www UIndex org - / UIndex.org -"""
    text = _strip_scraper_cn_ad_phrases(text, leading_only=True)
    text = re.sub(r"(?i)^\s*www[\s.]*[a-z0-9][a-z0-9.-]*[\s.]+[a-z0-9][a-z0-9.-]*\s*[-–—]?\s*", " ", text)
    text = re.sub(
        r"(?i)^\s*(?:[a-z0-9][a-z0-9.-]*\.)+" + SCRAPER_SITE_TLD_PATTERN + r"\b\s*[-–—]?\s*",
        " ",
        text,
    )
    return text


_SCRAPER_EMBEDDED_AD_URL_RE = re.compile(
    r"(?i)(?:https?://[^\s]+|www[\s.]*[a-z0-9][a-z0-9.-]*[\s.]*\."
    + SCRAPER_SITE_TLD_PATTERN
    + r"\b)"
)


def _clean_scraper_filename(name: str) -> str:
    """仅清理文件名中的广告网址与站点名称，保留其余原始命名信息。"""
    value = str(name or "")
    stem, ext = os.path.splitext(value)
    cleaned = _strip_scraper_cn_ad_phrases(stem, leading_only=True)
    # 裸域名前缀仅在带分隔符（如 “UIndex.org - ”）时清理，避免误伤影视名。
    cleaned = re.sub(
        r"(?i)^\s*(?:[a-z0-9][a-z0-9.-]*\.)+"
        + SCRAPER_SITE_TLD_PATTERN
        + r"\b\s*[-–—]\s*",
        " ",
        cleaned,
    )
    cleaned = _SCRAPER_EMBEDDED_AD_URL_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\s*\.\s*\.+", ".", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .-_")
    if not cleaned:
        return value
    return f"{cleaned}{ext}"


_SCRAPER_ANCHOR_YEAR_RE = re.compile(r"(?<![0-9])(?:19|20)\d{2}(?![0-9])")
_SCRAPER_ANCHOR_EPISODE_RE = re.compile(
    r"(?i)(?:\bs\d{1,2}\s*e\d{1,4}\b|\bep?\s*\d{1,4}\b|\be\d{1,4}\b|\bseason\s*\d{1,2}\b|"
    r"第\s*[0-9零〇一二三四五六七八九十两兩]{1,4}\s*(?:季|集|话|話))"
)


def _scraper_anchor_positions(raw_text: str) -> List[int]:
    """技术标记位置：媒体标签、年份、季集标记。标题在这些标记之前（或首个标记之后）。"""
    positions: List[int] = []
    spans = parse_media_tags(raw_text).get("spans", []) if isinstance(raw_text, str) else []
    for start, _end in spans if isinstance(spans, list) else []:
        positions.append(max(0, int(start)))
    for match in _SCRAPER_ANCHOR_YEAR_RE.finditer(raw_text):
        positions.append(match.start())
    for match in _SCRAPER_ANCHOR_EPISODE_RE.finditer(raw_text):
        positions.append(match.start())
    return sorted(set(positions))


def _load_guessit():
    """延迟加载 guessit 解析器；未安装时返回 None，由手写解析兜底。"""
    if getattr(_load_guessit, "_cached", None) is None:
        try:
            from guessit import guessit as _guessit_parse
        except Exception:  # pragma: no cover - 依赖可选
            _guessit_parse = None
        _load_guessit._cached = _guessit_parse
    return _load_guessit._cached


_GUESSIT_RELEASE_FIELDS = (
    "title",
    "alternative_title",
    "year",
    "season",
    "episode",
    "part",
    "type",
    "release_group",
    "screen_size",
    "source",
    "video_codec",
    "audio_codec",
    "language",
)


def _guessit_scraper_release(raw: str) -> Dict[str, Any]:
    """用 guessit 把发布名解析为结构化字段；解析失败或未安装时返回空字典。"""
    parser = _load_guessit()
    text = unicodedata.normalize("NFKC", str(raw or "")).strip()
    if parser is None or not text:
        return {}
    try:
        parsed = parser(text)
    except Exception:
        return {}
    if not isinstance(parsed, dict):
        return {}
    result: Dict[str, Any] = {}
    for field in _GUESSIT_RELEASE_FIELDS:
        value = parsed.get(field)
        if value is not None:
            result[field] = value
    return result


_SCRAPER_PART_WORDS = {
    1: "One", 2: "Two", 3: "Three", 4: "Four", 5: "Five", 6: "Six",
    7: "Seven", 8: "Eight", 9: "Nine", 10: "Ten", 11: "Eleven", 12: "Twelve",
    13: "Thirteen", 14: "Fourteen", 15: "Fifteen", 16: "Sixteen", 17: "Seventeen",
    18: "Eighteen", 19: "Nineteen", 20: "Twenty",
}


def _split_scraper_mixed_language_title(title: str, preserve_colon: bool = False) -> List[str]:
    """把中英混排标题拆成独立候选：中文部分优先，再英文部分。"""
    text = str(title or "").strip()
    if not text:
        return []
    # 纯中文标题不存在“中英混排”，不要拆：拆分用“非汉字换空格”重建标题，会把
    # 冒号等标点变成空格（“工作细胞：细胞大作战”→“工作细胞 细胞大作战”），
    # 这种分裂查询在 TMDB 搜不到原条目，还会按关键字去重挤掉带标点的正确候选。
    if not re.search(r"[A-Za-z]", text):
        return []
    latin = re.sub(r"[\u4e00-\u9fff]+", " ", text)
    latin = re.sub(r"^[\d\s._-]+", "", latin)
    latin = re.sub(r"^[\s:：,，;；|/\\·•]+|[\s:：,，;；|/\\·•]+$", "", latin)
    latin = re.sub(r"\s+", " ", latin).strip(" -_.")
    if preserve_colon:
        cjk = re.sub(r"[^\u4e00-\u9fff\uFF1A:]+", " ", text)
        cjk = re.sub(r"\s+", " ", cjk).strip(" -_.").strip("：: ")
    else:
        cjk = re.sub(r"[^\u4e00-\u9fff]+", " ", text)
        cjk = re.sub(r"\s+", " ", cjk).strip(" -_.")
    parts: List[str] = []
    for part in (cjk, latin):
        key_len = len(_scraper_keyword_key(part))
        if (
            part
            and part != text
            and key_len >= 2
            and ((not _contains_cjk(part) and key_len >= 3) or _contains_cjk(part))
        ):
            parts.append(part)
    return parts


def _scraper_guessit_candidates(raw: str) -> List[str]:
    """基于 guessit 结构化字段构造查询候选：多部曲拼回、中英混排拆分。"""
    text = re.sub(r"^\s*(?:[\[\(（【][^\]\)）】]{1,80}[\]\)）】]\s*)+", " ", str(raw or ""))
    parsed = _guessit_scraper_release(text)
    title = str(parsed.get("title") or "").strip()
    if not title:
        return []
    candidates: List[str] = []
    part = parsed.get("part")
    try:
        part_number = int(part or 0)
    except (TypeError, ValueError):
        part_number = 0
    if part_number > 0:
        candidates.append(f"{title} Part {part_number}")
        word = _SCRAPER_PART_WORDS.get(part_number)
        if word:
            candidates.append(f"{title} Part {word}")
    candidates.append(title)
    candidates.extend(_split_scraper_mixed_language_title(title))
    return _merge_scraper_title_candidates(candidates)


def _merge_scraper_title_candidates(candidates: List[str]) -> List[str]:
    """过滤通用噪声、按关键字去重、截断，保持候选顺序稳定。"""
    merged: List[str] = []
    seen: Set[str] = set()
    for candidate in candidates:
        cleaned = _clean_search_title(candidate)
        if not cleaned or _is_scraper_noise_keyword(cleaned) or len(_scraper_keyword_key(cleaned)) < 2:
            continue
        if len(cleaned) > 80:
            cleaned = cleaned[:80].strip(" -_.")
        key = _scraper_keyword_key(cleaned)
        if key in seen:
            continue
        seen.add(key)
        merged.append(cleaned)
        if len(merged) >= 8:
            break
    return merged


def _legacy_candidates_from_text(raw: str) -> List[str]:
    text = unicodedata.normalize("NFKC", str(raw or "")).strip()
    if not text:
        return []
    text = _strip_extension(text)
    text = re.sub(r"^\s*(?:[\[\(（【][^\]\)）】]{1,80}[\]\)）】]\s*)+", " ", text)
    text = _strip_scraper_site_prefix(text)
    text = re.sub(r"\s+", " ", text).strip(" -_.")
    anchors = _scraper_anchor_positions(text)
    raw_segments: List[str] = []
    if anchors:
        before = text[: anchors[0]]
        if before.strip():
            raw_segments.append(before)
        if anchors[0] == 0:
            # 首个技术标记位于开头（如 S01E01 开头）：取标记之后的标题段。
            for index, anchor in enumerate(anchors):
                segment = text[anchor : (anchors[index + 1] if index + 1 < len(anchors) else len(text))]
                if segment.strip():
                    raw_segments.append(segment)
    else:
        raw_segments.append(text)

    candidates: List[str] = []
    seen: Set[str] = set()
    for segment in raw_segments:
        cleaned = _clean_search_title(segment)
        if not cleaned or _is_scraper_noise_keyword(cleaned) or len(_scraper_keyword_key(cleaned)) < 2:
            continue
        key = _scraper_keyword_key(cleaned)
        if key in seen:
            continue
        seen.add(key)
        candidates.append(cleaned)
    return candidates


def _legacy_extract_scraper_title_candidates(raw: str) -> List[str]:
    """手写结构解析兜底：路径优先取最后一段，最后一段为通用噪声时再往前取。"""
    text = unicodedata.normalize("NFKC", str(raw or "")).strip()
    if not text:
        return []
    sources = [part for part in re.split(r"[\\/]+", text) if part.strip()]
    if len(sources) <= 1:
        return _legacy_candidates_from_text(text)
    candidates: List[str] = []
    for source in reversed(sources):
        for candidate in _legacy_candidates_from_text(source):
            if not _is_scraper_noise_keyword(candidate):
                candidates.append(candidate)
        if candidates:
            break
    if not candidates:
        candidates = _legacy_candidates_from_text(text)
    return candidates


_SCRAPER_LEADING_BRACKET_RE = re.compile(r"^\s*(?:[\[\(（【][^\]\)）】]{1,80}[\]\)）】]\s*)+")
_SCRAPER_SUBTITLE_MARKER_RE = re.compile(
    r"(?:字幕|字幕组|字幕組|简繁|簡繁|简中|簡中|繁中|中英|國英|国英|国粤|國粵|"
    r"双语|雙語|中字|英字|国语|國語|粤语|粵語|配音|音轨|音軌)"
)
# 目录/占位用的结构性中文词，不应被当成片名（如“文件夹A”“新建文件夹”）。
_SCRAPER_STRUCTURAL_CJK_TITLES = frozenset({
    "文件夹", "新建文件夹", "未命名", "未命名文件夹", "根目录",
    "未整理", "待整理", "已整理", "未处理", "待处理", "已处理",
    "临时", "临时文件", "回收站", "其他", "其它", "杂项",
})


def _extract_scraper_leading_cjk_titles(raw: str) -> List[str]:
    """提取文件名开头括号里的中文片名候选。

    发布名常把中文片名放在开头方括号里（如 ``[朱弦玉磐2024]``），而通用解析会把这些
    括号整体当成噪声丢弃，导致中文片名丢失。这里把每个开头括号的内容去掉年份后清洗，
    只保留仍是中文、且不是字幕/字幕组/版本等噪声的片段，作为高优先级候选。
    """
    text = unicodedata.normalize("NFKC", str(raw or "")).strip()
    match = _SCRAPER_LEADING_BRACKET_RE.match(text)
    if not match:
        return []
    contents = re.findall(r"[\[\(（【]([^\]\)）】]{1,80})[\]\)）】]", match.group(0))
    titles: List[str] = []
    for content in contents:
        stripped = re.sub(r"(?:19|20)\d{2}", " ", content)
        if _SCRAPER_SUBTITLE_MARKER_RE.search(stripped):
            continue
        cleaned = _clean_search_title(stripped)
        if not cleaned or not _contains_cjk(cleaned):
            continue
        if _is_scraper_noise_keyword(cleaned):
            continue
        common_re, _, _ = _get_scraper_noise_rules()
        if not common_re.sub(" ", cleaned).strip():
            continue
        titles.append(cleaned)
    return titles


def _extract_scraper_title_candidates(raw: str, preserve_colon: bool = False) -> List[str]:
    """按发布名结构提取候选标题（guessit 主解析 + 手写解析兜底合并）。

    guessit 擅长处理站点前缀、父目录路径、季集结构与发布组；手写解析补充多部曲
    与中英混排等场景。开头括号里的中文片名也作为高优先级候选，避免被当作噪声丢弃。
    三者按关键字去重合并，保证查询顺序稳定；
    中英混排候选拆成独立关键词，避免把两个名称合并成一条搜不出结果。
    """
    text = unicodedata.normalize("NFKC", str(raw or "")).strip()
    if not text:
        return []
    leading_cjk = _extract_scraper_leading_cjk_titles(text)
    candidates = _scraper_guessit_candidates(text)
    candidates = _merge_scraper_title_candidates(
        leading_cjk + candidates + _legacy_extract_scraper_title_candidates(text)
    )
    split_candidates: List[str] = []
    for candidate in candidates:
        split_candidates.extend(_split_scraper_mixed_language_title(candidate, preserve_colon=preserve_colon))
    candidates = _merge_scraper_title_candidates(split_candidates + candidates)
    return candidates


def _extract_scraper_filename_cjk_title(raw: str) -> str:
    """从原始文件名里取最可能的中文片名，用于文件夹命名优先（没有则返回空串）。"""
    text = unicodedata.normalize("NFKC", str(raw or "")).strip()
    if not text:
        return ""
    candidates: List[str] = list(_extract_scraper_leading_cjk_titles(text))
    head = re.sub(r"^[\s.\-_\[\]【】()（）]+", "", text)
    matched = re.match(r"([\u4e00-\u9fff][\u4e00-\u9fff0-9·]*)", head)
    if matched:
        head_candidate = re.sub(r"(?:19|20)\d{2}$", "", matched.group(1)).strip(" -_·")
        if head_candidate and _contains_cjk(head_candidate):
            candidates.append(head_candidate)
    for candidate in candidates:
        if candidate in _SCRAPER_STRUCTURAL_CJK_TITLES:
            continue
        if _is_scraper_noise_keyword(candidate):
            continue
        return candidate
    return ""


def _scraper_query_degradations(query: str) -> List[str]:
    """主查询无结果时的降级查询：只去掉尾部仍残留的发布组 token，避免生成无意义查询。"""
    tokens = str(query or "").strip().split()
    variants: List[str] = []
    while len(tokens) >= 2 and _is_scraper_release_group_token(tokens[-1]):
        tokens.pop()
        joined = " ".join(tokens).strip(" -_.")
        if joined and len(_scraper_keyword_key(joined)) >= 2:
            variants.append(joined)
    return variants


def _is_scraper_generic_keyword(value: str) -> bool:
    key = _normalize_scraper_keyword_compact(value)
    if not key:
        return True
    if key in SCRAPER_GENERIC_CATEGORY_KEYS:
        return True
    common_re, _, standalone_keys = _get_scraper_noise_rules()
    if not _normalize_scraper_keyword_compact(common_re.sub(" ", str(value or ""))):
        return True
    if key in standalone_keys:
        return True
    for fragment in _scraper_cn_ad_site_matches(value):
        if _normalize_scraper_keyword_compact(fragment) == key:
            return True
    # 整段只有推广话术的名字（如“更多无水印高品质资源请访问”）不含片名，按通用词处理。
    if _is_scraper_promotional_only(value):
        return True
    return bool(
        re.fullmatch(
            r"(?:电影|影片|影视|影視|电视剧|剧集|动漫|动画|動畫|番剧|新番|综艺|纪录片|紀錄片|纪录|紀錄|资源|資源|下载|下載|媒体|视频|高清|蓝光|藍光)"
            r"(?:资源|資源|下载|下載|合集|合輯|整理|已整理|已刮削|已命名|小库|大全|库|庫)?",
            key,
        )
    )


def _is_scraper_noise_keyword(value: str) -> bool:
    cleaned = str(value or "").strip()
    key = _scraper_keyword_key(cleaned)
    if not key:
        return True
    if _is_scraper_generic_keyword(cleaned):
        return True
    if re.fullmatch(r"(?:s\d{1,2}|season\d{1,2}|e\d{1,4}|ep\d{1,4}|\d{1,4})", key, re.I):
        return True
    if re.fullmatch(r"第[零〇一二三四五六七八九十两兩0-9]{1,4}(?:季|集|话|話)", cleaned):
        return True
    return False


def _clean_search_title(value: str) -> str:
    text = unicodedata.normalize("NFKC", _strip_extension(value))
    text = remove_media_tags(text)
    text = _strip_scraper_site_prefix(text)
    text = _strip_scraper_cn_ad_phrases(text)
    text = re.sub(
        r"(?i)\b(?:www[\s.]*)?(?:[a-z0-9][a-z0-9.-]*[\s.]+)+(?:com|org|net|tv|me|cc|xyz|site|top|club|io|co|info|biz)\b",
        " ",
        text,
    )
    text = re.sub(r"(?:简繁英|简中|繁中|中英|国英|国粤|中法|双语|内嵌|外挂|特效|简繁|繁简)?(?:字幕|双字)(?!组|站|网)", " ", text)
    common_re, standalone_re, _ = _get_scraper_noise_rules()
    text = common_re.sub(" ", text)
    text = standalone_re.sub(" ", text)
    text = re.sub(r"[\[\(（【][^\]\)）】]{0,90}?(?:第.+?季|s\d{1,2}e\d{1,4})[^\]\)）】]{0,90}?[\]\)）】]", " ", text, flags=re.I)
    text = re.sub(r"^[\[\(（【][A-Za-z0-9][A-Za-z0-9._ +&-]{0,40}[\]\)）】]\s*", " ", text)
    text = re.sub(r"[\[\(（【][A-Za-z0-9][A-Za-z0-9._ +&-]{0,60}[\]\)）】]", " ", text)
    text = re.sub(r"\b(19|20)\d{2}\b", " ", text)
    text = re.sub(r"\bS\d{1,2}\s*E\d{1,4}\b|\bEP?\s*\d{1,4}\b|\bE\d{1,4}\b", " ", text, flags=re.I)
    text = re.sub(r"\bS\d{1,2}\b|\bSeason\s*\d{1,2}\b", " ", text, flags=re.I)
    text = re.sub(r"第\s*[零〇一二三四五六七八九十两兩0-9]{1,4}\s*(?:季|集|话|話)", " ", text)
    text = re.sub(r"(?:全|共)\s*\d{1,4}\s*(?:集|话|話)", " ", text)
    text = re.sub(
        r"\b(?:complete|proper|repack|extended|uncut|internal|multi|chs|cht|gb|big5|"
        r"简繁英|简中|繁中|中英|国英|国粤|双语|内嵌|外挂|特效|简繁|中字|字幕|电影)\b",
        " ",
        text,
        flags=re.I,
    )
    if _contains_cjk(text):
        text = re.sub(r"(?:^|[\s._-]+)\d{1,4}(?=\s*$)", " ", text)
    text = re.sub(r"[\[\]{}()<>【】（）「」『』]+", " ", text)
    text = re.sub(r"[\._\-]+", " ", text)
    text = re.sub(r"\s*(?:\||/|／|·|•)\s*", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -_.")
    text = _trim_scraper_trailing_noise_tokens(text)
    text = _trim_scraper_trailing_release_group(text)
    return text or _strip_extension(value)


_SCRAPER_MEDIA_LABEL_PREFIX_RE = re.compile(
    r"^(?:[\[【（(]\s*)?(?:剧集|电视剧|电影|影片|影视|动漫|动画|動畫|番剧|综艺|纪录片|紀錄片|纪实|紀實|资源|資源|合集|合輯)"
    r"(?:[\]】）)]\s*)?(?:\s+|[:：])",
    re.IGNORECASE,
)


def _strip_scraper_media_label_prefix(value: str) -> str:
    return _SCRAPER_MEDIA_LABEL_PREFIX_RE.sub("", str(value or "")).strip()


def _sanitize_folder_preserving_colon(value: Any, fallback: Any = "") -> str:
    """目录名安全化时保留标题内的冒号（转全角），去掉孤立首尾冒号/空格。"""
    text = str(value or "").replace(":", "：").strip()
    text = re.sub(r"^[：\s]+", "", text)
    text = re.sub(r"[：\s]+$", "", text)
    text = re.sub(r"：\s+", "：", text)
    return sanitize_115_folder_name(text, fallback=fallback).strip()


def recommend_media_folder_name(title: str, year: str = "", raw_text: str = "") -> str:
    """按刮削标题解析规则生成“片名 (年份)”形式的推荐文件夹名。

    magnet / ED2K 等资源名通常是发布名，直接作为文件夹名会保留大量清晰度、
    编码、站点标识等噪音。这里复用刮削的标题候选抽取与噪声清洗，并做目录名
    安全化，返回适合“新建文件夹”默认值的名称。
    """
    source = str(title or "").strip() or str(raw_text or "").strip()
    candidate = ""
    for item in _extract_scraper_title_candidates(source, preserve_colon=True):
        cleaned = _sanitize_folder_preserving_colon(item, fallback="")
        if len(_scraper_keyword_key(cleaned)) >= 2 and not _is_scraper_generic_keyword(cleaned):
            candidate = cleaned
            break
    if not candidate:
        candidate = _sanitize_folder_preserving_colon(_clean_search_title(source), fallback="")
    candidate = _strip_scraper_media_label_prefix(candidate)
    candidate = _sanitize_folder_preserving_colon(candidate, fallback="")
    if not candidate:
        return "未命名影视"
    normalized_year = normalize_tmdb_year(year)
    if normalized_year:
        candidate = _sanitize_folder_preserving_colon(
            f"{candidate} ({normalized_year})",
            fallback=candidate,
        )
    return candidate


def _scraper_keyword_key(value: str) -> str:
    return re.sub(r"[\W_]+", "", str(value or "").lower())


def _split_scraper_title_parts(value: str) -> List[str]:
    text = _strip_extension(value)
    text = re.sub(r"^[\[\(（【][^\]\)）】]{1,40}[\]\)）】]\s*", " ", text)
    text = re.sub(r"[\[\(（【][0-9a-f]{8}[\]\)）】]", " ", text, flags=re.I)
    parts = []
    for segment in re.split(r"[\\/]+", text):
        segment = segment.strip()
        if not segment:
            continue
        parts.append(segment)
        for part in re.split(r"\s+(?:-|–|—|\||/|／|·|•)\s+", segment):
            part = part.strip()
            if part and part != segment:
                parts.append(part)
    return parts


def _common_scraper_prefix(names: List[str]) -> str:
    cleaned = [_clean_search_title(name) for name in names if str(name or "").strip()]
    cleaned = [item for item in cleaned if len(_scraper_keyword_key(item)) >= 2 and not _is_scraper_noise_keyword(item)]
    if len(cleaned) < 2:
        return ""
    prefix = os.path.commonprefix(cleaned).strip(" -_.")
    candidate = _clean_search_title(prefix)
    return candidate if len(_scraper_keyword_key(candidate)) >= 2 and not _is_scraper_noise_keyword(candidate) else ""


def build_scraper_keyword_suggestions(selected: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    weighted: Dict[str, Dict[str, Any]] = {}

    def add_candidate(raw: str, score: int, source: str = "") -> None:
        cleaned = _clean_search_title(raw)
        key = _scraper_keyword_key(cleaned)
        if len(key) < 2 or _is_scraper_noise_keyword(cleaned):
            return
        if len(cleaned) > 80:
            cleaned = cleaned[:80].strip()
        item = weighted.get(key)
        if not item:
            weighted[key] = {"keyword": cleaned, "score": 0, "sources": set()}
            item = weighted[key]
        item["score"] += score
        if source:
            item["sources"].add(source)

    selected_names: List[str] = []
    parent_names: List[str] = []
    for raw in selected:
        item = raw if isinstance(raw, dict) else {}
        name = str(item.get("name", "") or "").strip()
        path = normalize_relative_path(str(item.get("path", "") or ""))
        parent_path = normalize_relative_path(str(item.get("parent_path", "") or ""))
        if name:
            selected_names.append(name)
            add_candidate(name, 32 if item.get("is_dir") else 18, "选中项")
        if path:
            path_parts = [part for part in path.split("/") if part]
            if len(path_parts) > 1:
                parent_names.extend(path_parts[:-1])
            for part in path_parts[-3:]:
                add_candidate(part, 22 if part != name else 8, "路径")
        if parent_path:
            parts = [part for part in parent_path.split("/") if part]
            parent_names.extend(parts[-2:])
            for part in parts[-2:]:
                add_candidate(part, 26, "父文件夹")
        for part in _split_scraper_title_parts(name or path):
            add_candidate(part, 10, "拆分")

    common_prefix = _common_scraper_prefix(selected_names)
    if common_prefix:
        add_candidate(common_prefix, 34, "公共前缀")

    year = _extract_year_from_names(selected_names + parent_names)
    enriched: List[Dict[str, Any]] = []
    for item in weighted.values():
        keyword = str(item.get("keyword", "") or "").strip()
        if not keyword:
            continue
        score = int(item.get("score", 0) or 0)
        sources = item.get("sources", set()) if isinstance(item.get("sources"), set) else set()
        if _is_scraper_noise_keyword(keyword):
            continue
        if _contains_cjk(keyword):
            score += 25
        if "父文件夹" in sources:
            score += 10
        if re.search(r"\b(?:ddp|aac|dts|hevc|webdl|bluray|remux|hdr|2160p|1080p)\b", keyword, re.I):
            score -= 18
        if year and year not in keyword:
            score += 4
        enriched.append(
            {
                "keyword": keyword,
                "score": max(0, score),
                "source": "、".join(sorted(item.get("sources", set()))) if isinstance(item.get("sources"), set) else "",
            }
        )
        if year and keyword and year not in keyword:
            enriched.append({"keyword": f"{keyword} {year}", "score": max(0, score - 3), "source": "标题+年份"})

    seen: Set[str] = set()
    suggestions: List[Dict[str, Any]] = []
    for item in sorted(enriched, key=lambda payload: int(payload.get("score", 0) or 0), reverse=True):
        key = _scraper_keyword_key(str(item.get("keyword", "") or ""))
        if not key or key in seen:
            continue
        seen.add(key)
        suggestions.append(item)
        if len(suggestions) >= 5:
            break
    return suggestions


def _extract_year_from_names(names: List[str]) -> str:
    for name in names:
        matched = re.search(r"\b(19|20)\d{2}\b", str(name or ""))
        if matched:
            return matched.group(0)
    return ""


def _looks_like_tv(names: List[str]) -> bool:
    text = " ".join(str(name or "") for name in names)
    if re.search(r"\bS\d{1,2}\s*E\d{1,4}\b|\bEP?\s*\d{1,4}\b", text, re.I):
        return True
    if re.search(r"\bS\d{1,2}\b|\bSeason\s*\d{1,2}\b", text, re.I):
        return True
    if re.search(r"第\s*[零〇一二三四五六七八九十两兩0-9]{1,4}\s*(?:季|集|话|話)|(?:全|共)\s*\d{1,4}\s*(?:集|话|話)|完结|完結", text):
        return True
    for name in (names or [])[:10]:
        parsed = _guessit_scraper_release(name)
        if parsed.get("season") is not None or parsed.get("episode") is not None:
            return True
    # 纯数字序号文件（01.mkv / 02.mkv）：文件夹内 ≥2 个按剧集处理，
    # 年份（1900-2099）不参与计数，避免把按年份命名的电影目录误判为剧集。
    numeric_episode_count = 0
    for name in (names or [])[:40]:
        episode = _extract_numeric_episode_from_filename(name)
        if episode > 0 and not (1900 <= episode <= 2099):
            numeric_episode_count += 1
            if numeric_episode_count >= 2:
                return True
    return False


def _build_task_from_tmdb(tmdb: Dict[str, Any], options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    payload = tmdb if isinstance(tmdb, dict) else {}
    opts = options if isinstance(options, dict) else {}
    media_type = normalize_tmdb_media_type(payload.get("tmdb_media_type") or payload.get("media_type"), "movie")
    season = max(1, parse_int(opts.get("season") or payload.get("season") or 1, 1))
    episode_mode = normalize_tmdb_episode_mode(payload.get("tmdb_episode_mode") or payload.get("episode_mode") or "seasonal")
    return {
        "media_type": media_type,
        "season": season,
        "multi_season_mode": media_type == "tv" and episode_mode == "absolute",
        "anime_mode": media_type == "tv" and episode_mode == "absolute",
        "tmdb_id": max(0, parse_int(payload.get("tmdb_id") or payload.get("id") or 0, 0)),
        "tmdb_media_type": media_type,
        "tmdb_total_episodes": max(0, parse_int(payload.get("tmdb_total_episodes") or payload.get("total_episodes") or 0, 0)),
        "tmdb_total_seasons": max(0, parse_int(payload.get("tmdb_total_seasons") or payload.get("total_seasons") or 0, 0)),
        "tmdb_season_episode_map": normalize_tmdb_season_episode_map(payload.get("tmdb_season_episode_map") or payload.get("season_episode_map") or {}),
        "tmdb_episode_mode": episode_mode,
    }


def _scraper_match_key(value: Any) -> str:
    return re.sub(r"[\W_]+", "", str(value or "").lower())


def _score_tmdb_candidate(
    query: str,
    year: str,
    item: Dict[str, Any],
    aliases: Optional[List[str]] = None,
) -> int:
    """对单个 TMDB 候选打分：标题精确命中 > 包含 > 别名/译名 > 年份 > 人气。

    年份是硬约束：已知年份与候选年份冲突时重罚，避免 Robocop(2014) 配到 1987
    这类同名异年错配；人气只做极小加分，最终同分时由排序兜底。
    """
    query_key = _scraper_match_key(query)
    title_key = _scraper_match_key(item.get("title", ""))
    original_key = _scraper_match_key(item.get("original_title", ""))
    if not query_key:
        return 0
    score = 35
    if query_key in {title_key, original_key}:
        score += 35
    elif query_key in title_key or title_key in query_key or query_key in original_key or original_key in query_key:
        score += 22
    for alias in aliases or ():
        alias_key = _scraper_match_key(alias)
        if not alias_key:
            continue
        if alias_key == query_key:
            score += 25
            break
        if query_key in alias_key or alias_key in query_key:
            score += 12
    item_year = str(item.get("year", "") or "").strip()
    if year and item_year == year:
        score += 25
    elif year and item_year:
        score -= 45
    if float(item.get("popularity", 0) or 0) > 10:
        score += 3
    return max(0, min(100, score))


def identify_scraper_media(payload: Dict[str, Any]) -> Dict[str, Any]:
    provider = normalize_scraper_provider(payload.get("provider", "115")) or "115"
    selected = _normalize_scraper_selected_entries(
        _resolve_scraper_selected_paths(provider, payload.get("entries", []) if isinstance(payload.get("entries"), list) else [])
    )
    names = [str(item.get("path") or item.get("name") or "").strip() for item in selected if isinstance(item, dict)]
    if not names:
        return {"ok": True, "provider": provider, "query": "", "media_type": "movie", "year": "", "keywords": [], "items": [], "candidates": []}
    keywords = build_scraper_keyword_suggestions([item for item in selected if isinstance(item, dict)])
    query = str(keywords[0].get("keyword", "") if keywords else _clean_search_title(names[0])).strip()
    media_type = "tv" if _looks_like_tv(names) else "movie"
    year = _extract_year_from_names(names)
    binding = {}
    return {
        "ok": True,
        "provider": provider,
        "tmdb_configured": not bool(validate_tmdb_runtime_config(get_config())),
        "query": query,
        "media_type": media_type,
        "year": year,
        "keywords": keywords,
        "items": [],
        "candidates": [],
        "binding": binding,
    }


def sanitize_scraper_name(value: str, fallback: str = "Untitled") -> str:
    text = re.sub(r"[\\/:*?\"<>|]+", " ", str(value or "")).strip()
    text = re.sub(r"\s+", " ", text).strip(" .")
    return (text or fallback)[:180]


def _contains_cjk(value: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", str(value or "")))


def choose_scraper_title(tmdb: Dict[str, Any], language: str = "zh", fallback: str = "") -> str:
    payload = tmdb if isinstance(tmdb, dict) else {}
    normalized_language = str(language or "zh").strip().lower()
    if normalized_language in ("", "auto", "default", "config"):
        cfg_language = str((get_config() or {}).get("tmdb_language", "zh-CN") or "zh-CN").strip().lower()
        normalized_language = "en" if cfg_language.startswith("en") else "zh"
    # 电影条目名就是片名，文件名里已带中文片名时优先用它（比 TMDB 中文名更贴合发布名）；
    # 剧集条目的名字多为单集文件名，中文片段容易是占位词，仍以 TMDB 名称为准。
    media_type = normalize_tmdb_media_type(payload.get("tmdb_media_type") or payload.get("media_type"), "")
    if normalized_language != "en" and media_type == "movie":
        filename_cjk = _extract_scraper_filename_cjk_title(fallback)
        if filename_cjk:
            return sanitize_scraper_name(filename_cjk)
    localized = str(payload.get("tmdb_localized_title") or payload.get("tmdb_title") or payload.get("title") or "").strip()
    english = str(payload.get("tmdb_english_title") or "").strip()
    original = str(payload.get("tmdb_original_title") or payload.get("original_title") or "").strip()
    aliases = payload.get("tmdb_aliases") or payload.get("aliases") or []
    alias_values = [str(item or "").strip() for item in aliases if str(item or "").strip()] if isinstance(aliases, list) else []
    if normalized_language in ("en", "english"):
        return sanitize_scraper_name(english or (original if original and not _contains_cjk(original) else "") or localized or fallback)
    if localized and _contains_cjk(localized):
        return sanitize_scraper_name(localized)
    cjk_alias = next((item for item in alias_values if _contains_cjk(item)), "")
    return sanitize_scraper_name(cjk_alias or localized or fallback)


def _build_tag_suffix(tags: List[str]) -> str:
    cleaned = [sanitize_scraper_name(tag, "") for tag in tags if sanitize_scraper_name(tag, "")]
    return f" [{' '.join(cleaned)}]" if cleaned else ""


def _build_scraper_folder_title(title: str, year: str, tmdb: Dict[str, Any], options: Dict[str, Any]) -> str:
    year_suffix = f" ({year})" if year else ""
    folder_title = sanitize_scraper_name(f"{title}{year_suffix}")
    if bool(options.get("include_tmdb_id", False)):
        tmdb_id = max(0, parse_int(tmdb.get("tmdb_id") or tmdb.get("id") or 0, 0))
        if tmdb_id > 0:
            folder_title = sanitize_scraper_name(f"{folder_title} [tmdbid-{tmdb_id}]")
    return folder_title


def _build_scraper_media_titles(tmdb: Dict[str, Any], options: Dict[str, Any], fallback: str = "") -> Tuple[str, str, str]:
    language = str(options.get("title_language", "auto") or "auto")
    title = choose_scraper_title(tmdb, language, fallback=_clean_search_title(fallback))
    year = normalize_tmdb_year(tmdb.get("tmdb_year") or tmdb.get("year") or "") or _extract_year_from_names([fallback])
    file_title = sanitize_scraper_name(f"{title}{f' ({year})' if year else ''}")
    folder_title = _build_scraper_folder_title(title, year, tmdb, options)
    return title, file_title, folder_title


def _resolve_scraper_selection_mode(selected: List[Dict[str, Any]], options: Dict[str, Any]) -> str:
    items = _normalize_scraper_selected_entries(selected)
    single_folder_selection = len(items) == 1 and bool(items[0].get("is_dir"))
    requested = str((options if isinstance(options, dict) else {}).get("selection_mode", "") or "").strip().lower()
    if requested == "folder" and single_folder_selection:
        return "folder"
    if requested == "contents":
        return "contents"
    return "folder" if single_folder_selection else "contents"


def _relative_parent_path_from_base(parent_path: str, base_path: str) -> str:
    source = normalize_relative_path(str(parent_path or "").strip())
    base = normalize_relative_path(str(base_path or "").strip())
    if not source:
        return ""
    if not base:
        return source
    if source == base:
        return ""
    prefix = f"{base}/"
    if source.startswith(prefix):
        return source[len(prefix):]
    return source


def _canonical_scraper_mount_path(path: str, base_path: str) -> str:
    normalized_path = normalize_relative_path(str(path or "").strip())
    normalized_base = normalize_relative_path(str(base_path or "").strip())
    if not normalized_path or not normalized_base:
        return normalized_path
    if normalized_path == normalized_base or normalized_path.startswith(f"{normalized_base}/"):
        return normalized_path
    return normalize_relative_path(join_relative_path(normalized_base, normalized_path))


def _resolve_scraper_tv_episode_info(task: Dict[str, Any], episodes: Set[int], default_season: int) -> Tuple[Dict[str, Any], str]:
    normalized_values = sorted({max(0, int(value or 0)) for value in episodes if max(0, int(value or 0)) > 0})
    if not normalized_values:
        return {}, "无法识别集数"
    season_map = normalize_tmdb_season_episode_map(task.get("tmdb_season_episode_map", {}))
    if is_subscription_multi_season_mode(task) and season_map:
        mapped = [convert_subscription_absolute_to_season_episode(task, value) for value in normalized_values]
        mapped = [(season, episode) for season, episode in mapped if season > 0 and episode > 0]
        if not mapped:
            return {}, "连续编号无法映射到 TMDB 季集"
        seasons = {season for season, _ in mapped}
        if len(seasons) > 1:
            return {}, "单个文件跨季，暂不自动命名"
        season_no = next(iter(seasons))
        episode_values = sorted({episode for _, episode in mapped})
    else:
        season_no = max(1, int(default_season or task.get("season", 1) or 1))
        episode_values = normalized_values
    return {"season": season_no, "episodes": episode_values}, ""


def _normalize_scraper_manual_episode(value: Any) -> int:
    try:
        episode = int(value)
    except (TypeError, ValueError):
        return 0
    return episode if episode > 0 else 0


def _normalize_scraper_manual_episode_overrides(raw_overrides: Any) -> Dict[str, int]:
    if not isinstance(raw_overrides, dict):
        return {}
    episode_values: Dict[str, int] = {}
    for raw_entry_id, raw_episode in raw_overrides.items():
        entry_id = str(raw_entry_id or "").strip()
        episode = _normalize_scraper_manual_episode(raw_episode)
        if not entry_id or episode <= 0:
            continue
        episode_values[entry_id] = episode
    return episode_values


def _resolve_scraper_manual_episode_info(
    task: Dict[str, Any],
    entry: Dict[str, Any],
    episode: int,
    default_season: int,
) -> Tuple[Dict[str, Any], str]:
    item = entry if isinstance(entry, dict) else {}
    parent_path = normalize_relative_path(str(item.get("parent_path", "") or ""))
    source_path = normalize_relative_path(str(item.get("path", "") or item.get("name", "")))
    source_season = _extract_subscription_season_from_name(parent_path) or _extract_subscription_season_from_name(source_path)
    normalized_episode = _normalize_scraper_manual_episode(episode)
    if normalized_episode <= 0:
        return {}, "手动集数无效"
    if is_subscription_multi_season_mode(task) and source_season > 0:
        absolute_episode = convert_subscription_episode_to_absolute(task, source_season, normalized_episode)
        if absolute_episode <= 0:
            return {}, "手动集数无法映射到 TMDB 季集"
        return _resolve_scraper_tv_episode_info(task, {absolute_episode}, default_season)
    return _resolve_scraper_tv_episode_info(task, {normalized_episode}, source_season or default_season)


def _resolve_scraper_auto_episode_info(
    task: Dict[str, Any],
    entry: Dict[str, Any],
    default_season: int,
) -> Tuple[Dict[str, Any], str]:
    """自动识别刮削文件的季集信息。

    文件或父路径带明确季号时优先使用该季号（与手动集数覆盖保持一致），
    完全没有季号时才用“未识别时默认季号”兜底。避免 S03E07 这类标准文件名
    因页面默认季号为 1 而被单季模式以 season_mismatch 拒绝。
    """
    item = entry if isinstance(entry, dict) else {}
    parent_path = normalize_relative_path(str(item.get("parent_path", "") or ""))
    source_path = normalize_relative_path(str(item.get("path", "") or item.get("name", "")))
    source_season = _extract_subscription_season_from_name(parent_path) or _extract_subscription_season_from_name(source_path)
    effective_season = max(1, int(source_season or default_season or task.get("season", 1) or 1))
    effective_task = dict(task)
    effective_task["season"] = effective_season
    episodes = _extract_task_episodes_from_file_entry(
        effective_task,
        str(item.get("path") or item.get("name") or ""),
        parent_path=parent_path,
    )
    return _resolve_scraper_tv_episode_info(effective_task, episodes, effective_season)


def _scraper_episode_width_from_value(value: int) -> int:
    return max(2, len(str(max(0, int(value or 0)))))


def _scraper_tmdb_episode_total_for_season(task: Dict[str, Any], season_no: int) -> int:
    target_season = max(1, int(season_no or 1))
    season_map = normalize_tmdb_season_episode_map(task.get("tmdb_season_episode_map", {}))
    if season_map:
        return max(0, int(season_map.get(str(target_season), 0) or 0))
    tmdb_total_seasons = max(0, int(task.get("tmdb_total_seasons", 0) or 0))
    tmdb_total_episodes = max(0, int(task.get("tmdb_total_episodes", 0) or 0))
    task_season = max(1, int(task.get("season", 1) or 1))
    if tmdb_total_episodes > 0 and (tmdb_total_seasons <= 1 or target_season == task_season):
        return tmdb_total_episodes
    return 0


def _build_scraper_episode_widths_by_season(
    task: Dict[str, Any],
    episode_infos: List[Dict[str, Any]],
) -> Dict[int, int]:
    season_max_episodes: Dict[int, int] = {}
    for info in episode_infos:
        season_no = max(1, int((info or {}).get("season", 1) or 1))
        episodes = [
            max(0, int(value or 0))
            for value in ((info or {}).get("episodes", []) if isinstance((info or {}).get("episodes", []), list) else [])
            if max(0, int(value or 0)) > 0
        ]
        file_max = max(episodes) if episodes else 0
        tmdb_max = _scraper_tmdb_episode_total_for_season(task, season_no)
        season_max_episodes[season_no] = max(season_max_episodes.get(season_no, 0), file_max, tmdb_max)
    return {season_no: _scraper_episode_width_from_value(max_episode) for season_no, max_episode in season_max_episodes.items()}


def _format_tv_episode_code(episode_info: Dict[str, Any], episode_width: int = 2) -> Tuple[str, str]:
    season_no = max(1, int((episode_info or {}).get("season", 1) or 1))
    episode_values = sorted(
        {
            max(0, int(value or 0))
            for value in ((episode_info or {}).get("episodes", []) if isinstance((episode_info or {}).get("episodes", []), list) else [])
            if max(0, int(value or 0)) > 0
        }
    )
    if not episode_values:
        return "", "无法识别集数"
    width = max(2, int(episode_width or 2))

    def _episode_label(value: int) -> str:
        return f"E{max(0, int(value or 0)):0{width}d}"

    if len(episode_values) == 1:
        return f"S{season_no:02d}{_episode_label(episode_values[0])}", ""
    return f"S{season_no:02d}{_episode_label(episode_values[0])}-{_episode_label(episode_values[-1])}", ""


def _build_scraper_target_path(
    entry: Dict[str, Any],
    tmdb: Dict[str, Any],
    options: Dict[str, Any],
    episode_info: Optional[Dict[str, Any]] = None,
    episode_widths_by_season: Optional[Dict[int, int]] = None,
    subtitle_suffix: str = "",
    subtitle_index: int = 0,
    folder_parent_path: str = "",
) -> Tuple[str, str]:
    media_type = normalize_tmdb_media_type(tmdb.get("tmdb_media_type") or tmdb.get("media_type"), "movie")
    organize_into_media_folder = bool(options.get("organize_into_media_folder", True))
    use_season_subfolder = bool(options.get("use_season_subfolder", True))
    preserve_source_parent_path = bool(options.get("preserve_source_parent_path", False))
    organize_inside_source_folder = bool(options.get("organize_inside_source_folder", False))
    # 强制归档进媒体文件夹（接收夹快捷导入 / 监控根目录散文件用）：
    # 即使文件命名方式是"保持原名/仅清理"，也要建出「片名 (年份)/」目录，否则散文件进库后播放器认不出来。
    force_media_folder = bool(options.get("force_media_folder", False))
    source_relative_parent_path = _relative_parent_path_from_base(
        str(entry.get("parent_path", "") or ""),
        str(options.get("base_path", "") or ""),
    )
    _, ext = os.path.splitext(str(entry.get("name", "") or ""))
    file_name_mode = str(options.get("file_name_mode", "standard") or "standard")
    keep_original_name = file_name_mode in ("keep", "clean")
    tags = (
        media_tag_labels(str(entry.get("name", "") or ""), options.get("preserve_tags", {}))
        if (not keep_original_name and bool(options.get("preserve_file_info", False)))
        else []
    )
    tag_suffix = _build_tag_suffix(tags)
    subtitle_part = f" ({subtitle_index})" if subtitle_index > 1 else ""
    _, file_title, folder_title = _build_scraper_media_titles(tmdb, options, str(entry.get("name", "") or ""))
    # 文件已经在「同名媒体文件夹」里时（监控自动刮削会把 片名 (年份)/Season 01 这类子目录当条目、
    # 重复整理同一部片也会这样），就地在那个文件夹里规范化，不能再套一层同名文件夹，
    # 否则会整理出 片名 (2026) [tmdbid-x]/片名 (2026) [tmdbid-x]/ 这种嵌套。
    existing_media_root = _scraper_existing_media_folder_root(
        str(entry.get("path", "") or ""),
        folder_title,
        str(options.get("base_path", "") or ""),
    )
    if media_type == "tv":
        # 文件已经在「剧目录/Season NN/」里、且剧目录名就是这部剧时，剧目录本身就是媒体文件夹，
        # 不能在它里面再套一层「片名 (年份)」（订阅按 savepath/Season NN 落盘、用户手动归位都属于
        # 这种输入；监控自动整理会把季目录当成条目，锚点落在剧目录上）。
        if existing_media_root is None:
            existing_media_root = _scraper_season_show_folder_root(
                str(entry.get("path", "") or ""),
                folder_title,
                str(options.get("base_path", "") or ""),
                folder_parent_path,
            )
        task = _build_task_from_tmdb(tmdb, options)
        resolved_episode_info = episode_info if isinstance(episode_info, dict) else {}
        episode_issue = ""
        if not resolved_episode_info:
            resolved_episode_info, episode_issue = _resolve_scraper_auto_episode_info(
                task,
                entry,
                max(1, parse_int(options.get("season") or task.get("season") or 1, 1)),
            )
        season_folder_allowed = bool(use_season_subfolder)
        if keep_original_name:
            season_folder_allowed = season_folder_allowed and bool(resolved_episode_info)
            season_no = max(
                1,
                int(
                    (resolved_episode_info or {}).get("season")
                    or options.get("season")
                    or task.get("season")
                    or 1
                ),
            )
            file_name = (
                str(entry.get("name", "") or "")
                if file_name_mode == "keep"
                else _clean_scraper_filename(str(entry.get("name", "") or ""))
            )
        else:
            if episode_issue:
                return "", episode_issue
            season_no = max(1, int(resolved_episode_info.get("season") or options.get("season") or task.get("season") or 1))
            episode_width = (
                episode_widths_by_season.get(season_no, 2)
                if isinstance(episode_widths_by_season, dict)
                else 2
            )
            if episode_width <= 2 and not (isinstance(episode_widths_by_season, dict) and season_no in episode_widths_by_season):
                fallback_widths = _build_scraper_episode_widths_by_season(task, [resolved_episode_info])
                episode_width = fallback_widths.get(season_no, episode_width)
            episode_code, issue = _format_tv_episode_code(resolved_episode_info, episode_width)
            if issue:
                return "", issue
            file_name = sanitize_scraper_name(
                f"{file_title} - {episode_code}{tag_suffix}{subtitle_part}{subtitle_suffix}"
            ) + ext
        if preserve_source_parent_path:
            return normalize_relative_path(join_relative_path(source_relative_parent_path, file_name)), ""
        if not organize_into_media_folder:
            return file_name, ""
        if keep_original_name and not season_folder_allowed and not force_media_folder:
            # 保持/清理模式下文件不移动：文件夹重命名由文件夹动作覆盖，文件留在原目录。
            organize_root = source_relative_parent_path
        elif existing_media_root is not None:
            organize_root = existing_media_root
        else:
            organize_root = (
                source_relative_parent_path
                if (organize_inside_source_folder and not force_media_folder)
                else _scraper_folder_organize_root(folder_parent_path, options, folder_title)
            )
        if not season_folder_allowed:
            return normalize_relative_path(join_relative_path(organize_root, file_name)), ""
        source_parent_is_season = bool(source_relative_parent_path) and is_subscription_season_folder_name(
            os.path.basename(source_relative_parent_path.replace("\\", "/"))
        )
        if organize_inside_source_folder and source_parent_is_season and existing_media_root is None:
            # 文件已在源目录的 Season 子目录内：原地重命名，不再嵌套一层 Season。
            return normalize_relative_path(join_relative_path(organize_root, file_name)), ""
        return normalize_relative_path(join_relative_path(organize_root, f"Season {season_no:02d}", file_name)), ""
    if keep_original_name:
        file_name = (
            str(entry.get("name", "") or "")
            if file_name_mode == "keep"
            else _clean_scraper_filename(str(entry.get("name", "") or ""))
        )
    else:
        file_name = sanitize_scraper_name(f"{file_title}{tag_suffix}{subtitle_part}{subtitle_suffix}") + ext
    if preserve_source_parent_path:
        return normalize_relative_path(join_relative_path(source_relative_parent_path, file_name)), ""
    if not organize_into_media_folder:
        return file_name, ""
    organize_root = (
        _scraper_folder_organize_root(folder_parent_path, options, folder_title)
        if (force_media_folder or not (keep_original_name or organize_inside_source_folder))
        else source_relative_parent_path
    )
    if existing_media_root is not None:
        organize_root = existing_media_root
    return normalize_relative_path(join_relative_path(organize_root, file_name)), ""


def _scraper_existing_media_folder_root(
    entry_path: str,
    folder_title: str,
    base_path: str,
) -> Optional[str]:
    """文件目录链上已经有同名媒体文件夹时，返回它相对 base_path 的路径。

    - 返回 ``None``：没找到同名媒体文件夹（按老逻辑整理）；
    - 返回 ``""``：base_path 本身就是这个媒体文件夹（计划路径都是相对 base_path 的，
      就地整理即可）。

    按完整挂载路径从最外层开始匹配，避免已有的嵌套结构继续加深；也因为走完整路径，
    即使调用方把 base_path 收缩到了剧集文件夹本身（`build_scraper_rename_plan` 会用
    选中文件夹的父目录兜底 base_path），也不会漏判。
    """
    title_key = scraper_folder_name_key(folder_title)
    normalized_path = normalize_relative_path(str(entry_path or "").strip())
    if not title_key or not normalized_path:
        return None
    parent_path = normalize_relative_path(os.path.dirname(normalized_path.replace("\\", "/")))
    normalized_base = normalize_relative_path(str(base_path or "").strip())
    parts = [part for part in parent_path.split("/") if part]
    prefix: List[str] = []
    for part in parts:
        prefix.append(part)
        if scraper_folder_name_key(part) == title_key:
            matched = "/".join(prefix)
            if normalized_base and (matched == normalized_base or matched.startswith(f"{normalized_base}/")):
                return matched[len(normalized_base):].lstrip("/")
            return matched
    return None


# 剧目录名与媒体名的比对键：把「仙逆」「仙逆 (2023)」「仙逆(2023)」「仙逆 (2023) [tmdbid-1]」
# 都归到同一部剧，避免剧目录已经存在、却因为年份写法或空格差异被判成"另一部"而再套一层。
_SCRAPER_FOLDER_YEAR_SUFFIX_RE = re.compile(r"\s*[\(（]\s*(?:19|20)\d{2}\s*[\)）]\s*$")


def _scraper_folder_compact_key(value: str) -> str:
    """文件夹名压缩键：去掉 ``[tmdbid-…]`` / 网盘追加的 ``(n)`` 装饰与全部空格后小写比较。"""
    name = str(value or "").strip()
    if not name:
        return ""
    while True:
        stripped = _SCRAPER_FOLDER_TMDB_SUFFIX_RE.sub("", name).strip()
        stripped = _SCRAPER_FOLDER_AUTO_INDEX_RE.sub("", stripped).strip()
        if stripped == name:
            break
        name = stripped
    return "".join(name.split()).casefold()


def _scraper_show_folder_keys(folder_title: str) -> Set[str]:
    """一部剧可接受的剧目录写法键：带年份、不带年份、带 ``[tmdbid-…]`` 装饰都算同一部。"""
    keys: Set[str] = set()
    values = [
        str(folder_title or "").strip(),
        _SCRAPER_FOLDER_TMDB_SUFFIX_RE.sub("", str(folder_title or "")).strip(),
    ]
    for value in values:
        if not value:
            continue
        for candidate in (value, _SCRAPER_FOLDER_YEAR_SUFFIX_RE.sub("", value).strip()):
            key = _scraper_folder_compact_key(candidate)
            if key:
                keys.add(key)
    return keys


def _scraper_season_show_folder_root(
    entry_path: str,
    folder_title: str,
    base_path: str,
    folder_parent_path: str = "",
) -> Optional[str]:
    """文件已在「剧目录/Season NN/」里、且剧目录名对得上媒体名时，返回剧目录（相对 base_path）。

    监控自动整理与面板整理面对的条目经常是「新集所在的季目录」（订阅按 ``savepath/Season NN``
    落盘、用户手动把新集归位到季目录也一样）。此时如果仍按「所选文件夹的父目录 + 片名」算目标，
    就会在剧目录里再套一层同名媒体文件夹（真实案例：``115连载中/仙逆/Season 01/x.mkv``
    → ``115连载中/仙逆/仙逆 (2023)/x.mkv``，之后每整理一次还会继续加深）。剧目录本身就是这部剧的
    媒体文件夹，直接复用它，让文件原地留在 ``剧目录/Season NN/`` 里整理。

    只在「选中的正是季目录」（整理锚点 ``folder_parent_path`` 就是剧目录）时成立：如果用户选中的
    是剧目录本身，「同步重命名文件夹」会把它改成 ``片名 (年份) [tmdbid-…]``，这时文件仍要跟到改名后
    的目录里，不能复用它。
    """
    title_keys = _scraper_show_folder_keys(folder_title)
    normalized_path = normalize_relative_path(str(entry_path or "").strip())
    if not title_keys or not normalized_path:
        return None
    parent_path = normalize_relative_path(os.path.dirname(normalized_path.replace("\\", "/")))
    if not parent_path or not is_subscription_season_folder_name(os.path.basename(parent_path)):
        return None
    show_path = normalize_relative_path(os.path.dirname(parent_path))
    if not show_path or not os.path.basename(show_path):
        return None
    if _scraper_folder_compact_key(os.path.basename(show_path)) not in title_keys:
        return None
    normalized_base = normalize_relative_path(str(base_path or "").strip())
    show_rel = show_path
    if normalized_base and (show_path == normalized_base or show_path.startswith(f"{normalized_base}/")):
        show_rel = show_path[len(normalized_base):].lstrip("/")
    if normalize_relative_path(
        _relative_parent_path_from_base(str(folder_parent_path or ""), normalized_base)
    ) != show_rel:
        return None
    return show_rel


def _scraper_folder_organize_root(folder_parent_path: str, options: Dict[str, Any], folder_title: str) -> str:
    """文件夹模式下，文件目标文件夹锚定在“所选文件夹的父目录”，而不是当前浏览目录。

    例如在根目录选中库文件夹拆分为“一级/二级”条目时，文件应整理到
    “一级/新片名”，而不是被放到根目录下与一级同级。
    """
    normalized_parent = normalize_relative_path(str(folder_parent_path or "").strip())
    if not normalized_parent:
        return folder_title
    parent_rel = _relative_parent_path_from_base(
        normalized_parent,
        str((options or {}).get("base_path", "") or ""),
    )
    return normalize_relative_path(join_relative_path(parent_rel, folder_title))


def _scraper_file_folder_anchor(file_entry: Dict[str, Any], folder_anchors: Dict[str, str]) -> str:
    """根据文件所在目录，找到它所属的“所选文件夹”的父目录作为整理锚点。"""
    if not folder_anchors:
        return ""
    file_parent = normalize_relative_path(str((file_entry or {}).get("parent_path", "") or ""))
    best_parent = ""
    best_len = -1
    for folder_path, parent_path in folder_anchors.items():
        normalized_folder = normalize_relative_path(str(folder_path or ""))
        if not normalized_folder:
            continue
        if file_parent == normalized_folder or file_parent.startswith(f"{normalized_folder}/"):
            if len(normalized_folder) > best_len:
                best_len = len(normalized_folder)
                best_parent = str(parent_path or "")
    return best_parent


def _is_scraper_folder_prefix_only_change(
    old_path: str,
    new_path: str,
    folder_rename_paths: List[Tuple[str, str]],
) -> bool:
    """文件本身没变化，只是所在文件夹被重命名：新旧路径仅文件夹前缀不同。

    例如 一级/B/新片名 (2024).mkv -> 一级/新片名 (2024)/新片名 (2024).mkv，
    网盘侧只需一次文件夹改名，文件不应生成独立的移动/改名动作。
    """
    normalized_old = normalize_relative_path(str(old_path or ""))
    normalized_new = normalize_relative_path(str(new_path or ""))
    if not normalized_old or not normalized_new:
        return False
    for raw_old_folder, raw_new_folder in folder_rename_paths:
        old_prefix = f"{normalize_relative_path(str(raw_old_folder or ''))}/"
        new_prefix = f"{normalize_relative_path(str(raw_new_folder or ''))}/"
        if normalized_old.startswith(old_prefix) and normalized_new.startswith(new_prefix):
            suffix = normalized_old[len(old_prefix):]
            if suffix and suffix == normalized_new[len(new_prefix):]:
                return True
    return False


def _get_scraper_entries_page(
    provider: str,
    cookie: str,
    cid: str,
    folders_only: bool,
    offset: int,
    limit: int,
    cache: Optional[Dict[Tuple[str, bool, int, int], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """按 offset/limit 拉取一页目录条目（名称查找用，避免完整模式全量扫描）。"""
    target_id = str(cid or "0").strip() or "0"
    safe_offset = max(0, int(offset or 0))
    safe_limit = max(20, int(limit or SCRAPER_NAME_LOOKUP_PAGE_SIZE))
    cache_key = (target_id, bool(folders_only), safe_offset, safe_limit)
    if cache is not None and cache_key in cache:
        return cache[cache_key]
    payload = _list_provider_entries_payload(
        provider,
        cookie,
        target_id,
        folders_only=folders_only,
        offset=safe_offset,
        limit=safe_limit,
    )
    if cache is not None:
        cache[cache_key] = payload
    return payload


def _scraper_page_has_more(payload: Dict[str, Any], offset: int, page_size: int) -> bool:
    if not isinstance(payload, dict):
        return False
    if "has_more" in payload:
        return bool(payload.get("has_more", False))
    entries = payload.get("entries", []) if isinstance(payload.get("entries"), list) else []
    total = parse_int(payload.get("count"), default=len(entries))
    next_offset = max(0, parse_int(payload.get("next_offset"), default=offset + len(entries)))
    return bool(entries) and (len(entries) >= page_size or (total and next_offset < total))


# 115 建/搬同名文件夹时会自动追加 ``(1)``/``(2)``，旧版本写 TMDB ID 时还会追加 ``[tmdbid-123]``。
# 这些只是命名装饰，不代表另一个作品；查找现有文件夹时必须忽略，否则同一部片每整理一次
# 就会再建一个"新"文件夹（实测：一个剧集目录被拆成 片名/片名(1)/片名(2)/片名(3)）。
_SCRAPER_FOLDER_TMDB_SUFFIX_RE = re.compile(r"\s*\[(?:tmdb|tmdbid)[^\]]*\]\s*$", re.IGNORECASE)
_SCRAPER_FOLDER_AUTO_INDEX_RE = re.compile(r"\s*\(\d{1,2}\)\s*$")
# 同一部影视的多个版本（2160p/1080p 等）在标准命名下会算出同一个目标文件名，
# 这时给后面的文件追加 ``(2)``/``(3)`` 序号让它并存；序号上限只是防御，避免死循环。
SCRAPER_TARGET_NAME_SUFFIX_LIMIT = 20


def _scraper_folder_tmdb_marker(value: str) -> str:
    """取文件夹名里的 ``[tmdbid-123]`` 标记，用来判断两边是不是同一部影视。"""
    matched = re.search(r"\[\s*(?:tmdb|tmdbid)\s*-?\s*(\d+)\s*\]", str(value or ""), re.IGNORECASE)
    return matched.group(1) if matched else ""


def _disambiguate_scraper_target_path(target_path: str, taken: Set[str]) -> str:
    """目标路径已在用且来自别的条目时，给文件名追加 ``(2)``/``(3)`` 序号。

    只改文件名、保留扩展名（``片名 (2026).mkv`` → ``片名 (2026) (2).mkv``），
    和字幕同名去重用的是同一套写法。
    """
    normalized = normalize_relative_path(str(target_path or "").strip())
    if not normalized:
        return ""
    parent, _, name = normalized.rpartition("/")
    stem, ext = os.path.splitext(name)
    if not stem:
        return normalized
    for index in range(2, SCRAPER_TARGET_NAME_SUFFIX_LIMIT + 1):
        candidate_name = f"{stem} ({index}){ext}"
        candidate = normalize_relative_path(f"{parent}/{candidate_name}") if parent else candidate_name
        if candidate not in taken:
            return candidate
    return normalized


def _claim_scraper_target_path(
    target_path: str,
    entry_id: str,
    taken: Set[str],
    owners: Dict[str, str],
) -> Tuple[str, bool]:
    """登记并返回可用目标路径。

    - 路径已被**同批次其他条目**占用：自动加序号，让同一部影视的多个版本并存；
    - 路径被**同一条目**重复占用：返回 ``True``，调用方仍按原来的"目标路径重复"报冲突。
    """
    normalized = normalize_relative_path(str(target_path or "").strip())
    if not normalized:
        return "", False
    owner = owners.get(normalized, "")
    if owner and owner == str(entry_id or ""):
        return normalized, True
    if owner:
        normalized = _disambiguate_scraper_target_path(normalized, taken)
    taken.add(normalized)
    owners.setdefault(normalized, str(entry_id or ""))
    return normalized, False


def _reserve_scraper_target_path(target_path: str, entry_id: str, taken: Set[str], owners: Dict[str, str]) -> None:
    """把"文件已经就位、不会产生动作"的目标路径也登记为占用，避免别的文件再撞上来。"""
    normalized = normalize_relative_path(str(target_path or "").strip())
    if not normalized:
        return
    taken.add(normalized)
    owners.setdefault(normalized, str(entry_id or ""))


def scraper_folder_name_key(value: str) -> str:
    """媒体文件夹名归一化键：忽略 ``[tmdbid-xxx]`` 与 115 自动追加的 ``(n)`` 后缀。"""
    name = str(value or "").strip()
    if not name:
        return ""
    while True:
        stripped = _SCRAPER_FOLDER_TMDB_SUFFIX_RE.sub("", name).strip()
        stripped = _SCRAPER_FOLDER_AUTO_INDEX_RE.sub("", stripped).strip()
        if stripped == name:
            break
        name = stripped
    return " ".join(name.split()).casefold()


def _scraper_folder_name_rank(name: str) -> int:
    """同名候选的装饰数量：0 = 干净名字，越大说明装饰越多（优先复用最干净的那个）。"""
    text = str(name or "").strip()
    return int(bool(_SCRAPER_FOLDER_TMDB_SUFFIX_RE.search(text))) + int(
        bool(_SCRAPER_FOLDER_AUTO_INDEX_RE.search(text))
    )


def _match_scraper_folder_part(entries: List[Dict[str, Any]], part: str) -> Optional[Dict[str, Any]]:
    """在目录条目里按名字找文件夹：精确同名优先，其次忽略 ``[tmdbid-xxx]``/``(n)`` 装饰。"""
    target_name = str(part or "").strip()
    if not target_name:
        return None
    target_key = scraper_folder_name_key(target_name)
    best: Optional[Dict[str, Any]] = None
    best_rank = 0
    for item in entries or []:
        if not isinstance(item, dict) or not item.get("is_dir"):
            continue
        name = str(item.get("name", "") or "").strip()
        if not name:
            continue
        if name == target_name:
            return item
        if not target_key or scraper_folder_name_key(name) != target_key:
            continue
        rank = _scraper_folder_name_rank(name)
        if best is None or rank < best_rank:
            best = item
            best_rank = rank
    return best


def _find_scraper_folder_part(
    provider: str,
    cookie: str,
    parent_id: str,
    part: str,
    *,
    entries_cache: Optional[Dict[Tuple[str, bool], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """在 ``parent_id`` 下翻页查找文件夹条目（精确同名优先，其次忽略命名装饰）。"""
    target_name = str(part or "").strip()
    if not target_name:
        return {}
    page_offset = 0
    for _page_index in range(SCRAPER_NAME_LOOKUP_MAX_PAGES):
        payload = _get_scraper_entries_page(
            provider,
            cookie,
            parent_id,
            True,
            page_offset,
            SCRAPER_NAME_LOOKUP_PAGE_SIZE,
            entries_cache,
        )
        entries = payload.get("entries", []) if isinstance(payload, dict) and isinstance(payload.get("entries"), list) else []
        matched = _match_scraper_folder_part(entries, target_name)
        if matched:
            return matched
        if not _scraper_page_has_more(payload, page_offset, SCRAPER_NAME_LOOKUP_PAGE_SIZE):
            break
        next_offset = max(0, parse_int(payload.get("next_offset"), default=page_offset + len(entries)))
        if next_offset <= page_offset:
            break
        page_offset = next_offset
    return {}


def _walk_existing_folder(
    provider: str,
    cookie: str,
    base_cid: str,
    folder_path: str,
    *,
    entries_cache: Optional[Dict[Tuple[str, bool], Dict[str, Any]]] = None,
    path_cache: Optional[Dict[Tuple[str, str], Tuple[str, bool]]] = None,
) -> Tuple[str, bool]:
    current = str(base_cid or "0").strip() or "0"
    normalized_folder_path = normalize_relative_path(folder_path)
    path_cache_key = (current, normalized_folder_path)
    if path_cache is not None and path_cache_key in path_cache:
        return path_cache[path_cache_key]
    parts = [part for part in normalize_relative_path(folder_path).split("/") if part]
    for part in parts:
        matched = _find_scraper_folder_part(
            provider,
            cookie,
            current,
            part,
            entries_cache=entries_cache,
        )
        if not matched:
            if path_cache is not None:
                path_cache[path_cache_key] = ("", False)
            return "", False
        current = str(matched.get("id") or matched.get("cid") or "").strip() or "0"
    result = (current, True)
    if path_cache is not None:
        path_cache[path_cache_key] = result
    return result


def _ensure_folder_from_base(provider: str, cookie: str, base_cid: str, folder_path: str) -> str:
    current = str(base_cid or "0").strip() or "0"
    for part in [part for part in normalize_relative_path(folder_path).split("/") if part]:
        matched = _find_scraper_folder_part(provider, cookie, current, part)
        if matched:
            current = str(matched.get("id") or matched.get("cid") or "").strip() or current
            continue
        created = _create_provider_folder(provider, cookie, current, part)
        current = str(created.get("id", "") or "").strip() or current
    return current


def find_scraper_media_folder(provider: str, parent_id: str, name: str) -> Dict[str, Any]:
    """在指定目录下查找可复用的媒体文件夹（精确同名优先，其次忽略命名装饰）。

    返回命中的目录条目（含 ``id``/``name``），找不到时返回空字典。
    快捷导入分发前用它判断"目标监控目录里是否已经有这部剧/这部电影的文件夹"。
    """
    normalized = normalize_scraper_provider(provider)
    cookie = _require_provider_cookie(normalized)
    target_id = str(parent_id or "0").strip() or "0"
    return _find_scraper_folder_part(normalized, cookie, target_id, name)


def _target_name_exists(
    provider: str,
    cookie: str,
    parent_id: str,
    target_name: str,
    same_entry_id: str = "",
    *,
    entries_cache: Optional[Dict[Tuple[str, bool], Dict[str, Any]]] = None,
) -> bool:
    return bool(
        _find_scraper_entry_by_name(
            provider,
            cookie,
            parent_id,
            target_name,
            same_entry_id=same_entry_id,
            entries_cache=entries_cache,
        )
    )


def _find_scraper_entry_by_name(
    provider: str,
    cookie: str,
    parent_id: str,
    target_name: str,
    same_entry_id: str = "",
    *,
    entries_cache: Optional[Dict[Tuple[str, bool], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """在目录下按精确同名翻页查找条目（返回条目本身，跳过 ``same_entry_id`` 自己）。"""
    if not parent_id:
        return {}
    page_offset = 0
    for _page_index in range(SCRAPER_NAME_LOOKUP_MAX_PAGES):
        payload = _get_scraper_entries_page(
            provider,
            cookie,
            parent_id,
            False,
            page_offset,
            SCRAPER_NAME_LOOKUP_PAGE_SIZE,
            entries_cache,
        )
        entries = payload.get("entries", []) if isinstance(payload, dict) and isinstance(payload.get("entries"), list) else []
        for item in entries:
            if str(item.get("name", "") or "").strip() != target_name:
                continue
            if same_entry_id and str(item.get("id", "") or "").strip() == same_entry_id:
                continue
            return item
        if not _scraper_page_has_more(payload, page_offset, SCRAPER_NAME_LOOKUP_PAGE_SIZE):
            break
        next_offset = max(0, parse_int(payload.get("next_offset"), default=page_offset + len(entries)))
        if next_offset <= page_offset:
            break
        page_offset = next_offset
    return {}


def _scraper_conflicting_folder_is_same_media(
    conflicting: Dict[str, Any],
    old_name: str,
    new_name: str,
    *,
    same_title_entry_ids: Optional[List[Any]] = None,
) -> bool:
    """撞名的那个同名文件夹是不是"同一部影视的另一个文件夹"。

    三种证据任意一条成立就算同一部影视，此时不该报"当前目录中已有同名文件夹"：

    1. 它就是本批次里同一部影视的另一个条目（同一个 TMDB 条目）；
    2. 两侧名字只差命名装饰（``[tmdbid-…]``/``(n)``）；
    3. 两侧名字带的 ``[tmdbid-…]`` 标记相同（对方是之前整理留下的文件夹）。

    同一部影视改名本来就必然撞车，正确做法是不改名、让文件就地整理进那个现成文件夹，
    搬运/合并阶段再并成一个。
    """
    if not isinstance(conflicting, dict) or not bool(conflicting.get("is_dir")):
        return False
    conflicting_id = str(conflicting.get("id", "") or "").strip()
    sibling_ids = {
        str(value).strip()
        for value in (same_title_entry_ids or [])
        if str(value or "").strip()
    }
    if conflicting_id and conflicting_id in sibling_ids:
        return True
    if scraper_folder_name_key(old_name) == scraper_folder_name_key(new_name):
        return True
    marker = _scraper_folder_tmdb_marker(new_name)
    if not marker:
        return False
    return marker == _scraper_folder_tmdb_marker(str(conflicting.get("name", "") or ""))


def _is_scraper_folder_rename_affecting_path(folder_path: str, target_path: str) -> bool:
    normalized_folder = normalize_relative_path(str(folder_path or "").strip())
    normalized_target = normalize_relative_path(str(target_path or "").strip())
    if not normalized_folder or not normalized_target:
        return False
    if normalized_folder == normalized_target:
        return True
    return normalized_target.startswith(f"{normalized_folder}/")


def _collect_scraper_subscription_path_warning(
    provider: str,
    candidate_paths: List[str],
    *,
    kind: str = "generic",
) -> str:
    normalized_provider = normalize_scraper_provider(provider) or "115"
    normalized_paths = unique_preserve_order(
        [normalize_relative_path(str(item or "").strip()) for item in (candidate_paths or []) if normalize_relative_path(str(item or "").strip())]
    )
    if not normalized_paths:
        return ""

    cfg = get_config()
    tasks = cfg.get("subscription_tasks", []) if isinstance(cfg.get("subscription_tasks"), list) else []
    for raw_task in tasks:
        task = normalize_subscription_task(raw_task or {})
        if not task.get("name"):
            continue
        if normalize_subscription_provider(task.get("provider", "115"), fallback="115") != normalized_provider:
            continue
        task_savepath = normalize_relative_path(str(task.get("savepath", "") or "").strip())
        if not task_savepath:
            continue
        label = str(task.get("title", "") or task.get("name", "") or "").strip() or "未命名任务"
        affected_folder_path = ""
        for candidate_path in normalized_paths:
            if _is_scraper_folder_rename_affecting_path(candidate_path, task_savepath):
                affected_folder_path = candidate_path
                break
        if not affected_folder_path:
            continue
        if affected_folder_path == task_savepath:
            return f"文件夹【{affected_folder_path}】是订阅任务【{label}】的保存路径；重命名后可能导致保存路径失效。"
        return f"文件夹【{affected_folder_path}】是订阅任务【{label}】保存路径【{task_savepath}】的上级目录；重命名后可能导致保存路径失效。"

    return ""


def _collect_scraper_subscription_rename_warning(provider: str, old_path: str, new_path: str) -> str:
    return _collect_scraper_subscription_path_warning(provider, [old_path], kind="folder_rename")


def _collect_scraper_action_warning(provider: str, action: Dict[str, Any]) -> str:
    if not bool(action.get("is_dir")):
        return ""
    folder_path = str(action.get("old_path", "") or "").strip()
    if not folder_path:
        old_path = normalize_relative_path(str(action.get("old_path", "") or "").strip())
        folder_path = os.path.dirname(old_path).replace("\\", "/") if old_path else ""
    return _collect_scraper_subscription_path_warning(provider, [folder_path], kind="folder_rename")


def _expand_selected_scraper_entries(provider: str, cookie: str, selected: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[str]]:
    files: List[Dict[str, Any]] = []
    issues: List[str] = []
    dirs_seen = 0
    for raw in selected:
        item = raw if isinstance(raw, dict) else {}
        entry = _compact_scraper_entry(item, str(item.get("parent_id", "") or "0"), normalize_relative_path(str(item.get("parent_path", "") or "")))
        if not entry:
            continue
        if not entry.get("is_dir"):
            if _is_scraper_excluded_archive(str(entry.get("name", "") or "")):
                continue
            files.append(entry)
            continue
        queue: List[Tuple[str, str, int]] = [(str(entry.get("id", "") or entry.get("cid", "") or "0"), normalize_relative_path(str(entry.get("path", "") or entry.get("name", ""))), 0)]
        while queue and len(files) < SCRAPER_SCAN_MAX_ENTRIES and dirs_seen < SCRAPER_SCAN_MAX_DIRS:
            dir_id, dir_path, depth = queue.pop(0)
            dirs_seen += 1
            try:
                payload = _list_provider_entries_payload(provider, cookie, dir_id, folders_only=False)
            except Exception as exc:
                issues.append(f"读取目录 {dir_path or dir_id} 失败：{exc}")
                continue
            for child in payload.get("entries", []) if isinstance(payload, dict) else []:
                child_entry = _compact_scraper_entry(child, dir_id, dir_path)
                if not child_entry:
                    continue
                if child_entry.get("is_dir"):
                    if depth < 6:
                        queue.append((str(child_entry.get("id") or child_entry.get("cid") or "0"), normalize_relative_path(str(child_entry.get("path", ""))), depth + 1))
                else:
                    if _is_scraper_excluded_archive(str(child_entry.get("name", "") or "")):
                        continue
                    child_entry["parent_path"] = dir_path
                    files.append(child_entry)
                    if len(files) >= SCRAPER_SCAN_MAX_ENTRIES:
                        issues.append(f"已达到首版扫描上限 {SCRAPER_SCAN_MAX_ENTRIES} 个文件，超出部分未纳入计划")
                        break
    return files, issues


def build_scraper_rename_plan(
    payload: Dict[str, Any],
    *,
    entries_cache: Optional[Dict[Tuple[str, bool, int, int], Dict[str, Any]]] = None,
    path_cache: Optional[Dict[Tuple[str, str], Tuple[str, bool]]] = None,
) -> Dict[str, Any]:
    provider = normalize_scraper_provider(payload.get("provider", "115")) or "115"
    _require_scraper_operation(provider, "scrape", "执行")
    cookie = _require_provider_cookie(provider)
    tmdb = payload.get("tmdb") if isinstance(payload.get("tmdb"), dict) else {}
    if max(0, parse_int(tmdb.get("tmdb_id") or tmdb.get("id") or 0, 0)) <= 0:
        raise RuntimeError("请先选择 TMDB 条目")
    options = payload.get("options") if isinstance(payload.get("options"), dict) else {}
    base_cid = str(payload.get("base_cid", "0") or "0").strip() or "0"
    base_path = normalize_relative_path(str(payload.get("base_path", "") or ""))
    selected = _normalize_scraper_selected_entries(
        _resolve_scraper_selected_paths(provider, payload.get("entries", []) if isinstance(payload.get("entries"), list) else [])
    )
    if not base_path and selected:
        selected_parent_paths = {
            normalize_relative_path(str(item.get("parent_path", "") or "").strip())
            for item in selected
            if isinstance(item, dict) and str(item.get("parent_path", "") or "").strip()
        }
        if len(selected_parent_paths) == 1:
            base_path = next(iter(selected_parent_paths))
    plan_options = dict(options)
    plan_options["file_name_mode"] = _normalize_scraper_file_name_mode(plan_options.get("file_name_mode"))
    selection_mode = _resolve_scraper_selection_mode(selected, plan_options)
    folder_mode = selection_mode == "folder"
    # 调用方可以强制"整理进媒体文件夹"：接收夹快捷导入面对的是散文件（选中的是文件而不是目录），
    # 需要按「片名 (年份)/…」归档，而不是只在原地把文件改个名。
    force_media_folder = bool(plan_options.get("force_media_folder", False))
    organize_into_media_folder = folder_mode or force_media_folder
    plan_options["selection_mode"] = selection_mode
    plan_options["base_path"] = base_path
    plan_options["organize_into_media_folder"] = organize_into_media_folder
    plan_options["preserve_source_parent_path"] = not organize_into_media_folder
    # 选中的本身就是 Season 子目录时，不重命名目录（避免把 Season 01 改成片名），文件原地整理。
    selected_folder_names = [
        str(item.get("name", "") or "")
        for item in selected
        if isinstance(item, dict) and bool(item.get("is_dir", False))
    ]
    selected_season_folder = bool(
        folder_mode
        and len(selected_folder_names) == 1
        and is_subscription_season_folder_name(selected_folder_names[0])
    )
    if selected_season_folder:
        plan_options["rename_selected_folders"] = False
    # 文件夹条目不重命名文件夹时，文件仍整理在源文件夹内部，避免留下空的旧文件夹。
    plan_options["organize_inside_source_folder"] = bool(
        folder_mode and not bool(plan_options.get("rename_selected_folders", True))
    )
    folder_anchors: Dict[str, str] = {}
    if folder_mode:
        for raw in selected:
            item = raw if isinstance(raw, dict) else {}
            if not item.get("is_dir"):
                continue
            folder_path = normalize_relative_path(str(item.get("path", "") or ""))
            if folder_path:
                folder_anchors[folder_path] = normalize_relative_path(str(item.get("parent_path", "") or ""))
    if not folder_mode:
        # 选中的是散文件（contents 模式）：不重命名外层文件夹。
        plan_options["rename_selected_folders"] = False
        # 旧行为是"原地改名、不建媒体文件夹"，那种情况下不写 TMDB ID、不加 Season 子目录；
        # 但被 force_media_folder 强制归档时（接收夹快捷导入、监控根目录散文件），要跟
        # "选中文件夹"整理保持同一套命名形状，否则同一部剧会一半散在 片名 (年份)/、
        # 一半在 片名 (年份) [tmdbid-x]/Season 01/，怎么整理都对不上。
        if not force_media_folder:
            plan_options["include_tmdb_id"] = False
            plan_options["use_season_subfolder"] = False
    expanded_files, scan_issues = _expand_selected_scraper_entries(provider, cookie, selected)
    media_type = normalize_tmdb_media_type(tmdb.get("tmdb_media_type") or tmdb.get("media_type"), "movie")
    task = _build_task_from_tmdb(tmdb, plan_options) if media_type == "tv" else {}
    default_season = max(1, parse_int(plan_options.get("season") or task.get("season") or 1, 1)) if media_type == "tv" else 1
    file_episode_infos: List[Dict[str, Any]] = []
    episode_widths_by_season: Dict[int, int] = {}
    manual_episode_values: Dict[str, int] = {}
    if media_type == "tv":
        manual_episode_values = _normalize_scraper_manual_episode_overrides(payload.get("episode_overrides"))
        for entry in expanded_files:
            entry_id = str(entry.get("id", "") or "").strip()
            if _scraper_file_category(str(entry.get("name", "") or "")) in ("ad", "info", "other"):
                file_episode_infos.append(None)
                continue
            manual_episode = manual_episode_values.get(entry_id, 0)
            if manual_episode > 0:
                manual_episode_info, _ = _resolve_scraper_manual_episode_info(
                    task,
                    entry,
                    manual_episode,
                    default_season,
                )
                file_episode_infos.append(manual_episode_info)
                continue
            episode_info, _ = _resolve_scraper_auto_episode_info(task, entry, default_season)
            file_episode_infos.append(episode_info)
        episode_widths_by_season = _build_scraper_episode_widths_by_season(
            task,
            [info for info in file_episode_infos if info],
        )
    actions: List[Dict[str, Any]] = []
    issues: List[str] = list(scan_issues)
    warnings: List[str] = []
    target_paths: Set[str] = set()
    target_path_owners: Dict[str, str] = {}
    target_folder_names: Set[str] = set()
    preview_entries_cache = entries_cache if isinstance(entries_cache, dict) else {}
    preview_folder_path_cache = path_cache if isinstance(path_cache, dict) else {}
    action_index = 1
    unchanged_count = 0
    ignored_names: List[str] = []
    # 名字是纯推广话术、体积却很大的视频：不自动删，单独提示人工确认。
    oversized_ad_names: List[str] = []
    unchanged_rows: List[Dict[str, Any]] = []
    delete_actions: List[Dict[str, Any]] = []
    subtitle_seen: Dict[Tuple[str, str], int] = {}
    # 内容被并进"同一部影视已存在的媒体文件夹"时记录那个文件夹名：
    # 调用方（接收夹）据此不再单独分发这个条目，只清理留下的空壳目录。
    merged_into_folder = ""
    season_pack_mode = bool(plan_options.get("season_pack"))
    if folder_mode and bool(plan_options.get("rename_selected_folders", True)):
        _, _, target_folder_name = _build_scraper_media_titles(tmdb, plan_options, "")
        for raw in selected:
            item = raw if isinstance(raw, dict) else {}
            if not item.get("is_dir"):
                continue
            entry = _compact_scraper_entry(item, str(item.get("parent_id", "") or base_cid), normalize_relative_path(str(item.get("parent_path", "") or "")))
            if not entry:
                continue
            old_parent_id = str(entry.get("parent_id", "") or base_cid).strip() or "0"
            old_name = str(entry.get("name", "") or "")
            old_path = _canonical_scraper_mount_path(
                str(entry.get("path", "") or old_name),
                base_path,
            )
            new_name = target_folder_name
            if not new_name or new_name == old_name:
                if new_name and new_name == old_name:
                    unchanged_count += 1
                    unchanged_rows.append(
                        {
                            "old_name": old_name,
                            "old_path": old_path,
                            "new_name": old_name,
                            "new_path": old_path,
                            "is_dir": True,
                        }
                    )
                continue
            action_issue = ""
            if new_name in target_folder_names:
                action_issue = "本批次内目标文件夹重复"
            target_folder_names.add(new_name)
            try:
                conflicting_folder = _find_scraper_entry_by_name(
                    provider,
                    cookie,
                    old_parent_id,
                    new_name,
                    same_entry_id=str(entry.get("id", "") or ""),
                    entries_cache=preview_entries_cache,
                )
            except Exception:
                # 查不到就退回老行为（照常报冲突），避免静默跳过用户期望的改名。
                conflicting_folder = {}
            if conflicting_folder:
                if _scraper_conflicting_folder_is_same_media(
                    conflicting_folder,
                    old_name,
                    new_name,
                    same_title_entry_ids=plan_options.get("same_title_entry_ids"),
                ):
                    # 同目录里已经有同一部影视的媒体文件夹（本批次另一个条目 / 装饰名差异 /
                    # 同一个 [tmdbid-…] 标记）：改名必然撞车，但两边本来就是同一部影视——
                    # 不改名，文件就地整理进那个现成文件夹，等搬运/合并阶段并成一个。
                    merged_into_folder = str(conflicting_folder.get("name", "") or new_name).strip() or new_name
                    continue
                action_issue = "当前目录中已有同名文件夹"
            action = {
                "action_index": action_index,
                "entry_id": str(entry.get("id", "") or ""),
                "is_dir": True,
                "old_parent_id": old_parent_id,
                "old_name": old_name,
                "old_path": old_path,
                "new_parent_id": old_parent_id,
                "new_name": new_name,
                "new_path": _canonical_scraper_mount_path(
                    join_relative_path(normalize_relative_path(str(item.get("parent_path", "") or "")), new_name),
                    base_path,
                ),
                "target_parent_path": "",
                "file_size": max(0, parse_int(entry.get("size", 0), 0)),
                "remote_modified": str(entry.get("modified_at", "") or ""),
                "issue": action_issue,
                "warning": "",
                "ready": bool(new_name and not action_issue),
            }
            if not action_issue:
                action_warning = _collect_scraper_action_warning(provider, action)
                if action_warning:
                    action["warning"] = action_warning
                    warnings.append(action_warning)
            if action_issue:
                issues.append(f"{old_name or '--'}：{action_issue}")
            actions.append(action)
            action_index += 1
    folder_rename_paths: List[Tuple[str, str]] = [
        (
            normalize_relative_path(str(item.get("old_path", "") or "")),
            normalize_relative_path(str(item.get("new_path", "") or "")),
        )
        for item in actions
        if bool(item.get("is_dir"))
        and bool(item.get("ready"))
        and not item.get("issue")
    ]
    folder_rename_paths = [
        (old_folder, new_folder)
        for old_folder, new_folder in folder_rename_paths
        if old_folder and new_folder and old_folder != new_folder
    ]
    for file_index, entry in enumerate(expanded_files):
        entry_name = str(entry.get("name", "") or "")
        category = _scraper_file_category(entry_name)
        file_size = max(0, parse_int(entry.get("size", 0), 0))
        if season_pack_mode and (category in ("info", "image", "other") or _is_scraper_ad_file(entry_name, file_size)):
            # 整季包拆集时，广告 / NFO / 图片 / 说明等非视频文件不能原地留下：它们会让源季包
            # 目录永远非空，下一轮被反复识别成“整理失败”。默认“保留”就随季搬进
            # 片名 (年份)/Season NN/（文件名不改）；开启删除广告时仍然只删除广告类文件。
            if _is_scraper_ad_file_deletable(entry_name, file_size) and bool(plan_options.get("delete_ad_files", False)):
                delete_actions.append(entry)
                continue
            if (
                category == "video"
                and _is_scraper_ad_file(entry_name, file_size)
                and not _is_scraper_ad_file_deletable(entry_name, file_size)
            ):
                # 推广命名、体积大的视频：既不自动删，也不能搬进 Season 目录污染媒体库，留在原地。
                # （txt/图片这类小广告照旧随季搬走，不让源目录永远非空。）
                oversized_ad_names.append(entry_name)
                ignored_names.append(entry_name)
                continue
            _, _, pack_folder_title = _build_scraper_media_titles(tmdb, plan_options, "")
            pack_target_path = _canonical_scraper_mount_path(
                normalize_relative_path(
                    join_relative_path(pack_folder_title, f"Season {max(1, int(default_season or 1)):02d}", entry_name)
                ),
                base_path,
            )
            old_parent_id = str(entry.get("parent_id", "") or base_cid).strip() or "0"
            old_path = _canonical_scraper_mount_path(
                str(entry.get("path", "") or entry.get("name", "")),
                base_path,
            )
            action_issue = ""
            if pack_target_path and pack_target_path == old_path:
                unchanged_count += 1
                unchanged_rows.append(
                    {
                        "old_name": entry_name,
                        "old_path": old_path,
                        "new_name": entry_name,
                        "new_path": pack_target_path,
                        "is_dir": False,
                    }
                )
                continue
            if pack_target_path:
                pack_target_path, same_entry_duplicate = _claim_scraper_target_path(
                    pack_target_path,
                    str(entry.get("id", "") or ""),
                    target_paths,
                    target_path_owners,
                )
                if same_entry_duplicate:
                    action_issue = "本批次内目标路径重复"
            else:
                action_issue = "无法生成目标路径"
            pack_target_name = os.path.basename(pack_target_path) if pack_target_path else entry_name
            pack_target_parent = (
                normalize_relative_path(os.path.dirname(pack_target_path).replace("\\", "/"))
                if pack_target_path
                else ""
            )
            action = {
                "action_index": action_index,
                "entry_id": str(entry.get("id", "") or ""),
                "is_dir": False,
                "old_parent_id": old_parent_id,
                "old_name": entry_name,
                "old_path": old_path,
                "new_parent_id": "",
                "new_name": pack_target_name,
                "new_path": pack_target_path,
                "target_parent_path": pack_target_parent,
                "file_size": file_size,
                "remote_modified": str(entry.get("remote_modified", "") or ""),
                "issue": action_issue,
                "warning": "",
                "ready": bool(pack_target_path and not action_issue),
            }
            if action_issue:
                issues.append(f"{entry_name}：{action_issue}")
            actions.append(action)
            action_index += 1
            continue
        if category == "info":
            # NFO 等媒体信息文件：保留原名、不删除、不参与整理。
            ignored_names.append(entry_name)
            continue
        if _is_scraper_ad_file(entry_name, file_size):
            if not _is_scraper_ad_file_deletable(entry_name, file_size):
                oversized_ad_names.append(entry_name)
                ignored_names.append(entry_name)
            elif bool(plan_options.get("delete_ad_files", False)):
                delete_actions.append(entry)
            else:
                ignored_names.append(entry_name)
            continue
        if category == "other" or (category == "image" and _is_scraper_standard_image(entry_name)):
            ignored_names.append(entry_name)
            continue
        episode_info = file_episode_infos[file_index] if file_index < len(file_episode_infos) else None
        if (
            plan_options.get("file_name_mode") == "standard"
            and media_type == "tv"
            and category in ("subtitle", "image")
            and not episode_info
        ):
            # 剧集字幕/封面解析不到集数时保留原名，不生成改名动作。
            ignored_names.append(entry_name)
            continue
        subtitle_suffix = (
            _scraper_subtitle_suffix(entry_name)
            if category == "subtitle" and plan_options.get("file_name_mode") == "standard"
            else ""
        )
        execution_target_path, issue = _build_scraper_target_path(
            entry,
            tmdb,
            plan_options,
            episode_info=episode_info,
            episode_widths_by_season=episode_widths_by_season,
            subtitle_suffix=subtitle_suffix,
            folder_parent_path=_scraper_file_folder_anchor(entry, folder_anchors),
        )
        if category == "subtitle" and not issue:
            subtitle_dir = (
                normalize_relative_path(os.path.dirname(execution_target_path).replace("\\", "/"))
                if execution_target_path
                else ""
            )
            subtitle_key = (subtitle_dir, subtitle_suffix)
            subtitle_seen[subtitle_key] = subtitle_seen.get(subtitle_key, 0) + 1
            subtitle_index = subtitle_seen[subtitle_key]
            if subtitle_index > 1:
                execution_target_path, issue = _build_scraper_target_path(
                    entry,
                    tmdb,
                    plan_options,
                    episode_info=episode_info,
                    episode_widths_by_season=episode_widths_by_season,
                    subtitle_suffix=subtitle_suffix,
                    subtitle_index=subtitle_index,
                    folder_parent_path=_scraper_file_folder_anchor(entry, folder_anchors),
                )
        target_path = _canonical_scraper_mount_path(execution_target_path, base_path)
        old_parent_id = str(entry.get("parent_id", "") or base_cid).strip() or "0"
        old_path = _canonical_scraper_mount_path(
            str(entry.get("path", "") or entry.get("name", "")),
            base_path,
        )
        action_issue = issue
        if target_path and target_path == old_path:
            _reserve_scraper_target_path(target_path, str(entry.get("id", "") or ""), target_paths, target_path_owners)
            unchanged_count += 1
            unchanged_rows.append(
                {
                    "old_name": entry_name,
                    "old_path": old_path,
                    "new_name": entry_name,
                    "new_path": target_path,
                    "is_dir": False,
                }
            )
            continue
        if _is_scraper_folder_prefix_only_change(old_path, target_path, folder_rename_paths):
            # 文件本身没变，只是外层文件夹被重命名（目录 ID 不变）：
            # 网盘侧只需一次文件夹改名，文件不应作为独立可执行动作。
            _reserve_scraper_target_path(target_path, str(entry.get("id", "") or ""), target_paths, target_path_owners)
            unchanged_count += 1
            unchanged_rows.append(
                {
                    "old_name": entry_name,
                    "old_path": old_path,
                    "new_name": entry_name,
                    "new_path": target_path,
                    "is_dir": False,
                    "note": "随文件夹重命名，文件未单独移动",
                }
            )
            continue
        # 目标父目录使用完整挂载路径（dirname(target_path)），并统一从挂载根解析，
        # 避免 base_cid（当前浏览目录）与 base_path 兜底改写不一致时把文件建到错误层级。
        target_parent_path = (
            normalize_relative_path(os.path.dirname(target_path).replace("\\", "/"))
            if target_path
            else ""
        )
        new_name = os.path.basename(execution_target_path) if execution_target_path else ""
        existing_parent_id = ""
        if target_path:
            target_path, same_entry_duplicate = _claim_scraper_target_path(
                target_path,
                str(entry.get("id", "") or ""),
                target_paths,
                target_path_owners,
            )
            if same_entry_duplicate:
                action_issue = action_issue or "本批次内目标路径重复"
            new_name = os.path.basename(target_path) or new_name
            existing_parent_id, exists = _walk_existing_folder(
                provider,
                cookie,
                "0",
                target_parent_path,
                entries_cache=preview_entries_cache,
                path_cache=preview_folder_path_cache,
            )
            if exists and _target_name_exists(
                provider,
                cookie,
                existing_parent_id,
                new_name,
                same_entry_id=str(entry.get("id", "") or ""),
                entries_cache=preview_entries_cache,
            ):
                action_issue = action_issue or "目标目录中已有同名文件"
        action = {
            "action_index": action_index,
            "entry_id": str(entry.get("id", "") or ""),
            "is_dir": False,
            "old_parent_id": old_parent_id,
            "old_name": str(entry.get("name", "") or ""),
            "old_path": old_path,
            "new_parent_id": existing_parent_id,
            "new_name": new_name,
            "new_path": target_path,
            "target_parent_path": target_parent_path,
            "file_size": max(0, parse_int(entry.get("size", 0), 0)),
            "remote_modified": str(entry.get("modified_at", "") or ""),
            "issue": action_issue,
            "warning": "",
            "ready": bool(target_path and not action_issue),
        }
        manual_episode = manual_episode_values.get(str(entry.get("id", "") or "").strip(), 0)
        if media_type == "tv" and (manual_episode > 0 or action_issue == "无法识别集数"):
            action["manual_episode_allowed"] = True
        if manual_episode > 0:
            action["manual_episode"] = manual_episode
        action_warning = _collect_scraper_action_warning(provider, action)
        if action_warning:
            action["warning"] = action_warning
            warnings.append(action_warning)
        if action_issue:
            issues.append(f"{entry.get('name', '--')}：{action_issue}")
        actions.append(action)
        action_index += 1
    for entry in delete_actions:
        entry_name = str(entry.get("name", "") or "")
        old_parent_id = str(entry.get("parent_id", "") or base_cid).strip() or "0"
        old_path = _canonical_scraper_mount_path(
            str(entry.get("path", "") or entry_name),
            base_path,
        )
        actions.append(
            {
                "action_index": action_index,
                "entry_id": str(entry.get("id", "") or ""),
                "is_dir": False,
                "old_parent_id": old_parent_id,
                "old_name": entry_name,
                "old_path": old_path,
                "new_name": "",
                "new_path": "",
                "target_parent_path": "",
                "file_size": max(0, parse_int(entry.get("size", 0), 0)),
                "remote_modified": str(entry.get("modified_at", "") or ""),
                "issue": "",
                "warning": "广告文件，整理时删除",
                "delete": True,
                "ready": True,
            }
        )
        action_index += 1
    if delete_actions:
        warnings.append(f"将删除 {len(delete_actions)} 个广告文件（进入网盘回收站）")
    if oversized_ad_names:
        oversized_preview = "、".join(oversized_ad_names[:3])
        warnings.append(
            f"有 {len(oversized_ad_names)} 个推广命名的视频体积较大未自动删除，请人工确认：{oversized_preview}"
            + (" 等" if len(oversized_ad_names) > 3 else "")
        )
    if ignored_names:
        ignored_preview = "、".join(ignored_names[:5])
        warnings.append(
            f"已保留 {len(ignored_names)} 个非影视文件不改名（媒体信息 NFO/广告/说明/标准封面等）：{ignored_preview}"
            + (" 等" if len(ignored_names) > 5 else "")
        )
    ready_count = sum(1 for item in actions if item.get("ready"))
    return {
        "ok": True,
        "provider": provider,
        "base_cid": base_cid,
        "base_path": base_path,
        "actions": actions,
        "issues": issues,
        "warnings": unique_preserve_order(warnings),
        "ready": bool(actions) and ready_count == len(actions) and not issues,
        "ready_count": ready_count,
        "total_count": len(actions),
        "unchanged_count": unchanged_count,
        "unchanged_rows": unchanged_rows,
        "ignored_count": len(ignored_names),
        "merged_into_folder": merged_into_folder,
        "tmdb": tmdb,
        "options": plan_options,
    }


def _insert_scraper_job(provider: str, plan: Dict[str, Any], options: Dict[str, Any], tmdb: Dict[str, Any]) -> int:
    ensure_db()
    now = now_text()
    actions = [item for item in plan.get("actions", []) if isinstance(item, dict)]
    with db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO scraper_jobs(
                provider, status, status_detail, total_actions, created_at, updated_at,
                options_json, tmdb_json, plan_json
            ) VALUES (?, 'pending', '等待执行', ?, ?, ?, ?, ?, ?)
            """,
            (
                provider,
                len(actions),
                now,
                now,
                safe_json_dumps(options),
                safe_json_dumps(tmdb),
                safe_json_dumps(
                    {
                        "base_cid": plan.get("base_cid", "0"),
                        "base_path": plan.get("base_path", "") or options.get("base_path", ""),
                        "actions": actions,
                    }
                ),
            ),
        )
        job_id = int(cursor.lastrowid or 0)
        for action in actions:
            cursor.execute(
                """
                INSERT INTO scraper_job_actions(
                    job_id, action_index, provider, entry_id, is_dir, old_parent_id, old_name, old_path,
                    new_parent_id, new_name, new_path, target_parent_path, file_size, remote_modified,
                    status, status_detail,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', '', ?, ?)
                """,
                (
                    job_id,
                    max(0, parse_int(action.get("action_index"), 0)),
                    provider,
                    str(action.get("entry_id", "") or ""),
                    1 if action.get("is_dir") else 0,
                    str(action.get("old_parent_id", "") or "0"),
                    str(action.get("old_name", "") or ""),
                    str(action.get("old_path", "") or ""),
                    str(action.get("new_parent_id", "") or ""),
                    str(action.get("new_name", "") or ""),
                    str(action.get("new_path", "") or ""),
                    str(action.get("target_parent_path", "") or ""),
                    max(0, parse_int(action.get("file_size", 0), 0)),
                    str(action.get("remote_modified", "") or ""),
                    now,
                    now,
                ),
            )
        conn.commit()
    return job_id


def create_scraper_job_from_plan(payload: Dict[str, Any]) -> Dict[str, Any]:
    plan = payload.get("plan") if isinstance(payload.get("plan"), dict) else {}
    provider = normalize_scraper_provider(plan.get("provider") or payload.get("provider", "115")) or "115"
    _require_scraper_operation(provider, "scrape", "执行")
    actions = [item for item in plan.get("actions", []) if isinstance(item, dict)]
    if not actions:
        raise RuntimeError("没有可执行的改名计划")
    blocked = [item for item in actions if item.get("issue") or not item.get("ready")]
    if blocked:
        raise RuntimeError("改名计划仍存在冲突或未识别项，请先处理后再执行")
    options = plan.get("options") if isinstance(plan.get("options"), dict) else {}
    tmdb = plan.get("tmdb") if isinstance(plan.get("tmdb"), dict) else {}
    tmdb = _derive_scraper_batch_job_title(plan, actions, tmdb)
    job_id = _insert_scraper_job(provider, plan, options, tmdb)
    return {"ok": True, "job_id": job_id}


def _derive_scraper_batch_job_title(
    plan: Dict[str, Any],
    actions: List[Dict[str, Any]],
    tmdb: Dict[str, Any],
) -> Dict[str, Any]:
    """批量任务的任务名按实际执行的条目展示 TMDB 标题：
    单条用“标题 (年份)”，多条用“首部标题 等 N 项”；无条目信息时维持原任务名。"""
    if not tmdb.get("batch"):
        return tmdb
    items = [
        item
        for item in plan.get("items", [])
        if isinstance(item, dict) and str(item.get("title") or item.get("name") or "").strip()
    ]
    if not items:
        return tmdb
    selected_indexes = {max(0, int(item.get("item_index", 0) or 0)) for item in actions}
    if selected_indexes:
        matched = [
            item
            for item in items
            if max(0, int(item.get("item_index", 0) or 0)) in selected_indexes
        ]
        if matched:
            items = matched
    first_title = str(items[0].get("title") or items[0].get("name") or "").strip()
    if not first_title:
        return tmdb
    if len(items) == 1:
        year = str(items[0].get("year") or "").strip()
        job_title = f"{first_title} ({year})" if year else first_title
    else:
        job_title = f"{first_title} 等 {len(items)} 项"
    return {**tmdb, "title": job_title}


def _serialize_scraper_action_row(row: Any) -> Dict[str, Any]:
    item = sqlite_row_to_dict(row)
    if not item:
        return {}
    return {
        "id": int(item.get("id", 0) or 0),
        "job_id": int(item.get("job_id", 0) or 0),
        "action_index": int(item.get("action_index", 0) or 0),
        "provider": str(item.get("provider", "") or ""),
        "entry_id": str(item.get("entry_id", "") or ""),
        "is_dir": bool(item.get("is_dir", 0)),
        "old_parent_id": str(item.get("old_parent_id", "") or ""),
        "old_name": str(item.get("old_name", "") or ""),
        "old_path": str(item.get("old_path", "") or ""),
        "new_parent_id": str(item.get("new_parent_id", "") or ""),
        "new_name": str(item.get("new_name", "") or ""),
        "new_path": str(item.get("new_path", "") or ""),
        "target_parent_path": str(item.get("target_parent_path", "") or ""),
        "file_size": max(0, int(item.get("file_size", 0) or 0)),
        "remote_modified": str(item.get("remote_modified", "") or ""),
        "status": str(item.get("status", "") or ""),
        "status_detail": str(item.get("status_detail", "") or ""),
        "rollback_status": str(item.get("rollback_status", "") or ""),
        "rollback_detail": str(item.get("rollback_detail", "") or ""),
        "updated_at": str(item.get("updated_at", "") or ""),
    }


def _serialize_scraper_job_row(row: Any, actions: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    item = sqlite_row_to_dict(row)
    if not item:
        return {}
    return {
        "id": int(item.get("id", 0) or 0),
        "provider": str(item.get("provider", "") or ""),
        "status": str(item.get("status", "") or ""),
        "status_detail": str(item.get("status_detail", "") or ""),
        "total_actions": int(item.get("total_actions", 0) or 0),
        "succeeded_actions": int(item.get("succeeded_actions", 0) or 0),
        "failed_actions": int(item.get("failed_actions", 0) or 0),
        "rollback_succeeded_actions": int(item.get("rollback_succeeded_actions", 0) or 0),
        "rollback_failed_actions": int(item.get("rollback_failed_actions", 0) or 0),
        "created_at": str(item.get("created_at", "") or ""),
        "updated_at": str(item.get("updated_at", "") or ""),
        "started_at": str(item.get("started_at", "") or ""),
        "finished_at": str(item.get("finished_at", "") or ""),
        "options": safe_json_loads(item.get("options_json", "{}"), {}),
        "tmdb": safe_json_loads(item.get("tmdb_json", "{}"), {}),
        "can_rollback": int(item.get("succeeded_actions", 0) or 0) > 0 and str(item.get("status", "") or "") in {"completed", "partial", "rollback_failed"},
        "actions": actions or [],
    }


def get_scraper_jobs_state(
    limit: int = SCRAPER_JOB_LIMIT_DEFAULT,
    job_id: int = 0,
    page: int = 1,
    status_filter: str = "",
) -> Dict[str, Any]:
    ensure_db()
    page_size = max(1, min(int(limit or SCRAPER_JOB_LIMIT_DEFAULT), 100))
    page_number = max(1, int(page or 1))
    normalized_filter = str(status_filter or "all").strip().lower()
    filter_sql = "1 = 1"
    filter_params: Tuple[Any, ...] = ()
    if normalized_filter == "active":
        filter_sql = "status IN ('pending', 'running', 'rollback_running')"
    elif normalized_filter == "completed":
        filter_sql = "status = 'completed'"
    elif normalized_filter == "failed":
        filter_sql = "status IN ('failed', 'partial', 'rollback_failed')"
    elif normalized_filter == "rollback":
        filter_sql = "status = 'rolled_back'"
    else:
        normalized_filter = "all"
    with db_connection() as conn:
        cursor = conn.cursor()
        if job_id > 0:
            cursor.execute("SELECT * FROM scraper_jobs WHERE id = ?", (int(job_id),))
            rows = cursor.fetchall()
        else:
            cursor.execute(f"SELECT COUNT(1) AS count FROM scraper_jobs WHERE {filter_sql}", filter_params)
            total = int((cursor.fetchone() or {"count": 0})["count"] or 0)
            total_pages = max(1, (total + page_size - 1) // page_size)
            page_number = min(page_number, total_pages)
            cursor.execute(
                f"SELECT * FROM scraper_jobs WHERE {filter_sql} ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
                (*filter_params, page_size, (page_number - 1) * page_size),
            )
            rows = cursor.fetchall()
        if job_id > 0:
            total = len(rows)
        job_ids = [int(row["id"] or 0) for row in rows]
        actions_by_job: Dict[int, List[Dict[str, Any]]] = {jid: [] for jid in job_ids}
        if job_ids:
            placeholders = ",".join("?" for _ in job_ids)
            cursor.execute(
                f"SELECT * FROM scraper_job_actions WHERE job_id IN ({placeholders}) ORDER BY action_index ASC",
                job_ids,
            )
            for action_row in cursor.fetchall():
                action = _serialize_scraper_action_row(action_row)
                jid = int(action.get("job_id", 0) or 0)
                actions_by_job.setdefault(jid, []).append(action)
        jobs: List[Dict[str, Any]] = []
        for row in rows:
            row_id = int(row["id"] or 0)
            jobs.append(_serialize_scraper_job_row(row, actions_by_job.get(row_id, [])))
        cursor.execute("SELECT status, COUNT(1) AS count FROM scraper_jobs GROUP BY status")
        status_counts = {str(row["status"] or ""): int(row["count"] or 0) for row in cursor.fetchall()}
    counts = {
        "total": sum(status_counts.values()),
        "active": sum(status_counts.get(status, 0) for status in ("pending", "running", "rollback_running")),
        "completed": int(status_counts.get("completed", 0) or 0),
        "failed": sum(status_counts.get(status, 0) for status in ("failed", "partial", "rollback_failed")),
        "rollback": int(status_counts.get("rolled_back", 0) or 0),
    }
    return {
        "ok": True,
        "jobs": jobs,
        "active_jobs": [item for item in jobs if str(item.get("status", "") or "") in SCRAPER_JOB_ACTIVE_STATUSES],
        "job_counts": counts,
        "pagination": {
            "status": normalized_filter,
            "page": page_number,
            "page_size": page_size,
            "total": total,
            "total_pages": max(1, (total + page_size - 1) // page_size),
            "has_prev": page_number > 1,
            "has_next": page_number < max(1, (total + page_size - 1) // page_size),
        },
    }


def clear_scraper_jobs(scope: str = "completed") -> Dict[str, int]:
    normalized_scope = normalize_scraper_job_clear_scope(scope)
    if normalized_scope == "failed":
        target_statuses = ["failed", "partial", "rollback_failed"]
    elif normalized_scope == "rollback":
        target_statuses = ["rolled_back"]
    else:
        target_statuses = ["completed"]

    ensure_db()
    with db_connection() as conn:
        cursor = conn.cursor()
        placeholders = ",".join(["?"] * len(target_statuses))
        cursor.execute(
            f"SELECT COUNT(1) FROM scraper_job_actions WHERE job_id IN (SELECT id FROM scraper_jobs WHERE status IN ({placeholders}))",
            tuple(target_statuses),
        )
        action_row = cursor.fetchone()
        deleted_actions = int(action_row[0] if action_row else 0)
        cursor.execute(
            f"DELETE FROM scraper_job_actions WHERE job_id IN (SELECT id FROM scraper_jobs WHERE status IN ({placeholders}))",
            tuple(target_statuses),
        )
        cursor.execute(
            f"DELETE FROM scraper_jobs WHERE status IN ({placeholders})",
            tuple(target_statuses),
        )
        deleted_jobs = int(cursor.rowcount or 0)

        cursor.execute("SELECT COUNT(1) FROM scraper_jobs")
        remaining_jobs_row = cursor.fetchone()
        remaining_jobs = int(remaining_jobs_row[0] if remaining_jobs_row else 0)
        if remaining_jobs == 0:
            cursor.execute("DELETE FROM sqlite_sequence WHERE name = 'scraper_jobs'")
        cursor.execute("SELECT COUNT(1) FROM scraper_job_actions")
        remaining_actions_row = cursor.fetchone()
        remaining_actions = int(remaining_actions_row[0] if remaining_actions_row else 0)
        if remaining_actions == 0:
            cursor.execute("DELETE FROM sqlite_sequence WHERE name = 'scraper_job_actions'")

        conn.commit()
    return {
        "scope": normalized_scope,
        "deleted": deleted_jobs,
        "deleted_actions": deleted_actions,
    }


def _load_scraper_job(job_id: int) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    ensure_db()
    with db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM scraper_jobs WHERE id = ?", (int(job_id),))
        job = sqlite_row_to_dict(cursor.fetchone())
        if not job:
            raise RuntimeError("刮削任务不存在")
        cursor.execute("SELECT * FROM scraper_job_actions WHERE job_id = ? ORDER BY action_index ASC", (int(job_id),))
        actions = [sqlite_row_to_dict(row) for row in cursor.fetchall()]
    plan = safe_json_loads(job.get("plan_json", "{}"), {})
    plan_actions = plan.get("actions", []) if isinstance(plan, dict) else []
    plan_by_index = {
        max(0, int((item or {}).get("action_index", 0) or 0)): item
        for item in plan_actions
        if isinstance(item, dict)
    }
    merged_actions: List[Dict[str, Any]] = []
    for action in actions:
        merged = dict(action)
        plan_action = plan_by_index.get(max(0, int(action.get("action_index", 0) or 0)))
        if isinstance(plan_action, dict):
            for key, value in plan_action.items():
                if key not in merged or not merged.get(key) and value not in (None, ""):
                    merged[key] = value
        merged_actions.append(merged)
    return job, merged_actions


def _scraper_job_base_path(job: Dict[str, Any], plan: Dict[str, Any]) -> str:
    options = safe_json_loads(job.get("options_json", "{}"), {})
    if not isinstance(options, dict):
        options = {}
    return normalize_relative_path(
        str(plan.get("base_path", "") or options.get("base_path", "") or "")
    )


def _normalize_scraper_job_action_paths(action: Dict[str, Any], base_path: str) -> Dict[str, Any]:
    normalized = dict(action or {})
    normalized["old_path"] = _canonical_scraper_mount_path(
        str(normalized.get("old_path", "") or ""),
        base_path,
    )
    normalized["new_path"] = _canonical_scraper_mount_path(
        str(normalized.get("new_path", "") or ""),
        base_path,
    )
    return normalized


def _apply_scraper_path_rewrites(path: str, rewrites: List[Tuple[str, str]]) -> str:
    current = normalize_relative_path(str(path or ""))
    for raw_old_root, raw_new_root in rewrites:
        old_root = normalize_relative_path(str(raw_old_root or ""))
        new_root = normalize_relative_path(str(raw_new_root or ""))
        if not current or not old_root or not new_root:
            continue
        if current == old_root:
            current = new_root
        elif current.startswith(f"{old_root}/"):
            current = join_relative_path(new_root, current[len(old_root) + 1 :])
    return current


def _rebase_scraper_job_action_paths(
    action: Dict[str, Any],
    rewrites: List[Tuple[str, str]],
) -> Dict[str, Any]:
    rebased = dict(action or {})
    rebased["old_path"] = _apply_scraper_path_rewrites(
        str(rebased.get("old_path", "") or ""),
        rewrites,
    )
    rebased["new_path"] = _apply_scraper_path_rewrites(
        str(rebased.get("new_path", "") or ""),
        rewrites,
    )
    return rebased


def _build_scraper_forward_action_paths(
    actions: List[Dict[str, Any]],
) -> Tuple[Dict[str, Dict[str, Any]], List[Tuple[str, str]]]:
    effective_by_id: Dict[str, Dict[str, Any]] = {}
    rewrites: List[Tuple[str, str]] = []
    ordered_actions = sorted(
        (item for item in actions if isinstance(item, dict)),
        key=lambda item: max(0, parse_int(item.get("action_index", 0), 0)),
    )
    for action in ordered_actions:
        effective = _rebase_scraper_job_action_paths(action, rewrites)
        action_id = str(action.get("id", "") or "").strip()
        if action_id:
            effective_by_id[action_id] = effective
        if (
            bool(action.get("is_dir"))
            and str(action.get("status", "") or "").strip() == "completed"
            and effective.get("old_path")
            and effective.get("new_path")
            and effective.get("old_path") != effective.get("new_path")
        ):
            rewrites.append(
                (
                    str(effective.get("old_path", "") or ""),
                    str(effective.get("new_path", "") or ""),
                )
            )
    return effective_by_id, rewrites


def _remove_scraper_path_rewrite(
    rewrites: List[Tuple[str, str]],
    target: Tuple[str, str],
) -> List[Tuple[str, str]]:
    removed = False
    remaining: List[Tuple[str, str]] = []
    for rewrite in rewrites:
        if not removed and rewrite == target:
            removed = True
            continue
        remaining.append(rewrite)
    return remaining


def _scraper_job_action_monitor_operation(action: Dict[str, Any], *, reverse: bool = False) -> str:
    old_parent_id = str(
        action.get("new_parent_id" if reverse else "old_parent_id", "") or ""
    ).strip()
    new_parent_id = str(
        action.get("old_parent_id" if reverse else "new_parent_id", "") or ""
    ).strip()
    return "rename" if old_parent_id and old_parent_id == new_parent_id else "move"


def _update_scraper_job(job_id: int, _conn: Optional[Any] = None, **fields: Any) -> None:
    if not fields:
        return
    ensure_db()
    allowed = {
        "status",
        "status_detail",
        "succeeded_actions",
        "failed_actions",
        "rollback_succeeded_actions",
        "rollback_failed_actions",
        "started_at",
        "finished_at",
    }
    payload = {key: value for key, value in fields.items() if key in allowed}
    if not payload:
        return
    payload["updated_at"] = now_text()
    sets = ", ".join(f"{key} = ?" for key in payload.keys())
    values = list(payload.values()) + [int(job_id)]
    if _conn is not None:
        _conn.execute(f"UPDATE scraper_jobs SET {sets} WHERE id = ?", values)
    else:
        with db_connection() as conn:
            conn.execute(f"UPDATE scraper_jobs SET {sets} WHERE id = ?", values)
            conn.commit()


def _update_scraper_action(action_id: int, _conn: Optional[Any] = None, **fields: Any) -> None:
    if not fields:
        return
    allowed = {"new_parent_id", "status", "status_detail", "rollback_status", "rollback_detail", "response_json"}
    payload = {key: value for key, value in fields.items() if key in allowed}
    if not payload:
        return
    payload["updated_at"] = now_text()
    sets = ", ".join(f"{key} = ?" for key in payload.keys())
    values = list(payload.values()) + [int(action_id)]
    if _conn is not None:
        _conn.execute(f"UPDATE scraper_job_actions SET {sets} WHERE id = ?", values)
    else:
        with db_connection() as conn:
            conn.execute(f"UPDATE scraper_job_actions SET {sets} WHERE id = ?", values)
            conn.commit()


def _build_temp_name(action_id: int, entry_id: str, original_name: str) -> str:
    _, ext = os.path.splitext(str(original_name or ""))
    token = re.sub(r"[^A-Za-z0-9]+", "", str(entry_id or ""))[:12] or str(action_id)
    return f".mediahub-tmp-{int(action_id)}-{token}{ext}"


def _execute_move_rename(
    provider: str,
    cookie: str,
    action: Dict[str, Any],
    target_parent_id: str,
    *,
    reverse: bool = False,
) -> Dict[str, Any]:
    entry_id = str(action.get("entry_id", "") or "").strip()
    if not entry_id:
        raise RuntimeError("文件 ID 不能为空")
    if reverse:
        source_parent = str(action.get("new_parent_id", "") or "").strip() or "0"
        source_name = str(action.get("new_name", "") or "")
        target_parent = str(action.get("old_parent_id", "") or "0").strip() or "0"
        target_name = str(action.get("old_name", "") or "")
    else:
        source_parent = str(action.get("old_parent_id", "") or "0").strip() or "0"
        source_name = str(action.get("old_name", "") or "")
        target_parent = target_parent_id
        target_name = str(action.get("new_name", "") or "")
    if not target_name:
        raise RuntimeError("目标文件名为空")
    need_move = source_parent != target_parent
    need_rename = source_name != target_name
    responses: List[Dict[str, Any]] = []
    if not need_move and not need_rename:
        return {"skipped": True, "detail": "文件名和目录未变化"}
    if _target_name_exists(provider, cookie, target_parent, target_name, same_entry_id=entry_id):
        raise RuntimeError("目标目录中已有同名文件")
    if need_move and need_rename:
        temp_name = _build_temp_name(int(action.get("id", 0) or 0), entry_id, source_name)
        responses.append(_rename_provider_entry(provider, cookie, entry_id, temp_name, source_parent))
        responses.append(_move_provider_entries(provider, cookie, [entry_id], target_parent, source_parent))
        responses.append(_rename_provider_entry(provider, cookie, entry_id, target_name, target_parent))
    elif need_rename:
        responses.append(_rename_provider_entry(provider, cookie, entry_id, target_name, source_parent))
    elif need_move:
        responses.append(_move_provider_entries(provider, cookie, [entry_id], target_parent, source_parent))
    _invalidate_provider_parent(provider, source_parent)
    _invalidate_provider_parent(provider, target_parent)
    return {"skipped": False, "responses": responses, "target_parent_id": target_parent}


def _prepare_scraper_job_action_monitor_sync(
    provider: str,
    job_id: int,
    action: Dict[str, Any],
    *,
    reverse: bool = False,
    base_path: str = "",
) -> Dict[str, Any]:
    action = _normalize_scraper_job_action_paths(action, base_path)
    is_delete = bool(action.get("delete"))
    if is_delete:
        old_path = normalize_relative_path(str(action.get("old_path", "") or ""))
        new_path = ""
        old_parent_id = str(action.get("old_parent_id", "") or "").strip()
        new_parent_id = old_parent_id
    else:
        old_path = normalize_relative_path(str(action.get("new_path" if reverse else "old_path", "") or ""))
        new_path = normalize_relative_path(str(action.get("old_path" if reverse else "new_path", "") or ""))
        old_parent_id = str(action.get("new_parent_id" if reverse else "old_parent_id", "") or "").strip()
        new_parent_id = str(action.get("old_parent_id" if reverse else "new_parent_id", "") or "").strip()
    is_dir = bool(action.get("is_dir"))
    entry_id = str(action.get("entry_id", "") or "").strip()
    direction = "rollback" if reverse else "forward"
    event_entries = [] if not old_path or (not is_delete and (not new_path or old_path == new_path)) else [
        {
            "id": entry_id,
            "name": str(action.get("new_name" if reverse else "old_name", "") or ""),
            "old_path": old_path,
            "new_path": new_path,
            "old_parent_id": old_parent_id,
            "new_parent_id": new_parent_id,
            "old_cid": entry_id if is_dir else "",
            "new_cid": entry_id if is_dir else "",
            "is_dir": is_dir,
            "size": max(0, parse_int(action.get("file_size", 0), 0)),
            "modified_at": str(action.get("remote_modified", "") or ""),
        }
    ]
    return _prepare_scraper_monitor_sync(
        provider,
        "delete" if is_delete else _scraper_job_action_monitor_operation(action, reverse=reverse),
        event_entries,
        source_action=f"scraper-job:{int(job_id)}:{direction}",
        dedupe_key=(
            f"scraper-job:{int(job_id)}:action:{int(action.get('id', 0) or 0)}:{direction}"
        ),
    )


def _chunk_scraper_items(items: List[Any], size: int):
    normalized_size = max(1, int(size or 1))
    for index in range(0, len(items), normalized_size):
        yield items[index : index + normalized_size]


def _restore_scraper_move_rename_actions(
    provider: str,
    cookie: str,
    actions: List[Dict[str, Any]],
) -> None:
    """批量“移动+改名”失败后尽力恢复：先移回源目录，再改回旧名（可能停在临时名）。"""
    move_back: Dict[str, List[str]] = {}
    rename_back: Dict[str, Dict[str, str]] = {}
    for action in actions or []:
        entry_id = str(action.get("entry_id", "") or "").strip()
        old_parent_id = str(action.get("old_parent_id", "") or "0").strip() or "0"
        old_name = str(action.get("old_name", "") or "")
        if not entry_id or not old_name:
            continue
        move_back.setdefault(old_parent_id, []).append(entry_id)
        rename_back.setdefault(old_parent_id, {})[entry_id] = old_name
    for parent_id, ids in move_back.items():
        try:
            # 恢复路径只管"尽力挪回去"，不等待落地确认（否则救援会被拖慢甚至超时）。
            _move_provider_entries(provider, cookie, ids, parent_id, verify_landing=False)
        except Exception:
            pass
    for parent_id, renames in rename_back.items():
        try:
            _rename_provider_entries(provider, cookie, renames, parent_id=parent_id, verify_landing=False)
        except Exception:
            pass


def _execute_scraper_job_batch_forward(
    provider: str,
    cookie: str,
    job_id: int,
    actions: List[Dict[str, Any]],
    *,
    base_path: str,
    conn: Any,
) -> Tuple[int, int]:
    """批量执行刮削改名/移动（forward）：

    - 原地改名（文件夹/文件只改名不移动）按父目录分组合并成 batch_rename，
      每 100 条一次请求，避免一个动作一次请求触发风控；
    - 移动动作先按完整挂载路径解析目标目录（去重），再按目标目录合并 files/move；
    - 移动+改名保持“临时改名→移动→改最终名”三步安全模式，但每步按阶段批量提交；
    - 每个动作仍独立记录状态、监控事件与回滚所需字段。

    返回 (succeeded, failed)。
    """
    succeeded = 0
    failed = 0
    path_rewrites: List[Tuple[str, str]] = []

    def _progress(detail: str = "正在执行刮削改名") -> None:
        _update_scraper_job(
            job_id,
            _conn=conn,
            status_detail=f"{detail}：成功 {succeeded}，失败 {failed}",
            succeeded_actions=succeeded,
            failed_actions=failed,
        )

    def _mark_completed(action: Dict[str, Any], detail: str, response_json: Any = None) -> None:
        nonlocal succeeded
        _update_scraper_action(
            int(action.get("id", 0) or 0),
            _conn=conn,
            status="completed",
            status_detail=detail,
            response_json=safe_json_dumps(response_json) if response_json else "",
        )
        succeeded += 1
        _progress()

    def _mark_failed(action: Dict[str, Any], error: Exception) -> None:
        nonlocal failed
        failed += 1
        _update_scraper_action(
            int(action.get("id", 0) or 0),
            _conn=conn,
            status="failed",
            status_detail=str(error),
        )
        _progress()

    rename_conflict_cache: Dict[Tuple[str, bool], Dict[str, Any]] = {}

    def _run_rename_batch(chunk: List[Dict[str, Any]], parent_id: str) -> None:
        processable = [
            action
            for action in chunk
            if str(action.get("old_name", "") or "") != str(action.get("new_name", "") or "")
        ]
        ready: List[Dict[str, Any]] = []
        for action in processable:
            entry_id = str(action.get("entry_id", "") or "").strip()
            new_name = str(action.get("new_name", "") or "").strip()
            if new_name and _target_name_exists(
                provider,
                cookie,
                parent_id,
                new_name,
                same_entry_id=entry_id,
                entries_cache=rename_conflict_cache,
            ):
                _mark_failed(action, RuntimeError("当前目录中已有同名文件"))
                continue
            ready.append(action)
        if not ready:
            conn.commit()
            return
        for action in ready:
            _update_scraper_action(
                int(action.get("id", 0) or 0),
                _conn=conn,
                status="running",
                status_detail="正在批量重命名",
            )
        conn.commit()
        prepared_syncs: List[Dict[str, Any]] = []
        event_actions: List[Dict[str, Any]] = []
        renames: Dict[str, str] = {}
        try:
            for action in ready:
                event_action = _rebase_scraper_job_action_paths(action, path_rewrites)
                event_actions.append(event_action)
                prepared_syncs.append(
                    _prepare_scraper_job_action_monitor_sync(
                        provider,
                        job_id,
                        event_action,
                        base_path=base_path,
                    )
                )
                renames[str(action.get("entry_id", "") or "").strip()] = str(action.get("new_name", "") or "")
            result = _rename_provider_entries(provider, cookie, renames, parent_id=parent_id)
            _invalidate_provider_parent(provider, parent_id)
            _finish_scraper_syncs_with_landing(prepared_syncs, result.get("landing"))
            for action, event_action in zip(ready, event_actions):
                if bool(action.get("is_dir")):
                    path_rewrites.append(
                        (
                            str(event_action.get("old_path", "") or ""),
                            str(event_action.get("new_path", "") or ""),
                        )
                    )
                _mark_completed(action, "已重命名", {"renamed": True, "response": result.get("response", {})})
        except Exception as exc:
            for prepared_sync in prepared_syncs:
                _finish_scraper_monitor_sync(prepared_sync, succeeded=False, error=str(exc))
            for action in ready:
                _mark_failed(action, exc)
        conn.commit()

    # ---- 第一遍：删除与“无变化”动作保持逐条处理；其余进入批量波次。 ----
    pending: List[Dict[str, Any]] = []
    for action in actions:
        action_id = int(action.get("id", 0) or 0)
        if bool(action.get("delete")):
            _update_scraper_action(action_id, _conn=conn, status="running", status_detail="正在处理")
            conn.commit()
            prepared_sync: Optional[Dict[str, Any]] = None
            try:
                entry_id = str(action.get("entry_id", "") or "").strip()
                old_parent_id = str(action.get("old_parent_id", "") or "0").strip() or "0"
                event_action = _rebase_scraper_job_action_paths(action, path_rewrites)
                prepared_sync = _prepare_scraper_job_action_monitor_sync(
                    provider,
                    job_id,
                    event_action,
                    base_path=base_path,
                )
                result = _delete_provider_entries(provider, cookie, [entry_id], old_parent_id)
                _invalidate_provider_parent(provider, old_parent_id)
                result["monitor_sync"] = _finish_scraper_monitor_sync(prepared_sync, succeeded=True)
                _update_scraper_action(
                    action_id,
                    _conn=conn,
                    status="completed",
                    status_detail="广告文件已删除",
                    response_json=safe_json_dumps(result),
                )
                succeeded += 1
                _progress("正在执行刮削整理")
            except Exception as exc:
                if prepared_sync:
                    _finish_scraper_monitor_sync(prepared_sync, succeeded=False, error=str(exc))
                failed += 1
                _update_scraper_action(action_id, _conn=conn, status="failed", status_detail=str(exc))
                _progress("正在执行刮削整理")
            conn.commit()
            continue
        old_path_norm = normalize_relative_path(str(action.get("old_path", "") or ""))
        new_path_norm = normalize_relative_path(str(action.get("new_path", "") or ""))
        if old_path_norm and new_path_norm and old_path_norm == new_path_norm:
            # 文件名与路径均未变化：直接跳过，不做任何远程调用，避免限速等待。
            _update_scraper_action(action_id, _conn=conn, status="skipped", status_detail="文件名与路径未变化")
            succeeded += 1
            _progress()
            conn.commit()
            continue
        pending.append(action)

    # ---- 波次一：原地改名，按父目录分组批量提交。 ----
    rename_only = [
        action
        for action in pending
        if str(action.get("new_parent_id", "") or "").strip()
        and str(action.get("new_parent_id", "") or "").strip()
        == str(action.get("old_parent_id", "") or "").strip()
    ]
    rename_groups: Dict[str, List[Dict[str, Any]]] = {}
    for action in rename_only:
        parent_id = str(action.get("old_parent_id", "") or "0").strip() or "0"
        rename_groups.setdefault(parent_id, []).append(action)
    for parent_id, group in rename_groups.items():
        for chunk in _chunk_scraper_items(group, SCRAPER_BATCH_RENAME_CHUNK_SIZE):
            _run_rename_batch(chunk, parent_id)

    # ---- 波次二：移动 / 移动+改名。 ----
    move_pending = [action for action in pending if action not in rename_only]
    if move_pending:
        # 1) 目标目录解析（完整挂载路径，从挂载根解析；按路径去重避免重复建目录/请求）。
        ensure_cache: Dict[str, str] = {}
        for action in move_pending:
            action_id = int(action.get("id", 0) or 0)
            target_parent_path = str(action.get("target_parent_path", "") or "")
            target_parent_id = str(action.get("new_parent_id", "") or "").strip()
            if not target_parent_id:
                if target_parent_path not in ensure_cache:
                    ensure_cache[target_parent_path] = _ensure_folder_from_base(provider, cookie, "0", target_parent_path)
                target_parent_id = ensure_cache[target_parent_path]
                action["new_parent_id"] = target_parent_id
                _update_scraper_action(action_id, _conn=conn, new_parent_id=target_parent_id)
        conn.commit()

        # 2) 目标解析后父目录不变的动作退化为原地改名。
        late_rename = [
            action
            for action in move_pending
            if str(action.get("new_parent_id", "") or "").strip()
            == str(action.get("old_parent_id", "") or "").strip()
        ]
        actual_moves = [action for action in move_pending if action not in late_rename]
        if late_rename:
            late_groups: Dict[str, List[Dict[str, Any]]] = {}
            for action in late_rename:
                parent_id = str(action.get("old_parent_id", "") or "0").strip() or "0"
                late_groups.setdefault(parent_id, []).append(action)
            for parent_id, group in late_groups.items():
                for chunk in _chunk_scraper_items(group, SCRAPER_BATCH_RENAME_CHUNK_SIZE):
                    for action in chunk:
                        if str(action.get("old_name", "") or "") == str(action.get("new_name", "") or ""):
                            _update_scraper_action(
                                int(action.get("id", 0) or 0),
                                _conn=conn,
                                status="skipped",
                                status_detail="文件名与路径未变化",
                            )
                            succeeded += 1
                            _progress()
                    conn.commit()
                    processable = [
                        action
                        for action in chunk
                        if str(action.get("old_name", "") or "") != str(action.get("new_name", "") or "")
                    ]
                    if processable:
                        _run_rename_batch(processable, parent_id)

        # 3) 冲突预检（按目标目录一次列表去重）与移动执行。
        if actual_moves:
            move_ready: List[Dict[str, Any]] = []
            conflict_cache: Dict[Tuple[str, bool], Dict[str, Any]] = {}
            by_target: Dict[str, List[Dict[str, Any]]] = {}
            for action in actual_moves:
                target_parent_id = str(action.get("new_parent_id", "") or "0").strip() or "0"
                by_target.setdefault(target_parent_id, []).append(action)
            for target_parent_id, group in by_target.items():
                for action in group:
                    new_name = str(action.get("new_name", "") or "").strip()
                    entry_id = str(action.get("entry_id", "") or "").strip()
                    if new_name and _target_name_exists(
                        provider,
                        cookie,
                        target_parent_id,
                        new_name,
                        same_entry_id=entry_id,
                        entries_cache=conflict_cache,
                    ):
                        _mark_failed(action, RuntimeError("目标目录中已有同名文件"))
                        continue
                    move_ready.append(action)
            conn.commit()

            move_only = [
                action
                for action in move_ready
                if str(action.get("old_name", "") or "") == str(action.get("new_name", "") or "")
            ]
            move_rename = [action for action in move_ready if action not in move_only]

            if move_only:
                move_only_groups: Dict[str, List[Dict[str, Any]]] = {}
                for action in move_only:
                    target_parent_id = str(action.get("new_parent_id", "") or "0").strip() or "0"
                    move_only_groups.setdefault(target_parent_id, []).append(action)
                for target_parent_id, group in move_only_groups.items():
                    for chunk in _chunk_scraper_items(group, SCRAPER_BATCH_MOVE_CHUNK_SIZE):
                        for action in chunk:
                            _update_scraper_action(
                                int(action.get("id", 0) or 0),
                                _conn=conn,
                                status="running",
                                status_detail="正在批量移动",
                            )
                        conn.commit()
                        prepared_syncs: List[Dict[str, Any]] = []
                        event_actions: List[Dict[str, Any]] = []
                        try:
                            for action in chunk:
                                event_action = _rebase_scraper_job_action_paths(action, path_rewrites)
                                event_actions.append(event_action)
                                prepared_syncs.append(
                                    _prepare_scraper_job_action_monitor_sync(
                                        provider,
                                        job_id,
                                        event_action,
                                        base_path=base_path,
                                    )
                                )
                            ids = [str(action.get("entry_id", "") or "").strip() for action in chunk]
                            result = _move_provider_entries(provider, cookie, ids, target_parent_id)
                            for action in chunk:
                                _invalidate_provider_parent(provider, str(action.get("old_parent_id", "") or "").strip())
                            _invalidate_provider_parent(provider, target_parent_id)
                            _finish_scraper_syncs_with_landing(prepared_syncs, result.get("landing"))
                            for action in chunk:
                                _mark_completed(action, "已移动", {"moved": True, "response": result.get("response", {})})
                        except Exception as exc:
                            for prepared_sync in prepared_syncs:
                                _finish_scraper_monitor_sync(prepared_sync, succeeded=False, error=str(exc))
                            for action in chunk:
                                _mark_failed(action, exc)
                        conn.commit()

            if move_rename:
                for action in move_rename:
                    _update_scraper_action(
                        int(action.get("id", 0) or 0),
                        _conn=conn,
                        status="running",
                        status_detail="正在批量整理",
                    )
                conn.commit()
                prepared_syncs = []
                event_actions = []
                temp_by_action: Dict[int, str] = {}
                final_landings: List[Dict[str, Any]] = []
                try:
                    for action in move_rename:
                        event_action = _rebase_scraper_job_action_paths(action, path_rewrites)
                        event_actions.append(event_action)
                        prepared_syncs.append(
                            _prepare_scraper_job_action_monitor_sync(
                                provider,
                                job_id,
                                event_action,
                                base_path=base_path,
                            )
                        )

                    # 阶段 1：全部改成唯一临时名（按源父目录分组批量）。
                    temp_renames: Dict[str, Dict[str, str]] = {}
                    for action in move_rename:
                        action_id = int(action.get("id", 0) or 0)
                        source_parent = str(action.get("old_parent_id", "") or "0").strip() or "0"
                        temp_name = _build_temp_name(
                            action_id,
                            str(action.get("entry_id", "") or ""),
                            str(action.get("old_name", "") or ""),
                        )
                        temp_by_action[action_id] = temp_name
                        temp_renames.setdefault(source_parent, {})[
                            str(action.get("entry_id", "") or "").strip()
                        ] = temp_name
                    for source_parent, renames_map in temp_renames.items():
                        _rename_provider_entries(provider, cookie, renames_map, parent_id=source_parent)
                        _invalidate_provider_parent(provider, source_parent)

                    # 阶段 2：按目标目录分组批量移动临时名条目。
                    move_groups: Dict[str, List[Dict[str, Any]]] = {}
                    for action in move_rename:
                        target_parent_id = str(action.get("new_parent_id", "") or "0").strip() or "0"
                        move_groups.setdefault(target_parent_id, []).append(action)
                    for target_parent_id, group in move_groups.items():
                        ids = [str(action.get("entry_id", "") or "").strip() for action in group]
                        _move_provider_entries(provider, cookie, ids, target_parent_id)
                        for action in group:
                            _invalidate_provider_parent(provider, str(action.get("old_parent_id", "") or "").strip())
                        _invalidate_provider_parent(provider, target_parent_id)

                    # 阶段 3：按目标目录分组批量改回最终名。
                    final_renames: Dict[str, Dict[str, str]] = {}
                    for action in move_rename:
                        target_parent_id = str(action.get("new_parent_id", "") or "0").strip() or "0"
                        final_renames.setdefault(target_parent_id, {})[
                            str(action.get("entry_id", "") or "").strip()
                        ] = str(action.get("new_name", "") or "")
                    for target_parent_id, renames_map in final_renames.items():
                        final_result = _rename_provider_entries(
                            provider,
                            cookie,
                            renames_map,
                            parent_id=target_parent_id,
                        )
                        final_landings.append(final_result)
                        _invalidate_provider_parent(provider, target_parent_id)

                    # 三步都发完之后才按"最终名字 + 最终目录"的回验结果收尾监控事件。
                    _finish_scraper_syncs_with_landing(
                        prepared_syncs,
                        _merge_scraper_landing_results(final_landings),
                    )
                    for action in move_rename:
                        _mark_completed(action, "已整理", {"renamed": True, "moved": True})
                except Exception as exc:
                    # 批量失败时尽力恢复，避免条目停在临时名。
                    try:
                        _restore_scraper_move_rename_actions(provider, cookie, move_rename)
                    except Exception:
                        pass
                    for prepared_sync in prepared_syncs:
                        _finish_scraper_monitor_sync(prepared_sync, succeeded=False, error=str(exc))
                    for action in move_rename:
                        _mark_failed(action, exc)
                conn.commit()
    return succeeded, failed


def run_scraper_job(job_id: int) -> None:
    try:
        job, actions = _load_scraper_job(job_id)
        provider = normalize_scraper_provider(job.get("provider", "115")) or "115"
        _require_scraper_operation(provider, "scrape", "执行")
        cookie = _require_provider_cookie(provider)
        plan = safe_json_loads(job.get("plan_json", "{}"), {})
        base_cid = str(plan.get("base_cid", "0") or "0").strip() or "0"
        base_path = _scraper_job_base_path(job, plan)
        actions = [_normalize_scraper_job_action_paths(action, base_path) for action in actions]
    except Exception as exc:
        _update_scraper_job(job_id, status="failed", status_detail=str(exc), failed_actions=1, finished_at=now_text())
        return
    ensure_db()
    with db_connection() as conn:
        _update_scraper_job(job_id, _conn=conn, status="running", status_detail="正在执行刮削改名", started_at=now_text(), finished_at="")
        conn.commit()
        succeeded, failed = _execute_scraper_job_batch_forward(
            provider,
            cookie,
            job_id,
            actions,
            base_path=base_path,
            conn=conn,
        )
        if failed > 0 and succeeded > 0:
            status = "partial"
            detail = f"部分完成：成功 {succeeded}，失败 {failed}"
        elif failed > 0:
            status = "failed"
            detail = f"执行失败：失败 {failed}"
        else:
            status = "completed"
            detail = f"执行完成：{succeeded} 项"
        _update_scraper_job(
            job_id,
            _conn=conn,
            status=status,
            status_detail=detail,
            succeeded_actions=succeeded,
            failed_actions=failed,
            finished_at=now_text(),
        )
        conn.commit()


_scraper_job_executor = ThreadPoolExecutor(
    max_workers=1,
    thread_name_prefix="scraper-jobs",
)


def _run_scraper_job_guarded(job_id: int) -> None:
    """独立线程里执行刮削任务；意外异常时把任务标记失败，避免卡在“执行中”。"""
    try:
        run_scraper_job(job_id)
    except Exception as exc:
        try:
            _update_scraper_job(
                job_id,
                status="failed",
                status_detail=f"执行异常：{str(exc)[:200]}",
                failed_actions=1,
                finished_at=now_text(),
            )
        except Exception:
            logging.exception("Failed to mark scraper job %s as failed", job_id)


def _run_scraper_rollback_guarded(job_id: int) -> None:
    try:
        rollback_scraper_job(job_id)
    except Exception as exc:
        try:
            _update_scraper_job(
                job_id,
                status="rollback_failed",
                status_detail=f"回退异常：{str(exc)[:200]}",
                rollback_failed_actions=1,
                finished_at=now_text(),
            )
        except Exception:
            logging.exception("Failed to mark scraper job %s rollback failed", job_id)


def submit_scraper_job(job_id: int) -> Future:
    """刮削任务走独立单线程执行器，避免占用/被占用共享后台事件循环导致排队“等待”。"""
    return _scraper_job_executor.submit(_run_scraper_job_guarded, job_id)


def submit_scraper_rollback(job_id: int) -> Future:
    return _scraper_job_executor.submit(_run_scraper_rollback_guarded, job_id)


def requeue_scraper_jobs_on_startup() -> Dict[str, int]:
    """服务重启后恢复刮削任务：pending 重新入队执行；running 标记为中断失败。"""
    ensure_db()
    pending_ids: List[int] = []
    interrupted_ids: List[int] = []
    with db_connection() as conn:
        cursor = conn.execute(
            "SELECT id, status FROM scraper_jobs WHERE status IN ('pending', 'running') ORDER BY id ASC"
        )
        for row in cursor.fetchall():
            job_id = int(row["id"] or 0)
            if str(row["status"] or "") == "pending":
                pending_ids.append(job_id)
            else:
                interrupted_ids.append(job_id)
        for job_id in interrupted_ids:
            _update_scraper_job(
                job_id,
                _conn=conn,
                status="failed",
                status_detail="服务重启，任务中断，请重新执行",
                failed_actions=1,
                finished_at=now_text(),
            )
        conn.commit()
    for job_id in pending_ids:
        submit_scraper_job(job_id)
    return {"pending_requeued": len(pending_ids), "running_interrupted": len(interrupted_ids)}


def rollback_scraper_job(job_id: int) -> None:
    try:
        job, actions = _load_scraper_job(job_id)
        provider = normalize_scraper_provider(job.get("provider", "115")) or "115"
        _require_scraper_operation(provider, "rollback", "回退")
        cookie = _require_provider_cookie(provider)
        plan = safe_json_loads(job.get("plan_json", "{}"), {})
        base_path = _scraper_job_base_path(job, plan)
        actions = [_normalize_scraper_job_action_paths(action, base_path) for action in actions]
    except Exception as exc:
        _update_scraper_job(job_id, status="rollback_failed", status_detail=str(exc), rollback_failed_actions=1, finished_at=now_text())
        return
    successful_actions = [item for item in actions if str(item.get("status", "") or "") in {"completed", "skipped"}]
    forward_action_paths, active_path_rewrites = _build_scraper_forward_action_paths(successful_actions)
    ensure_db()
    with db_connection() as conn:
        _update_scraper_job(job_id, _conn=conn, status="rollback_running", status_detail="正在回退刮削任务", finished_at="")
        conn.commit()


# ---------------------------------------------------------------------------
        succeeded = 0
        failed = 0
        for action in reversed(successful_actions):
            action_id = int(action.get("id", 0) or 0)
            prepared_sync: Optional[Dict[str, Any]] = None
            try:
                if str(action.get("status", "") or "") == "skipped" or bool(action.get("delete")):
                    rollback_status = "skipped"
                    rollback_detail = "广告删除不回退（可在网盘回收站手动恢复）" if bool(action.get("delete")) else "原动作未产生变化"
                    _update_scraper_action(
                        action_id,
                        _conn=conn,
                        rollback_status=rollback_status,
                        rollback_detail=rollback_detail,
                    )
                    succeeded += 1
                    _update_scraper_job(
                        job_id,
                        _conn=conn,
                        status_detail=f"正在回退刮削任务：成功 {succeeded}，失败 {failed}",
                        rollback_succeeded_actions=succeeded,
                        rollback_failed_actions=failed,
                    )
                    conn.commit()
                    continue
                forward_action = forward_action_paths.get(str(action_id), action)
                own_rewrite = (
                    str(forward_action.get("old_path", "") or ""),
                    str(forward_action.get("new_path", "") or ""),
                )
                target_rewrites = active_path_rewrites
                if bool(action.get("is_dir")):
                    target_rewrites = _remove_scraper_path_rewrite(active_path_rewrites, own_rewrite)
                rollback_event_action = dict(action)
                rollback_event_action["old_path"] = _apply_scraper_path_rewrites(
                    str(forward_action.get("old_path", "") or ""),
                    target_rewrites,
                )
                rollback_event_action["new_path"] = _apply_scraper_path_rewrites(
                    str(forward_action.get("new_path", "") or ""),
                    active_path_rewrites,
                )
                prepared_sync = _prepare_scraper_job_action_monitor_sync(
                    provider,
                    job_id,
                    rollback_event_action,
                    reverse=True,
                    base_path=base_path,
                )
                result = _execute_move_rename(
                    provider,
                    cookie,
                    action,
                    str(action.get("old_parent_id", "") or "0"),
                    reverse=True,
                )
                if bool(action.get("is_dir")) and not result.get("skipped"):
                    active_path_rewrites = _remove_scraper_path_rewrite(
                        active_path_rewrites,
                        own_rewrite,
                    )
                result["monitor_sync"] = _finish_scraper_monitor_sync(prepared_sync, succeeded=True)
                _update_scraper_action(action_id, _conn=conn, rollback_status="completed", rollback_detail="已回退", response_json=safe_json_dumps(result))
                succeeded += 1
                _update_scraper_job(
                    job_id,
                    _conn=conn,
                    status_detail=f"正在回退刮削任务：成功 {succeeded}，失败 {failed}",
                    rollback_succeeded_actions=succeeded,
                    rollback_failed_actions=failed,
                )
            except Exception as exc:
                if prepared_sync:
                    _finish_scraper_monitor_sync(prepared_sync, succeeded=False, error=str(exc))
                failed += 1
                _update_scraper_action(action_id, _conn=conn, rollback_status="failed", rollback_detail=str(exc))
                _update_scraper_job(
                    job_id,
                    _conn=conn,
                    status_detail=f"正在回退刮削任务：成功 {succeeded}，失败 {failed}",
                    rollback_succeeded_actions=succeeded,
                    rollback_failed_actions=failed,
                )
            conn.commit()
        status = "rolled_back" if failed <= 0 else "rollback_failed"
        detail = f"回退完成：成功 {succeeded}" if failed <= 0 else f"回退部分失败：成功 {succeeded}，失败 {failed}"
        _update_scraper_job(
            job_id,
            _conn=conn,
            status=status,
            status_detail=detail,
            rollback_succeeded_actions=succeeded,
            rollback_failed_actions=failed,
            finished_at=now_text(),
        )
        conn.commit()
# 批量整理：扫描分组、自动识别、批量计划
# ---------------------------------------------------------------------------

SCRAPER_BATCH_MAX_ITEMS = 200
SCRAPER_LIBRARY_SPLIT_MAX_DEPTH = 4
SCRAPER_BATCH_FILE_NAME_MODES = ("keep", "clean", "standard")
SCRAPER_BATCH_PREFERENCE_KEYS = frozenset(
    {
        "split_mode",
        "title_language",
        "season",
        "episode_mode",
        "include_tmdb_id",
        "use_season_subfolder",
        "rename_selected_folders",
        "delete_ad_files",
        "preserve_file_info",
        "preserve_tags",
        "file_name_mode",
    }
)
SCRAPER_BATCH_PRESERVE_TAG_KEYS = frozenset(
    {
        "resolution",
        "source",
        "group",
        "dynamic_range",
        "video",
        "audio",
        "language",
        "subtitle",
    }
)


def _normalize_scraper_file_name_mode(value: Any) -> str:
    """批量整理文件命名方式：standard（标准重命名）/ clean（仅清理广告）/ keep（保持原名）。"""
    mode = str(value or "").strip().lower()
    return mode if mode in SCRAPER_BATCH_FILE_NAME_MODES else "standard"


def _normalize_scraper_batch_preferences(raw: Any) -> Dict[str, Any]:
    """白名单归一化批量整理偏好，过滤未知字段并修正类型。"""
    data = raw if isinstance(raw, dict) else {}
    data = {key: data[key] for key in SCRAPER_BATCH_PREFERENCE_KEYS if key in data}
    title_language = str(data.get("title_language") or "auto").strip().lower()
    if title_language not in ("auto", "zh", "en"):
        title_language = "auto"
    episode_mode = str(data.get("episode_mode") or "auto").strip().lower()
    if episode_mode not in ("auto", "seasonal", "absolute"):
        episode_mode = "auto"
    split_mode = str(data.get("split_mode") or "auto").strip().lower()
    if split_mode not in ("auto", "single", "split"):
        split_mode = "auto"
    season = max(1, min(99, parse_int(data.get("season"), 1)))
    raw_tags = data.get("preserve_tags") if isinstance(data.get("preserve_tags"), dict) else {}
    preserve_tags = {
        key: bool(raw_tags.get(key, True))
        for key in SCRAPER_BATCH_PRESERVE_TAG_KEYS
    }
    return {
        "split_mode": split_mode,
        "title_language": title_language,
        "season": season,
        "episode_mode": episode_mode,
        "include_tmdb_id": bool(data.get("include_tmdb_id", False)),
        "use_season_subfolder": bool(data.get("use_season_subfolder", True)),
        "rename_selected_folders": bool(data.get("rename_selected_folders", True)),
        "delete_ad_files": bool(data.get("delete_ad_files", False)),
        "preserve_file_info": bool(data.get("preserve_file_info", False)),
        "preserve_tags": preserve_tags,
        "file_name_mode": _normalize_scraper_file_name_mode(data.get("file_name_mode")),
    }


def get_scraper_batch_preferences(provider: str) -> Dict[str, Any]:
    """读取某网盘上次保存的批量整理选项；无记录时返回默认值。"""
    normalized = normalize_scraper_provider(provider)
    if not normalized:
        raise RuntimeError("不支持的网盘")
    ensure_db()
    updated_at = ""
    options: Dict[str, Any] = {}
    with db_connection() as conn:
        row = conn.execute(
            "SELECT options_json, updated_at FROM scraper_batch_preferences WHERE provider = ?",
            (normalized,),
        ).fetchone()
        if row:
            options = safe_json_loads(str(row[0] or "{}"), {})
            updated_at = str(row[1] or "")
    return {
        "ok": True,
        "provider": normalized,
        "options": _normalize_scraper_batch_preferences(options),
        "updated_at": updated_at,
    }


def save_scraper_batch_preferences(provider: str, options: Any) -> Dict[str, Any]:
    """保存某网盘的批量整理选项；空 options 表示清除记忆并恢复默认。"""
    normalized = normalize_scraper_provider(provider)
    if not normalized:
        raise RuntimeError("不支持的网盘")
    raw = options if isinstance(options, dict) else {}
    ensure_db()
    if not raw:
        with db_connection() as conn:
            conn.execute(
                "DELETE FROM scraper_batch_preferences WHERE provider = ?",
                (normalized,),
            )
            conn.commit()
        return get_scraper_batch_preferences(normalized)
    normalized_options = _normalize_scraper_batch_preferences(raw)
    now = now_text()
    with db_connection() as conn:
        conn.execute(
            """
            INSERT INTO scraper_batch_preferences(provider, options_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(provider) DO UPDATE SET
                options_json = excluded.options_json,
                updated_at = excluded.updated_at
            """,
            (normalized, safe_json_dumps(normalized_options), now),
        )
        conn.commit()
    return {
        "ok": True,
        "provider": normalized,
        "options": normalized_options,
        "updated_at": now,
    }


SCRAPER_LIBRARY_CONTAINER_KEYS = {
    "电影", "电视剧", "剧集", "动漫", "动画", "番剧", "新番", "综艺", "纪录片", "紀錄片", "纪录", "紀錄",
    "影视", "资源", "資源", "视频", "視頻", "电影库", "影视库", "电视剧库", "剧集库", "动漫库", "动画库",
    "资源库", "合集", "合輯", "系列", "美剧", "英剧", "日剧", "韩剧", "国产剧", "港剧", "台剧",
    "欧美", "日韩", "国产", "港台", "华语",
}
SCRAPER_BATCH_MEDIA_EXTENSIONS = {
    ".mkv", ".mp4", ".avi", ".ts", ".m2ts", ".wmv", ".mov", ".flv", ".webm",
    ".rmvb", ".rm", ".mpg", ".mpeg", ".vob", ".iso", ".m4v", ".3gp", ".m2v",
    ".mts", ".tp", ".divx", ".asf", ".ogm",
}
SCRAPER_BATCH_SUBTITLE_EXTENSIONS = {".srt", ".ass", ".ssa", ".sub", ".vtt", ".idx", ".smi", ".sup"}
SCRAPER_BATCH_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}
SCRAPER_BATCH_INFO_EXTENSIONS = {".nfo"}
SCRAPER_BATCH_AD_EXTENSIONS = {".txt", ".url", ".html", ".htm", ".lnk", ".torrent", ".torrent!"}
# 可以连续剥离的尾部后缀：站点会给同一份推广文件配 .mkv / .mp4 / .DOC，本地 STRM 侧还可能
# 再叠一层（.mkv.strm）。判断「整段是不是只有推广话术」前先把这些已知后缀剥干净，
# 否则残留的 “mkv” 会被当成片名，广告文件就漏判了。
SCRAPER_STRIPPABLE_EXTENSIONS = (
    SCRAPER_BATCH_MEDIA_EXTENSIONS
    | SCRAPER_BATCH_SUBTITLE_EXTENSIONS
    | SCRAPER_BATCH_IMAGE_EXTENSIONS
    | SCRAPER_BATCH_AD_EXTENSIONS
    | {".strm", ".doc", ".docx", ".pdf", ".exe", ".tbn", ".xml", ".json"}
)
SCRAPER_STANDARD_IMAGE_STEMS = {
    "poster", "folder", "cover", "backdrop", "fanart", "banner", "clearart",
    "logo", "landscape", "thumb",
}
SCRAPER_AD_IMAGE_MARKERS = (
    "official site", "visit", "logo", "banner", "广告", "水印", "推广", "推荐",
    "watch now", "download now", "扫码", "公众号", "二维码", "加群",
)
SCRAPER_SUBTITLE_LANGUAGE_MAP = {
    "dan": "dan", "danish": "dan", "da": "dan",
    "eng": "eng", "en": "eng", "english": "eng",
    "zh": "zh", "zho": "zh", "chi": "zh", "中文": "zh", "国语": "zh",
    "zh-hans": "zh-Hans", "zh-cn": "zh-Hans", "zh-sg": "zh-Hans",
    "chs": "zh-Hans", "sc": "zh-Hans", "简体": "zh-Hans", "简体中文": "zh-Hans",
    "zh-hant": "zh-Hant", "zh-tw": "zh-Hant", "zh-hk": "zh-Hant",
    "cht": "zh-Hant", "tc": "zh-Hant", "big5": "zh-Hant", "繁体": "zh-Hant",
    "繁體": "zh-Hant", "繁体中文": "zh-Hant", "繁體中文": "zh-Hant",
    "jpn": "jpn", "ja": "jpn", "jap": "jpn", "日语": "jpn",
    "kor": "kor", "ko": "kor", "韩语": "kor",
    "fre": "fre", "fr": "fre", "fra": "fre", "法语": "fre",
    "ger": "ger", "de": "ger", "deu": "ger", "德语": "ger",
    "spa": "spa", "es": "spa", "西班牙语": "spa",
    "ita": "ita", "it": "ita", "意大利语": "ita",
    "rus": "rus", "ru": "rus", "俄语": "rus",
    "por": "por", "pt": "por", "葡萄牙语": "por",
    "nld": "nld", "nl": "nld", "dut": "nld", "荷兰语": "nld",
    "swe": "swe", "sv": "swe", "瑞典语": "swe",
    "nor": "nor", "no": "nor", "挪威语": "nor",
    "fin": "fin", "fi": "fin", "芬兰语": "fin",
    "pol": "pol", "pl": "pol", "波兰语": "pol",
    "tur": "tur", "tr": "tur", "土耳其语": "tur",
    "tha": "tha", "th": "tha", "泰语": "tha",
    "vie": "vie", "vi": "vie", "越南语": "vie",
    "ara": "ara", "ar": "ara", "阿拉伯语": "ara",
    "heb": "heb", "he": "heb", "希伯来语": "heb",
    "gre": "gre", "el": "gre", "希腊语": "gre",
    "ces": "ces", "cs": "ces", "捷克语": "ces",
    "hun": "hun", "hu": "hun", "匈牙利语": "hun",
    "ukr": "ukr", "uk": "ukr", "乌克兰语": "ukr",
    "srp": "srp", "sr": "srp", "塞尔维亚语": "srp",
    "hrv": "hrv", "hr": "hrv", "克罗地亚语": "hrv",
    "ron": "ron", "ro": "ron", "罗马尼亚语": "ron",
    "bul": "bul", "bg": "bul", "保加利亚语": "bul",
    "slk": "slk", "sk": "slk", "斯洛伐克语": "slk",
    "cat": "cat", "ca": "cat", "加泰罗尼亚语": "cat",
    "epo": "epo", "eo": "epo", "世界语": "epo",
    "lat": "lat", "la": "lat", "拉丁语": "lat",
    "yue": "yue", "粤语": "yue", "粵語": "yue", "cantonese": "yue",
    "forced": "forced", "sdh": "sdh", "hi": "hi", "cc": "cc", "default": "default",
    "utf8": "utf8", "utf-8": "utf8", "gb": "gb", "gbk": "gbk", "shift-jis": "sjis",
}
_SCRAPER_SUBTITLE_MARKER_VALUES = {"forced", "sdh", "hi", "cc", "default", "utf8", "gb", "gbk", "sjis"}
# 组合写法：一个 token 里同时表达多种语言/字幕形态。值按文件名从左到右的顺序展开，
# "双语" 无法确定具体是哪两种语言时保留为原词，避免猜错。
SCRAPER_SUBTITLE_LANGUAGE_COMBOS: Dict[str, List[str]] = {
    "简繁英": ["zh-Hans", "zh-Hant", "eng"],
    "繁简英": ["zh-Hans", "zh-Hant", "eng"],
    "简繁": ["zh-Hans", "zh-Hant"],
    "繁简": ["zh-Hans", "zh-Hant"],
    "中英双语": ["zh-Hans", "eng"],
    "中英": ["zh-Hans", "eng"],
    "国英双语": ["zh", "eng"],
    "國英双语": ["zh", "eng"],
    "国英": ["zh", "eng"],
    "國英": ["zh", "eng"],
    "国粤双语": ["zh", "yue"],
    "國粵双语": ["zh", "yue"],
    "国粤": ["zh", "yue"],
    "國粵": ["zh", "yue"],
    "国语中字": ["zh"],
    "國語中字": ["zh"],
    "粤语中字": ["yue"],
    "粵語中字": ["yue"],
    "英语中字": ["eng"],
    "英語中字": ["eng"],
    "双语": ["双语"],
    "雙語": ["双语"],
}


def _scraper_subtitle_token_languages(token: str) -> List[str]:
    """解析单个文件名 token 里的语言/标记，支持组合词与 & - + , / 分隔写法。"""
    raw = str(token or "").strip()
    if not raw:
        return []
    key = raw.lower()
    combined = SCRAPER_SUBTITLE_LANGUAGE_COMBOS.get(raw) or SCRAPER_SUBTITLE_LANGUAGE_COMBOS.get(key)
    if combined:
        return list(combined)
    direct = SCRAPER_SUBTITLE_LANGUAGE_MAP.get(key)
    if direct:
        return [direct]
    # 组合写法：chs&eng / zh-Hans-zh-Hant / chs-eng 等。
    for separator in (r"[&+,/／|]+", r"[-]+"):
        parts = [part for part in re.split(separator, raw) if part]
        if len(parts) <= 1:
            continue
        resolved: List[str] = []
        for part in parts:
            part_key = part.lower()
            value = (
                SCRAPER_SUBTITLE_LANGUAGE_COMBOS.get(part)
                or SCRAPER_SUBTITLE_LANGUAGE_COMBOS.get(part_key)
                or SCRAPER_SUBTITLE_LANGUAGE_MAP.get(part_key)
            )
            if not value:
                resolved = []
                break
            resolved.extend(value if isinstance(value, list) else [value])
        if resolved:
            return resolved
    # 兜底：整个 token 由已知词 + 分隔符组成时按最长匹配切分。
    known = sorted(
        set(SCRAPER_SUBTITLE_LANGUAGE_COMBOS) | set(SCRAPER_SUBTITLE_LANGUAGE_MAP),
        key=len,
        reverse=True,
    )
    pattern = re.compile("(" + "|".join(re.escape(item) for item in known) + ")", re.IGNORECASE)
    resolved = []
    for index, part in enumerate(pattern.split(raw)):
        if index % 2 == 0:
            if part.strip(" ._-&+,/／|"):
                return []
            continue
        part_key = part.lower()
        value = (
            SCRAPER_SUBTITLE_LANGUAGE_COMBOS.get(part)
            or SCRAPER_SUBTITLE_LANGUAGE_COMBOS.get(part_key)
            or SCRAPER_SUBTITLE_LANGUAGE_MAP.get(part_key)
        )
        if not value:
            return []
        resolved.extend(value if isinstance(value, list) else [value])
    return resolved


def _scraper_file_category(name: str) -> str:
    """按扩展名分类：video / subtitle / image / info（NFO 等媒体信息）/ ad / other。"""
    ext = os.path.splitext(str(name or "").strip())[1].lower()
    if not ext:
        return "other"
    if ext in SCRAPER_BATCH_MEDIA_EXTENSIONS:
        return "video"
    if ext in SCRAPER_BATCH_SUBTITLE_EXTENSIONS:
        return "subtitle"
    if ext in SCRAPER_BATCH_IMAGE_EXTENSIONS:
        return "image"
    if ext in SCRAPER_BATCH_INFO_EXTENSIONS:
        return "info"
    if ext in SCRAPER_BATCH_AD_EXTENSIONS:
        return "ad"
    return "other"


def _scraper_subtitle_suffix(name: str) -> str:
    """从字幕文件名尾部提取语言/编码/特殊标记，多语言全部保留。

    例：Denmark.dan.srt → '.dan'；Movie.chs.eng.srt → '.zh-Hans.eng'；
    Movie.中英.srt → '.zh-Hans.eng'。以前只取最后一个语言 token，多语言字幕会
    丢失前面的语言，这里改为从尾部连续收集，直到遇到片名等非语言 token。
    """
    stem = os.path.splitext(str(name or "").strip())[0]
    tokens = [token for token in re.split(r"[._\s]+", stem) if token]
    suffix_parts: List[str] = []
    for token in reversed(tokens):
        resolved = _scraper_subtitle_token_languages(token)
        if not resolved:
            break
        for part in reversed(resolved):
            if part not in suffix_parts:
                suffix_parts.append(part)
        if len(suffix_parts) >= 4:
            break
    suffix_parts.reverse()
    return f".{'.'.join(suffix_parts)}" if suffix_parts else ""


_SCRAPER_CN_DIGITS = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "兩": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}


def _scraper_cn_number(value: Any) -> int:
    """把 1-99 的中文数字转成整数（用于“第N季”）。"""
    text = str(value or "").strip()
    if not text:
        return 0
    if text.isdigit():
        return int(text)
    if "十" in text:
        left, _, right = text.partition("十")
        tens = _SCRAPER_CN_DIGITS.get(left, 1) if left else 1
        ones = _SCRAPER_CN_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    return _SCRAPER_CN_DIGITS.get(text, 0)


def _scraper_season_pack_seasons(name: str) -> List[int]:
    """提取“发布式整季文件夹名”里的季号列表。

    只认明确的 S09 / Season 09 / 第9季 写法；裸的 ``Season 09`` 交给现有“就地整理”
    逻辑处理；带集数标记（S09E01 / EP01）的文件夹是单集或全集范围，不算单季包。
    返回去重后的季号列表，空列表表示不是整季包。
    """
    text = unicodedata.normalize("NFKC", str(name or "")).strip()
    if not text or is_subscription_season_folder_name(text):
        return []
    if re.search(r"(?i)(?<![A-Za-z])(?:e|ep)[\s._-]*\d{1,4}(?![0-9])", text):
        return []
    seasons: List[int] = []

    def add(value: Any) -> None:
        try:
            number = int(value)
        except (TypeError, ValueError):
            number = 0
        if 1 <= number <= 99 and number not in seasons:
            seasons.append(number)

    for match in re.finditer(r"(?<![A-Za-z0-9])S(\d{1,2})(?![0-9])", text):
        add(match.group(1))
    for match in re.finditer(r"(?i)(?<![A-Za-z0-9])season[\s._-]*(\d{1,2})(?![0-9])", text):
        add(match.group(1))
    for match in re.finditer(r"第\s*([0-9零〇一二三四五六七八九十两兩]{1,4})\s*季", text):
        add(_scraper_cn_number(match.group(1)))
    return sorted(seasons)


def _scraper_season_pack_number(name: str) -> Optional[int]:
    """单季包返回季号；多季合集/识别不了返回 None。"""
    seasons = _scraper_season_pack_seasons(name)
    return seasons[0] if len(seasons) == 1 else None


def _is_scraper_ad_image(name: str, size: int = 0) -> bool:
    """判断图片是否像站点广告图（站名 / 官网 / 发布页 / 网址水印等）。

    与文件名清理共用同一份站点词表：能在文件名里被当成站点广告清理掉的图，
    这里也要判成广告图，否则会出现“改名会清理、整理不删除”的口径不一致。
    名称先做 NFKC 归一，全角的 ｗｗｗ／．／（） 也能命中。
    """
    text = unicodedata.normalize("NFKC", str(name or "")).lower()
    if any(marker in text for marker in SCRAPER_AD_IMAGE_MARKERS):
        return True
    if _SCRAPER_CN_AD_PHRASE_RE.search(text) or _SCRAPER_CN_AD_PROMO_RE.search(text):
        return True
    if _SCRAPER_CN_AD_SITE_ACTION_RE.search(text):
        return True
    if re.search(r"www\s*[.\s]", text):
        return True
    if re.search(r"(?:^|[\s._-])(?:[a-z0-9][a-z0-9.-]*\.)+[a-z]{2,6}\b", text):
        if size and 0 < int(size or 0) < 60 * 1024:
            return True
        if re.search(r"(?:official|site|visit|watch|download|tor)", text):
            return True
    return False


def _is_scraper_ad_file_deletable(name: str, size: int = 0) -> bool:
    """广告文件能否**自动删除**（整理计划标记删除、接收夹清理都走这里）。

    识别只看名字（见 ``_is_scraper_ad_file``）；能不能删还要再卡一道体积：
    名字是纯推广话术、体积却超过 ``SCRAPER_AD_VIDEO_MAX_BYTES``（30MB）的视频，
    说明这个文件可能是被站点改名的大体积正片，删了不可逆（虽然有回收站），
    这种只跳过不删除，留给人工确认。

    反过来，**不能**用“体积小”单独作为广告判据：20MB 的短片、预告、花絮都是正常存在的，
    名字里带着完整片名的文件按正常资源走（见 test_is_scraper_ad_file_keeps_mixed_names_even_when_small）。
    """
    if not _is_scraper_ad_file(name, size):
        return False
    if _scraper_file_category(name) != "video":
        # 广告图 / 说明网页 / txt 这类再大也是垃圾，不受体积限制。
        return True
    total = int(size or 0)
    return total <= 0 or total < SCRAPER_AD_VIDEO_MAX_BYTES


def _is_scraper_ad_file(name: str, size: int = 0) -> bool:
    """判断是否广告类文件：广告扩展名（txt/url/html 等）、广告图片、“片名全是推广话术”的伪装视频，
    以及其他扩展名（.doc / .strm 等）里整段只有推广话术的名字。

    NFO 是媒体信息，不算广告。
    """
    category = _scraper_file_category(name)
    if category == "ad":
        return True
    if category == "image":
        return _is_scraper_ad_image(name, size)
    if category == "video":
        # 站点会把广告片伪装成 .mkv/.mp4；文件名去掉推广话术后没有片名残留时按广告处理。
        # 名字里还留着片名的文件不在这里判广告——不管体积多小都当正常资源
        # （体积只用来决定“能不能自动删”，见 `_is_scraper_ad_file_deletable`）。
        return _is_scraper_promotional_only(name)
    if category == "other":
        # 非视频扩展名同样会被拿来塞广告：同一份推广话术会配 .mkv / .mp4 / .DOC，
        # 115 源站上还可能躺着 .strm。整段只有推广话术时按广告处理，否则不动。
        return _is_scraper_promotional_only(name)
    return False


def _is_scraper_standard_image(name: str) -> bool:
    stem = os.path.splitext(str(name or "").strip())[0].strip().lower()
    return stem in SCRAPER_STANDARD_IMAGE_STEMS


def _is_scraper_media_file(name: str) -> bool:
    ext = os.path.splitext(str(name or "").strip())[1].lower()
    if not ext or _is_scraper_excluded_archive(name):
        return False
    return ext in SCRAPER_BATCH_MEDIA_EXTENSIONS


def _is_scraper_library_container_folder(name: str) -> bool:
    """判断文件夹名是否为通用库分类容器（电影/电视剧/动漫等），用于库根拆分时递归下探。"""
    key = _normalize_scraper_keyword_compact(name)
    if not key:
        return False
    if key in SCRAPER_LIBRARY_CONTAINER_KEYS:
        return True
    return _is_scraper_generic_keyword(name)


def _group_scraper_loose_tv_files(
    entries: List[Dict[str, Any]],
) -> Tuple[List[List[Dict[str, Any]]], List[Dict[str, Any]]]:
    """把散落的同一剧集单集文件合并成一个识别条目；电影/独立文件保持单条目。

    仅当同目录内 ≥2 个文件提取出相同标题且带集数特征时才合并，
    预览/计划阶段仍按文件逐个生成动作，显示与原来一致。
    """
    groups: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    singles: List[Dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name", "") or "")
        if not _is_scraper_media_file(name):
            continue
        candidates = _extract_scraper_title_candidates(name)
        title_key = _scraper_keyword_key(candidates[0]) if candidates else ""
        if title_key and _looks_like_tv([name]):
            parent_key = normalize_relative_path(str(entry.get("parent_path", "") or ""))
            groups.setdefault((parent_key, title_key), []).append(entry)
        else:
            singles.append(entry)
    merged_groups = [group for group in groups.values() if len(group) >= 2]
    for group in groups.values():
        if len(group) < 2:
            singles.extend(group)
    return merged_groups, singles


def _folder_has_any_media(
    provider: str,
    cookie: str,
    dir_entry: Dict[str, Any],
    *,
    depth: int = 0,
    max_depth: int = 3,
) -> bool:
    """轻量判断目录子树是否包含媒体文件（命中即返回，避免全量收集）。"""
    if depth > max_depth:
        return False
    dir_id = str(dir_entry.get("id") or dir_entry.get("cid") or "0")
    dir_path = normalize_relative_path(str(dir_entry.get("path", "") or dir_entry.get("name", "") or ""))
    try:
        payload = _list_provider_entries_payload(provider, cookie, dir_id, folders_only=False)
    except Exception:
        return False
    for raw in (payload.get("entries", []) if isinstance(payload, dict) else []):
        child = _compact_scraper_entry(raw, dir_id, dir_path)
        if not child:
            continue
        if child.get("is_dir"):
            if _folder_has_any_media(provider, cookie, child, depth=depth + 1, max_depth=max_depth):
                return True
        elif _is_scraper_media_file(str(child.get("name", "") or "")):
            return True
    return False


def _looks_like_scraper_library_root(provider: str, cookie: str, dir_entry: Dict[str, Any]) -> bool:
    """自动判断选中的文件夹是否像“媒体库根目录”，决定是否按子目录拆分识别。"""
    if _is_scraper_library_container_folder(str(dir_entry.get("name", "") or "")):
        return True
    dir_id = str(dir_entry.get("id") or dir_entry.get("cid") or "0")
    dir_path = normalize_relative_path(str(dir_entry.get("path", "") or dir_entry.get("name", "") or ""))
    try:
        payload = _list_provider_entries_payload(provider, cookie, dir_id, folders_only=False)
    except Exception:
        return False
    subfolders: List[Dict[str, Any]] = []
    has_direct_media = False
    for raw in (payload.get("entries", []) if isinstance(payload, dict) else []):
        child = _compact_scraper_entry(raw, dir_id, dir_path)
        if not child:
            continue
        if child.get("is_dir"):
            subfolders.append(child)
        elif _is_scraper_media_file(str(child.get("name", "") or "")):
            has_direct_media = True
    if not subfolders:
        return False
    if any(_is_scraper_library_container_folder(str(item.get("name", "") or "")) for item in subfolders):
        return True
    if has_direct_media:
        # 直接含媒体文件 → 更像单个作品文件夹（文件 + 花絮/Season 子目录）。
        return False
    media_subfolders = [item for item in subfolders if _folder_has_any_media(provider, cookie, item)]
    if not media_subfolders:
        return False
    if all(_extract_subscription_season_from_name(str(item.get("name", "") or "")) > 0 for item in media_subfolders):
        # 全部是 Season/Sxx/第x季 → 单个多季剧集文件夹。
        return False
    return len(media_subfolders) >= 2


def _split_scraper_library_item_sources(
    provider: str,
    cookie: str,
    dir_entry: Dict[str, Any],
    issues: List[str],
    *,
    depth: int = 0,
    max_depth: int = SCRAPER_LIBRARY_SPLIT_MAX_DEPTH,
) -> List[Dict[str, Any]]:
    """把库文件夹按子目录拆成识别条目；分层失败或没有媒体的文件夹跳过不处理。

    规则：直接含媒体的子文件夹=一个条目；散落媒体文件=单条目；
    通用分类容器文件夹（电影/电视剧/动漫等）递归下探；
    其他只有子文件夹、没有直接媒体的文件夹按作品条目处理（含 Season 子目录）；
    拆不出条目的容器或空文件夹跳过并提示。
    """
    entry_name = str(dir_entry.get("name", "") or "")
    if depth > max_depth:
        issues.append(f"文件夹 {entry_name or '--'} 嵌套过深，已跳过")
        return []
    dir_id = str(dir_entry.get("id") or dir_entry.get("cid") or "0")
    dir_path = normalize_relative_path(str(dir_entry.get("path", "") or dir_entry.get("name", "") or ""))
    try:
        payload = _list_provider_entries_payload(provider, cookie, dir_id, folders_only=False)
    except Exception as exc:
        issues.append(f"读取目录 {entry_name or dir_id} 失败：{exc}")
        return []
    children = [
        child
        for raw in (payload.get("entries", []) if isinstance(payload, dict) else [])
        for child in [_compact_scraper_entry(raw, dir_id, dir_path)]
        if child
    ]
    items: List[Dict[str, Any]] = []
    for child in children:
        if not child.get("is_dir"):
            if not _is_scraper_media_file(str(child.get("name", "") or "")):
                continue
            items.append(
                {
                    "entry": child,
                    "name": str(child.get("name", "") or ""),
                    "path": _scraper_entry_path(child),
                    "parent_path": str(child.get("parent_path", "") or ""),
                    "parent_id": str(child.get("parent_id", "") or ""),
                    "is_dir": False,
                    "files": [child],
                    "no_media": False,
                }
            )
            continue
        child_files, file_issues = _collect_batch_item_files(provider, cookie, child)
        issues.extend(file_issues)
        child_path = normalize_relative_path(str(child.get("path", "") or child.get("name", "") or ""))
        has_direct_media = any(
            normalize_relative_path(str(file_item.get("parent_path", "") or "")) == child_path
            for file_item in child_files
        )
        if has_direct_media:
            items.append(
                {
                    "entry": child,
                    "name": str(child.get("name", "") or ""),
                    "path": _scraper_entry_path(child),
                    "parent_path": str(child.get("parent_path", "") or ""),
                    "parent_id": str(child.get("parent_id", "") or ""),
                    "is_dir": True,
                    "files": child_files,
                    "no_media": False,
                }
            )
            continue
        if _is_scraper_library_container_folder(str(child.get("name", "") or "")):
            sub_items = _split_scraper_library_item_sources(
                provider,
                cookie,
                child,
                issues,
                depth=depth + 1,
                max_depth=max_depth,
            )
            if not sub_items:
                issues.append(f"分类文件夹 {child.get('name', '--')} 内未发现可识别条目，已跳过")
            items.extend(sub_items)
            continue
        if child_files:
            items.append(
                {
                    "entry": child,
                    "name": str(child.get("name", "") or ""),
                    "path": _scraper_entry_path(child),
                    "parent_path": str(child.get("parent_path", "") or ""),
                    "parent_id": str(child.get("parent_id", "") or ""),
                    "is_dir": True,
                    "files": child_files,
                    "no_media": False,
                }
            )
        else:
            issues.append(f"文件夹 {child.get('name', '--')} 未发现媒体文件，已跳过")
    return items


def _collect_batch_item_files(
    provider: str,
    cookie: str,
    dir_entry: Dict[str, Any],
    *,
    max_files: int = SCRAPER_SCAN_MAX_ENTRIES,
    max_dirs: int = SCRAPER_SCAN_MAX_DIRS,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """递归收集一个文件夹条目内的媒体文件，用于批量整理识别。"""
    files: List[Dict[str, Any]] = []
    issues: List[str] = []
    queue: List[Tuple[str, str, int]] = [
        (
            str(dir_entry.get("id") or dir_entry.get("cid") or "0"),
            normalize_relative_path(str(dir_entry.get("path", "") or dir_entry.get("name", ""))),
            0,
        )
    ]
    dirs_seen = 0
    while queue and len(files) < max_files and dirs_seen < max_dirs:
        dir_id, dir_path, depth = queue.pop(0)
        dirs_seen += 1
        try:
            payload = _list_provider_entries_payload(provider, cookie, dir_id, folders_only=False)
        except Exception as exc:
            issues.append(f"读取目录 {dir_path or dir_id} 失败：{exc}")
            continue
        entries = payload.get("entries", []) if isinstance(payload, dict) and isinstance(payload.get("entries"), list) else []
        for raw in entries:
            child = _compact_scraper_entry(raw, dir_id, dir_path)
            if not child:
                continue
            if child.get("is_dir"):
                if depth < 6:
                    queue.append(
                        (
                            str(child.get("id") or child.get("cid") or "0"),
                            normalize_relative_path(str(child.get("path", ""))),
                            depth + 1,
                        )
                    )
                continue
            if not _is_scraper_media_file(str(child.get("name", "") or "")):
                continue
            files.append(child)
            if len(files) >= max_files:
                issues.append(f"已达到单条目扫描上限 {max_files} 个文件，超出部分未纳入计划")
                break
    return files, issues


def scan_scraper_batch_items(
    provider: str,
    base_cid: str = "0",
    base_path: str = "",
    selected: Optional[List[Dict[str, Any]]] = None,
    split_folders: bool = False,
    split_mode: str = "auto",
) -> Dict[str, Any]:
    """按用户勾选的条目分组为批量整理候选；未勾选时回退为扫描根目录直接子条目。

    split_mode: auto=自动判断（库根拆分，作品文件夹保持单条目）；
    single=整个文件夹当一个条目；split=强制按子目录拆分。
    split_folders=True 等价于 split_mode=split（兼容旧调用）。
    """
    provider = normalize_scraper_provider(provider) or "115"
    _require_scraper_operation(provider, "scrape", "批量整理")
    cookie = _require_provider_cookie(provider)
    normalized_base_cid = str(base_cid or "0").strip() or "0"
    normalized_base_path = normalize_relative_path(str(base_path or "").strip())
    normalized_split_mode = str(split_mode or "").strip().lower()
    if normalized_split_mode not in ("auto", "single", "split"):
        normalized_split_mode = "auto"
    if split_folders:
        normalized_split_mode = "split"
    if selected:
        entries = _normalize_scraper_selected_entries(selected)
    else:
        payload = _list_provider_entries_payload(provider, cookie, normalized_base_cid, folders_only=False)
        raw_entries = (
            payload.get("entries", [])
            if isinstance(payload, dict) and isinstance(payload.get("entries"), list)
            else []
        )
        entries = []
        for raw in raw_entries:
            entry = _compact_scraper_entry(raw, normalized_base_cid, normalized_base_path)
            if entry:
                entries.append(entry)
    items: List[Dict[str, Any]] = []
    issues: List[str] = []
    item_index = 1
    file_groups, single_files = _group_scraper_loose_tv_files(
        [item for item in entries if not item.get("is_dir")]
    )
    for entry in entries:
        if len(items) >= SCRAPER_BATCH_MAX_ITEMS:
            issues.append(f"已达到批量整理上限 {SCRAPER_BATCH_MAX_ITEMS} 个条目，超出部分未纳入")
            break
        if not entry.get("is_dir"):
            # 散落文件统一在循环后处理（同剧集单集合并、电影保持单条目）。
            continue
        if normalized_split_mode == "single":
            effective_split = False
        elif normalized_split_mode == "split":
            effective_split = True
        else:
            effective_split = _looks_like_scraper_library_root(provider, cookie, entry)
        if effective_split:
            sub_items = _split_scraper_library_item_sources(provider, cookie, entry, issues)
            for sub_item in sub_items:
                if len(items) >= SCRAPER_BATCH_MAX_ITEMS:
                    issues.append(f"已达到批量整理上限 {SCRAPER_BATCH_MAX_ITEMS} 个条目，超出部分未纳入")
                    break
                sub_item["item_index"] = item_index
                item_index += 1
                items.append(sub_item)
            continue
        files, file_issues = _collect_batch_item_files(provider, cookie, entry)
        issues.extend(file_issues)
        items.append(
            {
                "item_index": item_index,
                "entry": entry,
                "name": str(entry.get("name", "") or ""),
                "path": _scraper_entry_path(entry),
                "parent_path": str(entry.get("parent_path", "") or ""),
                "parent_id": str(entry.get("parent_id", "") or ""),
                "is_dir": True,
                "files": files,
                "no_media": not files,
            }
        )
        item_index += 1
    for single in single_files:
        if len(items) >= SCRAPER_BATCH_MAX_ITEMS:
            issues.append(f"已达到批量整理上限 {SCRAPER_BATCH_MAX_ITEMS} 个条目，超出部分未纳入")
            break
        items.append(
            {
                "item_index": item_index,
                "entry": single,
                "name": str(single.get("name", "") or ""),
                "path": _scraper_entry_path(single),
                "parent_path": str(single.get("parent_path", "") or ""),
                "parent_id": str(single.get("parent_id", "") or ""),
                "is_dir": False,
                "files": [single],
                "no_media": False,
            }
        )
        item_index += 1
    for group in file_groups:
        if len(items) >= SCRAPER_BATCH_MAX_ITEMS:
            issues.append(f"已达到批量整理上限 {SCRAPER_BATCH_MAX_ITEMS} 个条目，超出部分未纳入")
            break
        first = group[0]
        title_candidates = _extract_scraper_title_candidates(str(first.get("name", "") or ""))
        group_title = title_candidates[0] if title_candidates else str(first.get("name", "") or "")
        items.append(
            {
                "item_index": item_index,
                "entry": first,
                "name": group_title,
                "path": _scraper_entry_path(first),
                "parent_path": str(first.get("parent_path", "") or ""),
                "parent_id": str(first.get("parent_id", "") or ""),
                "is_dir": False,
                "entries": group,
                "files": group,
                "no_media": False,
            }
        )
        item_index += 1
    return {
        "ok": True,
        "provider": provider,
        "base_cid": normalized_base_cid,
        "base_path": normalized_base_path,
        "items": items,
        "issues": issues,
    }


def _batch_item_query_payload(
    entry: Dict[str, Any],
    files: List[Dict[str, Any]],
) -> Tuple[str, str, str, List[str]]:
    names = [str(entry.get("name", "") or "")]
    names.extend(str(item.get("name", "") or "") for item in (files or [])[:40])
    # 主查询优先用条目自身名称按发布名结构提取的标题；父目录名（如“电影小库”）只作为噪声被过滤。
    # 条目名不可用时回退到内部媒体文件名，最后用文件公共前缀兜底。
    candidates = _extract_scraper_title_candidates(str(entry.get("name", "") or ""))
    if not candidates:
        for item in (files or [])[:40]:
            candidates.extend(_extract_scraper_title_candidates(str(item.get("name", "") or "")))
        if not candidates:
            cleaned_files = [
                _clean_search_title(str(item.get("name", "") or ""))
                for item in (files or [])[:40]
            ]
            cleaned_files = [
                item
                for item in cleaned_files
                if item and not _is_scraper_noise_keyword(item) and len(_scraper_keyword_key(item)) >= 2
            ]
            common_prefix = _common_scraper_prefix(cleaned_files)
            if common_prefix:
                candidates.append(common_prefix)
    unique_candidates: List[str] = []
    seen_queries: Set[str] = set()
    for candidate in candidates:
        key = _scraper_keyword_key(candidate)
        if not key or key in seen_queries:
            continue
        seen_queries.add(key)
        unique_candidates.append(candidate)
    query = unique_candidates[0] if unique_candidates else ""
    # 主查询保留原标题标点（如“工作细胞：细胞大作战”）；再补一条标点转空格的旧式变体兜底，
    # 因为两条的关键字 key 相同会被上面的去重跳过，这里单独追加。降级命中会按 query_index 扣分，
    # 只会被当作“建议”，不会被自动采纳。
    if query:
        punctuation_variant = re.sub(r"[^\u4e00-\u9fff0-9A-Za-z]+", " ", query)
        punctuation_variant = re.sub(r"\s+", " ", punctuation_variant).strip(" -_.")
        if punctuation_variant and punctuation_variant != query:
            unique_candidates.append(punctuation_variant)
    media_type = "tv" if _looks_like_tv(names) else "movie"
    year = _extract_year_from_names(names)
    return query, media_type, year, unique_candidates


# 资源名里的 TMDB 标记写法五花八门：`[tmdbid-721686]`、`[TMDB 721686]`、`tmdb_id=721686`、
# `【tmdb-id：721686】`、`tmdb.721686` 等。统一按「tmdb + 可选 id/number + 分隔符 + 数字」识别。
_SCRAPER_TMDB_ID_RE = re.compile(
    r"tmdb[\s._\-]*(?:id|number)?[\s._:=：#\-]*([0-9]{3,8})",
    re.IGNORECASE,
)


def _extract_scraper_tmdb_id(text: str) -> int:
    """从名称里取 TMDB ID，取不到返回 0。"""
    matched = _SCRAPER_TMDB_ID_RE.search(unicodedata.normalize("NFKC", str(text or "")))
    if not matched:
        return 0
    return max(0, parse_int(matched.group(1), 0))


def _batch_item_tmdb_id_hint(entry: Dict[str, Any], files: List[Dict[str, Any]]) -> int:
    """条目名 / 路径优先，其次文件名的 TMDB ID；用于跳过模糊搜索。"""
    for raw in (entry.get("name"), entry.get("path")):
        tmdb_id = _extract_scraper_tmdb_id(str(raw or ""))
        if tmdb_id:
            return tmdb_id
    for item in (files or [])[:40]:
        tmdb_id = _extract_scraper_tmdb_id(str(item.get("name", "") or ""))
        if tmdb_id:
            return tmdb_id
    return 0


def _resolve_batch_tmdb_id_hint(
    tmdb_id: int,
    media_type: str,
    query: str,
    cfg: Dict[str, Any],
) -> Dict[str, Any]:
    """按名字里带的 TMDB ID 直接取详情；类型不可靠时 movie / tv 都试一次。

    ID 是强证据但名字可能被改过（英文名、译名），所以仍用标题打分决定「自动」还是「建议」：
    标题对得上才自动采纳，对不上只给建议，避免把写错的 ID 直接绑上去。
    """
    preferred = media_type if media_type in ("movie", "tv") else ""
    order = ([preferred] if preferred else []) + [item for item in ("movie", "tv") if item != preferred]
    for current_type in order:
        try:
            detail = get_tmdb_media_detail(tmdb_id, current_type, cfg)
        except Exception:  # noqa: BLE001 - 取不到详情就退回模糊搜索
            continue
        if not isinstance(detail, dict) or not detail:
            continue
        aliases = detail.get("aliases") if isinstance(detail.get("aliases"), list) else []
        matched = _score_tmdb_candidate(query, "", detail, aliases=aliases) if query else 0
        return {**detail, "score": 100 if matched >= 55 else 60, "tmdb_id_hint": tmdb_id}
    return {}


def _search_batch_tmdb_candidates(
    query: str,
    media_type: str,
    year: str,
    cfg: Dict[str, Any],
) -> List[Dict[str, Any]]:
    normalized_type = normalize_tmdb_media_type(media_type, fallback="")
    types = [normalized_type] if normalized_type in ("movie", "tv") else ["movie", "tv"]
    # 优先按识别到的类型精确搜索；无结果时去掉年份，再回退到另一类型。
    for current_type in types + [""]:
        for current_year in ([year, ""] if year else [""]):
            data = search_tmdb_media(query, current_type, current_year, 1, cfg)
            items = data.get("items", []) if isinstance(data, dict) and isinstance(data.get("items"), list) else []
            if items:
                return items
    return []


def _score_batch_tmdb_candidate(
    query: str,
    year: str,
    preferred_type: str,
    item: Dict[str, Any],
    aliases: Optional[List[str]] = None,
) -> int:
    score = _score_tmdb_candidate(query, year, item, aliases=aliases)
    if normalize_tmdb_media_type(item.get("media_type"), "") == normalize_tmdb_media_type(preferred_type, ""):
        score += 8
    return min(100, score)


def _enrich_batch_candidates_with_aliases(
    scored: List[Dict[str, Any]],
    query: str,
    year: str,
    preferred_type: str,
    cfg: Dict[str, Any],
    penalty: int = 0,
) -> List[Dict[str, Any]]:
    """得分接近时补拉 TMDB 详情，用别名/译名打破僵局，避免热门同名片霸榜。"""
    if len(scored) < 2:
        return scored
    top_score = max(0, int(scored[0].get("score", 0) or 0))
    second_score = max(0, int(scored[1].get("score", 0) or 0))
    if top_score - second_score > 12 or top_score >= 90:
        return scored
    enriched: List[Dict[str, Any]] = []
    for candidate in scored[:3]:
        aliases: List[str] = []
        detail: Dict[str, Any] = {}
        try:
            detail = get_tmdb_media_detail(
                int(candidate.get("id", 0) or 0),
                str(candidate.get("media_type", "") or ""),
                cfg,
            )
        except Exception:
            detail = {}
        if isinstance(detail, dict):
            raw_aliases = detail.get("aliases", [])
            if isinstance(raw_aliases, list):
                aliases = [str(item or "").strip() for item in raw_aliases if str(item or "").strip()]
        candidate_score = max(
            0,
            _score_batch_tmdb_candidate(query, year, preferred_type, candidate, aliases=aliases) - penalty,
        )
        enriched.append({**candidate, "score": candidate_score})
    return enriched + scored[3:]


def _identify_scraper_batch_item(
    item: Dict[str, Any],
    cfg: Dict[str, Any],
) -> Dict[str, Any]:
    entry = item.get("entry") if isinstance(item.get("entry"), dict) else {}
    item_index = max(0, parse_int(item.get("item_index", 0), 0))
    name = str(item.get("name") or entry.get("name") or "")
    if not entry:
        return {"item_index": item_index, "ok": False, "name": name, "msg": "缺少网盘条目信息"}
    files = item.get("files") if isinstance(item.get("files"), list) else []
    query, media_type, year, query_variants = _batch_item_query_payload(entry, files)
    # 名字里已经带 TMDB ID 的条目直接按 ID 取详情，不再靠标题模糊搜索（标题里常有冒号、
    # 副标题、译名差异，搜索容易落空或配错片）。
    tmdb_hint = _batch_item_tmdb_id_hint(entry, files)
    if tmdb_hint:
        hinted = _resolve_batch_tmdb_id_hint(tmdb_hint, media_type, query, cfg)
        if hinted:
            hinted_score = max(0, int(hinted.get("score", 0) or 0))
            adopted = hinted_score >= 80
            return {
                "item_index": item_index,
                "ok": True,
                "name": name,
                "query": query,
                "media_type": str(hinted.get("media_type") or media_type),
                "year": str(hinted.get("year") or year),
                "candidates": [hinted],
                "auto_pick": hinted if adopted else None,
                "status": "auto" if adopted else "suggest",
                "confidence": hinted_score,
                "tmdb_id": tmdb_hint,
            }
    candidates: List[Dict[str, Any]] = []
    auto_pick: Optional[Dict[str, Any]] = None
    status = "manual"
    confidence = 0
    if query:
        search_queries: List[str] = []
        seen_queries: Set[str] = set()
        for candidate in query_variants + _scraper_query_degradations(query):
            key = _scraper_keyword_key(candidate)
            if not key or key in seen_queries:
                continue
            seen_queries.add(key)
            search_queries.append(candidate)
        raw_candidates: List[Dict[str, Any]] = []
        query_index = 0
        for index, candidate_query in enumerate(search_queries):
            found = _search_batch_tmdb_candidates(candidate_query, media_type, year, cfg)
            if found:
                raw_candidates = found
                query_index = index
                break
        # 只有主查询命中的候选才可能自动匹配；降级查询命中一律扣分，避免误自动选片。
        degradation_penalty = 25 * query_index
        scored: List[Dict[str, Any]] = []
        for candidate in raw_candidates:
            candidate_score = _score_batch_tmdb_candidate(
                search_queries[query_index],
                year,
                media_type,
                candidate,
            ) - degradation_penalty
            scored.append({**candidate, "score": candidate_score})
        scored.sort(
            key=lambda payload: (max(0, int(payload.get("score", 0) or 0)), float(payload.get("popularity", 0) or 0)),
            reverse=True,
        )
        candidates = scored[:5]
        if candidates:
            candidates = _enrich_batch_candidates_with_aliases(
                candidates,
                search_queries[query_index],
                year,
                media_type,
                cfg,
                penalty=degradation_penalty,
            )
            candidates.sort(
                key=lambda payload: (max(0, int(payload.get("score", 0) or 0)), float(payload.get("popularity", 0) or 0)),
                reverse=True,
            )
            candidates = candidates[:5]
            confidence = max(0, int(candidates[0].get("score", 0) or 0))
            top_year = str(candidates[0].get("year", "") or "").strip()
            year_conflict = bool(year) and bool(top_year) and top_year != year
            if confidence >= 80 and not year_conflict:
                status = "auto"
                auto_pick = candidates[0]
            elif confidence >= 55:
                status = "suggest"
    return {
        "item_index": item_index,
        "ok": True,
        "name": name,
        "query": query,
        "media_type": media_type,
        "year": year,
        "candidates": candidates,
        "auto_pick": auto_pick or None,
        "status": status,
        "confidence": confidence,
    }


def _scraper_ai_match_requested(payload: Dict[str, Any], cfg: Dict[str, Any]) -> bool:
    """请求体 use_ai 优先；缺省时跟随配置开关。"""
    raw = payload.get("use_ai") if isinstance(payload, dict) else None
    if isinstance(raw, bool):
        return raw
    return bool(cfg.get("ai_match_enabled", False))


def _merge_scraper_ai_candidates(limit: int = 5, *groups: Any) -> List[Dict[str, Any]]:
    """按 (media_type, tmdb_id) 去重合并候选，靠前的分组优先保留。"""
    merged: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    for group in groups:
        if not isinstance(group, list):
            continue
        for candidate in group:
            if not isinstance(candidate, dict):
                continue
            tmdb_id = max(0, parse_int(candidate.get("id", 0), 0))
            media_type = normalize_tmdb_media_type(candidate.get("media_type"), "")
            if tmdb_id <= 0:
                continue
            key = f"{media_type}:{tmdb_id}"
            if key in seen:
                continue
            seen.add(key)
            merged.append(candidate)
            if len(merged) >= limit:
                return merged
    return merged


# 关键词搜索已直接命中高分且明显领先时，跳过第二次 AI 选择调用（省一半调用）。
AI_MATCH_SKIP_SELECT_SCORE = 80
AI_MATCH_SKIP_SELECT_GAP = 12


def _should_skip_ai_select(candidates: List[Dict[str, Any]]) -> bool:
    if not isinstance(candidates, list) or not candidates:
        return False
    if len(candidates) == 1:
        return True
    top = max(0, int(candidates[0].get("score", 0) or 0))
    second = max(0, int(candidates[1].get("score", 0) or 0))
    return top >= AI_MATCH_SKIP_SELECT_SCORE and (top - second) >= AI_MATCH_SKIP_SELECT_GAP


def _ai_match_one_item(
    raw_item: Dict[str, Any],
    result: Dict[str, Any],
    cfg: Dict[str, Any],
    runtime: Dict[str, Any],
) -> None:
    """对单个未自动匹配条目执行「AI 关键词 → TMDB 搜索 → AI 二次选择」。

    所有异常都在这里吞掉并写进 result["ai_error"]，绝不打断整批识别。
    """
    from .ai_match import (
        ai_match_generate_query,
        ai_match_select_candidate,
        empty_ai_usage,
        merge_ai_usage,
    )

    usage = empty_ai_usage()

    try:
        generated = ai_match_generate_query(raw_item, runtime=runtime)
    except Exception as exc:  # noqa: BLE001 - 单条失败不影响整批
        result["ai_error"] = f"AI 关键词生成失败：{exc}"
        result["ai_usage"] = usage
        return
    merge_ai_usage(usage, generated.get("usage"))
    if not generated.get("ok"):
        result["ai_error"] = str(generated.get("error") or "AI 关键词生成失败")
        result["ai_usage"] = usage
        return
    keyword = str(generated.get("keyword") or "").strip()
    ai_year = str(generated.get("year") or "").strip()
    ai_media_type = str(generated.get("media_type") or "").strip()
    result["ai_keyword"] = keyword
    result["ai_year"] = ai_year
    result["ai_media_type"] = ai_media_type
    if not keyword:
        result["ai_error"] = "AI 未给出有效关键词"
        result["ai_usage"] = usage
        return

    media_type = ai_media_type or str(result.get("media_type") or "").strip()
    # 文件名里确定性提取的年份比 AI 给出的年份更可靠：优先用它，防止 AI 把 2024 误判成 2023。
    year = str(result.get("year") or "").strip() or ai_year
    try:
        found = _search_batch_tmdb_candidates(keyword, media_type, year, cfg)
    except Exception as exc:  # noqa: BLE001
        result["ai_error"] = f"AI 关键词搜索 TMDB 失败：{exc}"
        result["ai_usage"] = usage
        return
    existing_candidates = result.get("candidates") if isinstance(result.get("candidates"), list) else []
    if not found:
        result["ai_error"] = "AI 关键词未搜到 TMDB 结果"
        result["ai_usage"] = usage
        return

    scored: List[Dict[str, Any]] = []
    for candidate in found:
        candidate_score = _score_batch_tmdb_candidate(keyword, year, media_type, candidate)
        scored.append({**candidate, "score": candidate_score})
    scored.sort(
        key=lambda payload: (
            max(0, int(payload.get("score", 0) or 0)),
            float(payload.get("popularity", 0) or 0),
        ),
        reverse=True,
    )
    max_candidates = max(1, int(runtime.get("max_candidates", 5) or 5))
    top_candidates = scored[:max_candidates]

    if _should_skip_ai_select(top_candidates):
        # 关键词已直接命中一个明显更优的候选，不必再多花一次 AI 调用。
        result["ai_skipped_select"] = True
        selection = {
            "ok": True,
            "candidate": top_candidates[0],
            "confidence": max(0, min(100, int(top_candidates[0].get("score", 0) or 0))),
            "reason": "关键词直接命中高分候选，已跳过二次选择",
        }
    else:
        try:
            selection = ai_match_select_candidate(raw_item, top_candidates, runtime=runtime)
        except Exception as exc:  # noqa: BLE001
            selection = {"ok": False, "candidate": {}, "confidence": 0, "reason": "", "error": f"AI 候选选择失败：{exc}"}
        merge_ai_usage(usage, selection.get("usage"))

    min_confidence = max(0, min(100, int(runtime.get("min_confidence", 0) or 0)))

    if selection.get("ok"):
        chosen = selection.get("candidate") if isinstance(selection.get("candidate"), dict) else {}
        confidence = max(0, min(100, int(selection.get("confidence", 0) or 0)))
        reason = str(selection.get("reason") or "").strip()
        chosen_year = str(chosen.get("year") or "").strip()
        if year and chosen_year and chosen_year != year:
            # 已知条目年份时，AI 选中年份不一致直接不采纳，避免同名异年错配。
            result["ai_year_conflict"] = True
            result["ai_confidence"] = confidence
            result["ai_reason"] = f"AI 选中年份 {chosen_year} 与条目年份 {year} 不一致"
            result["ai_usage"] = usage
            return
        if min_confidence > 0 and confidence < min_confidence:
            # 模型自己都没把握，不当作建议，避免干扰人工判断。
            result["ai_low_confidence"] = confidence
            result["ai_reason"] = reason
            result["ai_usage"] = usage
            return
        marked = {
            **chosen,
            "source": "ai",
            "ai_confidence": confidence,
            "ai_reason": reason,
        }
        result["ai_selected"] = marked
        result["ai_confidence"] = confidence
        result["ai_reason"] = reason
        result["candidates"] = _merge_scraper_ai_candidates(5, [marked], top_candidates, existing_candidates)
        if str(result.get("status") or "") == "manual":
            result["status"] = "suggest"
        result["ai_usage"] = usage
        return

    result["ai_error"] = str(selection.get("error") or "AI 候选选择失败")
    # 二次选择失败时仍保留关键词命中的候选作为建议，同时保留原确定性候选。
    merged = _merge_scraper_ai_candidates(5, top_candidates, existing_candidates)
    if merged:
        result["candidates"] = merged
        if str(result.get("status") or "") == "manual":
            result["status"] = "suggest"
    result["ai_usage"] = usage


def _apply_ai_match_fallback(
    results: List[Dict[str, Any]],
    raw_items: List[Dict[str, Any]],
    payload: Dict[str, Any],
    cfg: Dict[str, Any],
) -> Dict[str, Any]:
    """对确定性识别未自动匹配（status != auto）的条目补充 AI 候选。

    返回本次 AI 运行状态：{"requested": 是否启用, "config_error": 配置错误, "usage": 用量汇总}。
    """
    if not _scraper_ai_match_requested(payload, cfg):
        return {"requested": False, "config_error": "", "usage": {}}

    from .ai_match import (
        build_ai_match_runtime_config,
        validate_ai_match_runtime_config,
        empty_ai_usage,
        merge_ai_usage,
    )

    runtime = build_ai_match_runtime_config(cfg)
    config_error = validate_ai_match_runtime_config(cfg)

    raw_by_index: Dict[int, Dict[str, Any]] = {}
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        index = max(0, parse_int(raw.get("item_index", 0), 0))
        if index > 0 and index not in raw_by_index:
            raw_by_index[index] = raw

    targets: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    for result in results:
        if not isinstance(result, dict) or not result.get("ok"):
            continue
        if str(result.get("status") or "") == "auto":
            continue
        index = max(0, parse_int(result.get("item_index", 0), 0))
        raw_item = raw_by_index.get(index)
        if raw_item is None:
            continue
        targets.append((raw_item, result))

    if not targets:
        return {"requested": True, "config_error": "", "usage": {}}
    if config_error:
        for _raw_item, result in targets:
            result["ai_error"] = config_error
        return {"requested": True, "config_error": config_error, "usage": {}}

    max_workers = max(1, int(runtime.get("max_concurrency", 1) or 1))
    if max_workers <= 1 or len(targets) == 1:
        for raw_item, result in targets:
            _ai_match_one_item(raw_item, result, cfg, runtime)
    else:
        with ThreadPoolExecutor(max_workers=min(max_workers, len(targets))) as executor:
            futures = [
                executor.submit(_ai_match_one_item, raw_item, result, cfg, runtime)
                for raw_item, result in targets
            ]
            for future in futures:
                try:
                    future.result()
                except Exception:  # noqa: BLE001 - 防御性兜底，单条异常不影响整批
                    continue

    totals = empty_ai_usage()
    for _raw_item, result in targets:
        merge_ai_usage(totals, result.get("ai_usage"))
    usage = totals if (totals["calls"] or totals["cache_hits"]) else {}
    return {"requested": True, "config_error": "", "usage": usage}


def identify_scraper_batch_items(payload: Dict[str, Any]) -> Dict[str, Any]:
    provider = normalize_scraper_provider(payload.get("provider", "115")) or "115"
    raw_items = payload.get("items", []) if isinstance(payload.get("items"), list) else []
    if not raw_items:
        return {"ok": True, "provider": provider, "results": []}
    cfg = get_config()
    config_error = validate_tmdb_runtime_config(cfg)
    if config_error:
        raise RuntimeError(config_error)
    results = [_identify_scraper_batch_item(item, cfg) for item in raw_items]
    ai_state = _apply_ai_match_fallback(results, raw_items, payload, cfg)
    response: Dict[str, Any] = {"ok": True, "provider": provider, "results": results}
    if ai_state.get("requested"):
        response["ai_enabled"] = True
        config_error = str(ai_state.get("config_error") or "").strip()
        if config_error:
            response["ai_config_error"] = config_error
        usage = ai_state.get("usage") if isinstance(ai_state.get("usage"), dict) else {}
        if usage.get("calls") or usage.get("cache_hits"):
            response["ai_usage"] = usage
    return response


def identify_scraper_batch_entries(
    provider: str,
    entries: Optional[List[Dict[str, Any]]] = None,
    *,
    base_cid: str = "0",
    base_path: str = "",
    use_ai: bool = True,
) -> Dict[str, Any]:
    """共享整理流程第一步：扫描条目 → 识别（TMDB + AI 兜底）→ 挑出可自动处理的候选。

    监控目录的自动刮削与接收夹快捷导入都走这里，保证两边"什么算高置信度""用哪套命名选项"完全一致。
    可自动处理的条目：TMDB 自动匹配（status == auto）或 AI 已采纳（受 ai_match_min_confidence 约束）。
    """
    normalized_provider = normalize_scraper_provider(provider) or "115"
    normalized_base_cid = str(base_cid or "0").strip() or "0"
    normalized_base_path = normalize_relative_path(str(base_path or "").strip())
    scan = scan_scraper_batch_items(
        normalized_provider,
        normalized_base_cid,
        normalized_base_path,
        entries,
    )
    scan_items = scan.get("items", []) if isinstance(scan, dict) else []
    if not scan_items:
        return {
            "ok": True,
            "provider": normalized_provider,
            "items": [],
            "results": [],
            "picked": {},
            "plan": {},
        }
    identify_payload = {
        "provider": normalized_provider,
        "items": [
            {
                "item_index": max(0, parse_int(item.get("item_index", 0), 0)),
                "name": item.get("name", ""),
                "entry": item.get("entry", {}),
                "files": (item.get("files") or [])[:40],
            }
            for item in scan_items
        ],
    }
    identify = identify_scraper_batch_items(identify_payload)
    results = identify.get("results", []) if isinstance(identify, dict) else []
    picked: Dict[int, Dict[str, Any]] = {}
    for result in results:
        if not isinstance(result, dict):
            continue
        index = max(0, parse_int(result.get("item_index", 0), 0))
        auto_pick = result.get("auto_pick")
        if result.get("status") == "auto" and isinstance(auto_pick, dict) and auto_pick:
            picked[index] = auto_pick
            continue
        ai_selected = result.get("ai_selected") if use_ai else None
        if isinstance(ai_selected, dict) and ai_selected:
            picked[index] = ai_selected
    return {
        "ok": True,
        "provider": normalized_provider,
        "items": scan_items,
        "results": results,
        "picked": picked,
    }


def build_scraper_plan_for_batch(
    provider: str,
    items: List[Dict[str, Any]],
    picked: Dict[int, Dict[str, Any]],
    options: Dict[str, Any],
    *,
    base_cid: str = "0",
    base_path: str = "",
    item_indexes: Optional[Set[int]] = None,
) -> Dict[str, Any]:
    """共享整理流程第二步：用识别结果生成批量计划（可选只取指定条目，便于按类型分组）。"""
    normalized_provider = normalize_scraper_provider(provider) or "115"
    allowed = set(item_indexes) if item_indexes else None
    candidates = picked if isinstance(picked, dict) else {}
    plan_items = []
    for item in items or []:
        index = max(0, parse_int(item.get("item_index", 0), 0))
        if allowed is not None and index not in allowed:
            continue
        binding = candidates.get(index)
        if not isinstance(binding, dict) or not binding:
            continue
        plan_item = {
            "item_index": index,
            "name": item.get("name", ""),
            "entry": item.get("entry", {}),
            "tmdb": binding,
        }
        # 同剧集散文件会被扫描合并成一个条目，这里要把整组文件透传下去，
        # 否则只有第一个文件会被整理。
        group_entries = item.get("entries")
        if isinstance(group_entries, list) and group_entries:
            plan_item["entries"] = group_entries
        plan_items.append(plan_item)
    if not plan_items:
        return {}
    return build_scraper_batch_plan(
        {
            "provider": normalized_provider,
            "base_cid": str(base_cid or "0").strip() or "0",
            "base_path": normalize_relative_path(str(base_path or "").strip()),
            "options": options if isinstance(options, dict) else {},
            "items": plan_items,
        }
    )


def build_scraper_organize_plan(
    provider: str,
    entries: Optional[List[Dict[str, Any]]],
    options: Dict[str, Any],
    *,
    base_cid: str = "0",
    base_path: str = "",
    use_ai: bool = True,
) -> Dict[str, Any]:
    """监控自动刮削用的便捷封装：识别 + 生成计划一次完成。"""
    identified = identify_scraper_batch_entries(
        provider,
        entries,
        base_cid=base_cid,
        base_path=base_path,
        use_ai=use_ai,
    )
    plan = build_scraper_plan_for_batch(
        provider,
        identified.get("items") or [],
        identified.get("picked") or {},
        options,
        base_cid=base_cid,
        base_path=base_path,
    )
    return {**identified, "plan": plan}


def _resolve_batch_tmdb_binding(tmdb: Dict[str, Any], cfg: Dict[str, Any]) -> Dict[str, Any]:
    """候选条目只带轻量字段；这里补拉 TMDB 详情生成完整任务绑定。"""
    tmdb_id = max(0, parse_int(tmdb.get("tmdb_id") or tmdb.get("id") or 0, 0))
    media_type = normalize_tmdb_media_type(tmdb.get("tmdb_media_type") or tmdb.get("media_type"), "")
    if tmdb_id <= 0 or media_type not in ("movie", "tv"):
        return {}
    if str(tmdb.get("tmdb_media_type") or tmdb.get("media_type") or "").strip() and tmdb.get("tmdb_season_episode_map") is not None:
        return dict(tmdb)
    try:
        detail = get_tmdb_media_detail(tmdb_id, media_type, cfg)
    except Exception:
        return {}
    if not isinstance(detail, dict) or not detail:
        return {}
    return build_tmdb_task_binding(detail, media_type=media_type)


def _scraper_batch_title_key(binding: Dict[str, Any]) -> Tuple[str, int]:
    """批量计划里判断"同一部影视"的键：媒体类型 + TMDB ID。"""
    data = binding if isinstance(binding, dict) else {}
    tmdb_id = max(0, parse_int(data.get("tmdb_id") or data.get("id") or 0, 0))
    media_type = normalize_tmdb_media_type(data.get("tmdb_media_type") or data.get("media_type"), "")
    if tmdb_id <= 0 or media_type not in ("movie", "tv"):
        return "", 0
    return media_type, tmdb_id


def build_scraper_batch_plan(payload: Dict[str, Any]) -> Dict[str, Any]:
    provider = normalize_scraper_provider(payload.get("provider", "115")) or "115"
    _require_scraper_operation(provider, "scrape", "执行")
    base_cid = str(payload.get("base_cid", "0") or "0").strip() or "0"
    base_path = normalize_relative_path(str(payload.get("base_path", "") or ""))
    options = payload.get("options") if isinstance(payload.get("options"), dict) else {}
    raw_items = payload.get("items", []) if isinstance(payload.get("items"), list) else []
    if not raw_items:
        raise RuntimeError("没有选择要整理的条目")
    cfg = get_config()
    config_error = validate_tmdb_runtime_config(cfg)
    if config_error:
        raise RuntimeError(config_error)

    actions: List[Dict[str, Any]] = []
    issues: List[str] = []
    warnings: List[str] = []
    item_summaries: List[Dict[str, Any]] = []
    item_issue_messages: Dict[int, List[str]] = {}
    item_title_keys: Dict[int, Tuple[str, int]] = {}

    def record_item_issue(index: int, name: str, text: str) -> None:
        normalized_index = max(0, parse_int(index, 0))
        item_issue_messages.setdefault(normalized_index, []).append(str(text))
        issues.append(f"条目 #{normalized_index} {name or '--'}：{text}")

    # 先解决 TMDB 绑定，并按"同一部影视"把条目归组：同一组条目（电影的多版本、同一剧集的多季包）
    # 整理时会落到同一个媒体文件夹，必须让每个条目的计划都知道同组还有谁，才能合并而不是互相报冲突。
    item_bindings: Dict[int, Dict[str, Any]] = {}
    title_entry_ids: Dict[Tuple[str, int], Set[str]] = {}
    for raw_item in raw_items:
        item = raw_item if isinstance(raw_item, dict) else {}
        entry = item.get("entry") if isinstance(item.get("entry"), dict) else {}
        tmdb = item.get("tmdb") if isinstance(item.get("tmdb"), dict) else {}
        if not entry.get("id"):
            continue
        item_index = max(0, parse_int(item.get("item_index", 0), 0))
        binding = _resolve_batch_tmdb_binding(tmdb, cfg)
        item_bindings[item_index] = binding
        title_key = _scraper_batch_title_key(binding)
        entry_id = str(entry.get("id", "") or "").strip()
        if title_key and entry_id:
            title_entry_ids.setdefault(title_key, set()).add(entry_id)

    # 批量条目共享目录/路径缓存：同一父目录（尤其大目录）只扫一次，避免每个条目重复扫描。
    shared_entries_cache: Dict[Tuple[str, bool, int, int], Dict[str, Any]] = {}
    shared_path_cache: Dict[Tuple[str, str], Tuple[str, bool]] = {}
    action_index = 1
    unchanged_count = 0
    ignored_count = 0
    unchanged_rows: List[Dict[str, Any]] = []
    for raw_item in raw_items:
        item = raw_item if isinstance(raw_item, dict) else {}
        item_index = max(0, parse_int(item.get("item_index", 0), 0))
        entry = item.get("entry") if isinstance(item.get("entry"), dict) else {}
        tmdb = item.get("tmdb") if isinstance(item.get("tmdb"), dict) else {}
        item_name = str(item.get("name") or entry.get("name") or "")
        if not entry.get("id"):
            record_item_issue(item_index, item_name, "缺少网盘条目信息")
            continue
        binding = item_bindings.get(item_index) or {}
        if not binding:
            record_item_issue(item_index, item_name, "未绑定 TMDB 或详情获取失败")
            continue
        title_key = _scraper_batch_title_key(binding)
        item_title_keys[item_index] = title_key
        item_options = dict(options)
        item_overrides = item.get("options") if isinstance(item.get("options"), dict) else {}
        item_options.update(item_overrides)
        same_title_ids = sorted(
            title_entry_ids.get(title_key) or set()
        ) if title_key else []
        own_entry_id = str(entry.get("id", "") or "").strip()
        if len(same_title_ids) > 1 and own_entry_id:
            item_options["same_title_entry_ids"] = [
                value for value in same_title_ids if value != own_entry_id
            ]
        if bool(entry.get("is_dir")):
            item_options["selection_mode"] = "folder"
            # 发布式整季文件夹（Show.S09.1080p…）不能当成“一个作品文件夹”整体改名，
            # 否则同一部剧的多季会都撞到同一个 片名 (年份) 目录。这里改成展开目录内容，
            # 按集落到 片名 (年份)/Season NN/，与散文件/单集整理保持同一套目标形状。
            binding_media_type = normalize_tmdb_media_type(
                binding.get("tmdb_media_type") or binding.get("media_type"),
                "",
            )
            season_pack = (
                _scraper_season_pack_number(str(entry.get("name", "") or item_name))
                if binding_media_type == "tv"
                else None
            )
            if season_pack:
                item_options["selection_mode"] = "contents"
                item_options["season"] = season_pack
                item_options["force_media_folder"] = True
                item_options["season_pack"] = True
        else:
            item_options["selection_mode"] = "contents"
        item_options["base_path"] = base_path
        plan_entries = item.get("entries") if isinstance(item.get("entries"), list) and item.get("entries") else [entry]
        item_payload: Dict[str, Any] = {
            "provider": provider,
            "base_cid": base_cid,
            "base_path": base_path,
            "entries": plan_entries,
            "tmdb": binding,
            "options": item_options,
        }
        episode_overrides = item.get("episode_overrides")
        if isinstance(episode_overrides, dict) and episode_overrides:
            item_payload["episode_overrides"] = episode_overrides
        try:
            plan = build_scraper_rename_plan(
                item_payload,
                entries_cache=shared_entries_cache,
                path_cache=shared_path_cache,
            )
        except Exception as exc:
            record_item_issue(item_index, item_name, str(exc))
            continue
        plan_actions = [action for action in plan.get("actions", []) if isinstance(action, dict)]
        item_issues = [str(value) for value in plan.get("issues", []) if str(value or "").strip()]
        item_warnings = [str(value) for value in plan.get("warnings", []) if str(value or "").strip()]
        item_ignored = max(0, int(plan.get("ignored_count", 0) or 0))
        for text in item_issues:
            record_item_issue(item_index, item_name, text)
        warnings.extend(f"条目 #{item_index} {item_name or '--'}：{text}" for text in item_warnings)
        unchanged_count += max(0, int(plan.get("unchanged_count", 0) or 0))
        ignored_count += item_ignored
        item_unchanged = plan.get("unchanged_rows", []) if isinstance(plan.get("unchanged_rows"), list) else []
        for row in item_unchanged:
            unchanged_rows.append(
                {
                    **row,
                    "item_index": item_index,
                    "item_name": item_name,
                }
            )
        for action in plan_actions:
            merged = dict(action)
            merged["action_index"] = action_index
            merged["item_index"] = item_index
            merged["item_name"] = item_name
            action_index += 1
            actions.append(merged)
        display_title = choose_scraper_title(binding, options.get("title_language", "auto"), fallback=item_name)
        item_summaries.append(
            {
                "item_index": item_index,
                "name": item_name,
                "title": display_title,
                "year": str(binding.get("tmdb_year") or binding.get("year") or ""),
                "media_type": normalize_tmdb_media_type(
                    binding.get("tmdb_media_type") or binding.get("media_type"),
                    "movie",
                ),
                "total": len(plan_actions),
                "ready": sum(1 for action in plan_actions if action.get("ready") and not action.get("issue")),
                "issue_count": len(item_issues),
                "unchanged": max(0, int(plan.get("unchanged_count", 0) or 0)),
                "ignored": item_ignored,
                "merged_into_folder": str(plan.get("merged_into_folder", "") or "").strip(),
            }
        )

    # 跨条目目标冲突检测：同一批内不同条目不能落到同一个目标路径。
    # 例外是"同一部影视的多个版本"（接收夹实测：同一部片的高码版 + 普通版）：
    #   - 文件夹撞名：后来的那个不再单独改名，内容并进先出现的那个媒体文件夹；
    #   - 文件撞名：给后来的文件加 (2) 序号让两个版本并存，而不是把整批留在接收夹。
    items_with_file_actions = {
        max(0, parse_int(action.get("item_index", 0), 0))
        for action in actions
        if not action.get("is_dir")
    }
    seen_targets: Dict[str, Dict[str, Any]] = {}
    # 已经就位（不改名）的文件同样占着目标路径：同一部影视的另一个版本不能再撞上它。
    for row in unchanged_rows:
        target = normalize_relative_path(str(row.get("new_path", "") or ""))
        if not target:
            continue
        row_index = max(0, parse_int(row.get("item_index", 0), 0))
        seen_targets.setdefault(
            target,
            {
                "entry_id": "",
                "item_index": row_index,
                "item_name": str(row.get("item_name", "") or ""),
                "title_key": item_title_keys.get(row_index) or ("", 0),
            },
        )
    dropped_action_indexes: Set[int] = set()
    for action in actions:
        if action.get("issue"):
            continue
        target = normalize_relative_path(str(action.get("new_path", "") or ""))
        if not target:
            continue
        entry_id = str(action.get("entry_id", "") or "")
        item_index = max(0, parse_int(action.get("item_index", 0), 0))
        current = {
            "entry_id": entry_id,
            "item_index": item_index,
            "item_name": str(action.get("item_name", "") or ""),
            "title_key": item_title_keys.get(item_index) or ("", 0),
        }
        previous = seen_targets.get(target)
        if not previous:
            seen_targets[target] = current
            continue
        previous_entry = str(previous.get("entry_id", "") or "")
        if previous_entry and previous_entry == entry_id:
            continue
        same_title = bool(current["title_key"][1]) and current["title_key"] == previous.get("title_key")
        if same_title and bool(action.get("is_dir")):
            if item_index in items_with_file_actions:
                dropped_action_indexes.add(max(0, parse_int(action.get("action_index", 0), 0)))
                merged_name = os.path.basename(target)
                for summary in item_summaries:
                    if max(0, parse_int(summary.get("item_index", 0), 0)) == item_index:
                        summary["merged_into_folder"] = merged_name
                warnings.append(
                    f"条目 #{item_index} {current['item_name'] or '--'}：与同一部影视的另一个条目合并，"
                    f"内容并入「{merged_name}」"
                )
                continue
            # 没有可并入的文件动作（空文件夹 / 只有非影视文件）：保持原来的冲突提示。
        elif same_title:
            new_target = _disambiguate_scraper_target_path(target, set(seen_targets.keys()))
            if new_target and new_target != target:
                action["new_path"] = new_target
                action["new_name"] = os.path.basename(new_target)
                seen_targets[new_target] = current
                warnings.append(
                    f"条目 #{item_index} {current['item_name'] or '--'}：与同一部影视的其他版本同名，"
                    f"目标文件名改为「{os.path.basename(new_target)}」"
                )
                continue
        action["issue"] = "目标路径与本批次其他条目重复"
        action["ready"] = False
        record_item_issue(
            item_index,
            current["item_name"],
            f"目标路径 {target} 与本批次其他条目重复",
        )
    if dropped_action_indexes:
        actions = [
            action
            for action in actions
            if max(0, parse_int(action.get("action_index", 0), 0)) not in dropped_action_indexes
        ]

    # 冲突/合并处理完再重算每个条目的可执行数与问题数，避免汇总和最终 ready_count 不一致。
    for summary in item_summaries:
        index = max(0, parse_int(summary.get("item_index", 0), 0))
        related = [
            action
            for action in actions
            if max(0, parse_int(action.get("item_index", 0), 0)) == index
        ]
        summary["total"] = len(related)
        summary["ready"] = sum(1 for action in related if action.get("ready") and not action.get("issue"))
        summary["issue_count"] = len(item_issue_messages.get(index, []))

    ready_count = sum(1 for action in actions if action.get("ready") and not action.get("issue"))
    return {
        "ok": True,
        "provider": provider,
        "base_cid": base_cid,
        "base_path": base_path,
        "options": options,
        "tmdb": {
            "batch": True,
            "title": "批量整理",
            "tmdb_id": 0,
            "media_type": "movie",
        },
        "items": item_summaries,
        "actions": actions,
        "issues": issues,
        "warnings": warnings,
        "total_count": len(actions),
        "ready_count": ready_count,
        "unchanged_count": unchanged_count,
        "unchanged_rows": unchanged_rows,
        "ignored_count": ignored_count,
    }
