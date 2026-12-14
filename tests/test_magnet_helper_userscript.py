import json
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
USERSCRIPT_PATH = ROOT / "115-magnet-helper-webhook.user.js"

DOM_SETUP = """
const registry = [];
const makeEl = (tag) => {
  const el = {
    tagName: (tag || 'div').toUpperCase(),
    style: {},
    dataset: {},
    children: [],
    textContent: '',
    id: '',
    type: '',
    title: '',
    className: '',
    innerHTML: '',
    _listeners: {},
    addEventListener(name, fn) { el._listeners[name] = fn; },
    appendChild(child) { el.children.push(child); registry.push(child); child.parentNode = el; return child; },
    removeChild(child) {
      const index = el.children.indexOf(child);
      if (index >= 0) el.children.splice(index, 1);
      const ridx = registry.indexOf(child);
      if (ridx >= 0) registry.splice(ridx, 1);
      return child;
    },
    remove() { if (el.parentNode) el.parentNode.removeChild(el); },
    setAttribute() {},
    querySelector() { return null; },
    querySelectorAll() { return []; },
    closest() { return null; },
    focus() {},
    insertAdjacentElement() {}
  };
  registry.push(el);
  return el;
};
const body = makeEl('body');
context.document = {
  body,
  readyState: 'complete',
  getElementById: (id) => registry.find((el) => el.id === id) || null,
  createElement: (tag) => makeEl(tag),
  createDocumentFragment: () => makeEl('fragment'),
  createTreeWalker: () => ({ nextNode: () => null }),
  addEventListener() {},
  removeEventListener() {},
  querySelectorAll: () => []
};
context.window = {
  setTimeout,
  clearTimeout,
  getComputedStyle: () => ({ display: 'block', visibility: 'visible' }),
  localStorage: { getItem: () => null, setItem() {} }
};
"""


def run_userscript(expression: str, setup: str = ""):
    if not USERSCRIPT_PATH.exists():
        raise AssertionError(f"油猴脚本文件不存在: {USERSCRIPT_PATH}")
    script = f"""
const fs = require('fs');
const vm = require('vm');
const context = {{
  module: {{ exports: {{}} }},
  console,
  setTimeout,
  clearTimeout,
  TextEncoder,
  URL,
  URLSearchParams,
  Symbol,
  Promise,
  JSON,
  Math,
  Date,
  String,
  Number,
  Set,
  Array,
  Object,
  RegExp,
  Error,
  Map,
  Uint8Array,
  ArrayBuffer,
  DataView,
  window: {{}}
}};
{setup}
vm.createContext(context);
vm.runInContext(fs.readFileSync({json.dumps(str(USERSCRIPT_PATH))}, 'utf8'), context);
const api = context.module.exports.__mhTest;
const window = context.window;
const document = context.document;
(async () => {{
  const result = await ({expression});
  process.stdout.write(JSON.stringify(result));
}})().catch((err) => {{
  console.error(err && err.stack ? err.stack : err);
  process.exit(1);
}});
"""
    completed = subprocess.run(
        ["node", "-e", script],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)


