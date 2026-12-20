"""阿里云盘网页版扫码登录（app/providers/aliyun_qr.py + 设置路由）测试。"""
import asyncio
import base64
import json
import types
import unittest
from unittest import mock

from app import core as app_core
from app.providers import aliyun_qr
from app.routes import settings as settings_routes


def _biz_ext(payload):
    raw = json.dumps(payload, ensure_ascii=False).encode("gbk")
    return base64.b64encode(raw).decode("ascii")


class AliyunQrProviderTest(unittest.TestCase):
    def test_create_session_parses_data_and_prefers_alipan_host(self):
        resp = {
            "content": {
                "data": {
                    "t": 1797790524083,
                    "ck": "ck123",
                    "codeContent": "https://passport.aliyundrive.com/qrcodeCheck.htm?lgToken=x",
                },
                "status": 0,
            }
        }
        with mock.patch.object(aliyun_qr, "http_request_json", return_value=resp) as mocked:
            session = aliyun_qr.create_aliyun_qr_session()
        self.assertEqual(session["host"], "https://passport.alipan.com")
        self.assertEqual(session["t"], "1797790524083")
        self.assertEqual(session["ck"], "ck123")
        self.assertTrue(session["code_content"].startswith("https://passport.aliyundrive.com/"))
        called_url = mocked.call_args[0][0]
        self.assertIn("/newlogin/qrcode/generate.do?", called_url)
        self.assertIn("appName=aliyun_drive", called_url)
        self.assertIn("fromSite=52", called_url)
        self.assertIn("appEntrance=web", called_url)
        self.assertIn("_bx-v=2.0.31", called_url)

    def test_create_session_falls_back_to_aliyundrive_host(self):
        resp = {"content": {"data": {"t": "t2", "ck": "ck2", "codeContent": "https://x/qr"}}}
        calls = []

        def fake_get(url, **kwargs):
            calls.append(url)
            if "passport.alipan.com" in url:
                raise RuntimeError("connection reset")
            return resp

        with mock.patch.object(aliyun_qr, "http_request_json", side_effect=fake_get):
            session = aliyun_qr.create_aliyun_qr_session()
        self.assertEqual(session["host"], "https://passport.aliyundrive.com")
        self.assertEqual(len(calls), 2)

    def test_create_session_raises_when_payload_incomplete(self):
        with mock.patch.object(aliyun_qr, "http_request_json", return_value={"content": {"data": {"t": "t"}}}):
            with self.assertRaises(RuntimeError) as ctx:
                aliyun_qr.create_aliyun_qr_session()
        self.assertIn("获取二维码失败", str(ctx.exception))

    def test_query_status_maps_waiting_and_scanned(self):
        for raw, expected in (("NEW", "waiting"), ("SCANED", "scanned"), ("EXPIRED", "expired"), ("CANCELED", "canceled")):
            resp = {"content": {"data": {"qrCodeStatus": raw}}}
            with mock.patch.object(aliyun_qr, "http_request_form_json", return_value=resp) as mocked:
                result = aliyun_qr.query_aliyun_qr_status("t1", "ck1", "https://passport.aliyundrive.com")
            self.assertEqual(result, {"status": expected})
            url, form = mocked.call_args[0][0], mocked.call_args[0][1]
            self.assertTrue(url.startswith("https://passport.aliyundrive.com/newlogin/qrcode/query.do?"))
            self.assertEqual(form["t"], "t1")
            self.assertEqual(form["ck"], "ck1")
            self.assertEqual(form["appName"], "aliyun_drive")
            self.assertEqual(form["fromSite"], "52")

    def test_query_status_confirmed_decodes_gbk_biz_ext(self):
        biz = _biz_ext({
            "pds_login_result": {
                "refreshToken": "web-refresh-token-123",
                "nickName": "仙人",
                "accessToken": "at",
            }
        })
        resp = {"content": {"data": {"qrCodeStatus": "CONFIRMED", "bizExt": biz}}}
        with mock.patch.object(aliyun_qr, "http_request_form_json", return_value=resp):
            result = aliyun_qr.query_aliyun_qr_status("t1", "ck1")
        self.assertEqual(result["status"], "confirmed")
        self.assertEqual(result["refresh_token"], "web-refresh-token-123")
        self.assertEqual(result["nickname"], "仙人")

    def test_query_status_confirmed_without_refresh_token_raises(self):
        resp = {"content": {"data": {"qrCodeStatus": "CONFIRMED", "bizExt": _biz_ext({"pds_login_result": {}})}}}
        with mock.patch.object(aliyun_qr, "http_request_form_json", return_value=resp):
            with self.assertRaises(RuntimeError) as ctx:
                aliyun_qr.query_aliyun_qr_status("t1", "ck1")
        self.assertIn("refresh_token", str(ctx.exception))

    def test_query_status_unknown_and_invalid_args(self):
        resp = {"content": {"data": {"qrCodeStatus": "SOMETHING"}}}
        with mock.patch.object(aliyun_qr, "http_request_form_json", return_value=resp):
            result = aliyun_qr.query_aliyun_qr_status("t1", "ck1")
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["raw_status"], "SOMETHING")
        with self.assertRaises(RuntimeError):
            aliyun_qr.query_aliyun_qr_status("", "ck1")

    def test_normalize_host_rejects_unknown_domain(self):
        self.assertEqual(aliyun_qr.normalize_aliyun_qr_host("https://evil.example"), "https://passport.alipan.com")
        self.assertEqual(
            aliyun_qr.normalize_aliyun_qr_host("https://passport.aliyundrive.com/"),
            "https://passport.aliyundrive.com",
        )

    def test_decode_biz_ext_handles_dict_and_invalid_base64(self):
        self.assertEqual(aliyun_qr.decode_aliyun_qr_biz_ext({"pds_login_result": {"refreshToken": "x"}}), {"refreshToken": "x"})
        with self.assertRaises(RuntimeError):
            aliyun_qr.decode_aliyun_qr_biz_ext("%%%not-base64%%%")


