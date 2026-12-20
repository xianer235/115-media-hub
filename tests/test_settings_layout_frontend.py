import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SETTINGS_TEMPLATE_PATH = ROOT / "templates/partials/pages/settings.html"
SETTINGS_MODULE_PATH = ROOT / "static/js/modules/tabs/settings.js"
INDEX_SCRIPT_PATH = ROOT / "static/js/index.js"
INDEX_CSS_PATH = ROOT / "static/css/index.css"

SECTION_KEYS = ["account", "network", "proxy", "strm", "seerr", "sources", "metadata", "system"]


class SettingsSectionLayoutFrontendTest(unittest.TestCase):
    """设置页改成「顶部横向分区条 + 单开折叠卡片」后的结构回归。"""

    def setUp(self):
        self.template = SETTINGS_TEMPLATE_PATH.read_text(encoding="utf-8")

    def test_template_has_section_nav_with_expand_controls(self):
        self.assertIn('id="settings-section-navbar"', self.template)
        self.assertIn('id="settings-section-nav"', self.template)
        self.assertIn('aria-label="设置分区导航"', self.template)
        self.assertIn('onclick="expandAllSettingsSections()"', self.template)
        self.assertIn('onclick="collapseAllSettingsSections()"', self.template)

    def test_template_has_one_collapsible_card_per_section(self):
        for key in SECTION_KEYS:
            self.assertIn(f'data-settings-section="{key}"', self.template)
        self.assertEqual(self.template.count('class="settings-section-head"'), len(SECTION_KEYS))
        self.assertEqual(self.template.count("settings-section-body"), len(SECTION_KEYS))

    def test_template_drops_manual_order_and_numbered_titles(self):
        self.assertNotIn('style="order:', self.template)
        # 步骤号必须是 1..N 连续：出现过 2b / 6b 说明是补丁式追加，重排后不再允许。
        for step in range(1, len(SECTION_KEYS) + 1):
            self.assertIn(f'data-settings-step="{step}"', self.template)
        self.assertNotIn('data-settings-step="2b"', self.template)
        self.assertNotIn('data-settings-step="6b"', self.template)
        self.assertNotIn(">9. 批量整理过滤词", self.template)
        self.assertIn(">批量整理过滤词（可选）<", self.template)

    def test_proxy_section_precedes_sources_that_depend_on_it(self):
        # TG 拉取、TMDB 查询、资源外链都走代理，代理必须排在它们前面。
        proxy_at = self.template.index('data-settings-subgroup="proxy"')
        for area in ("tg", "pansou", "tmdb", "ai"):
            self.assertLess(proxy_at, self.template.index(f'data-settings-subgroup="{area}"'))

    def test_all_original_areas_survive_the_merge(self):
        # 11 个分区合并成 6 组后，原来每块内容都必须还在，且只出现一次（防止搬块时漏抄 / 重复）。
        areas = [
            "auth", "strm", "seerr", "emby-bridge", "tg", "pansou", "proxy",
            "tmdb", "ai", "filter", "notify", "security", "storage",
        ]
        for area in areas:
            self.assertEqual(
                self.template.count(f'data-settings-subgroup="{area}"'), 1, f"分组 {area} 丢失或重复"
            )
        # 每组至少一块，总数对得上
        self.assertEqual(self.template.count('class="settings-subgroup '), len(areas))

    def test_merged_groups_keep_subgroup_titles(self):
        # 一组里装多块时必须有小标题，否则合并后又变成一坨。
        titles = re.findall(r'class="settings-subgroup-title[^"]*">([^<]+)<', self.template)
        self.assertEqual(len(titles), 12)  # 13 块里「网盘与账号」只有一块，不需要小标题
        self.assertIn("Seerr 点播对接", titles)

    def test_section_heads_control_existing_bodies(self):
        head_ids = re.findall(r'class="settings-section-head"[^>]*aria-controls="([^"]+)"', self.template)
        self.assertEqual(len(head_ids), len(SECTION_KEYS))
        self.assertEqual(len(set(head_ids)), len(SECTION_KEYS))
        for body_id in head_ids:
            self.assertIn(f'id="{body_id}"', self.template)
        # 折叠态在模板里默认收起，具体展开哪一个由 JS 决定。
        self.assertEqual(self.template.count('aria-expanded="false"'), len(SECTION_KEYS))

    def test_long_help_texts_are_folded(self):
        self.assertEqual(self.template.count('class="settings-help-fold"'), 3)
        self.assertEqual(self.template.count("<summary>查看说明"), 3)
        self.assertIn("兼容 DeepSeek / Qwen / OpenAI / 本地 Ollama", self.template)
        self.assertIn("推送范围：订阅成功入库", self.template)
        self.assertIn("油猴脚本和文件夹监控的关系", self.template)

    def test_save_button_lives_in_sticky_nav(self):
        # 底部固定保存条已移除，保存入口移进顶部吸顶条，释放页面底部空间。
        self.assertNotIn('id="settings-save-dock"', self.template)
        self.assertNotIn("settings-save-card", self.template)
        actions = re.search(r'<div class="settings-section-nav-actions">(.*?)</div>', self.template, re.S)
        self.assertIsNotNone(actions)
        self.assertIn('class="settings-section-save-btn"', actions.group(1))
        self.assertIn('onclick="saveSettings()"', actions.group(1))
        self.assertIn("保存全部配置", actions.group(1))
        css = INDEX_CSS_PATH.read_text(encoding="utf-8")
        self.assertNotIn("settings-save-card", css)
        self.assertNotIn("has-inline-save-dock", css)
        self.assertIn(".settings-section-save-btn", css)
        source = INDEX_SCRIPT_PATH.read_text(encoding="utf-8")
        self.assertNotIn("syncSettingsSaveDock", source)
        boot_source = (ROOT / "static/js/modules/app/boot.js").read_text(encoding="utf-8")
        self.assertNotIn("syncSettingsSaveDock", boot_source)

    def test_settings_module_implements_section_nav(self):
        source = SETTINGS_MODULE_PATH.read_text(encoding="utf-8")
        self.assertIn("export function initSettingsSectionNav", source)
        self.assertIn("export function openSettingsSection", source)
        self.assertIn("export function expandAllSettingsSections", source)
        self.assertIn("export function collapseAllSettingsSections", source)
        self.assertIn("export function refreshSettingsSectionSummaries", source)
        self.assertIn("const SETTINGS_OPEN_SECTION_STORAGE_KEY = 'settings-open-section'", source)
        self.assertIn("localStorage.setItem(SETTINGS_OPEN_SECTION_STORAGE_KEY", source)
        # 单开手风琴：打开一个就收起其它，重复点击可收起。
        self.assertIn("cards.forEach((card) => setSettingsSectionOpen(card, card === target));", source)
        self.assertIn("classList.toggle('is-open'", source)
        self.assertIn("aria-current", source)

    def test_ensure_tab_data_initializes_section_nav(self):
        source = SETTINGS_MODULE_PATH.read_text(encoding="utf-8")
        self.assertIn("initSettingsSectionNav();", source)
        self.assertIn("refreshSettingsSectionSummaries();", source)

    def test_index_script_measures_toolbar_and_exposes_actions(self):
        source = INDEX_SCRIPT_PATH.read_text(encoding="utf-8")
        self.assertIn("--shell-toolbar-h", source)
        self.assertIn("function expandAllSettingsSections()", source)
        self.assertIn("function collapseAllSettingsSections()", source)

    def test_styles_cover_sticky_nav_and_day_theme(self):
        css = INDEX_CSS_PATH.read_text(encoding="utf-8")
        self.assertIn(".settings-section-navbar", css)
        self.assertIn("top: calc(var(--shell-toolbar-h, 72px) + 8px);", css)
        self.assertIn(".settings-section-card:not(.is-open) > .settings-section-body", css)
        self.assertIn("html.theme-day .settings-section-navbar", css)
        self.assertIn(".settings-help-fold[open] > summary", css)

    def test_system_section_is_named_account_and_storage_with_clear_split(self):
        # 原「系统与存储」名不副实；拆成「账号与安全」+「跨盘复制与暂存」两块，
        # 暂存目录独立保存按钮要写明立即生效，避免和顶部「保存全部配置」混淆。
        self.assertIn('data-settings-title="账号与存储"', self.template)
        self.assertIn('data-settings-nav-label="账号与存储"', self.template)
        self.assertIn(">账号与安全<", self.template)
        self.assertIn(">跨盘复制与暂存<", self.template)
        self.assertIn("保存目录（立即生效）", self.template)
        self.assertNotIn("<style>", self.template)
        self.assertIn(".settings-subgroup-title", INDEX_CSS_PATH.read_text(encoding="utf-8"))
        # 反引号必须渲染成代码样式，不能原样留在页面上
        self.assertNotIn("`X-Webhook-Token`", self.template)


