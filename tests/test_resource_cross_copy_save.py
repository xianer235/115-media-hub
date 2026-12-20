"""资源中心跨盘保存（夸克分享 → 115）测试。

覆盖：
1. 路由校验与 extra 透传（target_provider / 目标网盘配置检查 / 查重按目标网盘区分）；
2. `_stage_share_to_quark(selected_entries=...)` 按勾选清单转存、不再扫分享根；
3. `run_resource_job` 跨盘分支解析目标目录并调用 `_run_resource_cross_copy_save`；
4. `_run_resource_cross_copy_save` 先落 submitted 再入队跨盘任务、中转目录按需清理；
5. `cross_copy_jobs` 对 origin=resource_share 的删源、收口回写（成功/部分/失败/取消）；
6. 取消失败任务联动取消跨盘任务、重试透传目标网盘；
7. 前端模板 / JS / CSS 关键接线。
"""

import asyncio
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from unittest.mock import MagicMock, patch

from app import db
from app import resource_jobs
from app.providers.registry import get_all_capabilities
from app.routes import resource as resource_routes
from app.services import cross_copy_jobs as ccj
from app.services import resource as resource_service
from app.services import subscription_cross_copy as sc


ROOT = Path(__file__).resolve().parents[1]
QUARK_URL = "https://pan.quark.cn/s/abc123"
SAMPLE_ENTRY = {"id": "share-1", "name": "movie.mkv", "is_dir": False, "size": 1024}


class FakeJsonRequest:
    def __init__(self, payload):
        self.payload = payload

    async def json(self):
        return self.payload


class FakeShareProvider:
    def __init__(self, name="quark", label="夸克网盘", link_type="quark", cookie="cookie-quark"):
        self.name = name
        self.label = label
        self.link_type = link_type
        self.cookie = cookie
        self.supports_share_receive = True
        self.supports_upload = True
        self.supports_delete = True
        self.supports_monitor = False
        self.resolve_calls = []
        self.deleted = []

    def get_cookie(self, cfg):
        cfg = cfg if isinstance(cfg, dict) else {}
        return str(cfg.get(f"cookie_{self.name}", "") or self.cookie)

    def resolve_share_payload(self, cookie, share_url, raw_text="", receive_code=""):
        return {"url": share_url, "pwd_id": "pwd-1", "stoken": "st-1"}

    def list_share_entries(self, cookie, share_payload, cid="0", offset=0, limit=200):
        self.resolve_calls.append(("list_share", str(cid)))
        return {"entries": [], "summary": {"folder_count": 0, "file_count": 0}}

    def list_entries(self, cookie, cid="0"):
        return []

    def delete_entries(self, cookie, entry_ids, parent_id=""):
        self.deleted.append(list(entry_ids))
        return {"ok": True}


class FakeTargetProvider:
    def __init__(self, name="115", label="115网盘", cookie="cookie-115", supports_upload=True):
        self.name = name
        self.label = label
        self.cookie = cookie
        self.supports_upload = supports_upload
        self.supports_delete = True
        self.supports_monitor = True
        self.resolve_calls = []
        self.deleted = []

    def get_cookie(self, cfg):
        cfg = cfg if isinstance(cfg, dict) else {}
        return str(cfg.get(f"cookie_{self.name}", "") or self.cookie)

    def resolve_folder_id_by_path(self, cookie, savepath):
        self.resolve_calls.append((cookie, savepath))
        return "target-folder-115"

    def delete_entries(self, cookie, entry_ids, parent_id=""):
        self.deleted.append(list(entry_ids))
        return {"ok": True}


class FakeQuarkStagingProvider(FakeShareProvider):
    """`_stage_share_to_quark` 的最小假实现：转存后条目真的出现在中转目录里。"""

    def __init__(self):
        super().__init__()
        self.share_entries = []
        self.list_share_calls = []
        self.received = []
        self.dirs = {}

    def list_share_entries(self, cookie, share_payload, cid="0", offset=0, limit=200):
        self.list_share_calls.append(str(cid))
        return {"entries": list(self.share_entries), "summary": {"folder_count": 0, "file_count": 0}}

    def ensure_folder_id_by_path(self, cookie, relative_path):
        folder_id = f"staging::{relative_path}"
        self.dirs.setdefault(folder_id, [])
        return folder_id

    def prepare_share_receive(self, cookie, share_payload, cid="0"):
        return {**share_payload, "target_cid": str(cid or "0")}

    def submit_share_receive(self, cookie, receive_payload, files):
        self.received.append(list(files))
        bucket = self.dirs.setdefault(str(receive_payload.get("target_cid", "")), [])
        for item in files:
            bucket.append(
                {
                    "id": f"staged-{item.get('id', '')}",
                    "name": item.get("name", ""),
                    "size": int(item.get("size", 0) or 0),
                    "is_dir": bool(item.get("is_dir")),
                }
            )
        return {"response": {"code": 0}, "selection": {}}

    def list_entries(self, cookie, cid="0"):
        return list(self.dirs.get(str(cid or ""), []))


def _json_response_payload(response):
    return json.loads(response.body.decode("utf-8"))


