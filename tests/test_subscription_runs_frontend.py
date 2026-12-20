"""订阅运行记录前端（static/js/modules/subscription/runs.js）分页与记录管理测试。

用 node + vm 实跑模块：桩出最小 DOM 与 MediaHubApi，断言
「每页 5 条、上一页/下一页走游标栈、页面标签跟随页码」，
以及模板里有分页与记录管理的入口（旧「加载更多」已移除）。
"""

import json
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUNS_PATH = ROOT / "static/js/modules/subscription/runs.js"
PAGE_TEMPLATE_PATH = ROOT / "templates/partials/pages/subscription.html"


def _run_pages_script():
    """返回 node 里跑出的三段快照：第 1 页 / 第 2 页 / 回到第 1 页。"""
    script = f"""
const fs = require('fs');
const vm = require('vm');

const elements = {{}};
function makeEl(id) {{
  if (!elements[id]) {{
    const classes = new Set();
    elements[id] = {{
      id, value: '', innerText: '', innerHTML: '', disabled: false, dataset: {{}},
      classList: {{
        add: (name) => classes.add(name),
        remove: (name) => classes.delete(name),
        contains: (name) => classes.has(name),
        toggle: (name, force) => {{
          const on = force === undefined ? !classes.has(name) : !!force;
          if (on) classes.add(name); else classes.delete(name);
          return on;
        }},
      }},
    }};
  }}
  return elements[id];
}}

const calls = [];
const pages = [
  {{ runs: [{{ id: 'r1', task_name: '凡人修仙传', media_type: 'tv', started_at: '2026-12-02T10:00:00', status: 'completed', hit_state: 'hit', hit_label: '命中 E1', duration_ms: 1200, counters: {{}}, trigger_label: '定时' }}], has_more: true, next_cursor: 'cursor-1', total: 7, stats: {{ hit: 1 }}, retention: {{ mode: 'days', days: 30 }} }},
  {{ runs: [{{ id: 'r2', task_name: '凡人修仙传', media_type: 'tv', started_at: '2026-12-02T09:00:00', status: 'completed', hit_state: 'miss', duration_ms: 900, counters: {{}}, trigger_label: '定时' }}], has_more: false, next_cursor: '', total: 7, stats: {{ hit: 1, miss: 1 }}, retention: {{ mode: 'longterm', days: 30 }} }},
];

const context = {{
  URLSearchParams,
  window: {{
    setInterval: () => 1,
    clearInterval: () => {{}},
    showToast: () => {{}},
    showLockedModal: () => {{}},
    hideLockedModal: () => {{}},
    MediaHubApi: {{
      getJson: async (url) => {{ calls.push(url); return pages[Math.min(calls.length - 1, pages.length - 1)]; }},
      postJson: async () => ({{ ok: true }}),
    }},
  }},
  document: {{ getElementById: (id) => makeEl(id), hidden: false }},
}};
vm.createContext(context);
vm.runInContext(fs.readFileSync({json.dumps(str(RUNS_PATH))}, 'utf8'), context);

(async () => {{
  await context.window.refreshSubscriptionRuns({{ reset: true }});
  const first = {{
    calls: calls.slice(),
    label: elements['subscription-run-page-label'].innerText,
    labelBottom: elements['subscription-run-page-label-bottom'].innerText,
    prevDisabled: elements['subscription-run-prev'].disabled,
    nextDisabled: elements['subscription-run-next'].disabled,
    bottomHidden: elements['subscription-run-pagination-bottom'].classList.contains('hidden'),
    summary: elements['subscription-run-summary'].innerText,
  }};
  await context.window.loadSubscriptionRunPage(1);
  const second = {{
    calls: calls.slice(),
    label: elements['subscription-run-page-label'].innerText,
    prevDisabled: elements['subscription-run-prev'].disabled,
    nextDisabled: elements['subscription-run-next'].disabled,
    summary: elements['subscription-run-summary'].innerText,
  }};
  await context.window.loadSubscriptionRunPage(-1);
  const back = {{ calls: calls.slice(), label: elements['subscription-run-page-label'].innerText }};
  process.stdout.write(JSON.stringify({{ first, second, back }}));
}})().catch((error) => {{ console.error(error); process.exit(1); }});
"""
    completed = subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True)
    if completed.returncode != 0:
        raise AssertionError(completed.stderr.strip())
    return json.loads(completed.stdout)


