"""极影视库存索引（jys_inventory）测试。

覆盖：条目抽取（有 TMDB ID 才收、BoxSet/Folder 等聚合类型过滤、Series 映射成 tv、
年份解析）、批量查询（精确匹配、空入参、非法 id）。数据库走项目自己的 DB_PATH，
用临时路径替换避免污染真实 data.db；极影视登录与拉库不真连，只测纯函数。
"""

import os
import unittest
from unittest import mock

from app.services import jys_inventory as jys
from app import db as db_module


def _item(**kw):
    base = {
        "Name": "测试片",
        "Type": "Movie",
        "ProductionYear": 2020,
        "ProviderIds": {"Tmdb": "12345"},
        "Id": "video_x",
    }
    base.update(kw)
    return base


class ExtractRowsTest(unittest.TestCase):
    def test_movie_with_tmdb(self):
        rows = jys._extract_inventory_rows([_item(Name="阿凡达", Type="Movie", ProductionYear=2009, ProviderIds={"Tmdb": "19995"})])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["tmdb_id"], 19995)
        self.assertEqual(rows[0]["media_type"], "movie")
        self.assertEqual(rows[0]["year"], 2009)

    def test_series_maps_to_tv(self):
        rows = jys._extract_inventory_rows([_item(Name="尚公主", Type="Series", ProductionYear=2025, ProviderIds={"Tmdb": "286171"})])
        self.assertEqual(rows[0]["media_type"], "tv")

    def test_skips_boxset_and_folder(self):
        items = [
            _item(Name="海贼王 剧场版（系列）", Type="BoxSet", ProviderIds=None),
            _item(Name="TMDB TOP100", Type="Folder", ProviderIds={}),
            _item(Name="正常电影", Type="Movie", ProviderIds={"Tmdb": "1"}),
        ]
        rows = jys._extract_inventory_rows(items)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "正常电影")

    def test_skips_missing_tmdb(self):
        rows = jys._extract_inventory_rows([
            _item(Name="无 ID 电影", Type="Movie", ProviderIds={}),
            _item(Name="无 ID 剧", Type="Series", ProviderIds=None),
        ])
        self.assertEqual(rows, [])

    def test_year_none_when_missing(self):
        rows = jys._extract_inventory_rows([_item(Name="无年份", Type="Movie", ProductionYear=None, ProviderIds={"Tmdb": "9"})])
        self.assertIsNone(rows[0]["year"])

    def test_skips_empty_name(self):
        rows = jys._extract_inventory_rows([_item(Name="", Type="Movie", ProviderIds={"Tmdb": "9"})])
        self.assertEqual(rows, [])

    def test_non_dict_item_ignored(self):
        rows = jys._extract_inventory_rows(["not-a-dict", None, 42])
        self.assertEqual(rows, [])


class ExtractSeasonRowsTest(unittest.TestCase):
    """季条目 → (tmdb_id, season_number, episode_count)。"""

    MAP = {"series_a": 1413, "series_b": 999}

    def _season(self, **kw):
        base = {"Type": "Season", "SeriesId": "series_a", "IndexNumber": 1,
                "ChildCount": 12, "Name": "第 1 季"}
        base.update(kw)
        return base

    def test_maps_series_id_to_tmdb_and_keeps_episode_count(self):
        rows = jys._extract_season_rows([self._season()], self.MAP)
        self.assertEqual(rows, [{"tmdb_id": 1413, "season_number": 1, "episode_count": 12}])

    def test_falls_back_to_parent_id(self):
        rows = jys._extract_season_rows([self._season(SeriesId=None, ParentId="series_b")], self.MAP)
        self.assertEqual(rows[0]["tmdb_id"], 999)

    def test_skips_unknown_series(self):
        self.assertEqual(jys._extract_season_rows([self._season(SeriesId="series_unknown")], self.MAP), [])

    def test_skips_out_of_range_season_number(self):
        # 实测 6.6% 的季是番剧/综艺把集数写进季号，最大到 452，这种不能入库
        rows = jys._extract_season_rows(
            [self._season(IndexNumber=452), self._season(IndexNumber=0), self._season(IndexNumber=None)],
            self.MAP,
        )
        self.assertEqual(rows, [])

    def test_keeps_season_at_upper_bound(self):
        rows = jys._extract_season_rows([self._season(IndexNumber=jys.MAX_TRUSTED_SEASON_NUMBER)], self.MAP)
        self.assertEqual(rows[0]["season_number"], jys.MAX_TRUSTED_SEASON_NUMBER)

    def test_missing_episode_count_becomes_none(self):
        rows = jys._extract_season_rows([self._season(ChildCount=None)], self.MAP)
        self.assertIsNone(rows[0]["episode_count"])

    def test_zero_episode_count_becomes_none(self):
        rows = jys._extract_season_rows([self._season(ChildCount=0)], self.MAP)
        self.assertIsNone(rows[0]["episode_count"])

    def test_ignores_non_season_items(self):
        rows = jys._extract_season_rows(
            [{"Type": "Series", "SeriesId": "series_a", "IndexNumber": 1}, {"Type": "Episode"}], self.MAP
        )
        self.assertEqual(rows, [])

    def test_non_dict_ignored(self):
        self.assertEqual(jys._extract_season_rows([None, "x", 3], self.MAP), [])

    def test_series_tmdb_map_skips_movies(self):
        rows = [
            {"tmdb_id": 1, "media_type": "movie", "item_id": "m1"},
            {"tmdb_id": 2, "media_type": "tv", "item_id": "s1"},
        ]
        self.assertEqual(jys._series_tmdb_map(rows), {"s1": 2})

    def test_inventory_rows_keep_item_id(self):
        rows = jys._extract_inventory_rows([_item(Id="video_9")])
        self.assertEqual(rows[0]["item_id"], "video_9")