class ResourceCrossCopyRouteTest(unittest.IsolatedAsyncioTestCase):
    def endpoint(self):
        endpoint = next(
            (
                route.endpoint
                for route in resource_routes.router.routes
                if getattr(route, "path", "") == "/resource/jobs/create"
                and "POST" in getattr(route, "methods", set())
            ),
            None,
        )
        self.assertIsNotNone(endpoint, "POST /resource/jobs/create 尚未注册")
        return endpoint

    def patch_route(self, *, share_provider=None, provider_map=None, cfg=None, existing=None):
        """统一打桩路由依赖，返回 (context_manager, mocks)。"""
        share_provider = share_provider or FakeShareProvider()
        provider_map = provider_map if provider_map is not None else {"quark": share_provider, "115": FakeTargetProvider()}
        cfg = cfg if cfg is not None else {"provider_enabled": {"quark": True, "115": True}}

        def fake_get_provider(name):
            return provider_map.get(name)

        mocks = SimpleNamespace(
            create_job=MagicMock(return_value=88),
            find_existing=MagicMock(return_value=existing or {}),
            match_monitor=MagicMock(return_value={"task_name": "电影监控", "full_path": "/115/影视库/电影"}),
            match_inbox=MagicMock(return_value={}),
            submit=MagicMock(),
            registry_get_by_link_type=MagicMock(return_value=share_provider),
            provider_map=provider_map,
        )
        stack = [
            patch.object(resource_routes, "get_config", return_value=cfg),
            patch.object(resource_routes, "get_provider_or_none", side_effect=fake_get_provider),
            patch("app.providers.registry.get_by_link_type", mocks.registry_get_by_link_type),
            patch.object(resource_routes, "find_existing_resource_job", mocks.find_existing),
            patch.object(resource_routes, "match_monitor_task_for_savepath", mocks.match_monitor),
            patch.object(resource_routes, "match_quick_import_inbox", mocks.match_inbox),
            patch.object(resource_routes, "create_resource_job", mocks.create_job),
            patch.object(resource_routes, "submit_background", mocks.submit),
        ]
        for patcher in stack:
            patcher.start()
        return stack, mocks

    async def test_quark_share_to_115_sets_cross_copy_fields(self):
        stack, mocks = self.patch_route()
        try:
            response = await self.endpoint()(
                FakeJsonRequest(
                    {
                        "resource": {"title": "测试电影", "link_url": QUARK_URL, "link_type": "quark"},
                        "savepath": "影视库/电影",
                        "target_provider": "115",
                        "share_selection": {"selected_entries": [SAMPLE_ENTRY]},
                        "auto_refresh": True,
                    }
                )
            )
        finally:
            for p in stack:
                p.stop()

        self.assertTrue(response["ok"])
        self.assertEqual(response["target_provider"], "115")
        resource, payload = mocks.create_job.call_args.args
        self.assertEqual(resource["title"], "测试电影")
        self.assertEqual(payload["extra"]["cross_copy_target_provider"], "115")
        self.assertEqual(payload["extra"]["cross_copy_target_label"], "115网盘")
        self.assertEqual(payload["monitor_task_name"], "电影监控")
        self.assertEqual(mocks.find_existing.call_args.kwargs["target_provider"], "115")
        self.assertEqual(mocks.match_monitor.call_args.kwargs["provider"], "115")
        self.assertEqual(mocks.match_inbox.call_args.kwargs["provider"], "115")

    async def test_aliyun_share_to_115_sets_cross_copy_fields(self):
        share = FakeShareProvider(
            name="aliyun", label="阿里云盘", link_type="aliyun", cookie="cookie-aliyun"
        )
        target = FakeTargetProvider()
        stack, mocks = self.patch_route(
            share_provider=share,
            provider_map={"aliyun": share, "115": target},
            cfg={"provider_enabled": {"aliyun": True, "115": True}},
        )
        try:
            response = await self.endpoint()(
                FakeJsonRequest(
                    {
                        "resource": {
                            "title": "测试电影",
                            "link_url": "https://www.alipan.com/s/abc123",
                            "link_type": "aliyun",
                        },
                        "savepath": "影视库/电影",
                        "target_provider": "115",
                        "share_selection": {"selected_entries": [SAMPLE_ENTRY]},
                    }
                )
            )
        finally:
            for p in stack:
                p.stop()

        self.assertTrue(response["ok"])
        self.assertEqual(response["target_provider"], "115")
        _resource, payload = mocks.create_job.call_args.args
        self.assertEqual(payload["extra"]["cross_copy_target_provider"], "115")
        self.assertEqual(payload["extra"]["cross_copy_target_label"], "115网盘")

    async def test_same_provider_target_keeps_same_disk_behavior(self):
        stack, mocks = self.patch_route()
        try:
            response = await self.endpoint()(
                FakeJsonRequest(
                    {
                        "resource": {"title": "测试电影", "link_url": QUARK_URL, "link_type": "quark"},
                        "savepath": "影视库/电影",
                        "target_provider": "quark",
                    }
                )
            )
        finally:
            for p in stack:
                p.stop()

        self.assertTrue(response["ok"])
        _resource, payload = mocks.create_job.call_args.args
        self.assertNotIn("cross_copy_target_provider", payload["extra"])
        self.assertEqual(mocks.find_existing.call_args.kwargs["target_provider"], "")
        self.assertEqual(response["target_provider"], "quark")
        mocks.match_monitor.assert_not_called()

    async def test_non_quark_share_cross_copy_is_rejected(self):
        share115 = FakeShareProvider(name="115", label="115网盘", link_type="115share", cookie="cookie-115")
        stack, _mocks = self.patch_route(share_provider=share115)
        try:
            response = await self.endpoint()(
                FakeJsonRequest(
                    {
                        "resource": {"title": "测试电影", "link_url": "https://115.com/s/abc", "link_type": "115share"},
                        "savepath": "影视库/电影",
                        "target_provider": "quark",
                    }
                )
            )
        finally:
            for p in stack:
                p.stop()

        self.assertEqual(response.status_code, 400)
        self.assertIn("115网盘 分享暂不支持跨盘保存", _json_response_payload(response)["msg"])

    async def test_target_provider_config_validation(self):
        cases = [
            ({"target": FakeTargetProvider(supports_upload=False)}, "暂不支持作为跨盘保存目标"),
            ({"target": FakeTargetProvider(cookie="")}, "请先在参数配置中填写 115网盘 认证信息"),
            ({"target": None}, "目标网盘不存在"),
            (
                {
                    "target": FakeTargetProvider(),
                    "cfg": {"provider_enabled": {"quark": True, "115": False}},
                },
                "115网盘 未启用",
            ),
        ]
        for case in cases:
            with self.subTest(expected=case[1]):
                share = FakeShareProvider()
                provider_map = {"quark": share, "115": case[0].get("target")}
                stack, _mocks = self.patch_route(
                    share_provider=share,
                    provider_map=provider_map,
                    cfg=case[0].get("cfg", {"provider_enabled": {"quark": True, "115": True}}),
                )
                try:
                    response = await self.endpoint()(
                        FakeJsonRequest(
                            {
                                "resource": {"title": "测试电影", "link_url": QUARK_URL, "link_type": "quark"},
                                "savepath": "影视库/电影",
                                "target_provider": "115",
                            }
                        )
                    )
                finally:
                    for p in stack:
                        p.stop()
                self.assertEqual(response.status_code, 400)
                self.assertIn(case[1], _json_response_payload(response)["msg"])


