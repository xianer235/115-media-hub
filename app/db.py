import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Callable, Dict, Generator, Optional, TypeVar


DB_PATH = "/app/config/data.db"
_DB_ENSURED = False
_DB_ENSURE_LOCK = threading.Lock()
_DB_LOCK_RETRY_ATTEMPTS = max(1, int(os.environ.get("SQLITE_LOCK_RETRY_ATTEMPTS", "8") or "8"))
_DB_LOCK_RETRY_BASE_DELAY_SECONDS = max(
    0.05,
    float(os.environ.get("SQLITE_LOCK_RETRY_BASE_DELAY_SECONDS", "0.2") or "0.2"),
)
_DB_LOCK_RETRY_MAX_DELAY_SECONDS = max(
    _DB_LOCK_RETRY_BASE_DELAY_SECONDS,
    float(os.environ.get("SQLITE_LOCK_RETRY_MAX_DELAY_SECONDS", "2.5") or "2.5"),
)
_T = TypeVar("_T")


def ensure_parent(path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)


def now_text() -> str:
    return datetime.now().isoformat(timespec="seconds")


def safe_json_dumps(value: Any) -> str:
    return json.dumps(value if value is not None else {}, ensure_ascii=False, sort_keys=True)


def safe_json_loads(raw: Any, fallback: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    text = str(raw or "").strip()
    if not text:
        return fallback
    try:
        return json.loads(text)
    except Exception:
        return fallback


def merge_json_object(base: Any, patch: Any) -> Dict[str, Any]:
    merged: Dict[str, Any] = {}
    if isinstance(base, dict):
        merged.update(base)
    if isinstance(patch, dict):
        merged.update(patch)
    return merged


def sqlite_row_to_dict(row: Optional[sqlite3.Row]) -> Dict[str, Any]:
    if row is None:
        return {}
    return {key: row[key] for key in row.keys()}


def is_sqlite_locked_error(exc: BaseException) -> bool:
    if not isinstance(exc, sqlite3.OperationalError):
        return False
    message = str(exc or "").lower()
    return "database is locked" in message or "database table is locked" in message or "database schema is locked" in message


def retry_sqlite_locked(operation: Callable[[], _T], *, attempts: Optional[int] = None) -> _T:
    max_attempts = max(1, int(attempts or _DB_LOCK_RETRY_ATTEMPTS))
    for attempt in range(max_attempts):
        try:
            return operation()
        except sqlite3.OperationalError as exc:
            if (not is_sqlite_locked_error(exc)) or attempt >= max_attempts - 1:
                raise
            delay = min(
                _DB_LOCK_RETRY_MAX_DELAY_SECONDS,
                _DB_LOCK_RETRY_BASE_DELAY_SECONDS * (2**attempt),
            )
            time.sleep(delay)
    # The loop either returns or raises. This keeps type checkers satisfied.
    return operation()


def _configure_connection(conn: sqlite3.Connection, enable_wal: bool = False) -> None:
    try:
        conn.execute("PRAGMA busy_timeout = 30000")
        if enable_wal:
            conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA temp_store = MEMORY")
    except Exception:
        # Some mounted filesystems do not support WAL; keep SQLite usable.
        pass


def ensure_db() -> None:
    global _DB_ENSURED
    if _DB_ENSURED and os.path.exists(DB_PATH):
        return
    with _DB_ENSURE_LOCK:
        if _DB_ENSURED and os.path.exists(DB_PATH):
            return
        ensure_parent(DB_PATH)
        conn = sqlite3.connect(DB_PATH, timeout=30)
        try:
            _configure_connection(conn, enable_wal=True)
            cursor = conn.cursor()
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS local_files (
                    path_hash TEXT PRIMARY KEY,
                    relative_path TEXT,
                    scan_token TEXT NOT NULL DEFAULT ''
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS monitor_files (
                    task_name TEXT NOT NULL,
                    local_rel_path TEXT NOT NULL,
                    remote_rel_path TEXT NOT NULL,
                    remote_modified TEXT,
                    file_size INTEGER DEFAULT 0,
                    PRIMARY KEY (task_name, local_rel_path)
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS monitor_dirs (
                    task_name TEXT NOT NULL,
                    dir_rel_path TEXT NOT NULL,
                    remote_modified TEXT,
                    entry_modified TEXT NOT NULL DEFAULT '',
                    needs_rescan INTEGER NOT NULL DEFAULT 0,
                    missing_confirmations INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (task_name, dir_rel_path)
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS monitor_change_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    dedupe_key TEXT NOT NULL,
                    provider TEXT NOT NULL DEFAULT '115',
                    operation TEXT NOT NULL DEFAULT '',
                    old_path TEXT NOT NULL DEFAULT '',
                    new_path TEXT NOT NULL DEFAULT '',
                    entry_snapshot_json TEXT NOT NULL DEFAULT '{}',
                    task_name TEXT NOT NULL DEFAULT '',
                    source_action TEXT NOT NULL DEFAULT '',
                    monitor_run_id TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'prepared',
                    needs_reconcile INTEGER NOT NULL DEFAULT 0,
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    next_retry_at REAL NOT NULL DEFAULT 0,
                    directory_count INTEGER NOT NULL DEFAULT 0,
                    file_count INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT NOT NULL DEFAULT '',
                    processor_revision INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT '',
                    confirmed_at TEXT NOT NULL DEFAULT '',
                    completed_at TEXT NOT NULL DEFAULT '',
                    UNIQUE(dedupe_key, task_name, old_path, new_path)
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS resource_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_type TEXT NOT NULL DEFAULT 'manual',
                    source_name TEXT NOT NULL DEFAULT '',
                    channel_name TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    normalized_title TEXT NOT NULL DEFAULT '',
                    raw_text TEXT NOT NULL DEFAULT '',
                    link_url TEXT NOT NULL DEFAULT '',
                    link_type TEXT NOT NULL DEFAULT 'unknown',
                    message_url TEXT NOT NULL DEFAULT '',
                    quality TEXT NOT NULL DEFAULT '',
                    year TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'new',
                    created_at TEXT NOT NULL,
                    published_at TEXT NOT NULL DEFAULT '',
                    last_seen_at TEXT NOT NULL DEFAULT '',
                    extra_json TEXT NOT NULL DEFAULT '{}'
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS resource_jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    resource_id INTEGER NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    link_url TEXT NOT NULL DEFAULT '',
                    link_type TEXT NOT NULL DEFAULT '',
                    folder_id TEXT NOT NULL DEFAULT '',
                    savepath TEXT NOT NULL DEFAULT '',
                    sharetitle TEXT NOT NULL DEFAULT '',
                    monitor_task_name TEXT NOT NULL DEFAULT '',
                    refresh_delay_seconds INTEGER NOT NULL DEFAULT 0,
                    auto_refresh INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'pending',
                    status_detail TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    started_at TEXT NOT NULL DEFAULT '',
                    finished_at TEXT NOT NULL DEFAULT '',
                    last_triggered_at TEXT NOT NULL DEFAULT '',
                    response_json TEXT NOT NULL DEFAULT '{}',
                    extra_json TEXT NOT NULL DEFAULT '{}',
                    inbox_task_name TEXT NOT NULL DEFAULT ''
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS subscription_task_state (
                    task_name TEXT PRIMARY KEY,
                    media_type TEXT NOT NULL DEFAULT 'movie',
                    status TEXT NOT NULL DEFAULT 'idle',
                    progress INTEGER NOT NULL DEFAULT 0,
                    detail TEXT NOT NULL DEFAULT '',
                    last_run_at TEXT NOT NULL DEFAULT '',
                    last_success_at TEXT NOT NULL DEFAULT '',
                    last_error TEXT NOT NULL DEFAULT '',
                    last_episode INTEGER NOT NULL DEFAULT 0,
                    total_episodes INTEGER NOT NULL DEFAULT 0,
                    matched_resource_id INTEGER NOT NULL DEFAULT 0,
                    matched_resource_title TEXT NOT NULL DEFAULT '',
                    matched_score INTEGER NOT NULL DEFAULT 0,
                    queued_job_id INTEGER NOT NULL DEFAULT 0,
                    stats_json TEXT NOT NULL DEFAULT '{}',
                    updated_at TEXT NOT NULL
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS subscription_channel_search_watermarks (
                    task_name TEXT NOT NULL,
                    channel_id TEXT NOT NULL,
                    last_post_cursor INTEGER NOT NULL DEFAULT 0,
                    last_published_at TEXT NOT NULL DEFAULT '',
                    last_run_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (task_name, channel_id)
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS subscription_channel_support_stats (
                    channel_id TEXT PRIMARY KEY,
                    channel_name TEXT NOT NULL DEFAULT '',
                    searched_runs INTEGER NOT NULL DEFAULT 0,
                    matched_runs INTEGER NOT NULL DEFAULT 0,
                    matched_items INTEGER NOT NULL DEFAULT 0,
                    error_runs INTEGER NOT NULL DEFAULT 0,
                    incremental_stop_hits INTEGER NOT NULL DEFAULT 0,
                    pages_scanned INTEGER NOT NULL DEFAULT 0,
                    last_task_name TEXT NOT NULL DEFAULT '',
                    last_provider TEXT NOT NULL DEFAULT '',
                    last_trigger TEXT NOT NULL DEFAULT '',
                    last_error TEXT NOT NULL DEFAULT '',
                    last_searched_at TEXT NOT NULL DEFAULT '',
                    last_matched_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT ''
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS subscription_matches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_name TEXT NOT NULL,
                    resource_id INTEGER NOT NULL,
                    job_id INTEGER NOT NULL DEFAULT 0,
                    media_type TEXT NOT NULL DEFAULT 'movie',
                    season INTEGER NOT NULL DEFAULT 0,
                    episode INTEGER NOT NULL DEFAULT 0,
                    total_episodes INTEGER NOT NULL DEFAULT 0,
                    score INTEGER NOT NULL DEFAULT 0,
                    matched_at TEXT NOT NULL,
                    UNIQUE(task_name, resource_id)
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS subscription_episode_ledger (
                    task_name TEXT NOT NULL,
                    episode INTEGER NOT NULL,
                    season INTEGER NOT NULL DEFAULT 0,
                    media_type TEXT NOT NULL DEFAULT 'tv',
                    best_score INTEGER NOT NULL DEFAULT 0,
                    best_resolution INTEGER NOT NULL DEFAULT 0,
                    source_fp TEXT NOT NULL DEFAULT '',
                    content_fp TEXT NOT NULL DEFAULT '',
                    link_type TEXT NOT NULL DEFAULT '',
                    link_url TEXT NOT NULL DEFAULT '',
                    resource_id INTEGER NOT NULL DEFAULT 0,
                    job_id INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'active',
                    first_seen_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (task_name, episode)
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS share_entries_cache (
                    cache_key TEXT PRIMARY KEY,
                    share_code TEXT NOT NULL DEFAULT '',
                    receive_code TEXT NOT NULL DEFAULT '',
                    cid TEXT NOT NULL DEFAULT '0',
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL DEFAULT '',
                    expires_at TEXT NOT NULL DEFAULT ''
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS notification_dedupe (
                    dedupe_key TEXT PRIMARY KEY,
                    scene TEXT NOT NULL DEFAULT '',
                    task_name TEXT NOT NULL DEFAULT '',
                    episode INTEGER NOT NULL DEFAULT 0,
                    savepath TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT '',
                    expires_at TEXT NOT NULL DEFAULT ''
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS scraper_jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    provider TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    status_detail TEXT NOT NULL DEFAULT '',
                    total_actions INTEGER NOT NULL DEFAULT 0,
                    succeeded_actions INTEGER NOT NULL DEFAULT 0,
                    failed_actions INTEGER NOT NULL DEFAULT 0,
                    rollback_succeeded_actions INTEGER NOT NULL DEFAULT 0,
                    rollback_failed_actions INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT '',
                    started_at TEXT NOT NULL DEFAULT '',
                    finished_at TEXT NOT NULL DEFAULT '',
                    options_json TEXT NOT NULL DEFAULT '{}',
                    tmdb_json TEXT NOT NULL DEFAULT '{}',
                    plan_json TEXT NOT NULL DEFAULT '{}'
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS scraper_job_actions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id INTEGER NOT NULL,
                    action_index INTEGER NOT NULL DEFAULT 0,
                    provider TEXT NOT NULL DEFAULT '',
                    entry_id TEXT NOT NULL DEFAULT '',
                    is_dir INTEGER NOT NULL DEFAULT 0,
                    old_parent_id TEXT NOT NULL DEFAULT '',
                    old_name TEXT NOT NULL DEFAULT '',
                    old_path TEXT NOT NULL DEFAULT '',
                    new_parent_id TEXT NOT NULL DEFAULT '',
                    new_name TEXT NOT NULL DEFAULT '',
                    new_path TEXT NOT NULL DEFAULT '',
                    target_parent_path TEXT NOT NULL DEFAULT '',
                    file_size INTEGER NOT NULL DEFAULT 0,
                    remote_modified TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    status_detail TEXT NOT NULL DEFAULT '',
                    rollback_status TEXT NOT NULL DEFAULT '',
                    rollback_detail TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT '',
                    response_json TEXT NOT NULL DEFAULT '{}'
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS scraper_batch_preferences (
                    provider TEXT PRIMARY KEY,
                    options_json TEXT NOT NULL DEFAULT '{}',
                    updated_at TEXT NOT NULL DEFAULT ''
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS recommendation_watchlist (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tmdb_id INTEGER NOT NULL,
                    media_type TEXT NOT NULL DEFAULT 'movie',
                    title TEXT NOT NULL,
                    original_title TEXT DEFAULT '',
                    year TEXT DEFAULT '',
                    poster_url TEXT DEFAULT '',
                    overview TEXT DEFAULT '',
                    vote_average REAL DEFAULT 0,
                    tmdb_detail_json TEXT DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'want',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(tmdb_id, media_type)
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS jys_inventory (
                    library_id TEXT NOT NULL DEFAULT '',
                    tmdb_id INTEGER NOT NULL,
                    library_name TEXT NOT NULL DEFAULT '',
                    name TEXT NOT NULL DEFAULT '',
                    year INTEGER,
                    media_type TEXT NOT NULL DEFAULT 'movie',
                    PRIMARY KEY (library_id, tmdb_id)
                )
                """
            )
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_jys_inventory_name_year ON jys_inventory(name, year)"
            )
            # 剧集季级库存：极影视把「一季」当成一个独立 Series 条目、多季共用剧级 TMDB ID，
            # 所以同一条 tmdb_id 会有多条季记录。电影没有季，这张表里就不会有它的行。
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS jys_inventory_season (
                    library_id TEXT NOT NULL DEFAULT '',
                    tmdb_id INTEGER NOT NULL,
                    season_number INTEGER NOT NULL,
                    episode_count INTEGER,
                    PRIMARY KEY (library_id, tmdb_id, season_number)
                )
                """
            )
            # 多库改造：老版本两张表的主键里没有 library_id，CREATE TABLE IF NOT EXISTS
            # 不会改已存在的表结构，只能重建一次。老行归到 library_id=''（首次刷新时被
            # 真实库替换），升级后到首次刷新之间推荐页角标不会消失。
            cursor.execute("PRAGMA table_info(jys_inventory)")
            item_columns = {row[1] for row in cursor.fetchall()}
            if item_columns and "library_id" not in item_columns:
                cursor.execute("ALTER TABLE jys_inventory RENAME TO jys_inventory_legacy")
                cursor.execute(
                    """
                    CREATE TABLE jys_inventory (
                        library_id TEXT NOT NULL DEFAULT '',
                        tmdb_id INTEGER NOT NULL,
                        library_name TEXT NOT NULL DEFAULT '',
                        name TEXT NOT NULL DEFAULT '',
                        year INTEGER,
                        media_type TEXT NOT NULL DEFAULT 'movie',
                        PRIMARY KEY (library_id, tmdb_id)
                    )
                    """
                )
                cursor.execute(
                    "INSERT OR IGNORE INTO jys_inventory (library_id, tmdb_id, name, year, media_type)"
                    " SELECT '', tmdb_id, name, year, media_type FROM jys_inventory_legacy"
                )
                cursor.execute("DROP TABLE jys_inventory_legacy")
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS idx_jys_inventory_name_year ON jys_inventory(name, year)"
                )
            cursor.execute("PRAGMA table_info(jys_inventory_season)")
            season_columns = {row[1] for row in cursor.fetchall()}
            if season_columns and "library_id" not in season_columns:
                cursor.execute("ALTER TABLE jys_inventory_season RENAME TO jys_inventory_season_legacy")
                cursor.execute(
                    """
                    CREATE TABLE jys_inventory_season (
                        library_id TEXT NOT NULL DEFAULT '',
                        tmdb_id INTEGER NOT NULL,
                        season_number INTEGER NOT NULL,
                        episode_count INTEGER,
                        PRIMARY KEY (library_id, tmdb_id, season_number)
                    )
                    """
                )
                cursor.execute(
                    "INSERT OR IGNORE INTO jys_inventory_season (library_id, tmdb_id, season_number, episode_count)"
                    " SELECT '', tmdb_id, season_number, episode_count FROM jys_inventory_season_legacy"
                )
                cursor.execute("DROP TABLE jys_inventory_season_legacy")
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS tree_export_jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL DEFAULT '',
                    folder_path TEXT NOT NULL DEFAULT '',
                    tree_name TEXT NOT NULL DEFAULT '',
                    prefix TEXT NOT NULL DEFAULT '',
                    exclude INTEGER NOT NULL DEFAULT 1,
                    export_id TEXT NOT NULL DEFAULT '',
                    file_id TEXT NOT NULL DEFAULT '',
                    file_name TEXT NOT NULL DEFAULT '',
                    pick_code TEXT NOT NULL DEFAULT '',
                    sha1 TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    changed INTEGER NOT NULL DEFAULT 0,
                    parsed_count INTEGER NOT NULL DEFAULT 0,
                    generated_count INTEGER NOT NULL DEFAULT 0,
                    error TEXT NOT NULL DEFAULT '',
                    submitted_at TEXT NOT NULL DEFAULT '',
                    completed_at TEXT NOT NULL DEFAULT ''
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS quick_import_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trigger TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT '',
                    inbox_path TEXT NOT NULL DEFAULT '',
                    started_at TEXT NOT NULL DEFAULT '',
                    finished_at TEXT NOT NULL DEFAULT '',
                    moved_count INTEGER NOT NULL DEFAULT 0,
                    left_count INTEGER NOT NULL DEFAULT 0,
                    summary TEXT NOT NULL DEFAULT '',
                    detail_json TEXT NOT NULL DEFAULT ''
                )
                """
            )
            # Structured folder-monitor history.  The legacy line log remains
            # useful for diagnostics, but cannot safely model concurrent runs.
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS monitor_runs (
                    id TEXT PRIMARY KEY,
                    parent_run_id TEXT NOT NULL DEFAULT '',
                    run_kind TEXT NOT NULL DEFAULT 'scan',
                    task_name TEXT NOT NULL DEFAULT '',
                    task_snapshot_json TEXT NOT NULL DEFAULT '{}',
                    source TEXT NOT NULL DEFAULT '',
                    sources_json TEXT NOT NULL DEFAULT '[]',
                    scope_json TEXT NOT NULL DEFAULT '{}',
                    subject TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'queued',
                    summary TEXT NOT NULL DEFAULT '',
                    result_json TEXT NOT NULL DEFAULT '{}',
                    queued_at TEXT NOT NULL DEFAULT '',
                    started_at TEXT NOT NULL DEFAULT '',
                    finished_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT ''
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS monitor_run_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'process',
                    operation TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL DEFAULT '',
                    detail_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL DEFAULT ''
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS monitor_run_links (
                    run_id TEXT NOT NULL,
                    related_run_id TEXT NOT NULL,
                    relation TEXT NOT NULL DEFAULT 'related',
                    created_at TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (run_id, related_run_id, relation)
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS cross_copy_jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL DEFAULT '',
                    source_provider TEXT NOT NULL DEFAULT '',
                    target_provider TEXT NOT NULL DEFAULT '',
                    source_file_id TEXT NOT NULL DEFAULT '',
                    source_mode TEXT NOT NULL DEFAULT 'save_first',
                    source_share_url TEXT NOT NULL DEFAULT '',
                    target_dir_id TEXT NOT NULL DEFAULT '',
                    target_savepath TEXT NOT NULL DEFAULT '',
                    source_path TEXT NOT NULL DEFAULT '',
                    target_path TEXT NOT NULL DEFAULT '',
                    filename TEXT NOT NULL DEFAULT '',
                    file_size INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'pending',
                    status_detail TEXT NOT NULL DEFAULT '',
                    progress_percent INTEGER NOT NULL DEFAULT 0,
                    phase TEXT NOT NULL DEFAULT '',
                    result_json TEXT NOT NULL DEFAULT '{}',
                    error_message TEXT NOT NULL DEFAULT '',
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    origin TEXT NOT NULL DEFAULT 'manual',
                    origin_ref TEXT NOT NULL DEFAULT '',
                    source_is_dir INTEGER NOT NULL DEFAULT 0,
                    resume_json TEXT NOT NULL DEFAULT '{}',
                    organize_state TEXT NOT NULL DEFAULT '',
                    organize_detail TEXT NOT NULL DEFAULT '',
                    progress_state TEXT NOT NULL DEFAULT '',
                    progress_detail TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    started_at TEXT NOT NULL DEFAULT '',
                    finished_at TEXT NOT NULL DEFAULT ''
                )
                """
            )
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_cross_copy_jobs_status ON cross_copy_jobs(status)"
            )
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_cross_copy_jobs_created_at ON cross_copy_jobs(created_at DESC)"
            )
            # 文件哈希备忘录：跨盘复制算出来的 SHA1 沉淀下来，下次秒传直接复用
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS media_hash_cache (
                    provider TEXT NOT NULL,
                    file_id TEXT NOT NULL,
                    size INTEGER NOT NULL DEFAULT 0,
                    sha1 TEXT NOT NULL DEFAULT '',
                    updated_ts REAL NOT NULL DEFAULT 0,
                    PRIMARY KEY (provider, file_id)
                )
                """
            )
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_media_hash_cache_updated_ts ON media_hash_cache(updated_ts)"
            )
            # 订阅运行记录：一次订阅执行一条，取代「在一条文本时间轴里翻找」。
            # 文本日志继续写盘作为兜底，但页面查历史走这两张表。
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS subscription_runs (
                    id TEXT PRIMARY KEY,
                    task_name TEXT NOT NULL DEFAULT '',
                    media_type TEXT NOT NULL DEFAULT '',
                    provider TEXT NOT NULL DEFAULT '',
                    trigger TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'running',
                    summary TEXT NOT NULL DEFAULT '',
                    reason_code TEXT NOT NULL DEFAULT '',
                    error_text TEXT NOT NULL DEFAULT '',
                    -- 运行结果是否命中：'' 未收尾 / hit 命中 / miss 未命中。
                    -- 列表要按「命中/未命中」筛选，单独存列比解析 result_json 稳。
                    hit_state TEXT NOT NULL DEFAULT '',
                    result_json TEXT NOT NULL DEFAULT '{}',
                    started_at TEXT NOT NULL DEFAULT '',
                    finished_at TEXT NOT NULL DEFAULT '',
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    event_count INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL DEFAULT ''
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS subscription_run_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    stage TEXT NOT NULL DEFAULT '',
                    level TEXT NOT NULL DEFAULT 'info',
                    event TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL DEFAULT '',
                    detail_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL DEFAULT ''
                )
                """
            )
            cursor.execute("PRAGMA table_info(cross_copy_jobs)")
            cross_copy_job_columns = {str(row[1]) for row in cursor.fetchall()}
            if "source_share_url" not in cross_copy_job_columns:
                cursor.execute("ALTER TABLE cross_copy_jobs ADD COLUMN source_share_url TEXT NOT NULL DEFAULT ''")
            if "source_path" not in cross_copy_job_columns:
                cursor.execute("ALTER TABLE cross_copy_jobs ADD COLUMN source_path TEXT NOT NULL DEFAULT ''")
            if "target_path" not in cross_copy_job_columns:
                cursor.execute("ALTER TABLE cross_copy_jobs ADD COLUMN target_path TEXT NOT NULL DEFAULT ''")
            if "source_is_dir" not in cross_copy_job_columns:
                # 0 = 复制单个文件，1 = 复制整个文件夹（一个任务一个文件夹）
                cursor.execute(
                    "ALTER TABLE cross_copy_jobs ADD COLUMN source_is_dir INTEGER NOT NULL DEFAULT 0"
                )
            if "resume_json" not in cross_copy_job_columns:
                # 断点续传状态（temp_path/size/sha1/md5/downloaded_bytes/upload），
                # 任务失败/取消/重启后继承本地已下载数据与 115 上传会话；'{}' = 无断点
                cursor.execute(
                    "ALTER TABLE cross_copy_jobs ADD COLUMN resume_json TEXT NOT NULL DEFAULT '{}'"
                )
            if "organize_state" not in cross_copy_job_columns:
                # 补源入库后整理状态：'' 不涉及 / pending 待整理 / running 整理中 /
                # done 已改名 / skipped 按开关不需要 / failed 整理失败（文件保持原名）
                cursor.execute(
                    "ALTER TABLE cross_copy_jobs ADD COLUMN organize_state TEXT NOT NULL DEFAULT ''"
                )
            if "organize_detail" not in cross_copy_job_columns:
                cursor.execute(
                    "ALTER TABLE cross_copy_jobs ADD COLUMN organize_detail TEXT NOT NULL DEFAULT ''"
                )
            if "progress_state" not in cross_copy_job_columns:
                # 补源落地后「回写订阅任务进度」的状态：'' 不涉及 / pending 待回写 /
                # running 回写中 / done 已回写 / skipped 无需回写 / failed 回写失败
                cursor.execute(
                    "ALTER TABLE cross_copy_jobs ADD COLUMN progress_state TEXT NOT NULL DEFAULT ''"
                )
            if "progress_detail" not in cross_copy_job_columns:
                cursor.execute(
                    "ALTER TABLE cross_copy_jobs ADD COLUMN progress_detail TEXT NOT NULL DEFAULT ''"
                )
            # 索引必须放在补列之后：老库这张表还没有 organize_state 时不能建
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_cross_copy_jobs_organize ON cross_copy_jobs(organize_state)"
            )
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_cross_copy_jobs_progress ON cross_copy_jobs(progress_state)"
            )
            cursor.execute("PRAGMA table_info(local_files)")
            local_file_columns = {str(row[1]) for row in cursor.fetchall()}
            if "scan_token" not in local_file_columns:
                cursor.execute("ALTER TABLE local_files ADD COLUMN scan_token TEXT NOT NULL DEFAULT ''")
            cursor.execute("PRAGMA table_info(monitor_dirs)")
            monitor_dir_columns = {str(row[1]) for row in cursor.fetchall()}
            if "needs_rescan" not in monitor_dir_columns:
                cursor.execute("ALTER TABLE monitor_dirs ADD COLUMN needs_rescan INTEGER NOT NULL DEFAULT 0")
            if "missing_confirmations" not in monitor_dir_columns:
                cursor.execute("ALTER TABLE monitor_dirs ADD COLUMN missing_confirmations INTEGER NOT NULL DEFAULT 0")
            if "entry_modified" not in monitor_dir_columns:
                cursor.execute("ALTER TABLE monitor_dirs ADD COLUMN entry_modified TEXT NOT NULL DEFAULT ''")
            cursor.execute("PRAGMA table_info(monitor_change_events)")
            monitor_change_columns = {str(row[1]) for row in cursor.fetchall()}
            if "processor_revision" not in monitor_change_columns:
                cursor.execute(
                    "ALTER TABLE monitor_change_events ADD COLUMN processor_revision INTEGER NOT NULL DEFAULT 0"
                )
            if "monitor_run_id" not in monitor_change_columns:
                cursor.execute(
                    "ALTER TABLE monitor_change_events ADD COLUMN monitor_run_id TEXT NOT NULL DEFAULT ''"
                )
            cursor.execute("PRAGMA table_info(scraper_job_actions)")
            scraper_action_columns = {str(row[1]) for row in cursor.fetchall()}
            if "file_size" not in scraper_action_columns:
                cursor.execute("ALTER TABLE scraper_job_actions ADD COLUMN file_size INTEGER NOT NULL DEFAULT 0")
            if "remote_modified" not in scraper_action_columns:
                cursor.execute("ALTER TABLE scraper_job_actions ADD COLUMN remote_modified TEXT NOT NULL DEFAULT ''")
            cursor.execute("PRAGMA table_info(resource_jobs)")
            job_columns = {str(row[1]) for row in cursor.fetchall()}
            if "extra_json" not in job_columns:
                cursor.execute("ALTER TABLE resource_jobs ADD COLUMN extra_json TEXT NOT NULL DEFAULT '{}'")
            if "inbox_task_name" not in job_columns:
                cursor.execute("ALTER TABLE resource_jobs ADD COLUMN inbox_task_name TEXT NOT NULL DEFAULT ''")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_local_files_scan_token ON local_files(scan_token)")
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_monitor_dirs_task_rescan
                ON monitor_dirs(task_name, needs_rescan, dir_rel_path)
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_monitor_change_events_task_status
                ON monitor_change_events(task_name, status, next_retry_at, id)
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_monitor_change_events_cleanup
                ON monitor_change_events(status, completed_at)
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_monitor_change_events_run
                ON monitor_change_events(monitor_run_id, task_name, status, id)
                """
            )
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_monitor_runs_list ON monitor_runs(parent_run_id, updated_at DESC)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_monitor_runs_task_status ON monitor_runs(task_name, status, updated_at DESC)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_monitor_run_events_run_category ON monitor_run_events(run_id, category, id)")
            # `subscription_runs` 建表之后才补的列，老库需要 ALTER 一次（CREATE TABLE IF NOT EXISTS 不会加列）。
            cursor.execute("PRAGMA table_info(subscription_runs)")
            subscription_run_columns = {str(row[1]) for row in cursor.fetchall()}
            if "hit_state" not in subscription_run_columns:
                cursor.execute("ALTER TABLE subscription_runs ADD COLUMN hit_state TEXT NOT NULL DEFAULT ''")
            # 列表默认按开始时间倒序翻页，游标用 (started_at, id) 做 keyset。
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_subscription_runs_started ON subscription_runs(started_at DESC, id DESC)"
            )
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_subscription_runs_task_started ON subscription_runs(task_name, started_at DESC)"
            )
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_subscription_runs_status_started ON subscription_runs(status, started_at DESC)"
            )
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_subscription_runs_hit_started ON subscription_runs(hit_state, started_at DESC)"
            )
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_subscription_run_events_run ON subscription_run_events(run_id, id)"
            )
            # `related_run_id` 不是 monitor_run_links 主键前缀，缺了它时列表查询会对每条
            # 运行记录整表扫描一遍子运行关联（实测 1.7 万条记录从 0.9ms 变成 137ms）。
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_monitor_run_links_related ON monitor_run_links(related_run_id, relation)"
            )
            cursor.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_resource_items_link ON resource_items(link_url) WHERE link_url <> ''"
            )
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_resource_items_message_url ON resource_items(message_url) WHERE message_url <> ''")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_resource_items_title_source ON resource_items(title, source_name, id DESC)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_resource_items_created_at ON resource_items(created_at DESC)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_resource_items_published_created ON resource_items(published_at DESC, created_at DESC, id DESC)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_resource_items_source_type ON resource_items(source_type)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_resource_items_channel_name ON resource_items(channel_name)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_resource_items_source_channel ON resource_items(source_type, channel_name)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_resource_items_source_channel_created ON resource_items(source_type, channel_name, created_at DESC, id DESC)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_resource_items_status ON resource_items(status)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_resource_items_status_created ON resource_items(status, created_at DESC, id DESC)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_resource_jobs_created_at ON resource_jobs(created_at DESC)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_resource_jobs_status ON resource_jobs(status)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_resource_jobs_status_id ON resource_jobs(status, id DESC)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_subscription_state_status ON subscription_task_state(status)")
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_subscription_channel_watermarks_updated_at "
                "ON subscription_channel_search_watermarks(updated_at DESC)"
            )
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_subscription_channel_support_updated_at "
                "ON subscription_channel_support_stats(updated_at DESC)"
            )
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_subscription_matches_task ON subscription_matches(task_name, matched_at DESC)")
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_subscription_episode_ledger_task_status ON subscription_episode_ledger(task_name, status)"
            )
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_share_entries_cache_expires_at ON share_entries_cache(expires_at)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_share_entries_cache_share_cid ON share_entries_cache(share_code, cid)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_notification_dedupe_expires_at ON notification_dedupe(expires_at)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_notification_dedupe_scene ON notification_dedupe(scene, task_name)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_scraper_jobs_created_at ON scraper_jobs(created_at DESC)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_scraper_jobs_status ON scraper_jobs(status)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_scraper_job_actions_job ON scraper_job_actions(job_id, action_index)")
            cursor.execute(
                """
                SELECT id, last_seen_at, extra_json
                FROM resource_items
                WHERE last_seen_at LIKE '{%' AND extra_json NOT LIKE '{%'
                """
            )
            for row in cursor.fetchall():
                row_id = int(row[0] or 0)
                legacy_extra_raw = str(row[1] or "").strip()
                last_seen_raw = str(row[2] or "").strip()
                legacy_extra = safe_json_loads(legacy_extra_raw, {})
                if not isinstance(legacy_extra, dict):
                    continue
                if not any(str(legacy_extra.get(key, "") or "").strip() for key in ("cover_url", "source_post_id", "source_url")):
                    continue
                cursor.execute(
                    "UPDATE resource_items SET last_seen_at = ?, extra_json = ? WHERE id = ?",
                    (last_seen_raw or now_text(), legacy_extra_raw, row_id),
                )
            conn.commit()
        finally:
            conn.close()
        _DB_ENSURED = True


def open_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30)
    _configure_connection(conn)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def db_connection() -> Generator[sqlite3.Connection, None, None]:
    ensure_db()
    conn = open_db()
    try:
        yield conn
    finally:
        conn.close()