class RebuildInventoryTest(unittest.TestCase):
    """季表：传 season_rows 就重建，传 None 表示这次没拿到季、保留旧数据。"""

    def setUp(self):
        import tempfile
        self._td = tempfile.mkdtemp(prefix="jys-inventory-test-")
        self._patch = mock.patch.object(db_module, "DB_PATH", os.path.join(self._td, "test.db"))
        self._patch.start()
        db_module._DB_ENSURED = False

    def tearDown(self):
        self._patch.stop()
        import shutil
        shutil.rmtree(self._td, ignore_errors=True)

    def _season_count(self):
        conn = db_module.open_db()
        try:
            return conn.execute("SELECT COUNT(*) FROM jys_inventory_season").fetchone()[0]
        finally:
            conn.close()

    def _rows(self):
        return [{"tmdb_id": 1413, "name": "美国恐怖故事", "year": 2011, "media_type": "tv"}]

    def test_writes_season_rows(self):
        jys._rebuild_inventory(self._rows(), [
            {"tmdb_id": 1413, "season_number": 1, "episode_count": 12},
            {"tmdb_id": 1413, "season_number": 2, "episode_count": 13},
        ])
        self.assertEqual(self._season_count(), 2)

    def test_none_keeps_previous_seasons(self):
        jys._rebuild_inventory(self._rows(), [{"tmdb_id": 1413, "season_number": 1, "episode_count": 12}])
        jys._rebuild_inventory(self._rows(), None)
        self.assertEqual(self._season_count(), 1)

    def test_empty_list_clears_seasons(self):
        jys._rebuild_inventory(self._rows(), [{"tmdb_id": 1413, "season_number": 1, "episode_count": 12}])
        jys._rebuild_inventory(self._rows(), [])
        self.assertEqual(self._season_count(), 0)


class RefreshSeasonsTest(unittest.TestCase):
    """刷新时第二趟拉季；季全失败不能清掉上次的季标记。"""

    def setUp(self):
        import tempfile
        self._td = tempfile.mkdtemp(prefix="jys-inventory-test-")
        self._patch = mock.patch.object(db_module, "DB_PATH", os.path.join(self._td, "test.db"))
        self._patch.start()
        db_module._DB_ENSURED = False

    def tearDown(self):
        self._patch.stop()
        import shutil
        shutil.rmtree(self._td, ignore_errors=True)

    def _run(self, aggregate):
        settings = {"enabled": True, "upstream": "https://jys.example.com", "username": "u", "password": "p"}
        views = {"Items": [{"Id": "lib1", "Name": "剧集"}]}
        with mock.patch.object(jys, "_bridge_settings", return_value=settings), \
                mock.patch.object(jys, "_get_token", return_value={"uid": "u1", "token": "t", "server_id": "s"}), \
                mock.patch("app.services.emby_bridge._forward_json", return_value=(200, {}, views)), \
                mock.patch.object(jys, "_aggregate_items", side_effect=aggregate):
            return jys.refresh_jys_inventory()

    def test_seasons_are_indexed(self):
        series = {"Items": [{"Type": "Series", "Name": "美国恐怖故事", "Id": "s1",
                             "ProviderIds": {"Tmdb": "1413"}}]}
        seasons = {"Items": [{"Type": "Season", "SeriesId": "s1", "IndexNumber": 1,
                              "ChildCount": 12, "Name": "凶宅"}]}

        def aggregate(upstream, path, query, headers, page_size=300):
            return (200, {}, seasons if "Season" in query else series)

        result = self._run(aggregate)
        self.assertTrue(result["ok"])
        owned = jys.query_inventory([{"id": 1413}])
        self.assertEqual(owned[1413]["seasons"], {"1": 12})

    def test_queries_request_provider_ids_and_child_count(self):
        """Jellyfin 默认不返回 ProviderIds / Season.ChildCount，必须显式要。

        2026-12-07 实测：不带 ``Fields=ProviderIds`` 时每个条目都没有 TMDB ID，
        判重全空；不带 ``Fields=ChildCount`` 时季集数全是 None，「已有几季几集」
        退化成「已有」。
        """
        seen = {}
        series = {"Items": [{"Type": "Series", "Name": "美国恐怖故事", "Id": "s1",
                             "ProviderIds": {"Tmdb": "1413"}}]}

        def aggregate(upstream, path, query, headers, page_size=300):
            if "IncludeItemTypes=Season" in query:
                seen["season"] = query
                return (200, {}, {"Items": []})
            seen["items"] = query
            return (200, {}, series)

        self._run(aggregate)
        self.assertIn("Fields=ProviderIds", seen["items"])
        self.assertIn("Fields=ChildCount", seen["season"])

    def test_all_seasons_failing_keeps_previous_season_rows(self):
        jys._rebuild_inventory(
            [{"tmdb_id": 1413, "name": "美国恐怖故事", "year": 2011, "media_type": "tv"}],
            [{"tmdb_id": 1413, "season_number": 1, "episode_count": 12}],
        )
        series = {"Items": [{"Type": "Series", "Name": "美国恐怖故事", "Id": "s1",
                             "ProviderIds": {"Tmdb": "1413"}}]}

        def aggregate(upstream, path, query, headers, page_size=300):
            if "Season" in query:
                return (502, {}, {})
            return (200, {}, series)

        result = self._run(aggregate)
        self.assertTrue(result["ok"])
        self.assertEqual(jys.query_inventory([{"id": 1413}])[1413]["seasons"], {"1": 12})