class StageSelectedEntriesTest(unittest.TestCase):
    def test_stage_uses_selected_entries_without_listing_share_root(self):
        provider = FakeQuarkStagingProvider()
        provider.share_entries = [
            {"id": "share-a", "name": "a.mkv", "size": 100, "is_dir": False},
            {"id": "share-b", "name": "b.mkv", "size": 200, "is_dir": False},
        ]
        staged = sc._stage_share_to_quark(
            provider,
            "cookie-quark",
            QUARK_URL,
            "",
            "云下载/跨盘中转/资源转存-7",
            selected_entries=[
                {
                    "id": "share-b",
                    "name": "b.mkv",
                    "size": 200,
                    "is_dir": False,
                    "fid_token": "tok-b",
                    "parent_id": "p-1",
                }
            ],
        )

        self.assertEqual(provider.list_share_calls, [])
        self.assertEqual(len(provider.received), 1)
        self.assertEqual([item["id"] for item in provider.received[0]], ["share-b"])
        self.assertEqual(provider.received[0][0]["fid_token"], "tok-b")
        self.assertEqual(provider.received[0][0]["parent_id"], "p-1")
        self.assertEqual([item["name"] for item in staged["files"]], ["b.mkv"])
        self.assertEqual(staged["folders"], [])

    def test_stage_empty_selected_entries_is_rejected(self):
        provider = FakeQuarkStagingProvider()
        with self.assertRaises(RuntimeError) as ctx:
            sc._stage_share_to_quark(
                provider,
                "cookie-quark",
                QUARK_URL,
                "",
                "云下载/跨盘中转/资源转存-8",
                selected_entries=[],
            )
        self.assertIn("没有选择要转存的文件", str(ctx.exception))
        self.assertEqual(provider.received, [])


class ResourceCrossCopyServiceTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.updated = []
        self.created_jobs = []
        self.submitted_jobs = []
        self.order = []
        self.events = []

    def _mock_update(self, job_id, **fields):
        self.events.append(("update", dict(fields)))
        self.updated.append((job_id, dict(fields)))

    async def test_run_resource_job_resolves_target_folder_and_calls_cross_save(self):
        share_provider = FakeShareProvider()
        target_provider = FakeTargetProvider()
        extra = {
            "cross_copy_target_provider": "115",
            "cross_copy_target_label": "115网盘",
            "monitor_task_name": "电影监控",
            "quick_import_inbox": 0,
            "selected_entries": [SAMPLE_ENTRY],
            "snapshot": {"receive_code": ""},
        }
        job = {
            "id": 66,
            "resource_id": 0,
            "title": "测试电影",
            "link_url": QUARK_URL,
            "link_type": "quark",
            "folder_id": "",
            "savepath": "影视库/电影",
            "monitor_task_name": "电影监控",
            "refresh_delay_seconds": 3,
            "auto_refresh": True,
            "extra": extra,
            "extra_json": json.dumps(extra),
            "_snapshot": {"receive_code": ""},
        }
        cross_save = mock.AsyncMock()
        updates = []
        with patch.object(resource_service, "get_resource_job", return_value=job), patch.object(
            resource_service, "get_resource_item", return_value={}
        ), patch.object(
            resource_service,
            "get_config",
            return_value={
                "cookie_quark": "qc",
                "cookie_115": "115c",
                "provider_enabled": {"quark": True, "115": True},
            },
        ), patch.object(
            resource_service, "_get_share_receive_provider_by_link_type", return_value=share_provider
        ), patch.object(
            resource_service,
            "get_provider_or_none",
            side_effect=lambda name: {"quark": share_provider, "115": target_provider}.get(name),
        ), patch.object(
            resource_service,
            "update_resource_job",
            side_effect=lambda job_id, **fields: updates.append((job_id, dict(fields))),
        ), patch.object(
            resource_service, "apply_share_receive_code_to_url", side_effect=lambda url, code: url
        ), patch.object(
            resource_service, "_run_resource_cross_copy_save", cross_save
        ), patch.object(
            resource_service, "release_process_memory"
        ):
            await resource_service.run_resource_job(66)

        self.assertEqual(target_provider.resolve_calls, [("115c", "影视库/电影")])
        self.assertEqual(share_provider.resolve_calls, [])
        cross_save.assert_awaited_once()
        kwargs = cross_save.await_args.kwargs
        self.assertIs(kwargs["target_provider"], target_provider)
        self.assertIs(kwargs["share_provider"], share_provider)
        self.assertEqual(kwargs["target_cookie"], "115c")
        self.assertEqual(kwargs["provider_cookie"], "qc")
        self.assertEqual(kwargs["folder_id"], "target-folder-115")
        self.assertEqual(kwargs["target_label"], "115网盘")
        self.assertEqual(
            [entry["id"] for entry in kwargs["job_selection"]["selected_entries"]],
            ["share-1"],
        )
        details = [fields.get("status_detail", "") for _job_id, fields in updates]
        self.assertIn("正在解析115网盘保存路径", details)
        self.assertIn("正在转存到 夸克网盘 中转，随后复制到 115网盘", details)

    async def test_run_resource_job_fails_when_target_cookie_missing(self):
        share_provider = FakeShareProvider()
        target_provider = FakeTargetProvider(cookie="")
        extra = {
            "cross_copy_target_provider": "115",
            "cross_copy_target_label": "115网盘",
            "snapshot": {"receive_code": ""},
        }
        job = {
            "id": 67,
            "resource_id": 0,
            "title": "测试电影",
            "link_url": QUARK_URL,
            "link_type": "quark",
            "folder_id": "target-folder-115",
            "savepath": "影视库/电影",
            "extra": extra,
            "extra_json": json.dumps(extra),
            "_snapshot": {"receive_code": ""},
        }
        cross_save = mock.AsyncMock()
        mark_failed = MagicMock()
        with patch.object(resource_service, "get_resource_job", return_value=job), patch.object(
            resource_service, "get_resource_item", return_value={}
        ), patch.object(
            resource_service, "get_config", return_value={"cookie_quark": "qc", "cookie_115": ""}
        ), patch.object(
            resource_service, "_get_share_receive_provider_by_link_type", return_value=share_provider
        ), patch.object(
            resource_service,
            "get_provider_or_none",
            side_effect=lambda name: {"quark": share_provider, "115": target_provider}.get(name),
        ), patch.object(resource_service, "update_resource_job"), patch.object(
            resource_service, "_run_resource_cross_copy_save", cross_save
        ), patch.object(
            resource_service, "_mark_resource_job_failed", mark_failed
        ), patch.object(
            resource_service, "release_process_memory"
        ):
            await resource_service.run_resource_job(67)

        cross_save.assert_not_awaited()
        mark_failed.assert_called_once()
        self.assertIn("请先在参数配置中填写 115网盘 认证信息", mark_failed.call_args.args[2])

    async def test_cross_save_updates_resource_job_before_queueing_jobs(self):
        share_provider = SimpleNamespace(name="quark", label="夸克网盘")
        target_provider = SimpleNamespace(name="115", label="115网盘")
        staged = {
            "folder_id": "staging-dir",
            "folders": [{"id": "f-dir", "name": "剧集", "is_dir": True, "size": 0}],
            "files": [{"id": "f-file", "name": "S01E01.mkv", "is_dir": False, "size": 1024}],
            "skipped": [],
        }
        job = {"id": 77, "title": "测试资源", "savepath": "影视库/剧集", "monitor_task_name": "剧集监控"}
        job_extra = {
            "quick_import_inbox": 0,
            "monitor_task_name": "剧集监控",
            "snapshot": {"receive_code": "abcd"},
        }
        job_selection = {
            "selected_entries": [
                {"id": "sel-1", "name": "S01E01.mkv", "is_dir": False, "size": 1024},
                {"id": "", "name": "skip"},
                {"name": "no-id"},
            ]
        }
        stage_mock = MagicMock(return_value=staged)
        next_id = {"value": 100}

        def fake_create(**kwargs):
            next_id["value"] += 1
            self.created_jobs.append(kwargs)
            self.order.append(("create", next_id["value"]))
            return next_id["value"]

        def fake_submit(cc_job_id):
            self.submitted_jobs.append(cc_job_id)
            self.order.append(("submit", cc_job_id))
            return {"ok": True}

        def fake_update(job_id, **fields):
            self.events.append(("update", dict(fields)))
            self.updated.append((job_id, dict(fields)))
            self.order.append(("update", job_id))

        cancelled_stages = []

        def ensure_not_cancelled(stage):
            cancelled_stages.append(stage)

        with patch.object(sc, "_stage_share_to_quark", stage_mock), patch.object(
            ccj, "create_cross_copy_job", side_effect=fake_create
        ), patch.object(
            ccj, "submit_cross_copy_job", side_effect=fake_submit
        ), patch.object(
            resource_service, "update_resource_job", side_effect=fake_update
        ), patch.object(
            resource_service, "update_resource_item_status"
        ):
            await resource_service._run_resource_cross_copy_save(
                job=job,
                job_id=77,
                resource_id=0,
                resource={},
                share_provider=share_provider,
                provider_cookie="qc",
                share_url=QUARK_URL,
                receive_code="",
                job_extra=job_extra,
                job_selection=job_selection,
                target_provider=target_provider,
                target_cookie="115c",
                folder_id="dir-115",
                target_label="115网盘",
                ensure_not_cancelled=ensure_not_cancelled,
            )

        stage_args, stage_kwargs = stage_mock.call_args
        self.assertEqual(stage_args[0], share_provider)
        self.assertEqual(stage_args[1], "qc")
        self.assertEqual(stage_args[2], QUARK_URL)
        self.assertEqual(stage_args[4], "云下载/跨盘中转/资源转存-77")
        self.assertEqual(
            [entry["id"] for entry in stage_kwargs["selected_entries"]],
            ["sel-1"],
        )
        self.assertIsNone(stage_kwargs["share_payload"])
        self.assertEqual(cancelled_stages, ["中转转存前", "中转转存后"])

        self.assertEqual(len(self.created_jobs), 2)
        first, second = self.created_jobs
        self.assertEqual(first["title"], "测试资源 / 剧集")
        self.assertTrue(first["source_is_dir"])
        self.assertEqual(second["title"], "测试资源 / S01E01.mkv")
        self.assertFalse(second["source_is_dir"])
        for created in (first, second):
            self.assertEqual(created["origin"], ccj.RESOURCE_SHARE_ORIGIN)
            self.assertEqual(created["origin_ref"], "resource:77")
            self.assertEqual(created["source_provider"], "quark")
            self.assertEqual(created["target_provider"], "115")
            self.assertEqual(created["target_dir_id"], "dir-115")
            self.assertEqual(created["target_savepath"], "影视库/剧集")
            self.assertEqual(created["source_mode"], "save_first")
            self.assertEqual(created["source_share_url"], QUARK_URL)

        self.assertEqual(len(self.updated), 1)
        _job_id, fields = self.updated[0]
        self.assertEqual(fields["status"], "submitted")
        self.assertIn("已转存到夸克网盘中转，正在跨盘复制到115网盘", fields["status_detail"])
        self.assertIn("触发监控任务（剧集监控）", fields["status_detail"])
        saved_extra = json.loads(fields["extra_json"])
        self.assertEqual(saved_extra["cross_copy_job_ids"], [101, 102])
        self.assertEqual(saved_extra["cross_copy_staging_folder_id"], "staging-dir")
        self.assertEqual(saved_extra["cross_copy_target_provider"], "115")
        self.assertEqual(saved_extra["cross_copy_target_label"], "115网盘")
        self.assertEqual(saved_extra["quick_import_inbox"], 0)
        response = json.loads(fields["response_json"])
        self.assertTrue(response["cross_copy"])
        self.assertEqual([item["name"] for item in response["items"]], ["剧集", "S01E01.mkv"])
        self.assertEqual(self.submitted_jobs, [101, 102])
        # 必须先落 submitted + 记录跨盘任务 id，再入队；否则第一个任务提前收口会看不到等待中的记录
        update_index = next(
            index for index, event in enumerate(self.order) if event[0] == "update"
        )
        submit_indexes = [
            index for index, event in enumerate(self.order) if event[0] == "submit"
        ]
        self.assertEqual(len(submit_indexes), 2)
        self.assertLess(update_index, submit_indexes[0])

    async def test_cross_save_raises_clear_error_when_staging_fails(self):
        share_provider = SimpleNamespace(name="quark", label="夸克网盘")
        target_provider = SimpleNamespace(name="115", label="115网盘")
        create_mock = MagicMock()
        with patch.object(
            sc, "_stage_share_to_quark", side_effect=RuntimeError("夸克风控")
        ), patch.object(ccj, "create_cross_copy_job", create_mock), patch.object(
            resource_service, "update_resource_job"
        ):
            with self.assertRaises(RuntimeError) as ctx:
                await resource_service._run_resource_cross_copy_save(
                    job={"id": 78, "title": "测试资源", "savepath": "影视库/剧集"},
                    job_id=78,
                    resource_id=0,
                    resource={},
                    share_provider=share_provider,
                    provider_cookie="qc",
                    share_url=QUARK_URL,
                    receive_code="",
                    job_extra={},
                    job_selection={"selected_entries": [SAMPLE_ENTRY]},
                    target_provider=target_provider,
                    target_cookie="115c",
                    folder_id="dir-115",
                    target_label="115网盘",
                )
        self.assertIn("夸克网盘中转转存失败：夸克风控", str(ctx.exception))
        create_mock.assert_not_called()

    async def test_cross_save_raises_when_staged_items_empty(self):
        share_provider = SimpleNamespace(name="quark", label="夸克网盘")
        target_provider = SimpleNamespace(name="115", label="115网盘")
        with patch.object(
            sc,
            "_stage_share_to_quark",
            return_value={"folder_id": "staging-dir", "folders": [], "files": [], "skipped": []},
        ), patch.object(ccj, "create_cross_copy_job") as create_mock, patch.object(
            resource_service, "update_resource_job"
        ):
            with self.assertRaises(RuntimeError) as ctx:
                await resource_service._run_resource_cross_copy_save(
                    job={"id": 79, "title": "测试资源", "savepath": "影视库/剧集"},
                    job_id=79,
                    resource_id=0,
                    resource={},
                    share_provider=share_provider,
                    provider_cookie="qc",
                    share_url=QUARK_URL,
                    receive_code="",
                    job_extra={},
                    job_selection={"selected_entries": [SAMPLE_ENTRY]},
                    target_provider=target_provider,
                    target_cookie="115c",
                    folder_id="dir-115",
                    target_label="115网盘",
                )
        self.assertIn("转存到夸克网盘中转后没有可复制的条目", str(ctx.exception))
        create_mock.assert_not_called()

    async def test_aliyun_share_cross_save_creates_jobs_from_aliyun_source(self):
        share_provider = SimpleNamespace(name="aliyun", label="阿里云盘")
        target_provider = SimpleNamespace(name="115", label="115网盘")
        staged = {
            "folder_id": "staging-dir",
            "folders": [],
            "files": [{"id": "f1", "name": "a.mkv", "is_dir": False, "size": 10}],
            "skipped": [],
        }
        created = []

        def fake_create(**kwargs):
            created.append(kwargs)
            return 301

        with patch.object(sc, "_stage_share_to_quark", return_value=staged) as stage_mock, patch.object(
            ccj, "create_cross_copy_job", side_effect=fake_create
        ), patch.object(ccj, "submit_cross_copy_job"), patch.object(
            resource_service, "update_resource_job"
        ) as update_mock, patch.object(
            resource_service, "update_resource_item_status"
        ):
            await resource_service._run_resource_cross_copy_save(
                job={"id": 80, "title": "测试资源", "savepath": "影视库/电影"},
                job_id=80,
                resource_id=0,
                resource={},
                share_provider=share_provider,
                provider_cookie="ac",
                share_url="https://www.alipan.com/s/abc123",
                receive_code="",
                job_extra={},
                job_selection={"selected_entries": [SAMPLE_ENTRY]},
                target_provider=target_provider,
                target_cookie="115c",
                folder_id="dir-115",
                target_label="115网盘",
            )

        self.assertEqual(stage_mock.call_args.args[0], share_provider)
        self.assertEqual(stage_mock.call_args.args[1], "ac")
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0]["source_provider"], "aliyun")
        self.assertEqual(created[0]["target_provider"], "115")
        self.assertEqual(created[0]["source_share_url"], "https://www.alipan.com/s/abc123")
        fields = update_mock.call_args.kwargs
        self.assertEqual(fields["status"], "submitted")
        self.assertIn("已转存到阿里云盘中转，正在跨盘复制到115网盘", fields["status_detail"])

    async def test_run_resource_job_allows_aliyun_share_cross_copy(self):
        share_provider = FakeShareProvider(
            name="aliyun", label="阿里云盘", link_type="aliyun", cookie="ac"
        )
        target_provider = FakeTargetProvider()
        extra = {
            "cross_copy_target_provider": "115",
            "cross_copy_target_label": "115网盘",
            "snapshot": {"receive_code": ""},
        }
        job = {
            "id": 68,
            "resource_id": 0,
            "title": "测试电影",
            "link_url": "https://www.alipan.com/s/abc123",
            "link_type": "aliyun",
            "folder_id": "",
            "savepath": "影视库/电影",
            "extra": extra,
            "extra_json": json.dumps(extra),
            "_snapshot": {"receive_code": ""},
        }
        cross_save = mock.AsyncMock()
        with patch.object(resource_service, "get_resource_job", return_value=job), patch.object(
            resource_service, "get_resource_item", return_value={}
        ), patch.object(
            resource_service,
            "get_config",
            return_value={"provider_enabled": {"aliyun": True, "115": True}},
        ), patch.object(
            resource_service, "_get_share_receive_provider_by_link_type", return_value=share_provider
        ), patch.object(
            resource_service,
            "get_provider_or_none",
            side_effect=lambda name: {"aliyun": share_provider, "115": target_provider}.get(name),
        ), patch.object(resource_service, "update_resource_job"), patch.object(
            resource_service, "update_resource_item_status"
        ), patch.object(
            resource_service, "apply_share_receive_code_to_url", side_effect=lambda url, code: url
        ), patch.object(
            resource_service, "_run_resource_cross_copy_save", cross_save
        ), patch.object(
            resource_service, "release_process_memory"
        ):
            await resource_service.run_resource_job(68)

        cross_save.assert_awaited_once()
        kwargs = cross_save.await_args.kwargs
        self.assertIs(kwargs["share_provider"], share_provider)
        self.assertIs(kwargs["target_provider"], target_provider)
        self.assertEqual(kwargs["provider_cookie"], "ac")
        self.assertEqual(kwargs["target_cookie"], "cookie-115")
        self.assertEqual(kwargs["folder_id"], "target-folder-115")

    async def test_cancel_resource_job_cancels_linked_cross_copy_jobs(self):
        job = {
            "id": 5,
            "resource_id": 0,
            "status": "submitted",
            "extra": {"cross_copy_job_ids": [101, 102], "cross_copy_target_provider": "115"},
        }
        with patch.object(resource_service, "get_resource_job", return_value=job), patch.object(
            resource_service, "_mark_resource_job_failed"
        ) as mark_failed, patch("app.services.cross_copy_jobs.cancel_cross_copy_job") as cancel_mock:
            result = await resource_service.cancel_resource_job(5)

        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "cancelled")
        mark_failed.assert_called_once()
        cancel_mock.assert_has_calls([mock.call(101), mock.call(102)])

    async def test_retry_resource_job_keeps_cross_copy_target(self):
        job = {
            "id": 7,
            "status": "failed",
            "link_url": QUARK_URL,
            "link_type": "quark",
            "savepath": "影视库/电影",
            "folder_id": "dir-115",
            "monitor_task_name": "电影监控",
            "refresh_delay_seconds": 0,
            "auto_refresh": False,
            "extra": {
                "cross_copy_target_provider": "115",
                "cross_copy_target_label": "115网盘",
                "selected_entries": [SAMPLE_ENTRY],
            },
            "_snapshot": {"receive_code": ""},
        }
        share_provider = SimpleNamespace(name="quark", label="夸克网盘", supports_share_receive=True)
        with patch.object(resource_service, "get_resource_job", return_value=job), patch.object(
            resource_service, "create_resource_job", return_value=88
        ) as create_job, patch.object(resource_service, "update_resource_job"), patch.object(
            resource_service, "submit_background"
        ), patch.object(
            resource_service, "_get_share_receive_provider_by_link_type", return_value=share_provider
        ):
            result = await resource_service.retry_resource_job(7)

        self.assertEqual(result["job_id"], 88)
        _resource, payload = create_job.call_args.args
        self.assertEqual(payload["extra"]["cross_copy_target_provider"], "115")
        self.assertEqual(payload["extra"]["cross_copy_target_label"], "115网盘")
        self.assertEqual(payload["folder_id"], "dir-115")
        self.assertEqual(payload["share_selection"]["selected_entries"][0]["id"], "share-1")


class ResourceCrossCopyDbTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wb_rcc_test_")
        self.original_db_path = db.DB_PATH
        self.original_db_ensured = db._DB_ENSURED
        db.DB_PATH = os.path.join(self.tmp, "test.db")
        db._DB_ENSURED = False
        db.ensure_db()
        with db.db_connection() as conn:
            conn.execute("DELETE FROM cross_copy_jobs")
            conn.execute("DELETE FROM resource_jobs")
            conn.commit()
        self.cfg = {
            "cross_copy_notify_subscription": True,
            "cross_copy_notify_manual": True,
            "cross_copy_delete_source_after": True,
            "provider_enabled": {"quark": True, "115": True},
        }
        self.source_provider = FakeShareProvider()
        self.target_provider = FakeTargetProvider()
        self.patchers = [
            patch.object(ccj, "get_config", return_value=self.cfg),
            patch.object(ccj, "_get_provider_or_none", side_effect=self._fake_get_provider),
            patch.object(ccj, "_send_notify_content", MagicMock()),
            patch.object(ccj, "notify_channel_ready", return_value=False),
            patch.object(ccj, "build_notify_runtime_config", return_value={"enabled": False}),
            patch.object(ccj, "submit_background", MagicMock()),
            patch.object(ccj, "_trigger_single_file_monitor_refresh", MagicMock()),
            patch.object(ccj, "_trigger_folder_monitor_refresh", MagicMock()),
        ]
        for patcher in self.patchers:
            patcher.start()

    def tearDown(self):
        for patcher in self.patchers:
            patcher.stop()
        db.DB_PATH = self.original_db_path
        db._DB_ENSURED = self.original_db_ensured
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _fake_get_provider(self, name):
        if name == "quark":
            return self.source_provider
        if name == "115":
            return self.target_provider
        return None

    def _create_resource_job(self, *, extra=None, status="submitted", detail="正在跨盘复制", monitor_task_name="", inbox_task_name=""):
        payload = {
            "savepath": "影视库/电影",
            "monitor_task_name": monitor_task_name,
            "inbox_task_name": inbox_task_name,
            "auto_refresh": False,
            "share_selection": {"selected_entries": [SAMPLE_ENTRY]},
            "extra": {
                "cross_copy_target_provider": "115",
                "cross_copy_target_label": "115网盘",
                "cross_copy_staging_folder_id": "staging-folder",
                **(extra or {}),
            },
        }
        resource_id = resource_jobs.create_resource_job(
            {"title": "测试电影", "link_url": QUARK_URL, "link_type": "quark"}, payload
        )
        resource_jobs.update_resource_job(resource_id, status=status, status_detail=detail)
        return resource_id

    def _create_cc_job(self, resource_id, *, status="pending", result=None, **overrides):
        params = dict(
            title="测试电影",
            source_provider="quark",
            target_provider="115",
            source_file_id="staged-1",
            target_dir_id="dir-115",
            target_savepath="影视库/电影",
            source_path="/云下载/跨盘中转/资源转存-1/movie.mkv",
            filename="movie.mkv",
            file_size=1024,
            source_mode="save_first",
            origin=ccj.RESOURCE_SHARE_ORIGIN,
            origin_ref=f"resource:{resource_id}",
            source_is_dir=False,
        )
        params.update(overrides)
        cc_job_id = ccj.create_cross_copy_job(**params)
        if status != "pending" or result is not None:
            fields = {"status": status}
            if result is not None:
                fields["result"] = result
            ccj.update_cross_copy_job(cc_job_id, **fields)
        return cc_job_id