class SettingsPlaybackSplitTest(unittest.TestCase):
    """0.16.9：原「播放与点播」拆成「STRM 设置」与「Seerr 与影视库」两个一级分区。"""

    def setUp(self):
        self.template = SETTINGS_TEMPLATE_PATH.read_text(encoding="utf-8")
        self.module = SETTINGS_MODULE_PATH.read_text(encoding="utf-8")
        self.script = INDEX_SCRIPT_PATH.read_text(encoding="utf-8")

    def _section(self, start_key):
        start = self.template.index(f'data-settings-section="{start_key}"')
        end = self.template.find('<section id="settings-group-', start + 10)
        return self.template[start:end if end != -1 else len(self.template)]

    def test_two_sections_replace_the_old_playback_group(self):
        self.assertNotIn('data-settings-section="library"', self.template)
        self.assertIn('data-settings-section="strm" data-settings-step="4"', self.template)
        self.assertIn('data-settings-section="seerr" data-settings-step="5"', self.template)
        self.assertLess(
            self.template.index('data-settings-section="strm"'),
            self.template.index('data-settings-section="seerr"'),
        )

    def test_subgroups_live_in_the_right_section(self):
        strm_section = self._section("strm")
        self.assertIn('data-settings-subgroup="strm"', strm_section)
        self.assertNotIn('data-settings-subgroup="seerr"', strm_section)
        self.assertNotIn('data-settings-subgroup="emby-bridge"', strm_section)

        seerr_section = self._section("seerr")
        self.assertIn('data-settings-subgroup="seerr"', seerr_section)
        self.assertIn('data-settings-subgroup="emby-bridge"', seerr_section)
        self.assertNotIn('data-settings-subgroup="strm"', seerr_section)

    def test_long_explanations_moved_into_info_buttons(self):
        # 一级界面只留字段名：这几段长文案不能再平铺在页面上。
        for flat_text in (
            "对接方法：在 Seerr",
            "① 识别已有库存",
            "Seerr 点播与推荐页订阅的电影共用此目录",
            "密码留空时用已保存的那份",
        ):
            self.assertNotIn(flat_text, self.template)
        for helper in ("showStrmHelp()", "showSeerrHelp()", "showJysBridgeHelp()"):
            self.assertIn(helper, self.template)
            self.assertIn(f"function {helper[:-2]}", self.script)

    def test_jys_help_explains_nfo_tmdb_id(self):
        """影视库接入说明要提醒「影视文件夹别放没有 TMDB 编号的 NFO」，否则库存判重认不出来。"""
        self.assertIn("NFO", self.script)
        self.assertIn('uniqueid type="tmdb"', self.script)
        self.assertIn("立即刷新库存索引", self.script)

    def test_jys_inventory_refresh_interval_is_configurable(self):
        """极影视库存刷新不能写死每天一次：设置页要有 1~720 小时的数字输入框。"""
        self.assertIn('id="jys_inventory_refresh_hours"', self.template)
        self.assertIn('id="jys_inventory_refresh_hours" type="number" min="1" max="720"', self.template)
        module = SETTINGS_MODULE_PATH.read_text(encoding="utf-8")
        self.assertIn("'jys_inventory_refresh_hours'", module)
        self.assertIn("cfg.jys_inventory_refresh_hours = Math.min(720, Math.max(1", module)

    def test_section_summaries_cover_new_keys(self):
        self.assertIn("case 'strm'", self.module)
        self.assertIn("case 'seerr'", self.module)
        self.assertNotIn("case 'library'", self.module)


if __name__ == "__main__":
    unittest.main()