def _run_detail_script():
    """实跑详情弹窗渲染：分节/字段折叠、仅看问题筛选、概要卡片。"""
    script = f"""
const fs = require('fs');
const vm = require('vm');

const elements = {{}};
function makeEl(id) {{
  if (!elements[id]) {{
    const classes = new Set();
    elements[id] = {{
      id, value: '', innerText: '', innerHTML: '', disabled: false, dataset: {{}},
      classList: {{
        add: (name) => classes.add(name),
        remove: (name) => classes.delete(name),
        contains: (name) => classes.has(name),
        toggle: (name, force) => {{
          const on = force === undefined ? !classes.has(name) : !!force;
          if (on) classes.add(name); else classes.delete(name);
          return on;
        }},
      }},
    }};
  }}
  return elements[id];
}}

const detail = {{
  ok: true,
  run: {{ id: 'sub-1', task_name: '仙逆', media_type: 'tv', status: 'completed', status_label: '执行成功', hit_state: 'hit', hit_label: '命中 E172', hit_count: 1, hit_episodes: 'E172', duration_ms: 150000, trigger_label: '定时', started_at: '2026-12-20T00:20:18' }},
  counters: {{ imported: 1, failed: 0, errors: 0, warnings: 1 }},
  timeline: [
    {{ stage: 'prepare', label: '准备', count: 3, errors: 0, warnings: 0, duration_ms: 1200 }},
    {{ stage: 'search', label: '搜索', count: 10, errors: 0, warnings: 1, duration_ms: 41200 }},
  ],
  events: [
    {{ created_at: '2026-12-20T00:20:18', level: 'info', stage_label: '其他', title: '━━━━━━━━━━【订阅开始 | 仙逆 | 时段定时触发】━━━━━━━━━━' }},
    {{ created_at: '2026-12-20T00:20:22', level: 'section-divider', stage_label: '其他', title: '·· 任务信息 ··' }},
    {{ created_at: '2026-12-20T00:20:22', level: 'info', stage_label: '其他', title: '保存路径: 115连载中/仙逆 | 执行批次: sub-1' }},
    {{ created_at: '2026-12-20T00:20:23', level: 'warn', stage_label: '搜索', title: '候选资源 #1 未完成分享清单精细识别，已跳过' }},
    {{ created_at: '2026-12-20T00:20:25', level: 'info', stage_label: '候选导入', title: '候选资源 #1 导入成功：仙逆 4K 第172集' }},
  ],
}};

const context = {{
  URLSearchParams,
  window: {{
    setInterval: () => 1,
    clearInterval: () => {{}},
    showToast: () => {{}},
    showLockedModal: () => {{}},
    hideLockedModal: () => {{}},
    MediaHubApi: {{
      getJson: async () => detail,
      postJson: async () => ({{ ok: true }}),
    }},
  }},
  document: {{ getElementById: (id) => makeEl(id), hidden: false }},
}};
vm.createContext(context);
vm.runInContext(fs.readFileSync({json.dumps(str(RUNS_PATH))}, 'utf8'), context);

(async () => {{
  context.window.openSubscriptionRunDetail('sub-1');
  await new Promise((resolve) => setTimeout(resolve, 20));
  context.window.switchSubscriptionRunTab('events');
  const eventsHtml = elements['subscription-run-modal-body'].innerHTML;
  context.window.setSubscriptionEventFilter('issues');
  const issuesHtml = elements['subscription-run-modal-body'].innerHTML;
  context.window.switchSubscriptionRunTab('overview');
  const overviewHtml = elements['subscription-run-modal-body'].innerHTML;
  process.stdout.write(JSON.stringify({{ eventsHtml, issuesHtml, overviewHtml }}));
}})().catch((error) => {{ console.error(error); process.exit(1); }});
"""
    completed = subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True)
    if completed.returncode != 0:
        raise AssertionError(completed.stderr.strip())
    return json.loads(completed.stdout)


class SubscriptionRunsPaginationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = _run_pages_script()

    def test_first_page_requests_five_rows_without_cursor(self):
        url = self.pages["first"]["calls"][0]
        self.assertIn("/subscription/runs?", url)
        self.assertIn("limit=5", url)
        self.assertNotIn("cursor=", url)

    def test_first_page_state(self):
        first = self.pages["first"]
        self.assertEqual(first["label"], "第 1 页")
        self.assertEqual(first["labelBottom"], "第 1 页")
        self.assertTrue(first["prevDisabled"])
        self.assertFalse(first["nextDisabled"])
        self.assertFalse(first["bottomHidden"])
        self.assertIn("保留 30 天", first["summary"])

    def test_next_page_uses_page_one_cursor(self):
        second = self.pages["second"]
        self.assertIn("cursor=cursor-1", second["calls"][-1])
        self.assertIn("limit=5", second["calls"][-1])
        self.assertEqual(second["label"], "第 2 页")
        self.assertFalse(second["prevDisabled"])
        self.assertTrue(second["nextDisabled"])
        self.assertIn("长期保留", second["summary"])

    def test_previous_page_returns_without_new_cursor(self):
        back = self.pages["back"]
        self.assertEqual(back["label"], "第 1 页")
        self.assertNotIn("cursor=", back["calls"][-1])


class SubscriptionRunsDetailRenderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detail = _run_detail_script()

    def test_events_are_structured_from_raw_log_lines(self):
        html = self.detail["eventsHtml"]
        self.assertIn("subscription-log-divider", html)
        self.assertIn("subscription-log-marker", html)
        self.assertIn("subscription-log-fields", html)
        self.assertIn("subscription-log-kv-key", html)
        self.assertIn("is-warn", html)
        self.assertIn("is-success", html)
        self.assertIn("仅看问题 1", html)

    def test_issue_filter_keeps_only_problem_events(self):
        html = self.detail["issuesHtml"]
        self.assertEqual(html.count("subscription-log-row"), 1)
        self.assertIn("is-warn", html)
        self.assertNotIn("subscription-log-divider", html)

    def test_overview_renders_metric_cards(self):
        html = self.detail["overviewHtml"]
        self.assertIn("subscription-overview-hero", html)
        self.assertEqual(html.count("subscription-metric-card"), 6)
        self.assertIn("命中集", html.replace(" ", ""))
        self.assertIn("1集", html.replace(" ", ""))


class SubscriptionRunsTemplateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = PAGE_TEMPLATE_PATH.read_text(encoding="utf-8")

    def test_template_has_page_navigation_instead_of_load_more(self):
        self.assertNotIn("加载更多", self.html)
        self.assertIn('id="subscription-run-prev"', self.html)
        self.assertIn('id="subscription-run-next"', self.html)
        self.assertIn('id="subscription-run-pagination-bottom"', self.html)
        self.assertIn("loadSubscriptionRunPage(-1)", self.html)
        self.assertIn("loadSubscriptionRunPage(1)", self.html)

    def test_template_has_retention_modal(self):
        self.assertIn('id="subscription-run-retention-modal"', self.html)
        self.assertIn('id="subscription-run-retention-longterm"', self.html)
        self.assertIn('id="subscription-run-retention-days"', self.html)
        self.assertIn("saveSubscriptionRunRetention()", self.html)
        self.assertIn("previewSubscriptionRunCleanup()", self.html)


if __name__ == "__main__":
    unittest.main()