class AliyunQrRoutesTest(unittest.IsolatedAsyncioTestCase):
    async def test_start_returns_qr_svg(self):
        session = {
            "host": "https://passport.alipan.com",
            "t": "t1",
            "ck": "ck1",
            "code_content": "https://passport.aliyundrive.com/qrcodeCheck.htm?lgToken=abc",
        }
        with mock.patch.object(settings_routes, "create_aliyun_qr_session", return_value=session):
            resp = await settings_routes.get_aliyun_qrcode_start(None)
        self.assertEqual(resp.status_code, 200)
        data = json.loads(resp.body)
        self.assertTrue(data["ok"])
        self.assertEqual(data["t"], "t1")
        self.assertEqual(data["ck"], "ck1")
        self.assertEqual(data["host"], "https://passport.alipan.com")
        self.assertTrue(data["qr_svg"].startswith("<svg"))

    async def test_start_returns_400_on_provider_error(self):
        with mock.patch.object(settings_routes, "create_aliyun_qr_session", side_effect=RuntimeError("接口不可用")):
            resp = await settings_routes.get_aliyun_qrcode_start(None)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("接口不可用", json.loads(resp.body)["error"])

    async def test_status_waiting_does_not_save(self):
        request = types.SimpleNamespace(query_params={"t": "t1", "ck": "ck1"})
        with mock.patch.object(settings_routes, "query_aliyun_qr_status", return_value={"status": "waiting"}), \
             mock.patch.object(settings_routes, "save_config") as save_mock:
            resp = await settings_routes.get_aliyun_qrcode_status(request)
        data = json.loads(resp.body)
        self.assertEqual(data["status"], "waiting")
        save_mock.assert_not_called()

    async def test_status_confirmed_saves_refresh_mode_and_resets_cache(self):
        request = types.SimpleNamespace(query_params={"t": "t1", "ck": "ck1", "host": "https://passport.alipan.com"})
        provider = mock.Mock()
        provider.probe_connectivity = mock.Mock(return_value=True)
        cfg = {
            "aliyun_refresh_token": "old",
            "aliyun_token_is_access": True,
            "aliyun_access_expires_at": 999,
        }
        saved = {}

        def fake_save(next_cfg):
            saved.update(next_cfg)

        qr_result = {"status": "confirmed", "refresh_token": "web-rt-new", "nickname": "仙人"}
        with mock.patch.object(settings_routes, "query_aliyun_qr_status", return_value=qr_result), \
             mock.patch.object(settings_routes, "get_config", return_value=cfg), \
             mock.patch.object(settings_routes, "save_config", side_effect=fake_save), \
             mock.patch.object(settings_routes, "_get_provider_or_none", return_value=provider), \
             mock.patch.object(settings_routes, "mark_cookie_health_checking"), \
             mock.patch.object(settings_routes, "submit_background"):
            resp = await settings_routes.get_aliyun_qrcode_status(request)
        data = json.loads(resp.body)
        self.assertTrue(data["ok"])
        self.assertEqual(data["status"], "confirmed")
        self.assertTrue(data["probe_ok"])
        self.assertEqual(data["nickname"], "仙人")
        self.assertEqual(saved["aliyun_refresh_token"], "web-rt-new")
        self.assertFalse(saved["aliyun_token_is_access"])
        self.assertEqual(saved["aliyun_access_expires_at"], 0)
        self.assertTrue(saved["provider_enabled"]["aliyun"])
        provider.reset_auth_cache.assert_called_once()
        provider.probe_connectivity.assert_called_once_with("web-rt-new")

    async def test_status_requires_t_and_ck(self):
        request = types.SimpleNamespace(query_params={"t": "", "ck": ""})
        resp = await settings_routes.get_aliyun_qrcode_status(request)
        data = json.loads(resp.body)
        self.assertFalse(data["ok"])
        self.assertIn("缺少", data["error"])