class QueryInventoryTest(unittest.TestCase):

    def setUp(self):
        import tempfile
        self._td = tempfile.mkdtemp(prefix="jys-inventory-test-")
        self._patch = mock.patch.object(db_module, "DB_PATH", os.path.join(self._td, "test.db"))
        self._patch.start()
        db_module._DB_ENSURED = False

    def tearDown(self):
        self._patch.stop()
        import shutil
        shutil.rmtree(self._td, ignore_errors=True)

    def _seed(self, tmdb_ids):
        db_module.ensure_db()
        conn = db_module.open_db()
        try:
            conn.executemany(
                "INSERT OR REPLACE INTO jys_inventory (tmdb_id, name, year, media_type) VALUES (?, 'x', 2020, 'movie')",
                [(i,) for i in tmdb_ids],
            )
            conn.commit()
        finally:
            conn.close()

    def _seed_seasons(self, rows):
        db_module.ensure_db()
        conn = db_module.open_db()
        try:
            conn.executemany(
                "INSERT OR REPLACE INTO jys_inventory_season (tmdb_id, season_number, episode_count) VALUES (?, ?, ?)",
                rows,
            )
            conn.commit()
        finally:
            conn.close()

        self._seed([1, 2, 3])
        owned = jys.query_inventory([{"id": 1}, {"id": 2}, {"id": 999}])
        self.assertEqual(sorted(owned.keys()), [1, 2])
        # 电影命中时 seasons 是空字典，但不能是 False/None（前端靠 truthy 判断画角标）
        self.assertEqual(owned[1], {"seasons": {}})

    def test_query_empty_input(self):
        self.assertEqual(jys.query_inventory([]), {})
        self.assertEqual(jys.query_inventory(None), {})

    def test_query_ignores_invalid_ids(self):
        self._seed([1])
        owned = jys.query_inventory([{"id": "abc"}, {"id": 0}, {"id": -5}, {"id": 1}])
        self.assertEqual(sorted(owned.keys()), [1])

    def test_query_accepts_tmdb_id_field(self):
        self._seed([7])
        owned = jys.query_inventory([{"tmdb_id": 7}])
        self.assertEqual(sorted(owned.keys()), [7])

    def test_query_returns_seasons_with_episode_counts(self):
        self._seed([1413])
        self._seed_seasons([(1413, 1, 12), (1413, 2, 13)])
        owned = jys.query_inventory([{"id": 1413}])
        self.assertEqual(owned[1413]["seasons"], {"1": 12, "2": 13})

    def test_query_seasonless_tv_still_marked_owned(self):
        # 季拉取失败时只有条目没有季，别把「整部已有」也丢了
        self._seed([1413])
        owned = jys.query_inventory([{"id": 1413}])
        self.assertEqual(owned[1413], {"seasons": {}})


