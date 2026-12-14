"""设置页：敏感项按需查看 / 跨盘并发设置测试。

覆盖：
1. `config_runtime.read_sensitive_setting` 白名单、不可回显项、库密码结构化读取；
2. `GET /settings/secret/{key}` 的 200 / 403 / 404 与 `library_id` 参数；
3. 跨盘并发配置归一化（夹取 1~8、默认 3 / 4、环境变量兜底）与运行时应用；
4. 设置页模板与 JS 关键接线（敏感项工具条、未保存提示、并发输入框）。
"""

import json
import os
import unittest
from pathlib import Path
from unittest import mock

from app import core
from app import config_runtime
from app.routes import settings as settings_routes
from app.services import cross_cloud_copy as xcc
from app.services import cross_copy_jobs as ccj


ROOT = Path(__file__).resolve().parents[1]


class FakeRequest:
    def __init__(self, query=None):
        self.query_params = query or {}


class ReadSensitiveSettingTest(unittest.TestCase):
    def test_allowed_sensitive_key_returns_plaintext(self):
        cfg = {"webhook_secret": "whsec-123", "tmdb_api_key": "tmdb-key"}
        self.assertEqual(config_runtime.read_sensitive_setting(cfg, "webhook_secret"), "whsec-123")
        self.assertEqual(config_runtime.read_sensitive_setting(cfg, "tmdb_api_key"), "tmdb-key")

    def test_password_and_derived_token_are_not_revealable(self):
        cfg = {"password": "hashed-value", "pansou_token": "jwt-token"}
        for key in ("password", "pansou_token"):
            with self.subTest(key=key):
                with self.assertRaises(config_runtime.SecretNotRevealableError):
                    config_runtime.read_sensitive_setting(cfg, key)

    def test_unknown_key_raises_key_error(self):
        with self.assertRaises(KeyError):
            config_runtime.read_sensitive_setting({}, "not_a_real_key")

    def test_media_library_password_requires_matching_library_id(self):
        cfg = {
            "media_libraries": [
                {"id": "lib-a", "password": "pw-a"},
                {"id": "lib-b", "password": "pw-b"},
            ]
        }
        self.assertEqual(
            config_runtime.read_sensitive_setting(cfg, "media_library_password", library_id="lib-b"),
            "pw-b",
        )
        with self.assertRaises(KeyError):
            config_runtime.read_sensitive_setting(cfg, "media_library_password")
        with self.assertRaises(KeyError):
            config_runtime.read_sensitive_setting(cfg, "media_library_password", library_id="missing")
        with self.assertRaises(KeyError):
            config_runtime.read_sensitive_setting(
                {"media_libraries": "broken"}, "media_library_password", library_id="lib-a"
            )


class SettingSecretRouteTest(unittest.IsolatedAsyncioTestCase):
    async def _call(self, key, query=None, cfg=None):
        with mock.patch.object(settings_routes, "get_config", return_value=cfg or {}):
            response = await settings_routes.get_setting_secret(key, FakeRequest(query))
        body = json.loads(response.body.decode("utf-8"))
        return response, body

    async def test_returns_saved_secret(self):
        response, body = await self._call(
            "servarr_api_key", cfg={"servarr_api_key": "api-key-xyz"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["key"], "servarr_api_key")
        self.assertEqual(body["value"], "api-key-xyz")
        self.assertTrue(body["configured"])

    async def test_empty_secret_reports_not_configured(self):
        response, body = await self._call("tmdb_api_key", cfg={"tmdb_api_key": ""})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body["value"], "")
        self.assertFalse(body["configured"])

    async def test_hashed_password_is_forbidden(self):
        response, body = await self._call("password", cfg={"password": "hash"})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(body["ok"])

    async def test_unknown_key_is_not_found(self):
        response, body = await self._call("whatever", cfg={})
        self.assertEqual(response.status_code, 404)
        self.assertFalse(body["ok"])

    async def test_media_library_password_reads_by_library_id(self):
        cfg = {"media_libraries": [{"id": "lib-1", "password": "media-pw"}]}
        response, body = await self._call(
            "media_library_password", query={"library_id": "lib-1"}, cfg=cfg
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body["value"], "media-pw")
        self.assertTrue(body["configured"])

        response, _body = await self._call("media_library_password", query={}, cfg=cfg)
        self.assertEqual(response.status_code, 404)


