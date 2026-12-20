"""阿里云盘网页版扫码登录（换取支持分享转存的网页会话 refresh_token）。

接口是阿里云盘网页登录页使用的 passport newlogin 内部接口（非开放平台 OAuth）：
    1. GET  {passport}/newlogin/qrcode/generate.do -> content.data{t, ck, codeContent}
    2. POST {passport}/newlogin/qrcode/query.do    -> qrCodeStatus
       NEW(等待扫码) / SCANED(已扫码) / CONFIRMED(已确认) / EXPIRED / CANCELED
    3. CONFIRMED 时 content.data.bizExt 为 base64(GBK JSON)：
       {"pds_login_result": {"refreshToken": "...", "nickName": "..."}}
       取出 refreshToken 即网页会话凭证，保存后走 api.alipan.com 网页端点，
       支持分享转存且能自动刷新（官方 OAuth 扫码拿到的 30 天 access_token
       只能在开放平台读写自己的文件，不能转存他人分享）。

passport.aliyundrive.com 与 passport.alipan.com 是同一套网关，按顺序尝试；
一旦在某个域名生成二维码，后续状态轮询必须回到同一个域名（t/ck 与域名绑）。
接口属于非官方，失败时设置页可回退手动粘贴 refresh_token。
"""
import base64
import json
from typing import Any, Dict
from urllib.parse import urlencode

from ..http_utils import http_request_form_json, http_request_json


ALIYUN_PASSPORT_HOSTS = (
    "https://passport.alipan.com",
    "https://passport.aliyundrive.com",
)

_ALIYUN_QR_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/128.0 Safari/537.36"
)

_GENERATE_PATH = "/newlogin/qrcode/generate.do"
_QUERY_PATH = "/newlogin/qrcode/query.do"

_STATUS_MAP = {
    "NEW": "waiting",
    "SCANED": "scanned",
    "CONFIRMED": "confirmed",
    "EXPIRED": "expired",
    "CANCELED": "canceled",
}


def _qr_headers() -> Dict[str, str]:
    return {
        "User-Agent": _ALIYUN_QR_UA,
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://www.alipan.com/",
    }


def normalize_aliyun_qr_host(host: Any) -> str:
    """只允许已知 passport 域名，非法值回落到首选域名。"""
    value = str(host or "").strip().rstrip("/")
    return value if value in ALIYUN_PASSPORT_HOSTS else ALIYUN_PASSPORT_HOSTS[0]


def _extract_content_data(resp: Any) -> Dict[str, Any]:
    if not isinstance(resp, dict):
        return {}
    content = resp.get("content")
    if not isinstance(content, dict):
        return {}
    data = content.get("data")
    return data if isinstance(data, dict) else {}


def create_aliyun_qr_session() -> Dict[str, str]:
    """第一步：生成扫码会话，返回 host/t/ck 与待编码成二维码的 codeContent。"""
    params = {
        "appName": "aliyun_drive",
        "fromSite": "52",
        "appEntrance": "web",
        "_csrf_token": "",
        "umidToken": "",
        "isMobile": "false",
        "lang": "zh_CN",
        "returnUrl": "",
        "hsiz": "",
        "bizParams": "",
        "_bx-v": "2.0.31",
    }
    last_error = ""
    for host in ALIYUN_PASSPORT_HOSTS:
        url = f"{host}{_GENERATE_PATH}?{urlencode(params)}"
        try:
            resp = http_request_json(url, timeout=12, extra_headers=_qr_headers())
        except Exception as exc:
            last_error = str(exc)
            continue
        data = _extract_content_data(resp)
        t = str(data.get("t", "") or "").strip()
        ck = str(data.get("ck", "") or "").strip()
        code_content = str(data.get("codeContent", "") or "").strip()
        if t and ck and code_content:
            return {"host": host, "t": t, "ck": ck, "code_content": code_content}
        last_error = str(resp.get("message", "") or "接口返回缺少 t/ck/codeContent").strip()
    raise RuntimeError(
        "阿里云盘网页版扫码接口获取二维码失败"
        + (f"：{last_error}" if last_error else "，请稍后重试或改用手动粘贴 refresh_token")
    )


def decode_aliyun_qr_biz_ext(raw: Any) -> Dict[str, Any]:
    """解码 CONFIRMED 时的 bizExt：base64 -> GBK JSON -> pds_login_result。"""
    if isinstance(raw, dict):
        payload = raw
    else:
        text = str(raw or "").strip()
        if not text:
            return {}
        try:
            decoded = base64.b64decode(text + "=" * (-len(text) % 4))
        except Exception as exc:
            raise RuntimeError(f"阿里云盘扫码结果解码失败：{exc}") from None
        try:
            parsed_text = decoded.decode("gbk")
        except UnicodeDecodeError:
            parsed_text = decoded.decode("utf-8", errors="ignore")
        try:
            payload = json.loads(parsed_text)
        except Exception as exc:
            raise RuntimeError(f"阿里云盘扫码结果格式异常：{exc}") from None
    if not isinstance(payload, dict):
        return {}
    result = payload.get("pds_login_result")
    return result if isinstance(result, dict) else payload


def query_aliyun_qr_status(t: Any, ck: Any, host: Any = "") -> Dict[str, Any]:
    """第二步：轮询扫码状态；确认后顺带解出网页版 refresh_token。

    返回形如 {"status": "waiting|scanned|expired|canceled|unknown"}；
    确认时额外带 refresh_token / nickname。
    """
    token_t = str(t or "").strip()
    token_ck = str(ck or "").strip()
    if not token_t or not token_ck:
        raise RuntimeError("缺少二维码参数")
    base_host = normalize_aliyun_qr_host(host)
    url = (
        f"{base_host}{_QUERY_PATH}?"
        f"appName=aliyun_drive&fromSite=52&_bx-v=2.0.31"
    )
    form = {
        "t": token_t,
        "ck": token_ck,
        "appName": "aliyun_drive",
        "appEntrance": "web",
        "isMobile": "false",
        "lang": "zh_CN",
        "returnUrl": "",
        "fromSite": "52",
        "bizParams": "",
        "navlanguage": "zh-CN",
        "navPlatform": "MacIntel",
    }
    resp = http_request_form_json(url, form, timeout=12, extra_headers=_qr_headers())
    data = _extract_content_data(resp)
    raw_status = str(data.get("qrCodeStatus", "") or "").strip().upper()
    status = _STATUS_MAP.get(raw_status, "unknown")
    result: Dict[str, Any] = {"status": status}
    if status != "confirmed":
        if raw_status and status == "unknown":
            result["raw_status"] = raw_status
        return result
    login_result = decode_aliyun_qr_biz_ext(data.get("bizExt", ""))
    refresh_token = str(login_result.get("refreshToken", "") or "").strip()
    if not refresh_token:
        raise RuntimeError("阿里云盘扫码已确认但未返回 refresh_token，请重新扫码")
    result["refresh_token"] = refresh_token
    result["nickname"] = str(
        login_result.get("nickName", "") or login_result.get("nickname", "") or ""
    ).strip()
    return result
