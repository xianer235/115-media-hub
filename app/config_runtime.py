from typing import Any, Dict, Iterable, List, Tuple


# 非 provider 相关的敏感 key
_STATIC_SENSITIVE_KEYS: Tuple[str, ...] = (
    "password",
    "notify_wecom_webhook",
    "notify_wecom_app_secret",
    "tmdb_api_key",
    "ai_match_api_key",
    "pansou_password",
    "pansou_token",
    "webhook_secret",
    "servarr_api_key",
    "emby_bridge_password",
)


def _build_sensitive_setting_keys() -> List[str]:
    keys: List[str] = list(_STATIC_SENSITIVE_KEYS)
    try:
        from .providers.registry import list_all as _list_all_providers
        for p in _list_all_providers():
            for ck in p.config_keys:
                if ck and ck not in keys:
                    keys.append(ck)
    except Exception:
        keys.extend(["cookie_115", "cookie_quark"])
    return keys


def _get_sensitive_keys() -> List[str]:
    return _build_sensitive_setting_keys()


# 已加密 / 内部派生、无法按明文回显的敏感 key：
# - password 存的是登录密码哈希，回显哈希既无用又泄露信息，只能重设；
# - pansou_token 是运行时从账号密码换取的 JWT，不是用户配置项。
_NON_REVEALABLE_SECRET_KEYS: Tuple[str, ...] = (
    "password",
    "pansou_token",
)


def _is_blank_secret_value(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return str(value).strip() == ""
    return False


def _merge_media_library_secrets(existing: Any, incoming: Any) -> Any:
    """影视库列表里的密码：提交时留空表示「沿用已保存的那份」，按 id 匹配。

    库列表是结构化配置，不走 ``sensitive_keys`` 那套「整键留空则跳过」的逻辑，
    否则用户只改地址、不动密码时会把密码冲掉。
    """
    if not isinstance(incoming, list):
        return incoming
    current = existing if isinstance(existing, list) else []
    saved_passwords = {
        str(item.get("id") or ""): str(item.get("password") or "")
        for item in current
        if isinstance(item, dict)
    }
    merged_items: List[Any] = []
    for item in incoming:
        if not isinstance(item, dict):
            continue
        entry = dict(item)
        if _is_blank_secret_value(entry.get("password")):
            saved = saved_passwords.get(str(entry.get("id") or ""))
            if saved:
                entry["password"] = saved
        merged_items.append(entry)
    return merged_items


def _mask_media_library_secrets(source: Dict[str, Any]) -> None:
    """下发给前端前清空每个库的密码，只留「是否已配置」标记。"""
    libraries = source.get("media_libraries")
    if not isinstance(libraries, list):
        return
    masked: List[Any] = []
    for item in libraries:
        if not isinstance(item, dict):
            continue
        entry = dict(item)
        entry["password_configured"] = bool(str(item.get("password") or "").strip())
        entry["password"] = ""
        masked.append(entry)
    source["media_libraries"] = masked


def merge_settings_preserve_sensitive(
    existing: Dict[str, Any],
    incoming: Dict[str, Any],
    sensitive_keys: Iterable[str] = None,
) -> Dict[str, Any]:
    if sensitive_keys is None:
        sensitive_keys = _get_sensitive_keys()
    current = existing if isinstance(existing, dict) else {}
    payload = incoming if isinstance(incoming, dict) else {}
    sensitive_key_set = set(sensitive_keys)

    merged = {**current}
    for key, value in payload.items():
        if key == "media_libraries":
            merged[key] = _merge_media_library_secrets(current.get("media_libraries"), value)
            continue
        if key in sensitive_key_set and _is_blank_secret_value(value):
            continue
        merged[key] = value
    return merged


def build_public_settings_payload(
    cfg: Dict[str, Any],
    sensitive_keys: Iterable[str] = None,
) -> Dict[str, Any]:
    if sensitive_keys is None:
        sensitive_keys = _get_sensitive_keys()
    from .core import build_cookie_health_payload

    source = cfg if isinstance(cfg, dict) else {}
    safe_payload = {**source}
    meta: Dict[str, bool] = {}
    for key in sensitive_keys:
        value = str(source.get(key, "") or "").strip()
        meta[key] = bool(value)
        if key in safe_payload:
            safe_payload[key] = ""
    safe_payload["sensitive_configured"] = meta
    safe_payload["cookie_health"] = build_cookie_health_payload(source)
    _mask_media_library_secrets(safe_payload)
    return safe_payload


class SecretNotRevealableError(PermissionError):
    """该敏感项不能回显明文（例如已哈希存储的管理密码）。"""


def read_sensitive_setting(
    cfg: Dict[str, Any],
    key: str,
    *,
    library_id: str = "",
    sensitive_keys: Iterable[str] = None,
) -> str:
    """按字段名读取已保存的敏感配置明文（仅受鉴权的单项接口调用）。

    - 只允许 ``_get_sensitive_keys()`` 里的键，或结构化的
      ``media_library_password``（需带 ``library_id``）；
    - ``password`` 等不可回显的键抛 ``SecretNotRevealableError``；
    - 未知键抛 ``KeyError``，由路由层转成 404 / 403。
    """
    token = str(key or "").strip()
    source = cfg if isinstance(cfg, dict) else {}
    if token == "media_library_password":
        libraries = source.get("media_libraries")
        target_id = str(library_id or "").strip()
        if not target_id or not isinstance(libraries, list):
            raise KeyError(token)
        target = next(
            (
                item
                for item in libraries
                if isinstance(item, dict) and str(item.get("id") or "") == target_id
            ),
            None,
        )
        if target is None:
            raise KeyError(token)
        return str(target.get("password") or "")
    keys = list(sensitive_keys) if sensitive_keys is not None else _get_sensitive_keys()
    if token not in set(keys):
        raise KeyError(token)
    if token in _NON_REVEALABLE_SECRET_KEYS:
        raise SecretNotRevealableError("该项已加密存储，无法查看；如需更改请直接填写新值")
    return str(source.get(token, "") or "")