class ResourceShareOriginSyncTest(ResourceCrossCopyDbTestBase):
    def test_all_success_marks_resource_job_completed_and_cleans_staging_folder(self):
        resource_id = self._create_resource_job()
        self._create_cc_job(resource_id, status="completed", result={"status": "uploaded"})
        ccj._sync_resource_share_origin_job(f"resource:{resource_id}", self.cfg)

        job = resource_jobs.get_resource_job(resource_id, include_private=True)
        self.assertEqual(job["status"], "completed")
        self.assertIn("跨盘复制到115网盘已完成（1 个复制任务）", job["status_detail"])
        self.assertIn("未纳入文件夹监控，不会自动生成 STRM", job["status_detail"])
        self.assertIn(["staging-folder"], self.source_provider.deleted)

    def test_all_success_with_monitor_task_mentions_trigger(self):
        resource_id = self._create_resource_job(monitor_task_name="电影监控")
        self._create_cc_job(resource_id, status="completed", result={"status": "uploaded"})
        ccj._sync_resource_share_origin_job(f"resource:{resource_id}", self.cfg)

        job = resource_jobs.get_resource_job(resource_id, include_private=True)
        self.assertEqual(job["status"], "completed")
        self.assertIn("已触发监控任务（电影监控）", job["status_detail"])
        self.assertNotIn("不会自动生成 STRM", job["status_detail"])

    def test_all_success_with_inbox_registers_quick_import(self):
        resource_id = self._create_resource_job(
            inbox_task_name="电影接收夹",
            extra={"quick_import_inbox": 1, "inbox_task_name": "电影接收夹"},
        )
        self._create_cc_job(resource_id, status="completed", result={"status": "uploaded"})
        with patch("app.services.quick_import.notify_quick_import") as notify:
            ccj._sync_resource_share_origin_job(f"resource:{resource_id}", self.cfg)

        job = resource_jobs.get_resource_job(resource_id, include_private=True)
        self.assertEqual(job["status"], "completed")
        self.assertIn("已登记接收夹整理", job["status_detail"])
        notify.assert_called_once_with(
            "import",
            source_ref=f"resource:{resource_id}",
            task_name="电影接收夹",
        )

    def test_partial_failure_marks_resource_job_failed(self):
        resource_id = self._create_resource_job()
        self._create_cc_job(resource_id, status="completed", result={"status": "uploaded"})
        self._create_cc_job(
            resource_id,
            status="failed",
            source_file_id="staged-2",
            result={"status": "failed"},
        )
        ccj._sync_resource_share_origin_job(f"resource:{resource_id}", self.cfg)

        job = resource_jobs.get_resource_job(resource_id, include_private=True)
        self.assertEqual(job["status"], "failed")
        self.assertIn("跨盘复制到115网盘部分完成（成功 1，失败 1）", job["status_detail"])
        self.assertIn("任务中心 → 跨盘复制", job["status_detail"])

    def test_folder_partial_result_marks_resource_job_failed(self):
        resource_id = self._create_resource_job()
        self._create_cc_job(
            resource_id,
            status="completed",
            result={"status": "partial"},
            source_is_dir=True,
        )
        ccj._sync_resource_share_origin_job(f"resource:{resource_id}", self.cfg)

        job = resource_jobs.get_resource_job(resource_id, include_private=True)
        self.assertEqual(job["status"], "failed")
        self.assertIn("1 个任务有文件失败", job["status_detail"])

    def test_all_failed_marks_resource_job_failed(self):
        resource_id = self._create_resource_job()
        self._create_cc_job(resource_id, status="failed", result={"status": "failed"})
        ccj._sync_resource_share_origin_job(f"resource:{resource_id}", self.cfg)

        job = resource_jobs.get_resource_job(resource_id, include_private=True)
        self.assertEqual(job["status"], "failed")
        self.assertIn("跨盘复制到115网盘失败（1 个复制任务）", job["status_detail"])

    def test_pending_job_keeps_resource_job_waiting(self):
        resource_id = self._create_resource_job()
        self._create_cc_job(resource_id, status="completed", result={"status": "uploaded"})
        self._create_cc_job(resource_id, status="pending", source_file_id="staged-2")
        ccj._sync_resource_share_origin_job(f"resource:{resource_id}", self.cfg)

        job = resource_jobs.get_resource_job(resource_id, include_private=True)
        self.assertEqual(job["status"], "submitted")
        self.assertEqual(job["status_detail"], "正在跨盘复制")
        self.assertEqual(self.source_provider.deleted, [])

    def test_manual_cancel_detail_is_not_overwritten(self):
        resource_id = self._create_resource_job(status="failed", detail="已手动取消导入任务")
        self._create_cc_job(resource_id, status="completed", result={"status": "uploaded"})
        ccj._sync_resource_share_origin_job(f"resource:{resource_id}", self.cfg)

        job = resource_jobs.get_resource_job(resource_id, include_private=True)
        self.assertEqual(job["status"], "failed")
        self.assertEqual(job["status_detail"], "已手动取消导入任务")

    def test_previous_cross_copy_failure_can_be_overwritten_on_retry(self):
        resource_id = self._create_resource_job(
            status="failed",
            detail="跨盘复制到115网盘失败（1 个复制任务），可在「任务中心 → 跨盘复制」查看原因并重试",
        )
        self._create_cc_job(resource_id, status="completed", result={"status": "uploaded"})
        ccj._sync_resource_share_origin_job(f"resource:{resource_id}", self.cfg)

        job = resource_jobs.get_resource_job(resource_id, include_private=True)
        self.assertEqual(job["status"], "completed")


