"""文件管理「分享」：服务层校验、路由拦截与 115 创建分享的出站请求。

分享是只读操作（只生成链接，不改文件），所以这里不测监控同步，只测：
参数归一化、能力位拦截、各家提取码 / 有效期规则，以及 115 的 send + updateshare 两步。
"""

import unittest
from unittest import mock

from fastapi.testclient import TestClient

from app.core import require_auth
from app import core as app_core
from app.main import app
from app.providers import pan115, quark
from app.routes import scraper as scraper_routes
from app.services import scraper as scraper_service


class _FakeShareProvider:
    """只实现 create_scraper_share 需要的那几个方法。"""

    name = "115"
    label = "115网盘"
    supports_folder_browse = True
    supports_share_create = True
    share_expire_days = [1, 7, -1]
    share_code_length = 4
    share_custom_code = True
    share_allow_no_code = False

    def __init__(self):
        self.calls = []

    def is_configured(self, _cfg):
        return True

    def get_cookie(self, _cfg):
        return "ck-115"

    def create_share(self, cookie, entry_ids, *, expire_days=7, receive_code=""):
        self.calls.append(
            {
                "cookie": cookie,
                "ids": list(entry_ids),
                "days": expire_days,
                "code": receive_code,
            }
        )
        return {
            "share_code": "swtest",
            "share_url": "https://115.com/s/swtest",
            "receive_code": receive_code or "SWTE",
            "expires_at": 1791000000,
            "expire_days": expire_days,
        }


class CreateScraperShareTest(unittest.TestCase):
    def setUp(self):
        self.provider = _FakeShareProvider()
        patcher_provider = mock.patch.object(
            scraper_service, "get_provider_or_none", return_value=self.provider
        )
        patcher_config = mock.patch.object(scraper_service, "get_config", return_value={})
        patcher_provider.start()
        patcher_config.start()
        self.addCleanup(patcher_provider.stop)
        self.addCleanup(patcher_config.stop)

    def test_random_mode_generates_code_server_side(self):
        result = scraper_service.create_scraper_share("115", ["1", "2"], expire_days=7)

        self.assertTrue(result["ok"])
        self.assertEqual(result["provider"], "115")
        self.assertEqual(result["entry_count"], 2)
        self.assertEqual(result["share_url"], "https://115.com/s/swtest")
        call = self.provider.calls[0]
        self.assertEqual(call["ids"], ["1", "2"])
        self.assertEqual(call["days"], 7)
        self.assertRegex(call["code"], r"^[A-Z0-9]{4}$")
        self.assertEqual(result["receive_code"], call["code"])

    def test_custom_mode_passes_user_code_uppercased(self):
        result = scraper_service.create_scraper_share(
            "115", ["1"], expire_days=1, code_mode="custom", custom_code="ab12"
        )

        self.assertEqual(self.provider.calls[0]["code"], "AB12")
        self.assertEqual(result["receive_code"], "AB12")

    def test_custom_mode_rejects_wrong_length(self):
        with self.assertRaises(RuntimeError) as ctx:
            scraper_service.create_scraper_share(
                "115", ["1"], code_mode="custom", custom_code="ab"
            )
        self.assertIn("提取码需要 4 位", str(ctx.exception))
        self.assertEqual(self.provider.calls, [])

    def test_no_code_mode_rejected_when_provider_requires_code(self):
        with self.assertRaises(RuntimeError) as ctx:
            scraper_service.create_scraper_share("115", ["1"], code_mode="none")
        self.assertIn("必须带提取码", str(ctx.exception))
        self.assertEqual(self.provider.calls, [])

    def test_unsupported_expire_days_rejected(self):
        with self.assertRaises(RuntimeError) as ctx:
            scraper_service.create_scraper_share("115", ["1"], expire_days=30)
        self.assertIn("不支持 30 天", str(ctx.exception))

    def test_empty_selection_rejected(self):
        with self.assertRaises(RuntimeError) as ctx:
            scraper_service.create_scraper_share("115", [])
        self.assertIn("请选择要分享的文件", str(ctx.exception))

    def test_too_many_entries_rejected(self):
        ids = [str(i) for i in range(scraper_service.SCRAPER_SHARE_MAX_ENTRIES + 1)]
        with self.assertRaises(RuntimeError) as ctx:
            scraper_service.create_scraper_share("115", ids)
        self.assertIn("一次最多分享", str(ctx.exception))

    def test_provider_without_capability_rejected(self):
        self.provider.supports_share_create = False
        with self.assertRaises(RuntimeError) as ctx:
            scraper_service.create_scraper_share("115", ["1"])
        self.assertIn("暂不支持创建分享", str(ctx.exception))


