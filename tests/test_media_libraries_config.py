"""影视库列表（media_libraries）配置层测试。

覆盖：老单库配置迁移、删空列表不复活、id 稳定性、库密码下发与保存保留、
桥上游取第一个启用且完整的库。
"""

import unittest
from unittest import mock

from app import core
from app.config_runtime import build_public_settings_payload, merge_settings_preserve_sensitive
from app.services import emby_bridge as bridge


class NormalizeMediaLibrariesTest(unittest.TestCase):
    def test_migrates_legacy_single_library(self):
        cfg = {
            "emby_bridge_upstream": "http://192.168.0.2:8021/",
            "emby_bridge_username": "media",
            "emby_bridge_password": "secret",
        }
        libs = core.normalize_media_libraries(None, cfg)
        self.assertEqual(len(libs), 1)
        lib = libs[0]
        self.assertEqual(lib["type"], "jys")
        self.assertEqual(lib["name"], "极影视")
        self.assertEqual(lib["upstream"], "http://192.168.0.2:8021")
        self.assertEqual(lib["username"], "media")
        self.assertTrue(lib["enabled"])

    def test_legacy_migration_id_is_stable(self):
        cfg = {"emby_bridge_upstream": "http://a", "emby_bridge_username": "u", "emby_bridge_password": "p"}
        first = core.normalize_media_libraries(None, cfg)[0]["id"]
        second = core.normalize_media_libraries(None, cfg)[0]["id"]
        self.assertEqual(first, second)

    def test_empty_list_does_not_resurrect_legacy(self):
        cfg = {"emby_bridge_upstream": "http://a", "emby_bridge_username": "u", "emby_bridge_password": "p"}
        self.assertEqual(core.normalize_media_libraries([], cfg), [])

    def test_item_fields_are_normalized(self):
        libs = core.normalize_media_libraries([
            {"upstream": "192.168.0.9:8021/", "username": " u ", "type": "bogus"},
            {"id": "keep-me", "name": "  飞牛  ", "type": "FNOS", "upstream": "http://fn:5666/emby", "enabled": False},
        ])
        self.assertEqual(len(libs), 2)
        self.assertEqual(libs[0]["upstream"], "http://192.168.0.9:8021")
        self.assertEqual(libs[0]["type"], "emby")
        self.assertEqual(libs[0]["name"], "Emby")
        self.assertEqual(libs[0]["username"], "u")
        self.assertEqual(libs[1]["id"], "keep-me")
        self.assertEqual(libs[1]["name"], "飞牛")
        self.assertEqual(libs[1]["type"], "fnos")
        self.assertEqual(libs[1]["upstream"], "http://fn:5666/emby")
        self.assertFalse(libs[1]["enabled"])

    def test_duplicate_ids_get_unique_suffix(self):
        libs = core.normalize_media_libraries([
            {"id": "same", "upstream": "http://a", "username": "u", "password": "p"},
            {"id": "same", "upstream": "http://b", "username": "u", "password": "p"},
        ])
        self.assertNotEqual(libs[0]["id"], libs[1]["id"])

    def test_normalize_config_keeps_list_type(self):
        cfg = core.normalize_config({
            "media_libraries": [
                {"id": "lib1", "name": "极影视", "type": "jys", "upstream": "http://a", "username": "u", "password": "p"},
            ]
        })
        self.assertIsInstance(cfg["media_libraries"], list)
        self.assertEqual(cfg["media_libraries"][0]["id"], "lib1")


class MediaLibrarySecretTest(unittest.TestCase):
    def test_public_payload_masks_passwords(self):
        cfg = {
            "media_libraries": [
                {"id": "a", "name": "A", "type": "jys", "upstream": "http://a", "username": "u", "password": "p1"},
                {"id": "b", "name": "B", "type": "emby", "upstream": "http://b", "username": "u", "password": ""},
            ]
        }
        payload = build_public_settings_payload(cfg)
        by_id = {lib["id"]: lib for lib in payload["media_libraries"]}
        self.assertEqual(by_id["a"]["password"], "")
        self.assertTrue(by_id["a"]["password_configured"])
        self.assertFalse(by_id["b"]["password_configured"])

    def test_public_payload_does_not_mutate_source(self):
        cfg = {"media_libraries": [
            {"id": "a", "upstream": "http://a", "username": "u", "password": "p1"},
        ]}
        build_public_settings_payload(cfg)
        self.assertEqual(cfg["media_libraries"][0]["password"], "p1")

    def test_save_keeps_password_by_id(self):
        current = {"media_libraries": [
            {"id": "a", "upstream": "http://a", "username": "u", "password": "saved"},
        ]}
        merged = merge_settings_preserve_sensitive(current, {"media_libraries": [
            {"id": "a", "upstream": "http://new", "username": "u2", "password": ""},
        ]})
        self.assertEqual(merged["media_libraries"][0]["password"], "saved")
        self.assertEqual(merged["media_libraries"][0]["upstream"], "http://new")

    def test_save_new_library_with_blank_password_stays_blank(self):
        merged = merge_settings_preserve_sensitive({}, {"media_libraries": [
            {"id": "new", "upstream": "http://n", "username": "u", "password": ""},
        ]})
        self.assertEqual(merged["media_libraries"][0]["password"], "")


class BridgeSettingsFromLibrariesTest(unittest.TestCase):
    def test_uses_first_enabled_complete_library(self):
        cfg = {"media_libraries": [
            {"id": "off", "name": "关闭的库", "upstream": "http://off", "username": "u", "password": "p", "enabled": False},
            {"id": "incomplete", "name": "没密码", "upstream": "http://x", "username": "u", "password": "", "enabled": True},
            {"id": "good", "name": "极影视", "upstream": "http://good", "username": "u", "password": "p", "enabled": True},
        ], "emby_bridge_enabled": True, "emby_bridge_allow_public": True}
        with mock.patch.object(bridge, "get_config", return_value=cfg):
            settings = bridge._bridge_settings()
        self.assertTrue(settings["enabled"])
        self.assertEqual(settings["upstream"], "http://good")
        self.assertEqual(settings["library_id"], "good")
        self.assertEqual(settings["library_name"], "极影视")
        self.assertTrue(settings["allow_public"])

    def test_no_usable_library_leaves_upstream_empty(self):
        with mock.patch.object(bridge, "get_config", return_value={"media_libraries": [], "emby_bridge_enabled": True}):
            settings = bridge._bridge_settings()
        self.assertEqual(settings["upstream"], "")
        self.assertFalse(bridge.bridge_configured(settings))


if __name__ == "__main__":
    unittest.main()