class AliyunPastedTokenModeTest(unittest.TestCase):
    def test_enable_aliyun_provider_preserves_other_switches(self):
        cfg = {"provider_enabled": {"115": True, "quark": False, "aliyun": False}}
        settings_routes._enable_aliyun_provider(cfg)
        self.assertEqual(
            cfg["provider_enabled"],
            {"115": True, "quark": False, "aliyun": True},
        )

    def test_legacy_configured_token_migrates_aliyun_enabled_once(self):
        legacy = app_core.normalize_config({
            "aliyun_refresh_token": "web-refresh-token",
            "provider_enabled": {"115": True, "quark": True, "aliyun": False},
        })
        self.assertTrue(legacy["provider_enabled"]["aliyun"])
        self.assertTrue(legacy["aliyun_provider_enabled_migrated"])

        # 迁移标记落盘后，用户手动关掉开关不会被再次改回启用
        turned_off = app_core.normalize_config({
            "aliyun_refresh_token": "web-refresh-token",
            "aliyun_provider_enabled_migrated": True,
            "provider_enabled": {"115": True, "quark": True, "aliyun": False},
        })
        self.assertFalse(turned_off["provider_enabled"]["aliyun"])

    def test_refresh_token_clears_access_mode_and_expiry(self):
        cfg = {"aliyun_token_is_access": True, "aliyun_access_expires_at": 999}
        pasted = settings_routes._apply_aliyun_pasted_token_mode(
            cfg, {"aliyun_refresh_token": "0123456789abcdef0123456789abcdef"}
        )
        self.assertTrue(pasted)
        self.assertFalse(cfg["aliyun_token_is_access"])
        self.assertEqual(cfg["aliyun_access_expires_at"], 0)

    def test_jwt_pasted_switches_to_access_mode(self):
        cfg = {"aliyun_token_is_access": False, "aliyun_access_expires_at": 0}
        pasted = settings_routes._apply_aliyun_pasted_token_mode(
            cfg, {"aliyun_refresh_token": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ4In0.sig"}
        )
        self.assertTrue(pasted)
        self.assertTrue(cfg["aliyun_token_is_access"])
        self.assertGreater(cfg["aliyun_access_expires_at"], 0)

    def test_blank_paste_leaves_config_untouched(self):
        cfg = {"aliyun_token_is_access": True, "aliyun_access_expires_at": 999}
        pasted = settings_routes._apply_aliyun_pasted_token_mode(cfg, {"aliyun_refresh_token": "  "})
        self.assertFalse(pasted)
        self.assertTrue(cfg["aliyun_token_is_access"])
        self.assertEqual(cfg["aliyun_access_expires_at"], 999)

    def test_reset_helper_swallows_provider_errors(self):
        provider = mock.Mock()
        provider.reset_auth_cache.side_effect = RuntimeError("boom")
        with mock.patch.object(settings_routes, "_get_provider_or_none", return_value=provider):
            settings_routes._reset_aliyun_provider_auth_cache()
        provider.reset_auth_cache.assert_called_once()
        with mock.patch.object(settings_routes, "_get_provider_or_none", return_value=None):
            settings_routes._reset_aliyun_provider_auth_cache()


class AliyunSaveSettingsModeSwitchTest(unittest.IsolatedAsyncioTestCase):
    async def test_save_settings_pasting_refresh_token_switches_web_mode(self):
        current = {
            "aliyun_refresh_token": "old-token",
            "aliyun_token_is_access": True,
            "aliyun_access_expires_at": 12345,
        }
        provider = mock.Mock()
        saved_cfg = {}

        class _Req:
            async def json(self):
                return {"aliyun_refresh_token": "web-refresh-token-abc"}

        def fake_get():
            return dict(saved_cfg) if saved_cfg else dict(current)

        def fake_save(next_cfg):
            saved_cfg.clear()
            saved_cfg.update(next_cfg)

        with mock.patch.object(settings_routes, "get_config", side_effect=fake_get), \
             mock.patch.object(settings_routes, "save_config", side_effect=fake_save), \
             mock.patch.object(settings_routes, "_get_provider_or_none", return_value=provider), \
             mock.patch.object(settings_routes, "apply_cross_copy_runtime_config"), \
             mock.patch.object(settings_routes, "get_enabled_cookie_health_providers", return_value=[]), \
             mock.patch.object(settings_routes, "build_cookie_health_payload", return_value={}), \
             mock.patch.object(settings_routes, "schedule_ui_state_push"), \
             mock.patch.object(settings_routes, "submit_background"):
            result = await settings_routes.save_settings_endpoint(_Req())

        self.assertTrue(result["ok"])
        self.assertEqual(saved_cfg["aliyun_refresh_token"], "web-refresh-token-abc")
        self.assertFalse(saved_cfg["aliyun_token_is_access"])
        self.assertEqual(saved_cfg["aliyun_access_expires_at"], 0)
        provider.reset_auth_cache.assert_called_once()


if __name__ == "__main__":
    unittest.main()