class RefreshFailureTest(unittest.TestCase):
    """拉库全失败时不能把索引清空，错误文案要能照着排查。"""

    def setUp(self):
        import tempfile
        self._td = tempfile.mkdtemp(prefix="jys-inventory-test-")
        self._patch = mock.patch.object(db_module, "DB_PATH", os.path.join(self._td, "test.db"))
        self._patch.start()
        db_module._DB_ENSURED = False

    def tearDown(self):
        self._patch.stop()
        import shutil
        shutil.rmtree(self._td, ignore_errors=True)

    def _count(self):
        db_module.ensure_db()
        conn = db_module.open_db()
        try:
            return conn.execute("SELECT COUNT(*) FROM jys_inventory").fetchone()[0]
        finally:
            conn.close()

    def test_all_libraries_failing_keeps_previous_index(self):
        db_module.ensure_db()
        conn = db_module.open_db()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO jys_inventory (tmdb_id, name, year, media_type) VALUES (1, '旧片', 2020, 'movie')"
            )
            conn.commit()
        finally:
            conn.close()

        settings = {"enabled": True, "upstream": "https://jys.example.com", "username": "u", "password": "p"}
        views = {"Items": [{"Id": "lib1", "Name": "电影"}]}
        with mock.patch.object(jys, "_bridge_settings", return_value=settings), \
                mock.patch.object(jys, "_get_token", return_value={"uid": "u1", "token": "t", "server_id": "s"}), \
                mock.patch("app.services.emby_bridge._forward_json", return_value=(200, {}, views)), \
                mock.patch.object(jys, "_aggregate_items", return_value=(502, {}, {})):
            result = jys.refresh_jys_inventory()

        self.assertFalse(result["ok"])
        self.assertIn("保留上次索引", result["msg"])
        self.assertEqual(self._count(), 1)  # 旧索引没被清空

    def test_tls_error_message_points_at_network(self):
        import ssl

        exc = ssl.SSLEOFError(8, "EOF occurred in violation of protocol")
        message = jys._explain_refresh_error(exc)
        self.assertIn("TLS", message)
        self.assertIn("局域网", message)

    def test_plain_error_kept_as_is(self):
        self.assertEqual(jys._explain_refresh_error(RuntimeError("极影视登录未返回用户 ID / token")),
                         "极影视登录未返回用户 ID / token")


class RefreshIntervalTest(unittest.TestCase):
    """设置页的「自动刷新间隔」：越界/非法值要夹回 1~720 小时，默认 24。"""

    def test_defaults_to_24_when_missing(self):
        self.assertEqual(jys.normalize_refresh_hours(None), 24)
        self.assertEqual(jys.normalize_refresh_hours(""), 24)

    def test_keeps_valid_hours(self):
        self.assertEqual(jys.normalize_refresh_hours(6), 6)
        self.assertEqual(jys.normalize_refresh_hours("12"), 12)
        self.assertEqual(jys.normalize_refresh_hours(5.9), 5)

    def test_clamps_out_of_range(self):
        self.assertEqual(jys.normalize_refresh_hours(0), 1)
        self.assertEqual(jys.normalize_refresh_hours(-8), 1)
        self.assertEqual(jys.normalize_refresh_hours(99999), 720)

    def test_invalid_text_falls_back_to_default(self):
        self.assertEqual(jys.normalize_refresh_hours("abc"), 24)

    def test_configured_seconds_follows_config(self):
        with mock.patch.object(jys, "get_config", return_value={"jys_inventory_refresh_hours": 6}):
            self.assertEqual(jys._configured_refresh_seconds(), 6 * 3600)

    def test_configured_seconds_falls_back_when_key_missing(self):
        with mock.patch.object(jys, "get_config", return_value={}):
            self.assertEqual(jys._configured_refresh_seconds(), 24 * 3600)

    def test_inventory_status_reports_refresh_hours(self):
        conn = mock.MagicMock()
        conn.execute.return_value.fetchone.return_value = (0,)
        with mock.patch.object(jys, "get_config", return_value={"jys_inventory_refresh_hours": 3}), \
                mock.patch.object(jys, "ensure_db"), \
                mock.patch.object(jys, "open_db", return_value=conn):
            self.assertEqual(jys.inventory_status()["refresh_hours"], 3)


class RefreshIntervalConfigTest(unittest.TestCase):
    """配置落盘时的归一化要和前端校验一致（1~720，缺省 24）。"""

    def test_normalize_config_clamps_and_fills_default(self):
        from app.core import normalize_config

        cases = {
            None: 24,
            "": 24,
            0: 1,
            "6": 6,
            720: 720,
            99999: 720,
            "abc": 24,
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                cfg = normalize_config({"jys_inventory_refresh_hours": raw})
                self.assertEqual(cfg["jys_inventory_refresh_hours"], expected)

    def test_normalize_config_adds_missing_key(self):
        from app.core import normalize_config

        self.assertEqual(normalize_config({})["jys_inventory_refresh_hours"], 24)


if __name__ == "__main__":
    unittest.main()