class MagnetHelperUserscriptCompatibilityTest(unittest.TestCase):
    def test_userscript_syntax_valid(self):
        completed = subprocess.run(
            ["node", "--check", str(USERSCRIPT_PATH)],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_async_gm_storage_round_trip(self):
        # Userscripts (iOS) 的 GM_getValue/GM_setValue 是异步 Promise，
        # 任务与密钥必须能正常加载、保存。
        setup = """
const store = {
  magnet_push_tasks_v2: [
    { id: 't1', name: '电影', webhookUrl: 'http://x/webhook/电影', savepath: '/自存' }
  ],
  magnet_push_secret_v2: 'abc'
};
const writes = [];
context.GM_getValue = async (key, fallback) => (key in store ? store[key] : fallback);
context.GM_setValue = async (key, value) => { store[key] = value; writes.push([key, value]); };
"""
        result = run_userscript(
            """
(async () => {
  await api.loadPersistedState();
  const loaded = { tasks: api.getTasks(), secret: api.getSecret() };
  api.saveTasks([
    { id: 't2', name: '剧集', webhookUrl: 'http://x/webhook/剧集', savepath: '/剧集' }
  ]);
  await new Promise((resolve) => setTimeout(resolve, 0));
  return { loaded, writes };
})()
""",
            setup,
        )
        self.assertEqual(result["loaded"]["secret"], "abc")
        self.assertEqual(
            result["loaded"]["tasks"],
            [
                {
                    "id": "t1",
                    "name": "电影",
                    "webhookUrl": "http://x/webhook/电影",
                    "savepath": "自存",
                    "delaySeconds": 0,
                    "saveOnly": False,
                    "enabled": True,
                }
            ],
        )
        self.assertEqual(result["writes"][0][0], "magnet_push_tasks_v2")
        self.assertEqual(result["writes"][0][1][0]["name"], "剧集")

    def test_local_storage_fallback_without_gm_api(self):
        # 某些内置脚本运行器完全没有 GM API 时，回退到页面 localStorage。
        setup = """
const ls = {};
context.window = {
  localStorage: {
    getItem: (key) => (key in ls ? ls[key] : null),
    setItem: (key, value) => { ls[key] = value; }
  }
};
context.window.localStorage.setItem('magnet_push_secret_v2', JSON.stringify('xyz'));
context.window.localStorage.setItem(
  'magnet_push_tasks_v2',
  JSON.stringify([{ id: 't3', name: '散片', webhookUrl: 'http://x/webhook/散片', savepath: '电影' }])
);
"""
        result = run_userscript(
            """
(async () => {
  await api.loadPersistedState();
  const loaded = { tasks: api.getTasks(), secret: api.getSecret() };
  api.setSecret('xyz2');
  await new Promise((resolve) => setTimeout(resolve, 0));
  return { loaded, saved: window.localStorage.getItem('magnet_push_secret_v2') };
})()
""",
            setup,
        )
        self.assertEqual(result["loaded"]["secret"], "xyz")
        self.assertEqual(result["loaded"]["tasks"][0]["name"], "散片")
        self.assertEqual(json.loads(result["saved"]), "xyz2")

    def test_hmac_sha256_fallback_without_webcrypto(self):
        # http 页面没有 crypto.subtle 时，纯 JS 实现必须与 RFC 4231 已知向量一致。
        setup = "context.window = {};"
        result = run_userscript(
            """
(async () => {
  const key20 = new Uint8Array(20).fill(0x0b);
  const hiThere = new Uint8Array([0x48,0x69,0x20,0x54,0x68,0x65,0x72,0x65]);
  const fox = new Uint8Array([
    0x54,0x68,0x65,0x20,0x71,0x75,0x69,0x63,0x6b,0x20,0x62,0x72,0x6f,0x77,0x6e,0x20,
    0x66,0x6f,0x78,0x20,0x6a,0x75,0x6d,0x70,0x73,0x20,0x6f,0x76,0x65,0x72,0x20,0x74,
    0x68,0x65,0x20,0x6c,0x61,0x7a,0x79,0x20,0x64,0x6f,0x67
  ]);
  const key = new Uint8Array([0x6b,0x65,0x79]);
  return {
    rfc4231_1: api.jsHmacSha256Hex(key20, hiThere),
    fox: api.jsHmacSha256Hex(key, fox),
    sha256_empty: api.jsSha256Hex(new Uint8Array(0)),
    string_path: await api.hmacSha256Hex('key', 'The quick brown fox jumps over the lazy dog')
  };
})()
""",
            setup,
        )
        self.assertEqual(
            result["rfc4231_1"],
            "b0344c61d8db38535ca8afceaf0bf12b881dc200c9833da726e9376c2e32cff7",
        )
        self.assertEqual(
            result["fox"],
            "f7bc83f430538424b13298e6aa6fb143ef4d59a14946175997479dbc2d1a3cd8",
        )
        self.assertEqual(
            result["sha256_empty"],
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        )
        self.assertEqual(
            result["string_path"],
            "f7bc83f430538424b13298e6aa6fb143ef4d59a14946175997479dbc2d1a3cd8",
        )

    def test_post_json_falls_back_to_fetch_without_gm_request(self):
        # 没有 GM_xmlhttpRequest 时不再抛错，直接走 fetch（后端 CORS 默认 *）。
        setup = """
context.fetch = async () => ({ ok: true, status: 200, text: async () => 'ok' });
"""
        result = run_userscript(
            "api.postJson('https://hub.example/webhook/t', {'X-Webhook-Token': 's'}, '{}')",
            setup,
        )
        self.assertEqual(result, {"ok": True, "status": 200, "body": "ok"})

    def test_post_json_falls_back_to_fetch_when_gm_throws(self):
        # GM_xmlhttpRequest 存在但同步抛错（如某些 iOS 运行器）时也走 fetch 兜底。
        setup = """
context.GM_xmlhttpRequest = () => { throw new Error('boom'); };
context.fetch = async () => ({ ok: true, status: 200, text: async () => 'ok2' });
"""
        result = run_userscript(
            "api.postJson('https://hub.example/webhook/t', {}, '{}')",
            setup,
        )
        self.assertEqual(result, {"ok": True, "status": 200, "body": "ok2"})

    def test_no_tasks_click_opens_manager_instead_of_alert(self):
        # 未配置任务时点击“115”按钮直接打开任务管理器，不再只弹“没有可用任务”，
        # 且任何路径都不会创建全局悬浮窗。
        result = run_userscript(
            """
(async () => {
  const btn = api.createPushButton('magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef');
  btn._listeners.click({ preventDefault() {}, stopPropagation() {} });
  await new Promise((resolve) => setTimeout(resolve, 0));
  return {
    managerOpened: registry.some((el) => el.id === 'mh-manager-overlay'),
    alertShown: registry.some((el) => el.id === 'mh-core-dialog-overlay'),
    fabShown: registry.some((el) => el.id === 'mh-manager-fab')
  };
})()
""",
            DOM_SETUP,
        )
        self.assertTrue(result["managerOpened"])
        self.assertFalse(result["alertShown"])
        self.assertFalse(result["fabShown"])

    def test_task_picker_has_manage_button_and_opens_manager(self):
        # 任务选择器底部有“任务管理”按钮，点击后进入任务管理器。
        result = run_userscript(
            """
(async () => {
  const candidates = [
    { id: 't1', name: '电影', webhookUrl: 'http://x/webhook/电影', savepath: '自存' },
    { id: 't2', name: '剧集', webhookUrl: 'http://x/webhook/剧集', savepath: '剧集' }
  ];
  const pickPromise = api.chooseTask(
    candidates,
    'magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef'
  );
  await new Promise((resolve) => setTimeout(resolve, 0));
  const picker = registry.find((el) => el.id === 'mh-task-picker-overlay');
  const hasManageButton = !!picker
    && picker.innerHTML.includes('任务管理')
    && picker.innerHTML.includes('data-mh-picker-action="manage"');
  const fakeBtn = makeEl('button');
  fakeBtn.dataset.mhPickerAction = 'manage';
  fakeBtn.closest = () => fakeBtn;
  picker._listeners.click({ target: fakeBtn, preventDefault() {} });
  await pickPromise;
  await new Promise((resolve) => setTimeout(resolve, 0));
  return {
    hasManageButton,
    managerOpened: registry.some((el) => el.id === 'mh-manager-overlay')
  };
})()
""",
            DOM_SETUP,
        )
        self.assertTrue(result["hasManageButton"])
        self.assertTrue(result["managerOpened"])

    def test_task_picker_shows_even_with_single_task(self):
        # 即使只有一个任务也必须弹出选择器，否则 iOS 用户无法进入任务管理器。
        result = run_userscript(
            """
(async () => {
  const candidates = [
    { id: 't1', name: '电影', webhookUrl: 'http://x/webhook/电影', savepath: '自存' }
  ];
  const pickPromise = api.chooseTask(
    candidates,
    'magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef'
  );
  await new Promise((resolve) => setTimeout(resolve, 0));
  const picker = registry.find((el) => el.id === 'mh-task-picker-overlay');
  const hasPicker = !!picker;
  const hasManage = !!picker && picker.innerHTML.includes('任务管理');
  const fakeBtn = makeEl('button');
  fakeBtn.dataset.mhPickerAction = 'pick';
  fakeBtn.dataset.taskId = 't1';
  fakeBtn.closest = () => fakeBtn;
  picker._listeners.click({ target: fakeBtn, preventDefault() {} });
  const picked = await pickPromise;
  return {
    hasPicker,
    hasManage,
    pickedId: picked && picked.id
  };
})()
""",
            DOM_SETUP,
        )
        self.assertTrue(result["hasPicker"])
        self.assertTrue(result["hasManage"])
        self.assertEqual(result["pickedId"], "t1")

    def test_exclude_hosts_normalize_and_match(self):
        # 排除域名应统一归一化为 hostname，裸域名同时匹配子域名，且带协议/端口/路径/通配符都能识别。
        setup = "context.window = {};"
        result = run_userscript(
            """
(() => {
  const entries = [
    'https://Hub.Example.com:8443/path?x=1',
    '*.nas.local',
    '/cgi-bin/foo',
    'EXAMPLE.COM',
    'example.com',
    ''
  ];
  const normalized = api.normalizeExcludeHostList(entries);
  return {
    normalized,
    ipv6: api.normalizeExcludeHost('[::1]:18080'),
    current: api.currentHostname(),
    match: api.isHostExcluded('hub.example.com', entries),
    exact: api.isHostExcluded('example.com', entries),
    sub: api.isHostExcluded('a.b.example.com', entries),
    nas: api.isHostExcluded('nas.local', entries),
    other: api.isHostExcluded('other.com', entries),
    noHost: api.isHostExcluded('', entries)
  };
})()
""",
            setup,
        )
        self.assertEqual(result["normalized"], ["hub.example.com", "nas.local", "example.com"])
        self.assertEqual(result["ipv6"], "[::1]")
        self.assertEqual(result["current"], "")
        self.assertTrue(result["match"])
        self.assertTrue(result["exact"])
        self.assertTrue(result["sub"])
        self.assertTrue(result["nas"])
        self.assertFalse(result["other"])
        self.assertFalse(result["noHost"])

    def test_exclude_hosts_persist_and_reload(self):
        # 排除域名应可保存到 GM 存储，并在下一次启动 loadPersistedState 时回读。
        setup = """
const store = {};
const writes = [];
context.GM_getValue = async (key, fallback) => (key in store ? store[key] : fallback);
context.GM_setValue = async (key, value) => { store[key] = value; writes.push([key, value]); };
"""
        result = run_userscript(
            """
(async () => {
  await api.loadPersistedState();
  api.saveExcludeHosts(['http://hub.example.com:18080', 'example.com', 'example.com', '  ']);
  await new Promise((resolve) => setTimeout(resolve, 0));
  const afterSave = api.getExcludeHosts();
  // 模拟下一次启动重新加载
  await api.loadPersistedState();
  const afterReload = api.getExcludeHosts();
  return {
    afterSave,
    afterReload,
    writes,
    excluded: api.isHostExcluded('a.example.com', afterReload)
  };
})()
""",
            setup,
        )
        self.assertEqual(result["afterSave"], ["hub.example.com", "example.com"])
        self.assertEqual(result["afterReload"], ["hub.example.com", "example.com"])
        self.assertEqual(result["writes"][0][0], "magnet_push_exclude_hosts_v1")
        self.assertTrue(result["excluded"])

    def test_exclude_hosts_ui_marked_in_userscript(self):
        # 任务管理器中必须包含“排除域名”设置区与保存按钮，用户在菜单里即可配置。
        source = USERSCRIPT_PATH.read_text(encoding="utf-8")
        for marker in (
            "mh-manager-exclude",
            "mh-manager-exclude-save",
            "不生效的网页（排除域名）",
            "保存排除域名",
        ):
            self.assertIn(marker, source)


class MagnetHelperPickerCopyTest(unittest.TestCase):
    """点 115 后的任务选择弹窗里，复制磁力按钮与推送选项同层级。"""

    def _setup(self):
        return DOM_SETUP + """
const copied = [];
context.navigator = { clipboard: { writeText: async (value) => { copied.push(value); } } };
"""

    def _open_picker_source(self, source_link):
        return f"""
(async () => {{
  const pickPromise = api.chooseTask(
    [{{ id: 't1', name: '电影', webhookUrl: 'http://x/webhook/电影', savepath: '自存' }}],
    {json.dumps(source_link)}
  );
  await new Promise((resolve) => setTimeout(resolve, 0));
  const picker = registry.find((el) => el.id === 'mh-task-picker-overlay');
  const html = picker ? picker.innerHTML : '';
  const cancelBtn = makeEl('button');
  cancelBtn.dataset.mhPickerAction = 'cancel';
  cancelBtn.closest = () => cancelBtn;
  picker._listeners.click({{ target: cancelBtn, preventDefault() {{}} }});
  await pickPromise;
  return {{ html }};
}})()
"""

    def test_task_picker_has_copy_magnet_row_for_magnet(self):
        result = run_userscript(self._open_picker_source("magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef"), self._setup())
        html = result["html"]
        self.assertIn('data-mh-picker-action="copy-magnet"', html)
        self.assertIn("复制磁力链接", html)
        self.assertIn("不推送", html)
        # 已经是磁力时不需要转换提示
        self.assertNotIn("torrent 链接会先自动转成磁力", html)

    def test_task_picker_copy_row_mentions_torrent_conversion(self):
        result = run_userscript(self._open_picker_source("https://example.com/abc.torrent"), self._setup())
        self.assertIn("torrent 链接会先自动转成磁力", result["html"])

    def test_task_picker_copy_magnet_copies_and_keeps_dialog_open(self):
        magnet = "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef"
        result = run_userscript(
            f"""
(async () => {{
  const pickPromise = api.chooseTask(
    [{{ id: 't1', name: '电影', webhookUrl: 'http://x/webhook/电影', savepath: '自存' }}],
    {json.dumps(magnet)}
  );
  await new Promise((resolve) => setTimeout(resolve, 0));
  const picker = registry.find((el) => el.id === 'mh-task-picker-overlay');
  const copyBtn = makeEl('button');
  copyBtn.dataset.mhPickerAction = 'copy-magnet';
  copyBtn.closest = () => copyBtn;
  picker._listeners.click({{ target: copyBtn, preventDefault() {{}} }});
  await new Promise((resolve) => setTimeout(resolve, 0));
  const stillOpen = !!registry.find((el) => el.id === 'mh-task-picker-overlay');
  const copiedCount = copied.length;
  const copyText = copyBtn.textContent;
  const copyDisabled = !!copyBtn.disabled;
  const cancelBtn = makeEl('button');
  cancelBtn.dataset.mhPickerAction = 'cancel';
  cancelBtn.closest = () => cancelBtn;
  picker._listeners.click({{ target: cancelBtn, preventDefault() {{}} }});
  const picked = await pickPromise;
  return {{ copied, copiedCount, copyText, copyDisabled, stillOpen, picked }};
}})()
""",
            self._setup(),
        )
        self.assertEqual(result["copied"], [magnet])
        self.assertEqual(result["copyText"], "已复制磁力链接")
        self.assertTrue(result["copyDisabled"])
        # 复制不应该关闭弹窗，用户仍可继续选任务推送
        self.assertTrue(result["stillOpen"])
        self.assertIsNone(result["picked"])

    def test_task_manager_allows_empty_savepath_for_inbox_push(self):
        """保存路径可以留空：绑定接收夹任务时后台默认落到接收夹，脚本不该在本地拦下来。"""
        result = run_userscript(
            "({"
            "  emptySavepath: api.validateManagerTask({ name: '接收', webhookUrl: 'http://x/webhook/接收', savepath: '' }),"
            "  missingName: api.validateManagerTask({ name: '', webhookUrl: 'http://x/webhook/接收', savepath: '接收' }),"
            "  badUrl: api.validateManagerTask({ name: '接收', webhookUrl: '不是地址', savepath: '接收' })"
            "})"
        )
        self.assertEqual(result["emptySavepath"], "")
        self.assertIn("任务名称", result["missingName"])
        self.assertIn("http", result["badUrl"])

    def _push_setup(self, gm_behavior):
        """GM 通道行为由入参决定；fetch 固定成功，便于检查兜底那次请求用的是哪份签名。"""
        return self._setup() + f"""
const attempts = [];
context.GM_getValue = (key, fallback) => (key === 'magnet_push_secret_v2' ? 's3cret' : fallback);
context.GM_setValue = () => {{}};
context.GM_xmlhttpRequest = (opts) => {{
  attempts.push({{ via: 'gm', headers: opts.headers }});
  {gm_behavior}
}};
context.fetch = async (url, init) => {{
  attempts.push({{ via: 'fetch', headers: init.headers }});
  return {{ ok: true, status: 200, text: async () => '{{"ok":true}}' }};
}};
"""

    def _push_expression(self):
        return """
(async () => {
  await api.loadPersistedState();
  const button = makeEl('button');
  await api.pushMagnet(
    { name: '接收', webhookUrl: 'http://hub/webhook/接收', savepath: '' },
    'magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef',
    button
  );
  const toast = registry.find((el) => el.id === 'mh-core-toast');
  return {
    attempts: attempts.map((item) => ({
      via: item.via,
      ts: (item.headers || {})['X-Webhook-Ts'] || '',
      nonce: (item.headers || {})['X-Webhook-Nonce'] || '',
      sign: (item.headers || {})['X-Webhook-Sign'] || ''
    })),
    toast: toast ? toast.textContent : '',
    buttonText: button.textContent
  };
})()
"""

    def test_push_resigns_when_gm_falls_back_to_fetch(self):
        """GM 失败后走 fetch 兜底必须换一份新签名，否则服务端会判「签名已被使用」。"""
        result = run_userscript(
            self._push_expression(),
            self._push_setup("setTimeout(() => opts.onerror({ error: 'boom' }), 0);"),
        )

        self.assertEqual([item["via"] for item in result["attempts"]], ["gm", "fetch"])
        first, second = result["attempts"]
        self.assertTrue(first["sign"] and second["sign"])
        self.assertNotEqual(first["nonce"], second["nonce"])
        self.assertNotEqual(first["sign"], second["sign"])
        self.assertEqual(result["buttonText"], "115")

    def test_push_reports_duplicate_submit_instead_of_generic_failure(self):
        """409 是「同一条磁力 + 同一个保存路径已在处理」，不是错误；提示要说明可能已提交成功。"""
        result = run_userscript(
            self._push_expression(),
            self._push_setup(
                "setTimeout(() => opts.onload({ status: 409, responseText: "
                "'{\"ok\":false,\"msg\":\"该磁力已在处理中，请勿重复提交。\"}' }), 0);"
            ),
        )

        self.assertEqual([item["via"] for item in result["attempts"]], ["gm"])
        self.assertIn("已提交过", result["toast"])
        self.assertIn("任务中心", result["toast"])
        self.assertEqual(result["buttonText"], "115")


class MagnetHelperSaveOnlyTest(unittest.TestCase):
    """仅保存模式：POST /webhook/save，不绑定监控任务，不生成 STRM。"""

    def test_resolve_push_url_switches_save_only_task_to_webhook_save(self):
        result = run_userscript(
            "({"
            "  saveOnly: api.resolvePushUrl({ webhookUrl: 'http://hub:18080/webhook/电影', saveOnly: true }),"
            "  normal: api.resolvePushUrl({ webhookUrl: 'http://hub:18080/webhook/电影', saveOnly: false }),"
            "  bareHost: api.resolvePushUrl({ webhookUrl: 'http://hub:18080', saveOnly: true }),"
            "  already: api.resolvePushUrl({ webhookUrl: 'http://hub:18080/webhook/save', saveOnly: true })"
            "})"
        )
        self.assertEqual(result["saveOnly"], "http://hub:18080/webhook/save")
        self.assertEqual(result["normal"], "http://hub:18080/webhook/电影")
        self.assertEqual(result["bareHost"], "http://hub:18080/webhook/save")
        self.assertEqual(result["already"], "http://hub:18080/webhook/save")

    def test_save_only_task_requires_savepath(self):
        result = run_userscript(
            "({"
            "  empty: api.validateManagerTask({ name: '自存', webhookUrl: 'http://x/webhook/save', savepath: '', saveOnly: true }),"
            "  filled: api.validateManagerTask({ name: '自存', webhookUrl: 'http://x/webhook/save', savepath: '电影/自存', saveOnly: true }),"
            "  normalEmpty: api.validateManagerTask({ name: '接收', webhookUrl: 'http://x/webhook/接收', savepath: '', saveOnly: false })"
            "})"
        )
        self.assertIn("仅保存", result["empty"])
        self.assertIn("保存路径", result["empty"])
        self.assertEqual(result["filled"], "")
        self.assertEqual(result["normalEmpty"], "")

    def test_normalize_task_keeps_save_only_flag(self):
        result = run_userscript(
            "api.normalizeTaskList([{ id: 't1', name: '自存', webhookUrl: 'http://x/webhook/自存', "
            "savepath: '电影/自存', saveOnly: true }])"
        )
        self.assertTrue(result[0]["saveOnly"])

    def test_save_only_push_posts_to_save_endpoint(self):
        setup = DOM_SETUP + """
const requests = [];
context.GM_getValue = (key, fallback) => (key === 'magnet_push_secret_v2' ? 's3cret' : fallback);
context.GM_setValue = () => {};
context.GM_xmlhttpRequest = (opts) => {
  requests.push({ url: opts.url, body: opts.data });
  setTimeout(() => opts.onload({ status: 200, responseText: '{"ok":true}' }), 0);
};
"""
        magnet = "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef"
        result = run_userscript(
            f"""
(async () => {{
  await api.loadPersistedState();
  const button = makeEl('button');
  await api.pushMagnet(
    {{ name: '自存', webhookUrl: 'http://hub:18080/webhook/随便', savepath: '电影/自存', saveOnly: true }},
    {json.dumps(magnet)},
    button
  );
  const toast = registry.find((el) => el.id === 'mh-core-toast');
  return {{ requests, toast: toast ? toast.textContent : '', buttonText: button.textContent }};
}})()
""",
            setup,
        )
        self.assertEqual(len(result["requests"]), 1)
        self.assertEqual(result["requests"][0]["url"], "http://hub:18080/webhook/save")
        payload = json.loads(result["requests"][0]["body"])
        self.assertEqual(payload["savepath"], "电影/自存")
        self.assertIn("仅保存", result["toast"])
        self.assertEqual(result["buttonText"], "115")