class ScraperShareRouteTest(unittest.TestCase):
    def setUp(self):
        app.dependency_overrides[require_auth] = lambda: True
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.pop(require_auth, None)

    def test_missing_entries_returns_400(self):
        with mock.patch.object(scraper_routes, "create_scraper_share") as share_mock:
            response = self.client.post("/scraper/115/share", json={})
        self.assertEqual(response.status_code, 400)
        self.assertIn("请选择要分享的条目", response.json()["msg"])
        share_mock.assert_not_called()

    def test_share_endpoint_forwards_options(self):
        with mock.patch.object(
            scraper_routes, "create_scraper_share", return_value={"ok": True, "share_url": "x"}
        ) as share_mock:
            response = self.client.post(
                "/scraper/115/share",
                json={
                    "entry_ids": ["1", "2"],
                    "expire_days": 7,
                    "code_mode": "custom",
                    "custom_code": "AB12",
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["share_url"], "x")
        share_mock.assert_called_once()
        args, kwargs = share_mock.call_args
        self.assertEqual(args[0], "115")
        self.assertEqual(args[1], ["1", "2"])
        self.assertEqual(kwargs["expire_days"], 7)
        self.assertEqual(kwargs["code_mode"], "custom")
        self.assertEqual(kwargs["custom_code"], "AB12")


class InspectScraperShareMediaTest(unittest.TestCase):
    """分享弹窗「带上影视信息」的嗅探：猜片名/类型 + 实扫集数（只读）。"""

    def setUp(self):
        self.cookie_patcher = mock.patch.object(scraper_service, "_require_provider_cookie", return_value="ck")
        self.cookie_patcher.start()
        self.addCleanup(self.cookie_patcher.stop)
        # 识别流程会读配置（TMDB 是否配置过）；测试里给假配置，别去碰真实 config 目录。
        fake_cfg = {"tmdb_api_key": "dummy", "tmdb_language": "zh-CN"}
        for target, name in ((scraper_service, "get_config"), (app_core, "get_config")):
            patcher = mock.patch.object(target, name, return_value=dict(fake_cfg))
            patcher.start()
            self.addCleanup(patcher.stop)

    def _install_tree(self, tree):
        class _FakeProvider:
            name = "115"
            label = "115网盘"
            supports_folder_browse = True

            def __init__(self, mapping):
                self.mapping = mapping
                self.calls = []

            def list_entries(self, cookie, cid="0"):
                self.calls.append(cid)
                return list(self.mapping.get(cid, []))

        provider = _FakeProvider(tree)
        patcher = mock.patch.object(scraper_service, "get_provider_or_none", return_value=provider)
        patcher.start()
        self.addCleanup(patcher.stop)
        return provider

    @staticmethod
    def _entry(entry_id, name, is_dir=True):
        return {"id": entry_id, "name": name, "path": f"/{name}", "is_dir": is_dir}

    def test_counts_episodes_from_season_folder(self):
        self._install_tree({
            "show": [{"id": "s1", "name": "Season 01", "is_dir": True}],
            "s1": [
                {"id": "f1", "name": "Show.S01E01.mkv", "is_dir": False},
                {"id": "f2", "name": "Show.S01E02.mkv", "is_dir": False},
                {"id": "f3", "name": "Show.S01E03.mkv", "is_dir": False},
                {"id": "f4", "name": "poster.jpg", "is_dir": False},
            ],
        })
        result = scraper_service.inspect_scraper_share_media("115", [self._entry("show", "某剧")])

        self.assertEqual(result["episodes"], [1, 2, 3])
        self.assertEqual(result["episode_count"], 3)
        self.assertEqual(result["seasons"], [1])
        self.assertEqual(result["media_type"], "tv")
        self.assertEqual(result["video_count"], 3)

    def test_reports_missing_episodes(self):
        self._install_tree({
            "show": [
                {"id": "f1", "name": "我剧 第1集.mp4", "is_dir": False},
                {"id": "f3", "name": "我剧 第3集.mp4", "is_dir": False},
            ],
        })
        result = scraper_service.inspect_scraper_share_media("115", [self._entry("show", "我剧")])

        self.assertEqual(result["episodes"], [1, 3])
        self.assertEqual(result["missing"], [2])

    def test_file_entry_needs_no_directory_listing(self):
        provider = self._install_tree({})
        entry = self._entry("f1", "某电影 (2024).mkv", is_dir=False)
        result = scraper_service.inspect_scraper_share_media("115", [entry])

        self.assertEqual(provider.calls, [])
        self.assertEqual(result["episodes"], [])
        self.assertEqual(result["video_count"], 1)
        self.assertEqual(result["media_type"], "movie")

    def test_reads_tmdb_marker_and_year_from_folder_name(self):
        self._install_tree({
            "show": [{"id": "f1", "name": "凡人修仙传 S01E01.mp4", "is_dir": False}],
        })
        entry = self._entry("show", "凡人修仙传 (2020) [tmdbid-106449]")
        result = scraper_service.inspect_scraper_share_media("115", [entry])

        self.assertEqual(result["tmdb_id"], 106449)
        self.assertEqual(result["year"], "2020")
        self.assertEqual(result["query"], "凡人修仙传")

    def test_empty_selection_rejected(self):
        with self.assertRaises(RuntimeError):
            scraper_service.inspect_scraper_share_media("115", [])


class ScraperShareInspectRouteTest(unittest.TestCase):
    def setUp(self):
        app.dependency_overrides[require_auth] = lambda: True
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.pop(require_auth, None)

    def test_missing_entries_returns_400(self):
        with mock.patch.object(scraper_routes, "inspect_scraper_share_media") as inspect_mock:
            response = self.client.post("/scraper/115/share/inspect", json={})
        self.assertEqual(response.status_code, 400)
        inspect_mock.assert_not_called()

    def test_forwards_entries(self):
        with mock.patch.object(
            scraper_routes, "inspect_scraper_share_media", return_value={"ok": True, "episode_count": 3}
        ) as inspect_mock:
            response = self.client.post(
                "/scraper/quark/share/inspect",
                json={"entries": [{"id": "fid1", "name": "某剧", "path": "/某剧", "is_dir": True}]},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["episode_count"], 3)
        args, _ = inspect_mock.call_args
        self.assertEqual(args[0], "quark")
        self.assertEqual(args[1][0]["id"], "fid1")


class Pan115CreateShareTest(unittest.TestCase):
    def setUp(self):
        for name in ("throttle_115_api_requests", "mark_cookie_health_success", "mark_cookie_health_failure"):
            patcher = mock.patch.object(pan115, name)
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def _send_ok():
        return {
            "state": True,
            "errno": 0,
            "data": {
                "share_code": "swabc123",
                "share_url": "https://115cdn.com/s/swabc123",
                "receive_code": "XIAN",
                "share_ex_time": 1790000000,
            },
        }

    @staticmethod
    def _update_ok(code="AB12"):
        return {
            "state": True,
            "errno": 0,
            "data": {"swabc123": {"receive_code": code, "share_ex_time": 1791000000}},
        }

    def test_send_then_update_with_code_and_duration(self):
        with mock.patch.object(
            pan115, "http_request_form_json", side_effect=[self._send_ok(), self._update_ok()]
        ) as form:
            result = pan115.create_115_share(
                "ck", ["111", "222"], expire_days=7, receive_code="AB12"
            )

        self.assertEqual(form.call_count, 2)
        send_args = form.call_args_list[0]
        self.assertEqual(send_args.args[0], "https://webapi.115.com/share/send")
        self.assertEqual(send_args.args[1]["file_ids"], "111,222")
        self.assertEqual(send_args.args[1]["ignore_warn"], "1")

        update_args = form.call_args_list[1]
        self.assertEqual(update_args.args[0], "https://webapi.115.com/share/updateshare")
        self.assertEqual(update_args.args[1]["share_code"], "swabc123")
        self.assertEqual(update_args.args[1]["share_duration"], "7")
        self.assertEqual(update_args.args[1]["receive_code"], "AB12")

        self.assertEqual(result["share_url"], "https://115.com/s/swabc123")
        self.assertEqual(result["receive_code"], "AB12")
        self.assertEqual(result["expires_at"], 1791000000)

    def test_update_failure_cancels_share(self):
        failed_update = {"state": False, "errno": 4100034, "error": "无法取消访问码"}
        with mock.patch.object(
            pan115,
            "http_request_form_json",
            side_effect=[self._send_ok(), failed_update, {"state": True, "errno": 0}],
        ) as form, mock.patch.object(
            pan115, "http_request_json", return_value={"state": True, "list": []}
        ):
            with self.assertRaises(RuntimeError) as ctx:
                pan115.create_115_share("ck", ["111"], expire_days=7, receive_code="AB12")

        self.assertIn("无法取消访问码", str(ctx.exception))
        self.assertEqual(form.call_count, 3)
        cleanup_args = form.call_args_list[2]
        self.assertEqual(cleanup_args.args[0], "https://webapi.115.com/share/updateshare")
        self.assertEqual(cleanup_args.args[1]["action"], "delete")

    def test_cancel_retries_when_delete_reports_ok_but_share_remains(self):
        # 实测：115 偶发返回 state=true 却没真删，撤回到列表里确认还在就得再删一次
        failed_update = {"state": False, "errno": 4100034, "error": "无法取消访问码"}
        delete_ok = {"state": True, "errno": 0}
        still_listed = {"state": True, "list": [{"share_code": "swabc123"}]}
        already_gone = {"state": True, "list": []}
        with mock.patch.object(
            pan115,
            "http_request_form_json",
            side_effect=[self._send_ok(), failed_update, delete_ok, delete_ok],
        ) as form, mock.patch.object(
            pan115, "http_request_json", side_effect=[still_listed, already_gone]
        ) as lister, mock.patch.object(pan115.time, "sleep"):
            with self.assertRaises(RuntimeError):
                pan115.create_115_share("ck", ["111"], expire_days=7, receive_code="AB12")

        self.assertEqual(form.call_count, 4)
        self.assertEqual(lister.call_count, 2)

    def test_rejects_unsupported_duration_before_request(self):
        with mock.patch.object(pan115, "http_request_form_json") as form:
            with self.assertRaises(RuntimeError):
                pan115.create_115_share("ck", ["111"], expire_days=30, receive_code="AB12")
        form.assert_not_called()


class QuarkCreateShareTest(unittest.TestCase):
    SHARE_ID = "a" * 32

    def setUp(self):
        for name in ("mark_cookie_health_success", "mark_cookie_health_failure"):
            patcher = mock.patch.object(quark, name)
            patcher.start()
            self.addCleanup(patcher.stop)
        sleep_patcher = mock.patch.object(quark.time, "sleep")
        sleep_patcher.start()
        self.addCleanup(sleep_patcher.stop)

    def _created(self):
        return {"code": 0, "message": "ok", "data": {"task_resp": {"data": {"share_id": self.SHARE_ID}}}}

    @staticmethod
    def _listed(*items):
        return {"code": 0, "message": "ok", "data": {"list": list(items)}}

    def _item(self, **kwargs):
        item = {
            "share_id": self.SHARE_ID,
            "pwd_id": "04c6cb16d2b0",
            "share_url": "https://pan.quark.cn/s/04c6cb16d2b0",
            "passcode": None,
            "url_type": 1,
            "expired_type": 1,
            "expired_at": 4102416000000,
        }
        item.update(kwargs)
        return item

    def test_long_term_without_code_uses_public_link(self):
        with mock.patch.object(quark, "_request_quark_json_payload", return_value=self._created()) as post, \
                mock.patch.object(quark, "_request_quark_json", return_value=self._listed(self._item())):
            result = quark.create_quark_share("ck", ["fid1"], expire_days=-1, receive_code="")

        body = post.call_args.args[1]
        self.assertEqual(body["url_type"], 1)
        self.assertEqual(body["expired_type"], 1)
        self.assertNotIn("passcode", body)
        self.assertEqual(result["share_code"], "04c6cb16d2b0")
        self.assertEqual(result["share_url"], "https://pan.quark.cn/s/04c6cb16d2b0")
        self.assertEqual(result["receive_code"], "")
        # 长期分享的 expired_at 是 2100 占位值，不能透给前端当到期时间展示
        self.assertEqual(result["expires_at"], 0)

    def test_custom_code_and_7_days_uses_private_link(self):
        item = self._item(passcode="MH26", url_type=2, expired_type=3, expired_at=1796659199000)
        with mock.patch.object(quark, "_request_quark_json_payload", return_value=self._created()) as post, \
                mock.patch.object(quark, "_request_quark_json", return_value=self._listed(item)):
            result = quark.create_quark_share("ck", ["fid1"], expire_days=7, receive_code="mh26")

        body = post.call_args.args[1]
        self.assertEqual(body["url_type"], 2)
        self.assertEqual(body["expired_type"], 3)
        self.assertEqual(body["passcode"], "MH26")
        self.assertEqual(result["receive_code"], "MH26")
        self.assertEqual(result["expires_at"], 1796659199)

    def test_falls_back_to_pwd_id_when_share_url_missing(self):
        item = self._item(share_url="")
        with mock.patch.object(quark, "_request_quark_json_payload", return_value=self._created()), \
                mock.patch.object(quark, "_request_quark_json", return_value=self._listed(item)):
            result = quark.create_quark_share("ck", ["fid1"], expire_days=7, receive_code="AB12")

        self.assertEqual(result["share_url"], "https://pan.quark.cn/s/04c6cb16d2b0")

    def test_waits_for_list_to_show_share(self):
        items = [self._listed(), self._listed(self._item())]
        with mock.patch.object(quark, "_request_quark_json_payload", return_value=self._created()), \
                mock.patch.object(quark, "_request_quark_json", side_effect=items) as listing:
            result = quark.create_quark_share("ck", ["fid1"], expire_days=7, receive_code="AB12")

        self.assertEqual(listing.call_count, 2)
        self.assertEqual(result["share_code"], "04c6cb16d2b0")

    def test_missing_share_in_list_cancels_and_raises(self):
        delete_ok = {"code": 0, "message": "ok"}
        with mock.patch.object(quark, "_request_quark_json", return_value=self._listed()), \
                mock.patch.object(
                    quark, "_request_quark_json_payload", side_effect=[self._created(), delete_ok]
                ) as post:
            with self.assertRaises(RuntimeError):
                quark.create_quark_share("ck", ["fid1"], expire_days=7, receive_code="AB12")

        self.assertEqual(post.call_args_list[1].args[1], {"share_ids": [self.SHARE_ID]})

    def test_rejects_unsupported_duration_before_request(self):
        with mock.patch.object(quark, "_request_quark_json_payload") as post:
            with self.assertRaises(RuntimeError):
                quark.create_quark_share("ck", ["fid1"], expire_days=15, receive_code="AB12")
        post.assert_not_called()

    def test_rejects_code_with_wrong_length(self):
        with mock.patch.object(quark, "_request_quark_json_payload") as post:
            with self.assertRaises(RuntimeError):
                quark.create_quark_share("ck", ["fid1"], expire_days=7, receive_code="ABC")
        post.assert_not_called()

    def test_async_task_id_is_polled_for_share_id(self):
        # 分享文件夹时夸克只回 task_id（task_sync=false），share_id 要轮询任务接口才有
        created = {"code": 0, "message": "ok", "data": {"task_id": "t1", "task_sync": False}}
        task_ok = {"code": 0, "message": "ok", "data": {"task_id": "t1", "status": 2, "share_id": self.SHARE_ID}}
        with mock.patch.object(quark, "_request_quark_json_payload", return_value=created), \
                mock.patch.object(
                    quark, "_request_quark_json", side_effect=[task_ok, self._listed(self._item())]
                ):
            result = quark.create_quark_share("ck", ["fid"], expire_days=7, receive_code="AB12")

        self.assertEqual(result["share_code"], "04c6cb16d2b0")

    def test_unfinished_task_reports_real_reason_not_ok(self):
        created = {"code": 0, "message": "ok", "data": {"task_id": "t1", "task_sync": False}}
        pending = {"code": 0, "message": "ok", "data": {"task_id": "t1", "status": 1}}
        with mock.patch.object(quark, "_request_quark_json_payload", return_value=created), \
                mock.patch.object(quark, "_request_quark_json", return_value=pending):
            with self.assertRaises(RuntimeError) as ctx:
                quark.create_quark_share("ck", ["fid"], expire_days=7, receive_code="AB12")

        message = str(ctx.exception)
        self.assertIn("分享编号", message)
        self.assertIn("t1", message)

    def test_provider_declares_share_capability(self):
        from app.providers.registry import get_or_none

        quark_provider = get_or_none("quark")
        pan115_provider = get_or_none("115")
        self.assertTrue(quark_provider.supports_share_create)
        self.assertEqual(quark_provider.share_expire_days, [1, 7, 30, -1])
        self.assertTrue(quark_provider.share_allow_no_code)
        # 115 实测不能取消访问码，能力位必须保持 False，前端才不会给出「不要提取码」选项
        self.assertFalse(pan115_provider.share_allow_no_code)


if __name__ == "__main__":
    unittest.main()