class CrossCopyConcurrencyConfigTest(unittest.TestCase):
    def test_clamp_values(self):
        self.assertEqual(core.clamp_cross_copy_concurrency(None, 3), 3)
        self.assertEqual(core.clamp_cross_copy_concurrency("", 4), 4)
        self.assertEqual(core.clamp_cross_copy_concurrency("abc", 4), 4)
        self.assertEqual(core.clamp_cross_copy_concurrency(0, 3), 1)
        self.assertEqual(core.clamp_cross_copy_concurrency(-5, 3), 1)
        self.assertEqual(core.clamp_cross_copy_concurrency(99, 3), 8)
        self.assertEqual(core.clamp_cross_copy_concurrency("6", 3), 6)
        self.assertEqual(core.clamp_cross_copy_concurrency("5.9", 3), 5)

    def test_normalize_config_defaults_and_clamps(self):
        with mock.patch.dict(
            os.environ,
            {"CROSS_COPY_MAX_CONCURRENT": "", "CROSS_COPY_DOWNLOAD_PARALLEL": ""},
        ):
            defaults = core.normalize_config({})
            self.assertEqual(defaults["cross_copy_max_concurrent"], 3)
            self.assertEqual(defaults["cross_copy_download_parallel"], 4)
            clamped = core.normalize_config(
                {"cross_copy_max_concurrent": 99, "cross_copy_download_parallel": 0}
            )
            self.assertEqual(clamped["cross_copy_max_concurrent"], 8)
            self.assertEqual(clamped["cross_copy_download_parallel"], 1)

    def test_old_config_without_keys_falls_back_to_env(self):
        with mock.patch.dict(
            os.environ,
            {"CROSS_COPY_MAX_CONCURRENT": "6", "CROSS_COPY_DOWNLOAD_PARALLEL": "2"},
        ):
            cfg = core.normalize_config({})
            self.assertEqual(cfg["cross_copy_max_concurrent"], 6)
            self.assertEqual(cfg["cross_copy_download_parallel"], 2)
            explicit = core.normalize_config(
                {"cross_copy_max_concurrent": 4, "cross_copy_download_parallel": 5}
            )
            self.assertEqual(explicit["cross_copy_max_concurrent"], 4)
            self.assertEqual(explicit["cross_copy_download_parallel"], 5)

    def test_resolvers_prefer_settings_then_env(self):
        with mock.patch.dict(os.environ, {"CROSS_COPY_MAX_CONCURRENT": "7"}):
            self.assertEqual(ccj.resolve_configured_max_concurrent({"cross_copy_max_concurrent": 5}), 5)
            self.assertEqual(ccj.resolve_configured_max_concurrent({"cross_copy_max_concurrent": "bad"}), 7)
            self.assertEqual(ccj.resolve_configured_max_concurrent({}), 7)
        with mock.patch.dict(os.environ, {"CROSS_COPY_DOWNLOAD_PARALLEL": "6"}):
            self.assertEqual(
                xcc.resolve_configured_download_parallel({"cross_copy_download_parallel": 4}), 4
            )
            self.assertEqual(xcc.resolve_configured_download_parallel({"cross_copy_download_parallel": 0}), 6)
            self.assertEqual(xcc.resolve_configured_download_parallel({}), 6)

    def test_apply_runtime_config_updates_globals_and_schedules(self):
        original_max = ccj.MAX_CONCURRENT_JOBS
        original_parallel = xcc.DOWNLOAD_PARALLEL_WORKERS
        cfg = {"cross_copy_max_concurrent": 5, "cross_copy_download_parallel": 6}
        try:
            with mock.patch.object(ccj, "_schedule") as schedule_mock:
                resolved = ccj.apply_cross_copy_runtime_config(cfg)
            self.assertEqual(resolved, 5)
            self.assertEqual(ccj.MAX_CONCURRENT_JOBS, 5)
            self.assertEqual(xcc.DOWNLOAD_PARALLEL_WORKERS, 6)
            schedule_mock.assert_called_once()
        finally:
            ccj.MAX_CONCURRENT_JOBS = original_max
            xcc.DOWNLOAD_PARALLEL_WORKERS = original_parallel

    def test_apply_download_parallel_runtime_config(self):
        original_parallel = xcc.DOWNLOAD_PARALLEL_WORKERS
        try:
            self.assertEqual(xcc.apply_runtime_config({"cross_copy_download_parallel": 2}), 2)
            self.assertEqual(xcc.DOWNLOAD_PARALLEL_WORKERS, 2)
        finally:
            xcc.DOWNLOAD_PARALLEL_WORKERS = original_parallel


class SettingsSecretFrontendTest(unittest.TestCase):
    def test_settings_template_has_secret_tools_hooks_and_concurrency_inputs(self):
        html = (ROOT / "templates/partials/pages/settings.html").read_text(encoding="utf-8")
        for marker in (
            'id="settings-unsaved-hint"',
            'id="cross_copy_max_concurrent"',
            'id="cross_copy_download_parallel"',
            'id="webhook_secret"',
            'id="servarr_api_key"',
            'id="tmdb_api_key"',
        ):
            self.assertIn(marker, html)
        # 管理密码不可查看，所以不能出现它的显示按钮占位
        self.assertIn("管理密码只保存加密后的摘要", html)

    def test_settings_js_has_secret_viewer_and_dirty_tracking(self):
        index_js = (ROOT / "static/js/index.js").read_text(encoding="utf-8")
        for marker in (
            "function settingsSecretToolsHtml(",
            "function toggleSettingSecretVisibility(",
            "function copySettingSecret(",
            "function applySecretFieldDecorators(",
            "function resetAutoFilledSettingSecrets(",
            "/settings/secret/",
        ):
            self.assertIn(marker, index_js)
        settings_js = (ROOT / "static/js/modules/tabs/settings.js").read_text(encoding="utf-8")
        for marker in (
            "function markSettingsDirty(",
            "settings-unsaved-hint",
            "cfg.cross_copy_max_concurrent",
            "cfg.cross_copy_download_parallel",
        ):
            self.assertIn(marker, settings_js)


if __name__ == "__main__":
    unittest.main()