class CrossCopyResourceShareCleanupTest(ResourceCrossCopyDbTestBase):
    def test_single_file_success_deletes_staged_source(self):
        cc_job_id = self._create_cc_job(1, source_file_id="staged-f1")
        from app.services import cross_cloud_copy as xcc

        copy_result = xcc.CopyFileResult(
            status="uploaded",
            source_provider="quark",
            target_provider="115",
            file_id="F-1",
            name="movie.mkv",
            size=1024,
            sha1="ABC",
            message="已完成",
        )
        with patch.object(xcc, "copy_file_across_clouds", return_value=copy_result):
            asyncio.run(ccj.run_cross_copy_job(cc_job_id))

        self.assertEqual(self.source_provider.deleted, [["staged-f1"]])
        self.assertEqual(ccj.get_cross_copy_job(cc_job_id)["status"], "completed")

    def test_single_file_skipped_still_deletes_staged_source(self):
        cc_job_id = self._create_cc_job(1, source_file_id="staged-f2")
        from app.services import cross_cloud_copy as xcc

        copy_result = xcc.CopyFileResult(
            status="skipped",
            source_provider="quark",
            target_provider="115",
            file_id="",
            name="movie.mkv",
            size=1024,
            sha1="ABC",
            message="目标已存在同名同大小文件，跳过",
        )
        with patch.object(xcc, "copy_file_across_clouds", return_value=copy_result):
            asyncio.run(ccj.run_cross_copy_job(cc_job_id))

        self.assertEqual(self.source_provider.deleted, [["staged-f2"]])

    def test_manual_origin_does_not_delete_source(self):
        cc_job_id = self._create_cc_job(
            1, source_file_id="manual-f1", origin="manual", origin_ref=""
        )
        from app.services import cross_cloud_copy as xcc

        copy_result = xcc.CopyFileResult(
            status="uploaded",
            source_provider="quark",
            target_provider="115",
            file_id="F-2",
            name="movie.mkv",
            size=1024,
            sha1="ABC",
            message="已完成",
        )
        with patch.object(xcc, "copy_file_across_clouds", return_value=copy_result):
            asyncio.run(ccj.run_cross_copy_job(cc_job_id))

        self.assertEqual(self.source_provider.deleted, [])

    def test_delete_source_after_disabled_keeps_staged_source(self):
        self.cfg["cross_copy_delete_source_after"] = False
        cc_job_id = self._create_cc_job(1, source_file_id="staged-f3")
        from app.services import cross_cloud_copy as xcc

        copy_result = xcc.CopyFileResult(
            status="uploaded",
            source_provider="quark",
            target_provider="115",
            file_id="F-3",
            name="movie.mkv",
            size=1024,
            sha1="ABC",
            message="已完成",
        )
        with patch.object(xcc, "copy_file_across_clouds", return_value=copy_result):
            asyncio.run(ccj.run_cross_copy_job(cc_job_id))

        self.assertEqual(self.source_provider.deleted, [])

    def test_folder_completed_deletes_staged_folder(self):
        cc_job_id = self._create_cc_job(
            1, source_file_id="staged-folder", source_is_dir=True, filename="剧集包"
        )
        job = ccj.get_cross_copy_job(cc_job_id)
        result = SimpleNamespace(
            status="completed",
            folder_name="剧集包",
            total_bytes=2048,
            message="整个文件夹复制完成",
            to_dict=lambda: {"status": "completed"},
        )
        ccj._finish_folder_job(cc_job_id, job, self.cfg, result)

        self.assertEqual(self.source_provider.deleted, [["staged-folder"]])
        self.assertEqual(ccj.get_cross_copy_job(cc_job_id)["status"], "completed")

    def test_folder_partial_keeps_staged_folder(self):
        cc_job_id = self._create_cc_job(
            1, source_file_id="staged-folder-2", source_is_dir=True, filename="剧集包"
        )
        job = ccj.get_cross_copy_job(cc_job_id)
        result = SimpleNamespace(
            status="partial",
            folder_name="剧集包",
            total_bytes=2048,
            message="部分完成",
            to_dict=lambda: {"status": "partial"},
        )
        ccj._finish_folder_job(cc_job_id, job, self.cfg, result)

        self.assertEqual(self.source_provider.deleted, [])
        self.assertEqual(ccj.get_cross_copy_job(cc_job_id)["status"], "completed")

    def test_find_existing_resource_job_separates_target_provider(self):
        cross_id = self._create_resource_job()
        same_id = self._create_resource_job(extra={"cross_copy_target_provider": ""})
        resource = {"title": "测试电影", "link_url": QUARK_URL, "link_type": "quark"}

        found_cross = resource_jobs.find_existing_resource_job(
            resource, "影视库/电影", target_provider="115"
        )
        self.assertEqual(found_cross["id"], cross_id)
        found_same = resource_jobs.find_existing_resource_job(
            resource, "影视库/电影", target_provider=""
        )
        self.assertEqual(found_same["id"], same_id)
        found_other = resource_jobs.find_existing_resource_job(
            resource, "影视库/电影", target_provider="quark"
        )
        self.assertEqual(found_other, {})

    def test_capabilities_expose_supports_upload(self):
        caps = {item["name"]: item for item in get_all_capabilities()}
        self.assertIn("115", caps)
        self.assertIn("quark", caps)
        self.assertTrue(caps["115"]["supports_upload"])
        self.assertTrue(caps["quark"]["supports_upload"])
        self.assertIn("supports_upload", caps["115"])


class ResourceShareBrowseGenericProviderTest(unittest.IsolatedAsyncioTestCase):
    """通用分享浏览分支必须兼容真实 Provider 的 list_share_entries 签名。"""

    async def test_aliyun_share_browse_does_not_pass_unknown_diagnostics_kwarg(self):
        from app.providers.aliyun import AliyunProvider

        provider = AliyunProvider()
        page = {
            "items": [
                {
                    "file_id": "ali-file-1",
                    "name": "示例电影.mkv",
                    "type": "file",
                    "size": 2048,
                    "parent_file_id": "root",
                    "drive_id": "drive-1",
                },
                {
                    "file_id": "ali-dir-1",
                    "name": "剧集文件夹",
                    "type": "folder",
                    "parent_file_id": "root",
                    "drive_id": "drive-1",
                },
            ],
            "next_marker": "",
        }
        with mock.patch.object(AliyunProvider, "_is_open_access_mode", return_value=False), \
             mock.patch.object(AliyunProvider, "_get_share_token", return_value="share-token-1"), \
             mock.patch.object(AliyunProvider, "_list_share_page", return_value=page) as page_mock:
            result = await resource_routes._list_resource_share_entries_with_provider(
                provider,
                "refresh-token",
                "https://www.alipan.com/s/abc123",
                "",
                "",
                "0",
                0,
                100,
                paged=False,
                folders_only=False,
            )

        self.assertEqual([entry["id"] for entry in result["entries"]], ["ali-file-1", "ali-dir-1"])
        self.assertTrue(result["entries"][1]["is_dir"])
        self.assertEqual(result["share_code"], "abc123")
        self.assertEqual(result["count"], 2)
        self.assertFalse(result["has_more"])
        # 根目录传 "0" 时阿里分享接口要的是 "root"
        self.assertEqual(page_mock.call_args.args[3], "root")


class ResourceCrossCopyFrontendTest(unittest.TestCase):
    def test_template_has_target_provider_selector_before_save_dir(self):
        html = (ROOT / "templates/partials/modals/resource_import.html").read_text(encoding="utf-8")
        for marker in (
            'id="resource-target-provider-section"',
            'id="resource-target-provider-options"',
            'id="resource-target-provider-note"',
        ):
            self.assertIn(marker, html)
        self.assertLess(
            html.index('id="resource-target-provider-section"'),
            html.index('id="resource-savepath-provider-label"'),
        )

    def test_core_helpers_and_source_cookie_check(self):
        core = (ROOT / "static/js/modules/resource/core.js").read_text(encoding="utf-8")
        for name in (
            "getResourceSourceProviderForLinkType",
            "getResourceCrossCopyTargetOptions",
            "getResourceTargetProviderForLinkType",
            "isResourceCrossCopySaveActive",
            "renderResourceTargetProviderOptions",
        ):
            self.assertIn(f"function {name}(", core)
        self.assertIn(
            "return isProviderCookieConfigured(getResourceSourceProviderForLinkType(linkType));",
            core,
        )
        self.assertIn("renderResourceTargetProviderOptions();", core)
        self.assertIn("getResourceProviderForLinkType,\n            getResourceSourceProviderForLinkType,", core)

    def test_import_modal_posts_target_provider_and_switches_folder(self):
        modal = (ROOT / "static/js/modules/resource/import-modal.js").read_text(encoding="utf-8")
        self.assertIn("function setResourceTargetProvider(", modal)
        self.assertIn("payload.target_provider = currentProvider;", modal)
        self.assertIn("payload.cross_copy = true;", modal)
        self.assertIn("跨盘保存到 ${currentProviderLabel}", modal)
        self.assertIn("resourceTargetProvider = '';", modal)

    def test_browser_and_receive_code_use_source_provider_label(self):
        folder_api = (ROOT / "static/js/modules/resource/folder-api.js").read_text(encoding="utf-8")
        browser = (ROOT / "static/js/modules/resource/browser.js").read_text(encoding="utf-8")
        self.assertIn(
            "getResourceProviderLabel(getResourceSourceProviderForLinkType(resourceModalLinkType))",
            folder_api,
        )
        self.assertIn("getResourceSourceProviderLabel", folder_api)
        self.assertIn("ctx.getResourceSourceProviderLabel", browser)

    def test_cross_copy_ui_labels_resource_share_origin(self):
        ui = (ROOT / "static/js/modules/cross_copy/ui.js").read_text(encoding="utf-8")
        self.assertIn("resource_share: '资源转存'", ui)

    def test_css_has_target_provider_styles_for_both_themes(self):
        css = (ROOT / "static/css/index.css").read_text(encoding="utf-8")
        self.assertIn(".resource-target-provider-option.is-active", css)
        self.assertIn("html.theme-day .resource-target-provider-option.is-active", css)
        self.assertIn("html.theme-day .resource-target-provider-note", css)


if __name__ == "__main__":
    unittest.main()
