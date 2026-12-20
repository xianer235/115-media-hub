export async function ensureTabData(context) {
    context.moduleVisitState.settings = true;
    initSettingsSectionNav();
    refreshSettingsSectionSummaries();
    await loadStorageTempDir({ silent: true });
}

let latestCookieHealthState = {};
let latestSettingsSensitiveMeta = {};
const cookieHealthBusyProviders = new Set();

// 本地暂存目录（跨盘复制）的最近一次读取结果，供当前目录卡片和分区摘要共用
let latestStorageState = {
    dir: '',
    isDefault: true,
    defaultDir: '',
    probe: null,
    tier: 'unknown',
    warning: '',
    candidates: [],
    scanSupported: true,
    containerLayer: null,
    // 候选列表里当前选中的目录（未保存），保存时提交它
    pendingPath: '',
};
let storageActionBusy = false;
let settingsDirty = false;

function syncSettingsDirtyUI() {
    const hint = document.getElementById('settings-unsaved-hint');
    const saveBtn = document.querySelector('#settings-section-navbar .settings-section-save-btn');
    const dirty = !!settingsDirty;
    if (hint) hint.classList.toggle('hidden', !dirty);
    if (saveBtn) {
        saveBtn.classList.toggle('has-unsaved', dirty);
        saveBtn.setAttribute('aria-label', dirty ? '保存全部配置（有未保存的修改）' : '保存全部配置');
    }
}

function markSettingsDirty() {
    if (settingsDirty) return;
    settingsDirty = true;
    syncSettingsDirtyUI();
}

function clearSettingsDirty() {
    if (!settingsDirty) return;
    settingsDirty = false;
    syncSettingsDirtyUI();
}

const SETTINGS_OPEN_SECTION_STORAGE_KEY = 'settings-open-section';
const SETTINGS_OPEN_SECTION_ALL = 'all';
const SETTINGS_OPEN_SECTION_NONE = 'none';

function settingsSectionCards() {
    return Array.from(document.querySelectorAll('#page-settings [data-settings-section]'));
}

function settingsSectionKey(card) {
    return String(card?.dataset?.settingsSection || '').trim();
}

function setSettingsSectionOpen(card, open) {
    if (!card) return;
    const nextOpen = !!open;
    card.classList.toggle('is-open', nextOpen);
    const head = card.querySelector('.settings-section-head');
    if (head) head.setAttribute('aria-expanded', nextOpen ? 'true' : 'false');
    const body = card.querySelector('.settings-section-body');
    if (body) body.hidden = !nextOpen;
}

// 0.16.9 把「播放与点播」拆成「STRM 设置」和「Seerr 与影视库」，
// 老版本记在 localStorage 里的 library 统一落到前一半，避免落到第一个分区。
const SETTINGS_LEGACY_SECTION_KEYS = { library: 'strm' };

function readRememberedSettingsSection() {
    try {
        const raw = String(localStorage.getItem(SETTINGS_OPEN_SECTION_STORAGE_KEY) || '').trim();
        return SETTINGS_LEGACY_SECTION_KEYS[raw] || raw;
    } catch (e) {
        return '';
    }
}

function rememberSettingsSection(value) {
    try {
        const next = String(value || '').trim();
        if (next) localStorage.setItem(SETTINGS_OPEN_SECTION_STORAGE_KEY, next);
        else localStorage.removeItem(SETTINGS_OPEN_SECTION_STORAGE_KEY);
    } catch (e) {
        /* 隐身模式等禁用 localStorage 的场景下忽略记忆失败 */
    }
}

function syncSettingsSectionNavState(activeKey) {
    const key = String(activeKey || '').trim();
    document.querySelectorAll('#settings-section-nav [data-settings-section-target]').forEach((item) => {
        const isActive = !!key && item.getAttribute('data-settings-section-target') === key;
        item.classList.toggle('is-active', isActive);
        if (isActive) item.setAttribute('aria-current', 'true');
        else item.removeAttribute('aria-current');
    });
}

function settingsSectionScrollOffset() {
    const toolbar = document.querySelector('.shell-toolbar');
    const navbar = document.getElementById('settings-section-navbar');
    const toolbarHeight = toolbar ? toolbar.getBoundingClientRect().height : 0;
    const navbarHeight = navbar ? navbar.getBoundingClientRect().height : 0;
    return toolbarHeight + navbarHeight + 16;
}

export function openSettingsSection(sectionKey, { scroll = true, remember = true } = {}) {
    const cards = settingsSectionCards();
    if (!cards.length) return;
    const target = cards.find(card => settingsSectionKey(card) === sectionKey) || cards[0];
    cards.forEach((card) => setSettingsSectionOpen(card, card === target));
    const targetKey = settingsSectionKey(target);
    syncSettingsSectionNavState(targetKey);
    if (remember) rememberSettingsSection(targetKey);
    if (!scroll) return;
    const top = target.getBoundingClientRect().top + window.scrollY - settingsSectionScrollOffset();
    window.scrollTo({ top: Math.max(0, top), behavior: 'smooth' });
}

export function expandAllSettingsSections() {
    settingsSectionCards().forEach((card) => setSettingsSectionOpen(card, true));
    syncSettingsSectionNavState('');
    rememberSettingsSection(SETTINGS_OPEN_SECTION_ALL);
}

export function collapseAllSettingsSections() {
    settingsSectionCards().forEach((card) => setSettingsSectionOpen(card, false));
    syncSettingsSectionNavState('');
    rememberSettingsSection(SETTINGS_OPEN_SECTION_NONE);
}

function settingsValue(id) {
    const el = document.getElementById(id);
    return el ? String(el.value || '').trim() : '';
}

function settingsChecked(id) {
    return !!document.getElementById(id)?.checked;
}

function settingsLineCount(id) {
    return settingsValue(id).split('\n').map(line => line.trim()).filter(Boolean).length;
}

function buildAuthSectionSummary() {
    const meta = Array.isArray(window.providerMeta) ? window.providerMeta : [];
    const parts = [];
    if (meta.length) {
        const enabled = meta.filter(p => settingsChecked('provider_enabled_' + p.name)).length;
        parts.push(`启用 ${enabled}/${meta.length} 个网盘`);
    }
    const health = latestCookieHealthState && typeof latestCookieHealthState === 'object'
        ? latestCookieHealthState['115']
        : null;
    const healthState = String(health?.state || '').trim().toLowerCase();
    if (healthState === 'valid') parts.push('115 认证有效');
    else if (healthState === 'invalid' || healthState === 'error') parts.push('115 认证异常');
    else if (health?.configured || latestSettingsSensitiveMeta.cookie_115) parts.push('115 已配置');
    else parts.push('115 未配置');
    parts.push(settingsChecked('sign115_enabled') ? '签到已开' : '签到关闭');
    return parts.join(' · ');
}

function buildSettingsSectionSummary(key) {
    switch (key) {
        case 'account':
            return buildAuthSectionSummary();
        case 'strm': {
            const base = settingsValue('strm_proxy_base_url');
            const rate = settingsValue('api_115_rate_limit_seconds');
            return [
                base ? '对外地址已填' : '未填对外地址',
                rate ? `限频 ${rate}s` : '限频未填',
            ].join(' · ');
        }
        case 'seerr': {
            const servarrConfigured = !!settingsValue('servarr_api_key') || !!latestSettingsSensitiveMeta.servarr_api_key;
            const bridgeOn = settingsChecked('emby_bridge_enabled');
            const libraryCount = document.querySelectorAll('#media-library-list [data-media-library]').length;
            return [
                servarrConfigured ? '点播接口已开启' : '点播接口未开启',
                libraryCount ? `影视库 ${libraryCount} 个` : '未添加影视库',
                bridgeOn ? 'Seerr 判重已开启' : 'Seerr 判重未开启',
            ].join(' · ');
        }
        case 'sources': {
            const total = String(document.getElementById('resource-source-total-count')?.textContent || '0').trim();
            const search = String(document.getElementById('resource-source-search-count')?.textContent || '0').trim();
            const pansou = settingsChecked('pansou_enabled') ? 'PanSou 已启用' : 'PanSou 未启用';
            return `频道 ${total} 个 · 参与搜索 ${search} 个 · ${pansou}`;
        }
        case 'metadata': {
            const tmdb = settingsChecked('tmdb_enabled')
                ? `TMDB ${settingsValue('tmdb_language') || 'zh-CN'}`
                : 'TMDB 未启用';
            const ai = settingsChecked('ai_match_enabled')
                ? `AI ${settingsValue('ai_match_model') || '已启用'}`
                : 'AI 未启用';
            const noise = settingsLineCount('scraper_noise_phrases') + settingsLineCount('scraper_standalone_noise_words');
            return `${tmdb} · ${ai} · 过滤词 ${noise} 条`;
        }
        case 'network': {
            const channel = settingsValue('notify_channel') === 'wecom_app' ? '企业微信应用' : '企业微信群机器人';
            const switches = ['notify_push_enabled', 'notify_monitor_enabled', 'cross_copy_notify_subscription', 'cross_copy_notify_manual'].filter(id => settingsChecked(id)).length;
            return `${channel} · ${switches}/4 个推送开关`;
        }
        case 'proxy': {
            return settingsChecked('tg_proxy_enabled')
                ? `代理 ${settingsValue('tg_proxy_protocol') || 'http'}://${settingsValue('tg_proxy_host') || '未填'}${settingsValue('tg_proxy_port') ? ':' + settingsValue('tg_proxy_port') : ''}`
                : '代理未启用';
        }
        case 'system': {
            const accountName = String(settingsValue('username') || '').trim();
            const account = accountName ? `账号 ${accountName}` : '账号未填';
            const secretConfigured = !!settingsValue('webhook_secret') || !!latestSettingsSensitiveMeta.webhook_secret;
            const dir = String(latestStorageState.dir || '').trim();
            let storage = '暂存目录读取中…';
            if (dir) {
                const probe = latestStorageState.probe;
                if (!probe?.ok) storage = '暂存目录不可用';
                else if (String(latestStorageState.warning || '').trim()) storage = '暂存目录需注意';
                else storage = `${latestStorageState.isDefault ? '默认暂存（config 卷）' : '自定义暂存'} · 剩余 ${formatStorageBytes(probe.free_bytes)}`;
            }
            return `${account} · ${secretConfigured ? '签名密钥已配置' : '签名密钥未配置'} · ${storage}`;
        }
        default:
            return '';
    }
}

export function refreshSettingsSectionSummaries() {
    settingsSectionCards().forEach((card) => {
        const key = settingsSectionKey(card);
        const target = card.querySelector(`[data-settings-summary="${key}"]`);
        if (!target) return;
        target.textContent = buildSettingsSectionSummary(key);
    });
}

export function initSettingsSectionNav() {
    const page = document.getElementById('page-settings');
    const nav = document.getElementById('settings-section-nav');
    const cards = settingsSectionCards();
    if (!page || !nav || !cards.length) return;

    if (page.dataset.settingsSectionNavReady !== '1') {
        page.dataset.settingsSectionNavReady = '1';
        initSettingsSubgroupAnchors(cards);
        nav.innerHTML = cards.map((card) => {
            const key = settingsSectionKey(card);
            const step = String(card.dataset.settingsStep || '').trim();
            const label = String(card.dataset.settingsNavLabel || card.dataset.settingsTitle || key).trim();
            return '<button type="button" class="settings-section-nav-item" data-settings-section-target="' + escapeHtml(key) + '">' +
                '<span class="settings-section-nav-index">' + escapeHtml(step) + '</span>' +
                '<span>' + escapeHtml(label) + '</span></button>';
        }).join('');
        nav.addEventListener('click', (event) => {
            const item = event.target.closest('[data-settings-section-target]');
            if (!item) return;
            event.preventDefault();
            openSettingsSection(item.getAttribute('data-settings-section-target'));
        });
        cards.forEach((card) => {
            const head = card.querySelector('.settings-section-head');
            if (!head) return;
            head.addEventListener('click', () => {
                // 卡片头是纯开关（可以同时展开多个）；分区条点击才是单开跳转。
                const willOpen = !card.classList.contains('is-open');
                setSettingsSectionOpen(card, willOpen);
                if (willOpen) {
                    syncSettingsSectionNavState(settingsSectionKey(card));
                    rememberSettingsSection(settingsSectionKey(card));
                    return;
                }
                const stillOpen = settingsSectionCards().filter(item => item.classList.contains('is-open'));
                if (stillOpen.length === 1) {
                    syncSettingsSectionNavState(settingsSectionKey(stillOpen[0]));
                    rememberSettingsSection(settingsSectionKey(stillOpen[0]));
                    return;
                }
                if (!stillOpen.length) {
                    syncSettingsSectionNavState('');
                    rememberSettingsSection(SETTINGS_OPEN_SECTION_NONE);
                }
            });
        });
        window.markSettingsDirty = markSettingsDirty;
        page.addEventListener('change', (event) => {
            if (!event.target || !event.target.closest('#page-settings')) return;
            markSettingsDirty();
            refreshSettingsSectionSummaries();
        });
        page.addEventListener('input', (event) => {
            if (!event.target || !event.target.closest('#page-settings')) return;
            markSettingsDirty();
        });
        window.addEventListener('beforeunload', (event) => {
            if (!settingsDirty) return;
            event.preventDefault();
            event.returnValue = '';
        });
        syncSettingsDirtyUI();

        const remembered = readRememberedSettingsSection();
        if (remembered === SETTINGS_OPEN_SECTION_ALL) {
            expandAllSettingsSections();
        } else if (remembered === SETTINGS_OPEN_SECTION_NONE) {
            collapseAllSettingsSections();
        } else {
            const initial = cards.find(card => settingsSectionKey(card) === remembered) || cards[0];
            cards.forEach((card) => setSettingsSectionOpen(card, card === initial));
            syncSettingsSectionNavState(settingsSectionKey(initial));
            rememberSettingsSection(settingsSectionKey(initial));
        }
    }
    refreshSettingsSectionSummaries();
}

// 组内锚点：在每个大组顶部注入一行子块快捷跳转，点击平滑滚动到对应子块并高亮。
// 锚点标签优先取子块上的 data-settings-anchor（短名），否则退回取标题文字（去掉内嵌按钮）。
function settingsSubgroupAnchorLabel(group) {
    if (group.dataset && group.dataset.settingsAnchor) {
        return String(group.dataset.settingsAnchor).trim();
    }
    const title = group.querySelector('.settings-subgroup-title');
    if (!title) return '';
    const clone = title.cloneNode(true);
    clone.querySelectorAll('button, [role="button"]').forEach((el) => el.remove());
    return String(clone.textContent || '').replace(/\s+/g, ' ').trim();
}

function initSettingsSubgroupAnchors(cards) {
    cards.forEach((card) => {
        const body = card.querySelector('.settings-section-body');
        if (!body) return;
        const groups = Array.from(body.querySelectorAll('[data-settings-subgroup]'));
        if (groups.length < 2) return; // 只有一个子块时不加锚点，避免冗余

        const existing = card.querySelector('.settings-subgroup-anchors');
        if (existing) existing.remove();

        const bar = document.createElement('div');
        bar.className = 'settings-subgroup-anchors';
        bar.setAttribute('role', 'navigation');
        bar.setAttribute('aria-label', '组内快捷跳转');

        groups.forEach((group, idx) => {
            const label = settingsSubgroupAnchorLabel(group);
            if (!label) return;
            const anchorId = 'subgroup-anchor-' + settingsSectionKey(card) + '-' + idx;
            group.setAttribute('data-settings-subgroup-id', anchorId);

            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'settings-subgroup-anchor';
            btn.textContent = label;
            btn.setAttribute('data-settings-subgroup-target', anchorId);
            btn.addEventListener('click', (event) => {
                event.preventDefault();
                const target = body.querySelector('[data-settings-subgroup-id="' + anchorId + '"]');
                if (!target) return;
                const top = target.getBoundingClientRect().top + window.scrollY - settingsSectionScrollOffset();
                window.scrollTo({ top: Math.max(0, top), behavior: 'smooth' });
                bar.querySelectorAll('.settings-subgroup-anchor').forEach((b) => b.classList.remove('is-active'));
                btn.classList.add('is-active');
            });
            bar.appendChild(btn);
        });

        if (bar.children.length) {
            body.insertBefore(bar, body.firstChild);
        }
    });
}

function escapeHtml(value = '') {
    return String(value ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

function randomAlphaNumericSecret(length = 32) {
    const size = Math.max(8, Number(length || 32) || 32);
    const alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789';
    const chars = alphabet.split('');
    const out = [];
    if (window.crypto && typeof window.crypto.getRandomValues === 'function') {
        const random = new Uint32Array(size);
        window.crypto.getRandomValues(random);
        for (let i = 0; i < size; i += 1) {
            out.push(chars[random[i] % chars.length]);
        }
    } else {
        for (let i = 0; i < size; i += 1) {
            out.push(chars[Math.floor(Math.random() * chars.length)]);
        }
    }
    return out.join('');
}

function normalizeFavoriteDirPath(value = '') {
    return String(value || '')
        .split(/[\\/]+/)
        .map(part => part.trim())
        .filter(Boolean)
        .join('/');
}

function parseFavoriteDirLines(value = '') {
    const seen = new Set();
    return String(value || '')
        .split(/\r?\n/)
        .map(line => line.trim())
        .filter(Boolean)
        .map((line) => {
            const separatorIndex = line.indexOf('=');
            const rawName = separatorIndex >= 0 ? line.slice(0, separatorIndex).trim() : '';
            const rawPath = separatorIndex >= 0 ? line.slice(separatorIndex + 1).trim() : line;
            const path = normalizeFavoriteDirPath(rawPath);
            if (!path || seen.has(path)) return null;
            seen.add(path);
            const fallbackName = path.split('/').filter(Boolean).pop() || path;
            return {
                name: (rawName || fallbackName).slice(0, 32),
                path,
            };
        })
        .filter(Boolean)
        .slice(0, 12);
}

function formatFavoriteDirLines(items = []) {
    return (Array.isArray(items) ? items : [])
        .map((item) => {
            const path = normalizeFavoriteDirPath(item?.path || item?.savepath || '');
            if (!path) return '';
            const name = String(item?.name || '').trim();
            return name ? `${name}=${path}` : path;
        })
        .filter(Boolean)
        .join('\n');
}

/* ---------------- 网盘目录选择器（设置页统一入口） ----------------
   复用「文件夹监控」那套选择弹窗（provider 感知、可新建目录），
   传空 targetInputId + onPick 回调，选择结果以相对路径回传，
   避免用户在设置页手打「电影/新片」这种路径打错一个字就落错目录。 */

function settingsToast(message, tone = 'info', duration = 2600) {
    if (typeof window.showToast === 'function') {
        window.showToast(message, { tone, duration, placement: 'top-center' });
    }
}

function openSettingsFolderPicker({
    provider = '115',
    initialPath = '',
    title = '',
    summary = '',
    onPick,
} = {}) {
    const opener = window.openMonitorFolderModal;
    if (typeof opener !== 'function') {
        settingsToast('目录选择器还没加载好，请刷新页面重试或直接手动填写路径', 'warn', 3200);
        return;
    }
    opener('', provider, {
        title,
        summary,
        pathLabel: '当前目录',
        initialPath: normalizeFavoriteDirPath(initialPath),
        onPick,
    });
}

function applyPickedRelativePath(input, picked, { emptyMessage = '不能选择网盘根目录，请进到具体文件夹再选' } = {}) {
    const relativePath = normalizeFavoriteDirPath(picked?.relative_path || '');
    if (!relativePath) {
        settingsToast(emptyMessage, 'warn', 3000);
        return '';
    }
    if (input) input.value = relativePath;
    return relativePath;
}

export function pickServarrSavepath(kind = 'movie') {
    const isTv = String(kind) === 'tv';
    const input = document.getElementById(isTv ? 'servarr_tv_savepath' : 'servarr_movie_savepath');
    openSettingsFolderPicker({
        provider: '115',
        initialPath: String(input?.value || ''),
        title: isTv ? '选择电视剧保存目录' : '选择电影保存目录',
        summary: '选择后会写成 115 网盘根目录下的相对路径（不带 /115 前缀）。',
        onPick: (picked) => applyPickedRelativePath(input, picked),
    });
}

export function pickMagnetStagingRoot() {
    const input = document.getElementById('magnet_staging_root');
    openSettingsFolderPicker({
        provider: '115',
        initialPath: String(input?.value || ''),
        title: '选择磁力中转目录',
        summary: '离线下载先落到这里，命中文件后再移动入库。建议选一个不参与扫描的独立目录。',
        onPick: (picked) => applyPickedRelativePath(input, picked),
    });
}

export function appendFavoriteDirFromPicker(provider = '115') {
    const providerName = String(provider || '').trim() || '115';
    const textarea = document.querySelector(`[data-resource-favorite-provider="${providerName}"]`)
        || document.getElementById(`resource_favorite_dirs_${providerName.replace(/[^A-Za-z0-9_-]/g, '_')}`);
    if (!textarea) return;
    openSettingsFolderPicker({
        provider: providerName,
        initialPath: '',
        title: `添加${providerName === '115' ? ' 115' : ` ${providerName} `}常用目录`,
        summary: '选中的目录会追加到上面的列表，名称默认取文件夹名，保存后出现在资源导入弹窗的快捷按钮里。',
        onPick: (picked) => {
            const relativePath = normalizeFavoriteDirPath(picked?.relative_path || '');
            if (!relativePath) {
                settingsToast('不能把网盘根目录加成常用目录，请进到具体文件夹再选', 'warn', 3000);
                return;
            }
            const items = parseFavoriteDirLines(textarea.value || '');
            if (items.some(item => item.path === relativePath)) {
                settingsToast('这个目录已经在列表里了', 'info', 2200);
                return;
            }
            const name = relativePath.split('/').filter(Boolean).pop() || relativePath;
            items.push({ name: name.slice(0, 32), path: relativePath });
            textarea.value = formatFavoriteDirLines(items);
            settingsToast(`已添加常用目录：${relativePath}`, 'success', 2600);
        },
    });
}

function parseKeywordLines(value = '', maxItems = 200) {    const seen = new Set();
    return String(value || '')
        .split(/\r?\n/)
        .map(line => line.trim())
        .filter(Boolean)
        .filter(item => {
            if (seen.has(item)) return false;
            seen.add(item);
            return true;
        })
        .slice(0, Math.max(1, Number(maxItems) || 200));
}

export function renderResourceFavoriteDirSettings(favoriteDirs = {}) {
    const grid = document.getElementById('resource-favorite-dir-settings-grid');
    if (!grid) return;
    const meta = (window.providerMeta || []).filter(p => p.supports_folder_browse !== false);
    const providers = meta.length ? meta : [
        { name: '115', label: '115' },
        { name: 'quark', label: 'Quark' },
    ];
    const source = favoriteDirs && typeof favoriteDirs === 'object' ? favoriteDirs : {};
    grid.innerHTML = providers.map((p) => {
        const providerName = String(p.name || '').trim();
        const providerLabel = String(p.label || providerName).trim();
        const textareaId = `resource_favorite_dirs_${providerName.replace(/[^A-Za-z0-9_-]/g, '_')}`;
        return `
            <div class="block">
                <span class="text-xs text-slate-500">${escapeHtml(providerLabel)} 常用目录</span>
                <textarea id="${escapeHtml(textareaId)}" data-resource-favorite-provider="${escapeHtml(providerName)}" class="w-full bg-slate-900 border-slate-700 rounded-xl p-3 text-sm mt-1 min-h-[110px]" placeholder="电影=影视/电影&#10;电视剧=影视/电视剧">${escapeHtml(formatFavoriteDirLines(source[providerName] || []))}</textarea>
                <div class="mt-2 flex flex-wrap items-center gap-2">
                    <button type="button" data-favorite-dir-picker="${escapeHtml(providerName)}" onclick="appendFavoriteDirFromPicker('${escapeHtml(providerName)}')" class="px-3 py-1.5 rounded-lg bg-slate-700 hover:bg-slate-600 text-slate-100 text-xs font-bold">从网盘选目录加入</button>
                    <span class="text-[11px] text-slate-500">也可以手动按「名称=路径」一行一个填写</span>
                </div>
            </div>
        `;
    }).join('');
}

function collectResourceFavoriteDirs() {
    const result = {};
    document.querySelectorAll('[data-resource-favorite-provider]').forEach((el) => {
        const provider = String(el.getAttribute('data-resource-favorite-provider') || '').trim();
        if (!provider) return;
        result[provider] = parseFavoriteDirLines(el.value || '');
    });
    if (Object.keys(result).length) return result;
    return {
        '115': parseFavoriteDirLines(document.getElementById('resource_favorite_dirs_115')?.value || ''),
        quark: parseFavoriteDirLines(document.getElementById('resource_favorite_dirs_quark')?.value || ''),
    };
}

function collectSettingsPayload({
    sensitiveSettingFields = [],
    getMonitorTasks,
} = {}) {
    const cfg = {};
    const standardIds = [
        'strm_proxy_base_url',
        'api_115_rate_limit_seconds',
        'api_115_list_cache_ttl_seconds',
        'api_115_download_url_cache_ttl_seconds',
        'sign115_cron_time',
        'tg_proxy_protocol',
        'tg_proxy_host',
        'tg_proxy_port',
        'notify_channel',
        'notify_wecom_webhook',
        'notify_wecom_app_corp_id',
        'notify_wecom_app_agent_id',
        'notify_wecom_app_secret',
        'notify_wecom_app_touser',
        'notify_wecom_app_api_base',
        'tmdb_api_key',
        'tmdb_language',
        'tmdb_region',
        'ai_match_base_url',
        'ai_match_api_key',
        'ai_match_model',
        'ai_match_timeout_seconds',
        'ai_match_temperature',
        'ai_match_max_concurrency',
        'ai_match_thinking_mode',
        'ai_match_min_confidence',
        'ai_match_cache_ttl_hours',
        'pansou_base_url',
        'pansou_username',
        'pansou_password',
        'pansou_src',
        'pansou_channels',
        'pansou_plugins',
        'cross_copy_staging_retention_days',
        'extensions',
        'username',
        'password',
        'webhook_secret',
        'servarr_api_key',
        'servarr_default_savepath',
        'servarr_movie_savepath',
        'servarr_tv_savepath',
        'jys_inventory_refresh_hours'
    ];
    const sensitiveFieldSet = new Set(Array.isArray(sensitiveSettingFields) ? sensitiveSettingFields : []);
    standardIds.forEach((id) => {
        const el = document.getElementById(id);
        if (!el) return;
        const value = String(el.value || '');
        if (sensitiveFieldSet.has(id) && !value.trim()) return;
        cfg[id] = value;
    });

    const syncCleanElement = document.getElementById('sync_clean');
    if (syncCleanElement) cfg.sync_clean = !!syncCleanElement.checked;
    cfg.sign115_enabled = !!document.getElementById('sign115_enabled')?.checked;
    cfg.tg_proxy_enabled = !!document.getElementById('tg_proxy_enabled')?.checked;
    cfg.notify_push_enabled = !!document.getElementById('notify_push_enabled')?.checked;
    cfg.notify_monitor_enabled = !!document.getElementById('notify_monitor_enabled')?.checked;
    cfg.cross_copy_notify_subscription = !!document.getElementById('cross_copy_notify_subscription')?.checked;
    cfg.cross_copy_notify_manual = !!document.getElementById('cross_copy_notify_manual')?.checked;
    cfg.tmdb_enabled = !!document.getElementById('tmdb_enabled')?.checked;
    cfg.ai_match_enabled = !!document.getElementById('ai_match_enabled')?.checked;
    cfg.pansou_enabled = !!document.getElementById('pansou_enabled')?.checked;
    cfg.subscription_magnet_offline_fallback = !!document.getElementById('subscription_magnet_offline_fallback')?.checked;
    cfg.emby_bridge_enabled = !!document.getElementById('emby_bridge_enabled')?.checked;
    cfg.emby_bridge_allow_public = !!document.getElementById('emby_bridge_allow_public')?.checked;
    // 影视库列表由库卡片渲染，按 id 提交；密码留空表示沿用已保存的那份。
    cfg.media_libraries = typeof collectMediaLibraries === 'function' ? collectMediaLibraries() : [];
    cfg.resource_favorite_dirs = collectResourceFavoriteDirs();
    cfg.scraper_noise_phrases = parseKeywordLines(document.getElementById('scraper_noise_phrases')?.value);
    cfg.scraper_standalone_noise_words = parseKeywordLines(document.getElementById('scraper_standalone_noise_words')?.value);

    // Dynamically collect provider cookies
    const meta = window.providerMeta || [];
    const providerEnabled = {};
    meta.forEach(p => {
        const keys = Array.isArray(p.config_keys) && p.config_keys.length ? p.config_keys : ['cookie_' + p.name];
        keys.forEach((key) => {
            const el = document.getElementById(key);
            if (el) cfg[key] = el.value;
        });
        const enabledEl = document.getElementById('provider_enabled_' + p.name);
        providerEnabled[p.name] = enabledEl ? enabledEl.checked : p.enabled;
    });
    cfg.provider_enabled = providerEnabled;
    cfg.default_magnet_provider = '115';
    cfg.magnet_staging_root = String(document.getElementById('magnet_staging_root')?.value || '').trim() || '云下载/磁力中转';

    const rawTmdbCacheTtl = parseInt(document.getElementById('tmdb_cache_ttl_hours')?.value || '', 10);
    cfg.tmdb_cache_ttl_hours = Math.min(720, Math.max(1, Number.isFinite(rawTmdbCacheTtl) ? rawTmdbCacheTtl : 24));

    const rawAiTimeout = parseInt(document.getElementById('ai_match_timeout_seconds')?.value || '', 10);
    cfg.ai_match_timeout_seconds = Math.min(120, Math.max(3, Number.isFinite(rawAiTimeout) ? rawAiTimeout : 20));
    const rawAiTemperature = parseFloat(document.getElementById('ai_match_temperature')?.value || '');
    cfg.ai_match_temperature = Math.min(2, Math.max(0, Number.isFinite(rawAiTemperature) ? rawAiTemperature : 0));
    const rawAiConcurrency = parseInt(document.getElementById('ai_match_max_concurrency')?.value || '', 10);
    cfg.ai_match_max_concurrency = Math.min(8, Math.max(1, Number.isFinite(rawAiConcurrency) ? rawAiConcurrency : 3));
    const rawAiMinConfidence = parseInt(document.getElementById('ai_match_min_confidence')?.value || '', 10);
    cfg.ai_match_min_confidence = Math.min(100, Math.max(0, Number.isFinite(rawAiMinConfidence) ? rawAiMinConfidence : 60));
    const rawAiCacheTtl = parseInt(document.getElementById('ai_match_cache_ttl_hours')?.value || '', 10);
    cfg.ai_match_cache_ttl_hours = Math.min(720, Math.max(0, Number.isFinite(rawAiCacheTtl) ? rawAiCacheTtl : 24));

    const rawTgThreads = parseInt(document.getElementById('tg_channel_threads')?.value || '', 10);
    cfg.tg_channel_threads = Math.min(20, Math.max(1, Number.isFinite(rawTgThreads) ? rawTgThreads : 6));

    const rawTgSyncLimit = parseInt(document.getElementById('tg_channel_sync_limit')?.value || '', 10);
    cfg.tg_channel_sync_limit = Math.min(30, Math.max(1, Number.isFinite(rawTgSyncLimit) ? rawTgSyncLimit : 10));

    const rawJysRefreshHours = parseInt(document.getElementById('jys_inventory_refresh_hours')?.value || '', 10);
    cfg.jys_inventory_refresh_hours = Math.min(720, Math.max(1, Number.isFinite(rawJysRefreshHours) ? rawJysRefreshHours : 24));

    const rawCrossMaxConcurrent = parseInt(document.getElementById('cross_copy_max_concurrent')?.value || '', 10);
    cfg.cross_copy_max_concurrent = Math.min(8, Math.max(1, Number.isFinite(rawCrossMaxConcurrent) ? rawCrossMaxConcurrent : 3));
    const rawCrossDownloadParallel = parseInt(document.getElementById('cross_copy_download_parallel')?.value || '', 10);
    cfg.cross_copy_download_parallel = Math.min(8, Math.max(1, Number.isFinite(rawCrossDownloadParallel) ? rawCrossDownloadParallel : 4));

    cfg.monitor_tasks = typeof getMonitorTasks === 'function' ? (getMonitorTasks() || []) : [];

    return cfg;
}

export function syncNotifyChannelUI() {
    const channel = String(document.getElementById('notify_channel')?.value || 'wecom_bot').trim().toLowerCase();
    const botFields = document.getElementById('notify-bot-fields');
    const appFields = document.getElementById('notify-app-fields');
    if (botFields) botFields.classList.toggle('hidden', channel !== 'wecom_bot');
    if (appFields) appFields.classList.toggle('hidden', channel === 'wecom_bot');
}

export function renderTgProxyTestStatus({
    tgProxyTestState,
    escapeHtml,
    formatDurationText,
} = {}) {
    const state = tgProxyTestState || {};
    const btn = document.getElementById('tg-proxy-test-btn');
    const statusEl = document.getElementById('tg-proxy-test-status');
    if (btn) {
        btn.disabled = !!state.loading;
        btn.classList.toggle('btn-disabled', !!state.loading);
        btn.textContent = state.loading ? '测试中...' : '测试 TG 延迟';
    }
    if (!statusEl) return;

    if (state.loading) {
        statusEl.className = 'tg-proxy-status tg-proxy-status--loading';
        statusEl.innerHTML = `
            <div class="tg-proxy-status-title">正在测试 TG 访问链路</div>
            <div class="tg-proxy-status-meta">正在请求 TG 频道页并测量当前响应时间，请稍候...</div>
        `;
        statusEl.classList.remove('hidden');
        return;
    }

    if (state.ok === true) {
        const modeLabel = state.mode === 'proxy'
            ? `代理模式 ${escapeHtml(state.proxy_url || '--')}`
            : '直连模式';
        statusEl.className = 'tg-proxy-status tg-proxy-status--success';
        statusEl.innerHTML = `
            <div class="tg-proxy-status-title">TG 可达 · ${escapeHtml(formatDurationText(state.latency_ms) || `总耗时 ${String(state.latency_ms || 0)} ms`)}</div>
            <div class="tg-proxy-status-meta">${modeLabel}</div>
            <div class="tg-proxy-status-note">测试地址：${escapeHtml(state.target_url || '')}</div>
        `;
        statusEl.classList.remove('hidden');
        return;
    }

    if (state.ok === false) {
        statusEl.className = 'tg-proxy-status tg-proxy-status--error';
        statusEl.innerHTML = `
            <div class="tg-proxy-status-title">TG 延迟测试失败</div>
            <div class="tg-proxy-status-meta">${escapeHtml(state.message || '未知错误')}</div>
        `;
        statusEl.classList.remove('hidden');
        return;
    }

    statusEl.classList.add('hidden');
    statusEl.textContent = '';
}

export async function testTgProxyLatency({
    getCurrentTgProxyConfig,
    getTgProxyTestState,
    setTgProxyTestState,
    renderTgProxyTestStatus,
} = {}) {
    const currentState = typeof getTgProxyTestState === 'function' ? getTgProxyTestState() : {};
    if (currentState?.loading) return;
    if (typeof setTgProxyTestState === 'function') {
        setTgProxyTestState({ loading: true, ok: null, message: '', latency_ms: 0, mode: '', proxy_url: '', target_url: '' });
    }
    if (typeof renderTgProxyTestStatus === 'function') renderTgProxyTestStatus();
    try {
        const data = await window.MediaHubApi.postJson(
            '/settings/tg_proxy/test',
            typeof getCurrentTgProxyConfig === 'function' ? getCurrentTgProxyConfig() : {}
        );
        if (typeof setTgProxyTestState === 'function') {
            setTgProxyTestState({
                loading: false,
                ok: true,
                message: data.msg || '',
                latency_ms: Number(data.latency_ms || 0),
                mode: String(data.mode || ''),
                proxy_url: String(data.proxy_url || ''),
                target_url: String(data.target_url || '')
            });
        }
    } catch (e) {
        if (typeof setTgProxyTestState === 'function') {
            setTgProxyTestState({
                loading: false,
                ok: false,
                message: e instanceof Error ? e.message : String(e || 'TG 延迟测试失败'),
                latency_ms: 0,
                mode: '',
                proxy_url: '',
                target_url: ''
            });
        }
    }
    if (typeof renderTgProxyTestStatus === 'function') renderTgProxyTestStatus();
}

export function renderPansouTestStatus({
    pansouTestState,
    escapeHtml,
    formatDurationText,
} = {}) {
    const state = pansouTestState || {};
    const btn = document.getElementById('pansou-test-btn');
    const statusEl = document.getElementById('pansou-test-status');
    if (btn) {
        btn.disabled = !!state.loading;
        btn.classList.toggle('btn-disabled', !!state.loading);
        btn.textContent = state.loading ? '测试中...' : '测试 PanSou';
    }
    if (!statusEl) return;

    if (state.loading) {
        statusEl.className = 'tg-proxy-status tg-proxy-status--loading';
        statusEl.innerHTML = `
            <div class="tg-proxy-status-title">正在检测 PanSou 服务</div>
            <div class="tg-proxy-status-meta">正在请求健康接口，请稍候...</div>
        `;
        statusEl.classList.remove('hidden');
        return;
    }

    if (state.ok === true) {
        statusEl.className = 'tg-proxy-status tg-proxy-status--success';
        statusEl.innerHTML = `
            <div class="tg-proxy-status-title">PanSou 可达 · ${escapeHtml(formatDurationText(state.latency_ms) || `总耗时 ${String(state.latency_ms || 0)} ms`)}</div>
            <div class="tg-proxy-status-meta">认证：${state.auth_enabled ? (state.auth_logged_in ? '已开启，账号已验证' : '已开启') : '未开启'}｜插件 ${escapeHtml(String(state.plugin_count || 0))}｜频道 ${escapeHtml(String(state.channels_count || 0))}</div>
        `;
        statusEl.classList.remove('hidden');
        return;
    }

    if (state.ok === false) {
        statusEl.className = 'tg-proxy-status tg-proxy-status--error';
        statusEl.innerHTML = `
            <div class="tg-proxy-status-title">PanSou 测试失败</div>
            <div class="tg-proxy-status-meta">${escapeHtml(state.message || '未知错误')}</div>
        `;
        statusEl.classList.remove('hidden');
        return;
    }

    statusEl.classList.add('hidden');
    statusEl.textContent = '';
}

export async function testPansouConnection({
    getCurrentPansouConfig,
    getPansouTestState,
    setPansouTestState,
    renderPansouTestStatus,
} = {}) {
    const currentState = typeof getPansouTestState === 'function' ? getPansouTestState() : {};
    if (currentState?.loading) return;
    if (typeof setPansouTestState === 'function') {
        setPansouTestState({ loading: true, ok: null, message: '', latency_ms: 0, auth_enabled: false, auth_configured: false, auth_logged_in: false, plugin_count: 0, channels_count: 0 });
    }
    if (typeof renderPansouTestStatus === 'function') renderPansouTestStatus();
    try {
        const data = await window.MediaHubApi.postJson(
            '/settings/pansou/test',
            typeof getCurrentPansouConfig === 'function' ? getCurrentPansouConfig() : {}
        );
        if (typeof setPansouTestState === 'function') {
            setPansouTestState({
                loading: false,
                ok: true,
                message: String(data.msg || 'PanSou 可用'),
                latency_ms: Number(data.latency_ms || 0),
                auth_enabled: !!data.auth_enabled,
                auth_configured: !!data.auth_configured,
                auth_logged_in: !!data.auth_logged_in,
                plugin_count: Number(data.plugin_count || 0),
                channels_count: Number(data.channels_count || 0)
            });
        }
    } catch (e) {
        if (typeof setPansouTestState === 'function') {
            setPansouTestState({
                loading: false,
                ok: false,
                message: e instanceof Error ? e.message : String(e || 'PanSou 测试失败'),
                latency_ms: 0,
                auth_enabled: false,
                auth_configured: false,
                auth_logged_in: false,
                plugin_count: 0,
                channels_count: 0
            });
        }
    }
    if (typeof renderPansouTestStatus === 'function') renderPansouTestStatus();
}

export function renderNotifyTestStatus({
    notifyTestState,
    escapeHtml,
    notifyChannelLabel,
} = {}) {
    const state = notifyTestState || {};
    const btn = document.getElementById('notify-test-btn');
    const statusEl = document.getElementById('notify-test-status');
    if (btn) {
        btn.disabled = !!state.loading;
        btn.classList.toggle('btn-disabled', !!state.loading);
        btn.textContent = state.loading ? '发送中...' : '发送测试消息';
    }
    if (!statusEl) return;

    if (state.loading) {
        statusEl.className = 'tg-proxy-status tg-proxy-status--loading';
        statusEl.innerHTML = `
            <div class="tg-proxy-status-title">正在发送测试消息</div>
            <div class="tg-proxy-status-meta">请稍候，正在请求企业微信通知接口...</div>
        `;
        statusEl.classList.remove('hidden');
        return;
    }

    if (state.ok === true) {
        const label = typeof notifyChannelLabel === 'function'
            ? notifyChannelLabel(state.channel || document.getElementById('notify_channel')?.value || '')
            : '企业微信群机器人';
        statusEl.className = 'tg-proxy-status tg-proxy-status--success';
        statusEl.innerHTML = `
            <div class="tg-proxy-status-title">测试消息发送成功</div>
            <div class="tg-proxy-status-meta">${escapeHtml(state.message || '通知配置可用')}</div>
            <div class="tg-proxy-status-note">渠道：${escapeHtml(label)}｜目标：${escapeHtml(state.target_desc || state.webhook_host || '--')}</div>
        `;
        statusEl.classList.remove('hidden');
        return;
    }

    if (state.ok === false) {
        statusEl.className = 'tg-proxy-status tg-proxy-status--error';
        statusEl.innerHTML = `
            <div class="tg-proxy-status-title">测试消息发送失败</div>
            <div class="tg-proxy-status-meta">${escapeHtml(state.message || '未知错误')}</div>
        `;
        statusEl.classList.remove('hidden');
        return;
    }

    statusEl.classList.add('hidden');
    statusEl.textContent = '';
}

export async function testNotifyPush({
    getCurrentNotifyConfig,
    getNotifyTestState,
    setNotifyTestState,
    renderNotifyTestStatus,
} = {}) {
    const currentState = typeof getNotifyTestState === 'function' ? getNotifyTestState() : {};
    if (currentState?.loading) return;
    if (typeof setNotifyTestState === 'function') {
        setNotifyTestState({ loading: true, ok: null, message: '', channel: '', target_desc: '', webhook_host: '', sent_at: '' });
    }
    if (typeof renderNotifyTestStatus === 'function') renderNotifyTestStatus();
    try {
        const data = await window.MediaHubApi.postJson(
            '/settings/notify/test',
            typeof getCurrentNotifyConfig === 'function' ? getCurrentNotifyConfig() : {}
        );
        if (typeof setNotifyTestState === 'function') {
            setNotifyTestState({
                loading: false,
                ok: true,
                message: String(data.msg || '测试消息已发送'),
                channel: String(data.channel || ''),
                target_desc: String(data.target_desc || ''),
                webhook_host: String(data.webhook_host || ''),
                sent_at: String(data.sent_at || '')
            });
        }
    } catch (e) {
        if (typeof setNotifyTestState === 'function') {
            setNotifyTestState({
                loading: false,
                ok: false,
                message: e instanceof Error ? e.message : String(e || '测试消息发送失败'),
                channel: '',
                target_desc: '',
                webhook_host: '',
                sent_at: ''
            });
        }
    }
    if (typeof renderNotifyTestStatus === 'function') renderNotifyTestStatus();
}

function escapeAiMatchHtml(value) {
    return String(value === null || value === undefined ? '' : value).replace(/[&<>"']/g, (ch) => (
        { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]
    ));
}

let _aiMatchUsageState = null;

export function renderAiMatchTestStatus({ aiMatchTestState } = {}) {
    const state = aiMatchTestState || {};
    const btn = document.getElementById('ai-match-test-btn');
    const statusEl = document.getElementById('ai-match-test-status');
    if (btn) {
        btn.disabled = !!state.loading;
        btn.classList.toggle('btn-disabled', !!state.loading);
        btn.textContent = state.loading ? '测试中...' : '测试 AI 可用性';
    }
    if (!statusEl) return;
    if (state.loading) {
        statusEl.className = 'tg-proxy-status tg-proxy-status--loading';
        statusEl.innerHTML = `
            <div class="tg-proxy-status-title">正在测试 AI 接口</div>
            <div class="tg-proxy-status-meta">正在用一条实际样例请求验证地址 / Key / 模型 / JSON 输出，请稍候...</div>
        `;
        statusEl.classList.remove('hidden');
        return;
    }
    if (state.ok === true) {
        const usage = state.usage && typeof state.usage === 'object' ? state.usage : {};
        statusEl.className = 'tg-proxy-status tg-proxy-status--success';
        statusEl.innerHTML = `
            <div class="tg-proxy-status-title">AI 可用 · 耗时 ${escapeAiMatchHtml(String(state.latency_ms || 0))} ms</div>
            <div class="tg-proxy-status-meta">${escapeAiMatchHtml(state.base_url || '')} · 模型 ${escapeAiMatchHtml(state.model || '')}${state.thinking_disabled ? ' · 已关闭思考模式' : ''}</div>
            <div class="tg-proxy-status-note">样例识别结果：关键词「${escapeAiMatchHtml(state.keyword || '--')}」 年份 ${escapeAiMatchHtml(state.year || '--')} 类型 ${escapeAiMatchHtml(state.media_type || '--')} · 本次 ${escapeAiMatchHtml(String(usage.total_tokens || 0))} tokens</div>
        `;
        statusEl.classList.remove('hidden');
        return;
    }
    if (state.ok === false) {
        statusEl.className = 'tg-proxy-status tg-proxy-status--error';
        statusEl.innerHTML = `
            <div class="tg-proxy-status-title">AI 测试失败</div>
            <div class="tg-proxy-status-meta">${escapeAiMatchHtml(state.message || '未知错误')}</div>
        `;
        statusEl.classList.remove('hidden');
        return;
    }
    statusEl.classList.add('hidden');
    statusEl.textContent = '';
}

export async function testAiMatchConnection({
    getCurrentAiMatchConfig,
    getAiMatchTestState,
    setAiMatchTestState,
    renderAiMatchTestStatus,
} = {}) {
    const currentState = typeof getAiMatchTestState === 'function' ? getAiMatchTestState() : {};
    if (currentState?.loading) return;
    if (typeof setAiMatchTestState === 'function') {
        setAiMatchTestState({
            loading: true,
            ok: null,
            message: '',
            latency_ms: 0,
            base_url: '',
            model: '',
            keyword: '',
            year: '',
            media_type: '',
            thinking_disabled: false,
            usage: null,
        });
    }
    if (typeof renderAiMatchTestStatus === 'function') renderAiMatchTestStatus();
    try {
        const data = await window.MediaHubApi.postJson(
            '/settings/ai_match/test',
            typeof getCurrentAiMatchConfig === 'function' ? getCurrentAiMatchConfig() : {}
        );
        if (typeof setAiMatchTestState === 'function') {
            setAiMatchTestState({
                loading: false,
                ok: true,
                message: '',
                latency_ms: Number(data?.latency_ms || 0),
                base_url: String(data?.base_url || ''),
                model: String(data?.model || ''),
                keyword: String(data?.keyword || ''),
                year: String(data?.year || ''),
                media_type: String(data?.media_type || ''),
                thinking_disabled: !!data?.thinking_disabled,
                usage: data?.usage || null,
            });
        }
    } catch (e) {
        const payload = e && typeof e === 'object' && e.payload && typeof e.payload === 'object' ? e.payload : {};
        if (typeof setAiMatchTestState === 'function') {
            setAiMatchTestState({
                loading: false,
                ok: false,
                message: String(payload.msg || payload.error || (e instanceof Error ? e.message : e) || 'AI 测试失败'),
                latency_ms: Number(payload.latency_ms || 0),
                base_url: String(payload.base_url || ''),
                model: String(payload.model || ''),
                keyword: '',
                year: '',
                media_type: '',
                thinking_disabled: false,
                usage: payload.usage || null,
            });
        }
    }
    if (typeof renderAiMatchTestStatus === 'function') renderAiMatchTestStatus();
    try {
        await loadAiMatchUsage();
    } catch (_) { /* 用量刷新失败不影响测试结论 */ }
}

export function renderAiMatchUsage(usage = _aiMatchUsageState) {
    const el = document.getElementById('ai-match-usage');
    if (!el) return;
    el.className = 'tg-proxy-status';
    const data = usage && typeof usage === 'object' ? usage : null;
    if (!data) {
        el.innerHTML = '<div class="tg-proxy-status-meta">暂无记录。跑一次批量识别或点上面的测试按钮后，这里会显示累计用量。</div>';
        return;
    }
    const calls = Number(data.calls || 0);
    const cacheHits = Number(data.cache_hits || 0);
    const prompt = Number(data.prompt_tokens || 0);
    const completion = Number(data.completion_tokens || 0);
    const total = Number(data.total_tokens || 0);
    const cacheHitTokens = Number(data.prompt_cache_hit_tokens || 0);
    const lastCall = String(data.last_call_at || '').trim() || '--';
    const lastError = String(data.last_error || '').trim();
    el.innerHTML = `
        <div class="tg-proxy-status-title">累计调用 ${escapeAiMatchHtml(String(calls))} 次（缓存命中 ${escapeAiMatchHtml(String(cacheHits))} 次）</div>
        <div class="tg-proxy-status-meta">输入 ${escapeAiMatchHtml(String(prompt))} tokens（其中缓存命中 ${escapeAiMatchHtml(String(cacheHitTokens))}） · 输出 ${escapeAiMatchHtml(String(completion))} tokens · 合计 ${escapeAiMatchHtml(String(total))} tokens</div>
        <div class="tg-proxy-status-note">最近调用：${escapeAiMatchHtml(lastCall)}${lastError ? ` · 最近错误：${escapeAiMatchHtml(lastError)}` : ''}</div>
    `;
}

export async function loadAiMatchUsage() {
    try {
        const data = await window.MediaHubApi.getJson('/settings/ai_match/usage');
        _aiMatchUsageState = data?.usage && typeof data.usage === 'object' ? data.usage : null;
    } catch (_) {
        _aiMatchUsageState = null;
    }
    renderAiMatchUsage(_aiMatchUsageState);
}

export async function resetAiMatchUsage({ showToast } = {}) {
    try {
        const data = await window.MediaHubApi.postJson('/settings/ai_match/usage/reset', {});
        _aiMatchUsageState = data?.usage && typeof data.usage === 'object' ? data.usage : null;
    } catch (_) {
        _aiMatchUsageState = null;
    }
    renderAiMatchUsage(_aiMatchUsageState);
    if (typeof showToast === 'function') {
        showToast('AI 用量统计已重置', { tone: 'info', duration: 2200, placement: 'top-center' });
    }
}

export async function refreshCookieHealthStatus({
    force = false,
    applyCookieHealthState,
} = {}) {
    try {
        const endpoint = force ? '/settings/cookies/status?refresh=1' : '/settings/cookies/status';
        const data = await window.MediaHubApi.getJson(endpoint);
        if (data?.cookie_health && typeof applyCookieHealthState === 'function') {
            applyCookieHealthState(data.cookie_health);
        }
    } catch (err) {
        console.warn('Cookie health status refresh failed', err);
    }
}

export async function checkCookiesNow({
    force = true,
    providers = null,
    isBusy = false,
    setBusy,
    renderCookieHealthCards,
    getCookieHealthState,
    applyCookieHealthState,
    showToast,
} = {}) {
    return checkCookieHealthProviders({
        providers,
        force,
        isBusy,
        setBusy,
        renderCookieHealthCards,
        getCookieHealthState,
        applyCookieHealthState,
        showToast,
    });
}

export async function refreshSign115Status({
    force = false,
    applySign115State,
} = {}) {
    try {
        const endpoint = force ? '/settings/115/sign/status?refresh=1' : '/settings/115/sign/status';
        const data = await window.MediaHubApi.getJson(endpoint);
        if (typeof applySign115State === 'function') applySign115State(data);
    } catch (err) {
        console.warn('Sign115 status refresh failed', err);
    }
}

export async function manualSign115({
    notify = false,
    sign115State,
    applySign115State,
    showToast,
} = {}) {
    if (sign115State?.running) return;
    try {
        const data = await window.MediaHubApi.postJson('/settings/115/sign/run');
        if (!data.ok) {
            if (data?.state && typeof applySign115State === 'function') applySign115State(data.state);
            if (notify && typeof showToast === 'function') {
                showToast(`签到失败：${data?.msg || '请稍后重试'}`, { tone: 'error', duration: 3200, placement: 'top-center' });
            }
            return;
        }
        if (data?.state && typeof applySign115State === 'function') applySign115State(data.state);
        if (notify && typeof showToast === 'function') {
            const message = String(data?.state?.message || '签到完成');
            showToast(message, { tone: 'success', duration: 3000, placement: 'top-center' });
        }
    } catch (err) {
        if (err?.payload?.state && typeof applySign115State === 'function') applySign115State(err.payload.state);
        if (notify && typeof showToast === 'function') {
            showToast(`签到失败：${err?.message || '请稍后重试'}`, { tone: 'error', duration: 3200, placement: 'top-center' });
        }
    }
}

function revealGeneratedSecretInput(input) {
    if (!input) return;
    input.type = 'text';
    const tools = input.parentElement?.querySelector('.settings-secret-tools');
    const toggle = tools?.querySelector('[data-secret-action="toggle"]');
    if (toggle) toggle.textContent = '隐藏';
}

export function generateWebhookSecret({ showToast } = {}) {
    const input = document.getElementById('webhook_secret');
    if (!input) return;
    input.value = randomAlphaNumericSecret(32);
    revealGeneratedSecretInput(input);
    markSettingsDirty();
    input.focus();
    input.select();
    if (typeof showToast === 'function') {
        showToast('已生成随机密钥，请记得点击“保存全部配置”', { tone: 'success', duration: 3000, placement: 'top-center' });
    }
}

export function generateServarrApiKey({ showToast } = {}) {
    const input = document.getElementById('servarr_api_key');
    if (!input) return;
    input.value = randomAlphaNumericSecret(32);
    revealGeneratedSecretInput(input);
    markSettingsDirty();
    input.focus();
    input.select();
    if (typeof showToast === 'function') {
        showToast('已生成随机密钥，请记得点击“保存全部配置”', { tone: 'success', duration: 3000, placement: 'top-center' });
    }
}

export function renderProviderAuthBlocks(cfg, sensitiveMeta) {
    const container = document.getElementById('settings-provider-auth-container');
    if (!container) return;
    const meta = window.providerMeta || [];
    if (!meta.length) return;

    const sm = sensitiveMeta && typeof sensitiveMeta === 'object' ? sensitiveMeta : {};
    latestSettingsSensitiveMeta = sm;

    container.innerHTML = meta.map(p => {
        const enabled = p.enabled;
        const configKeys = Array.isArray(p.config_keys) && p.config_keys.length ? p.config_keys : ['cookie_' + p.name];
        const cookieKey = configKeys[0] || 'cookie_' + p.name;
        const passwordKey = configKeys[1] || '';
        const mixedUsernameKey = configKeys[1] || '';
        const mixedPasswordKey = configKeys[2] || '';
        const isConfigured = p.auth_type === 'password'
            ? (!!sm[cookieKey] && !!sm[passwordKey])
            : p.auth_type === 'password_cookie'
            ? ((!!sm[mixedUsernameKey] && !!sm[mixedPasswordKey]) || !!sm[cookieKey])
            : !!sm[cookieKey];
        const placeholder = p.auth_type === 'refresh_token'
            ? (p.name === 'aliyun' ? '粘贴网页版 refresh_token（备用）' : '粘贴 refresh_token')
            : p.auth_type === 'password'
            ? '输入 ' + p.label + ' 账号'
            : p.auth_type === 'password_cookie'
            ? '粘贴 ' + p.label + ' Cookie（账号密码触发验证码时备用）'
            : '粘贴 ' + p.label + ' Cookie';

        let authHint = '';
        if (p.auth_type === 'refresh_token' && p.name === 'aliyun') {
            authHint = '<span class="text-xs text-slate-500">粘贴网页版 refresh_token（备用）：保存后切回网页会话模式，支持分享转存</span>';
        } else if (p.auth_type === 'refresh_token') {
            authHint = '<a href="https://aliyuntoken.vercel.app/" target="_blank" class="text-xs text-blue-400 hover:text-blue-300">备用：用第三方工具获取 refresh_token（不推荐）</a>';
        } else if (p.auth_type === 'oauth2') {
            authHint = '<span class="text-xs text-slate-500">Cookie + OAuth2 自动续期</span>';
        } else if (p.auth_type === 'password') {
            authHint = '<span class="text-xs text-slate-500">账号密码登录，自动获取 Token</span>';
        } else if (p.auth_type === 'password_cookie') {
            authHint = '<span class="text-xs text-slate-500">优先账号密码登录；如触发验证码/短信/设备锁，可保留 Cookie 备用</span>';
        } else {
            authHint = '<span class="text-xs text-slate-500">从浏览器复制 Cookie</span>';
        }

        const tags = [];
        if (p.supports_share_receive) tags.push('分享转存');
        if (p.supports_offline) tags.push('离线下载');
        if (p.supports_strm) tags.push('STRM');
        const tagsHtml = tags.length ? '<span class="text-xs text-slate-500 ml-2">' + tags.join(' · ') + '</span>' : '';

        const statusDot = isConfigured
            ? '<span class="w-2 h-2 rounded-full bg-emerald-400 inline-block ml-1" title="已配置"></span>'
            : '<span class="w-2 h-2 rounded-full bg-slate-600 inline-block ml-1" title="未配置"></span>';

        const isScanProvider = p.name === '115' || p.name === 'aliyun';

        const manualInputs = p.auth_type === 'password'
            ? ('<input id="' + cookieKey + '" class="w-full bg-slate-900 border-slate-700 rounded-xl p-3 text-sm mt-2" placeholder="' + placeholder + '">' +
               '<input id="' + passwordKey + '" type="password" class="w-full bg-slate-900 border-slate-700 rounded-xl p-3 text-sm mt-2" placeholder="输入 ' + p.label + ' 密码">')
            : p.auth_type === 'password_cookie'
            ? ('<input id="' + mixedUsernameKey + '" class="w-full bg-slate-900 border-slate-700 rounded-xl p-3 text-sm mt-2" placeholder="输入 ' + p.label + ' 账号">' +
               '<input id="' + mixedPasswordKey + '" type="password" class="w-full bg-slate-900 border-slate-700 rounded-xl p-3 text-sm mt-2" placeholder="输入 ' + p.label + ' 密码">' +
               '<textarea id="' + cookieKey + '" class="w-full bg-slate-900 border-slate-700 rounded-xl p-3 text-sm mt-2 font-mono" rows="3" placeholder="' + placeholder + '"></textarea>')
            : '<textarea id="' + cookieKey + '" class="w-full bg-slate-900 border-slate-700 rounded-xl p-3 text-sm mt-2 font-mono" rows="3" placeholder="' + placeholder + '"></textarea>';

        const canCopyCredential = ['cookie', 'password_cookie', 'refresh_token'].includes(p.auth_type);
        const copyStatusId = 'provider-copy-status-' + p.name;
        const copyButton = canCopyCredential
            ? '<button type="button" id="provider-copy-' + p.name + '" onclick="copyProviderCredential(\'' + p.name + '\')" ' +
              'class="text-xs text-slate-400 hover:text-slate-200 bg-slate-700 hover:bg-slate-600 px-3 py-1 rounded-lg transition-colors' + (isConfigured ? '' : ' opacity-50 cursor-not-allowed') + '"' +
              (isConfigured ? '' : ' disabled title="未配置凭证"') + '>复制凭证</button>' +
              '<span id="' + copyStatusId + '" class="text-xs text-slate-500"></span>'
            : '';
        const healthRow = '<div class="mt-2 flex items-center gap-2">' +
            '<button type="button" onclick="testProviderCookie(\'' + p.name + '\')" class="text-xs text-slate-400 hover:text-slate-200 bg-slate-700 hover:bg-slate-600 px-3 py-1 rounded-lg transition-colors">健康检查</button>' +
            '<span id="provider-health-' + p.name + '" class="text-xs text-slate-500"></span>' +
            copyButton +
        '</div>';

        const scanBlock = p.name === '115'
            ? '<div id="pan115-qr-wrap">' +
                '<div class="flex items-center justify-between mb-2">' +
                    '<div class="flex items-center gap-2">' +
                        '<span class="text-[11px] leading-4 px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-400/30">推荐</span>' +
                        '<span class="text-sm font-medium text-slate-200">扫码登录</span>' +
                    '</div>' +
                    '<button type="button" id="pan115-qr-btn" onclick="start115QrLogin()" class="text-xs text-slate-200 hover:text-white bg-slate-700 hover:bg-slate-600 px-3 py-1 rounded-lg transition-colors">获取二维码</button>' +
                '</div>' +
                '<p class="text-[11px] leading-relaxed text-slate-500 mb-2">用不常用设备（微信/支付宝小程序、电视端）扫码，自动写入 Cookie，不挤掉你现有登录。</p>' +
                '<div class="mb-2">' +
                    '<label class="text-[11px] text-slate-500 block mb-1" for="pan115-qr-client">扫码客户端</label>' +
                    '<select id="pan115-qr-client" class="w-full bg-slate-900 border-slate-700 rounded-xl p-2 text-sm">' +
                        '<option value="wechatmini" selected>微信小程序</option>' +
                    '</select>' +
                '</div>' +
                '<div id="pan115-qr" class="hidden">' +
                    '<img id="pan115-qr-image" class="w-44 h-44 bg-white rounded-xl p-1" alt="115 扫码二维码" />' +
                    '<div id="pan115-qr-status" class="text-xs text-slate-500 mt-2"></div>' +
                '</div>' +
            '</div>'
            : p.name === 'aliyun'
            ? '<div id="aliyun-qr-wrap">' +
                '<div class="flex items-center justify-between mb-2">' +
                    '<div class="flex items-center gap-2">' +
                        '<span class="text-[11px] leading-4 px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-400/30">推荐</span>' +
                        '<span class="text-sm font-medium text-slate-200">网页版扫码登录</span>' +
                    '</div>' +
                    '<button type="button" id="aliyun-qr-btn" onclick="startAliyunQrLogin()" class="text-xs text-slate-200 hover:text-white bg-slate-700 hover:bg-slate-600 px-3 py-1 rounded-lg transition-colors">获取二维码</button>' +
                '</div>' +
                '<p class="text-[11px] leading-relaxed text-slate-500 mb-2">用阿里云盘 App 扫码并确认，自动写入网页版 refresh_token：支持分享转存、自动续期，不会像开放平台授权那样 30 天过期。</p>' +
                '<div id="aliyun-qr" class="hidden">' +
                    '<div id="aliyun-qr-image" class="w-44 h-44 bg-white rounded-xl p-1 flex items-center justify-center overflow-hidden"></div>' +
                    '<div id="aliyun-qr-status" class="text-xs text-slate-500 mt-2"></div>' +
                '</div>' +
            '</div>'
            : '';

        const manualLabel = scanBlock
            ? '<div class="flex items-center gap-2 mb-1">' +
                '<span class="text-[11px] leading-4 px-1.5 py-0.5 rounded bg-slate-700/40 text-slate-400 border border-slate-600">备用</span>' +
                '<span class="text-xs text-slate-400">手动粘贴 ' + (p.name === 'aliyun' ? '网页版 refresh_token（支持分享转存）' : 'Cookie') + '</span>' +
              '</div>'
            : '';

        return '<div class="provider-auth-block mb-3 bg-slate-800/50 rounded-xl border border-slate-700/50 overflow-hidden">' +
            '<div data-provider-header="' + p.name + '" class="flex items-center justify-between p-3 cursor-pointer" role="button" aria-expanded="false" onclick="toggleProviderBlock(\'' + p.name + '\')">' +
                '<div class="flex items-center gap-3">' +
                    '<span class="text-sm text-slate-200">' + p.label + '</span>' +
                    statusDot +
                    tagsHtml +
                '</div>' +
                '<div class="flex items-center gap-2">' +
                    '<svg class="provider-chevron" data-provider-chevron="' + p.name + '" viewBox="0 0 24 24" width="16" height="16" fill="none" aria-hidden="true">' +
                        '<path d="M6 9l6 6 6-6" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>' +
                    '</svg>' +
                    '<label class="relative inline-flex items-center cursor-pointer" onclick="event.stopPropagation()">' +
                        '<input type="checkbox" id="provider_enabled_' + p.name + '" ' + (enabled ? 'checked' : '') + ' onchange="toggleProviderEnabled(\'' + p.name + '\', this.checked)" class="sr-only peer">' +
                        '<div class="provider-toggle w-9 h-5 bg-slate-600 rounded-full peer peer-checked:bg-emerald-500/70 peer-focus:ring-2 peer-focus:ring-emerald-400/30 after:content-[\'\'] after:absolute after:top-0.5 after:left-[2px] after:bg-white after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:after:translate-x-full"></div>' +
                    '</label>' +
                '</div>' +
            '</div>' +
            '<div id="provider-block-body-' + p.name + '" class="p-3 pt-0 border-t border-slate-700/50 hidden">' +
                (scanBlock
                    ? scanBlock +
                      '<div class="mt-3 pt-3 border-t border-slate-700/50">' + manualLabel + manualInputs + '</div>' +
                      healthRow
                    : authHint + manualInputs + healthRow) +
            '</div>' +
        '</div>';
    }).join('');

    populatePan115QrClients();
}

let _pan115QrTimer = null;
let _pan115QrAttempts = 0;
const _PAN115_QR_DEFAULT_CLIENTS = [
    ['wechatmini', '微信小程序（推荐，默认）'],
    ['alipaymini', '支付宝小程序（推荐）'],
    ['tv', '电视端 TV（推荐）'],
    ['qandroid', '安卓 Q 版'],
    ['android', '安卓 App'],
    ['ios', 'iOS App'],
    ['web', '网页端 Web（不推荐，会顶掉现有登录）'],
];

function _fillPan115QrClientDefaults(selectEl) {
    if (!selectEl) return;
    selectEl.innerHTML = _PAN115_QR_DEFAULT_CLIENTS.map(([value, label]) =>
        '<option value="' + escapeHtml(value) + '"' + (value === 'wechatmini' ? ' selected' : '') + '>' + escapeHtml(label) + '</option>'
    ).join('');
}

async function populatePan115QrClients() {
    const selectEl = document.getElementById('pan115-qr-client');
    if (!selectEl) return;
    try {
        const data = await window.MediaHubApi.getJson('/settings/providers/115/qrcode/apps');
        const apps = Array.isArray(data?.apps) ? data.apps : [];
        if (apps.length) {
            selectEl.innerHTML = apps.map((a) =>
                '<option value="' + escapeHtml(a.value) + '"' + (a.default ? ' selected' : '') + '>' +
                escapeHtml(a.label) + (a.rec ? '（推荐）' : '') + '</option>'
            ).join('');
            return;
        }
    } catch (_) { /* fall through to defaults */ }
    _fillPan115QrClientDefaults(selectEl);
}

function _pan115QrSetStatus(text, isError = false) {
    const statusEl = document.getElementById('pan115-qr-status');
    if (statusEl) {
        statusEl.textContent = text;
        statusEl.className = 'text-xs mt-2 ' + (isError ? 'text-red-400' : 'text-slate-500');
    }
}

function _pan115QrResetButton() {
    const btn = document.getElementById('pan115-qr-btn');
    if (btn) {
        btn.disabled = false;
        btn.innerText = '获取二维码';
    }
}

function _pan115QrStop() {
    if (_pan115QrTimer) {
        clearInterval(_pan115QrTimer);
        _pan115QrTimer = null;
    }
}

function _pan115QrClientValue() {
    const selectEl = document.getElementById('pan115-qr-client');
    return selectEl ? (selectEl.value || 'wechatmini') : 'wechatmini';
}

async function start115QrLogin() {
    const wrap = document.getElementById('pan115-qr');
    const img = document.getElementById('pan115-qr-image');
    const btn = document.getElementById('pan115-qr-btn');
    if (!wrap || !img) return;
    _pan115QrStop();
    _pan115QrAttempts = 0;
    if (btn) {
        btn.disabled = true;
        btn.innerText = '获取中…';
    }
    _pan115QrSetStatus('正在获取二维码…');
    wrap.classList.remove('hidden');
    try {
        const data = await window.MediaHubApi.getJson('/settings/providers/115/qrcode/token');
        if (!data?.ok) throw new Error(data?.error || '获取二维码失败');
        const uid = data.uid, time = data.time, sign = data.sign;
        img.src = '/settings/providers/115/qrcode/image?uid=' + encodeURIComponent(uid);
        _pan115QrSetStatus('请使用 115 App 或所选客户端扫码（默认微信小程序）');
        _pan115QrTimer = setInterval(() => poll115QrLogin(uid, time, sign), 2000);
    } catch (e) {
        _pan115QrSetStatus('✗ 获取二维码失败：' + (e?.message || e), true);
        _pan115QrResetButton();
    }
}

async function poll115QrLogin(uid, time, sign) {
    _pan115QrAttempts += 1;
    try {
        const data = await window.MediaHubApi.getJson(
            '/settings/providers/115/qrcode/status?uid=' + encodeURIComponent(uid) +
            '&time=' + encodeURIComponent(time) +
            '&sign=' + encodeURIComponent(sign)
        );
        const code = Number(data?.status);
        if (code === 0) {
            _pan115QrSetStatus('等待扫码…');
        } else if (code === 1) {
            _pan115QrSetStatus('已扫码，请在手机上确认…');
        } else if (code === 2) {
            _pan115QrStop();
            await finish115QrLogin(uid);
            return;
        } else if (code === -1) {
            _pan115QrStop();
            _pan115QrSetStatus('二维码已过期，请重新获取', true);
            _pan115QrResetButton();
        } else if (code === -2) {
            _pan115QrStop();
            _pan115QrSetStatus('已取消扫码', true);
            _pan115QrResetButton();
        } else {
            _pan115QrStop();
            _pan115QrSetStatus('二维码状态异常，请重新获取', true);
            _pan115QrResetButton();
        }
    } catch (e) {
        _pan115QrStop();
        _pan115QrSetStatus('轮询失败：' + (e?.message || e), true);
        _pan115QrResetButton();
    }
    if (_pan115QrAttempts >= 90) {
        _pan115QrStop();
        _pan115QrSetStatus('二维码已超时，请重新获取', true);
        _pan115QrResetButton();
    }
}

async function finish115QrLogin(uid) {
    _pan115QrSetStatus('扫码成功，正在绑定设备并保存 Cookie…');
    try {
        const app = _pan115QrClientValue();
        const data = await window.MediaHubApi.postJson('/settings/providers/115/qrcode/result', { uid, app });
        if (data?.ok) {
            _pan115QrSetStatus('✓ 已绑定「' + (data.app || app) + '」，Cookie 已保存，正在检测…');
            if (typeof window.checkCookieHealthProvider === 'function') {
                window.checkCookieHealthProvider('115');
            }
            if (typeof window.renderProviderAuthBlocks === 'function' && typeof window.MediaHubApi === 'object') {
                window.MediaHubApi.getJson('/get_settings').then((cfg) => {
                    if (cfg && typeof window.renderProviderAuthBlocks === 'function') {
                        window.renderProviderAuthBlocks(cfg, cfg.sensitive_configured || {});
                    }
                }).catch(() => {});
            }
        } else {
            _pan115QrSetStatus('✗ 保存失败：' + (data?.error || '请重试'), true);
        }
    } catch (e) {
        _pan115QrSetStatus('✗ 保存失败：' + (e?.message || e), true);
    }
    _pan115QrResetButton();
}

let _aliyunQrTimer = null;
let _aliyunQrAttempts = 0;
let _aliyunQrPolling = false;

function _aliyunQrSetStatus(text, isError = false) {
    const statusEl = document.getElementById('aliyun-qr-status');
    if (statusEl) {
        statusEl.textContent = text;
        statusEl.className = 'text-xs mt-2 ' + (isError ? 'text-red-400' : 'text-slate-500');
    }
}

function _aliyunQrResetButton() {
    const btn = document.getElementById('aliyun-qr-btn');
    if (btn) {
        btn.disabled = false;
        btn.innerText = '获取二维码';
    }
}

function _aliyunQrStop() {
    if (_aliyunQrTimer) {
        clearInterval(_aliyunQrTimer);
        _aliyunQrTimer = null;
    }
}

async function startAliyunQrLogin() {
    const wrap = document.getElementById('aliyun-qr');
    const box = document.getElementById('aliyun-qr-image');
    const btn = document.getElementById('aliyun-qr-btn');
    if (!wrap || !box) return;
    _aliyunQrStop();
    _aliyunQrAttempts = 0;
    _aliyunQrPolling = false;
    if (btn) {
        btn.disabled = true;
        btn.innerText = '获取中…';
    }
    _aliyunQrSetStatus('正在获取二维码…');
    wrap.classList.remove('hidden');
    box.innerHTML = '';
    try {
        const data = await window.MediaHubApi.getJson('/settings/providers/aliyun/qrcode/start');
        if (!data?.ok) throw new Error(data?.error || '获取二维码失败');
        box.innerHTML = String(data.qr_svg || '');
        _aliyunQrSetStatus('请使用阿里云盘 App 扫码，并在手机上确认登录');
        _aliyunQrTimer = setInterval(() => pollAliyunQrLogin(data.t, data.ck, data.host), 2500);
    } catch (e) {
        _aliyunQrSetStatus('✗ 获取二维码失败：' + (e?.message || e), true);
        _aliyunQrResetButton();
    }
}

async function pollAliyunQrLogin(t, ck, host) {
    if (_aliyunQrPolling || !_aliyunQrTimer) return;
    _aliyunQrPolling = true;
    _aliyunQrAttempts += 1;
    try {
        const data = await window.MediaHubApi.getJson(
            '/settings/providers/aliyun/qrcode/status?t=' + encodeURIComponent(t) +
            '&ck=' + encodeURIComponent(ck) +
            '&host=' + encodeURIComponent(host || '')
        );
        if (!data?.ok) throw new Error(data?.error || '查询扫码状态失败');
        const status = String(data.status || '');
        if (status === 'waiting') {
            _aliyunQrSetStatus('等待扫码…');
        } else if (status === 'scanned') {
            _aliyunQrSetStatus('已扫码，请在手机上确认登录…');
        } else if (status === 'confirmed') {
            _aliyunQrStop();
            await finishAliyunQrLogin(data);
            return;
        } else if (status === 'expired') {
            _aliyunQrStop();
            _aliyunQrSetStatus('二维码已过期，请重新获取', true);
            _aliyunQrResetButton();
            return;
        } else if (status === 'canceled') {
            _aliyunQrStop();
            _aliyunQrSetStatus('已取消扫码', true);
            _aliyunQrResetButton();
            return;
        } else {
            _aliyunQrStop();
            _aliyunQrSetStatus('二维码状态异常，请重新获取', true);
            _aliyunQrResetButton();
            return;
        }
        if (_aliyunQrAttempts >= 80) {
            _aliyunQrStop();
            _aliyunQrSetStatus('二维码已超时，请重新获取', true);
            _aliyunQrResetButton();
        }
    } catch (e) {
        _aliyunQrStop();
        _aliyunQrSetStatus('✗ ' + (e?.message || e), true);
        _aliyunQrResetButton();
    } finally {
        _aliyunQrPolling = false;
    }
}

async function finishAliyunQrLogin(data) {
    const nickname = String(data?.nickname || '').trim();
    const probeOk = data?.probe_ok !== false;
    _aliyunQrSetStatus(
        (probeOk ? '✓ ' : '⚠ ') + (data?.message || '扫码成功，已保存网页版凭证') + (nickname ? '（' + nickname + '）' : ''),
        !probeOk
    );
    _aliyunQrResetButton();
    // 后端登录成功时已自动启用阿里云盘，这里同步页面开关与 providerMeta，
    // 免得紧接着去资源中心导入时仍按「未启用」判断。
    const enabledEl = document.getElementById('provider_enabled_aliyun');
    if (enabledEl) enabledEl.checked = true;
    const aliyunMeta = (window.providerMeta || []).find(p => p && p.name === 'aliyun');
    if (aliyunMeta) aliyunMeta.enabled = true;
    if (typeof window.checkCookieHealthProvider === 'function') {
        window.checkCookieHealthProvider('aliyun');
    }
}

async function copyProviderCredential(name) {
    const statusEl = document.getElementById('provider-copy-status-' + name);
    const setStatus = (text, isError = false) => {
        if (statusEl) {
            statusEl.textContent = text;
            statusEl.className = 'text-xs ' + (isError ? 'text-red-400' : 'text-slate-500');
        }
    };
    setStatus('获取中…');
    try {
        const data = await window.MediaHubApi.getJson('/settings/providers/' + encodeURIComponent(name) + '/credential');
        if (!data?.ok) throw new Error(data?.error || '获取失败');
        const value = String(data.credential || '').trim();
        if (!value) {
            setStatus('未配置凭证');
            return;
        }
        try {
            if (!navigator.clipboard?.writeText) throw new Error('当前浏览器不支持剪贴板接口');
            await navigator.clipboard.writeText(value);
            setStatus('已复制 ✓');
            if (typeof window.showToast === 'function') {
                window.showToast('已复制 ' + (data.label || name) + ' 凭证到剪贴板', { tone: 'success', duration: 2200, placement: 'top-center' });
            }
        } catch (clipError) {
            if (typeof window.showAppPrompt === 'function') {
                window.showAppPrompt('复制失败，请手动复制凭证：', value);
                setStatus('请手动复制');
            } else {
                throw clipError;
            }
        }
    } catch (e) {
        setStatus('复制失败', true);
        if (typeof window.showToast === 'function') {
            window.showToast('复制失败：' + (e?.message || e), { tone: 'error', duration: 3000, placement: 'top-center' });
        }
    }
}

function toggleProviderBlock(name) {
    const body = document.getElementById('provider-block-body-' + name);
    if (!body) return;
    const wasVisible = !body.classList.contains('hidden');
    body.classList.toggle('hidden');
    const block = body.closest?.('.provider-auth-block');
    const chevron = block?.querySelector('[data-provider-chevron="' + name + '"]');
    if (chevron) chevron.classList.toggle('is-open', !wasVisible);
    const header = block?.querySelector('[data-provider-header="' + name + '"]');
    if (header) header.setAttribute('aria-expanded', String(!wasVisible));
}

function toggleProviderEnabled(name, checked) {
    window._providerEnabledChanged = true;
}

async function testProviderCookie(name) {
    const meta = window.providerMeta || [];
    const p = meta.find(m => m.name === name);
    if (!p) return;
    const cookieKey = p.config_keys[0] || 'cookie_' + name;
    const credentials = {};
    (Array.isArray(p.config_keys) ? p.config_keys : [cookieKey]).forEach((key) => {
        credentials[key] = String(document.getElementById(key)?.value || '').trim();
    });
    const cookie = String(credentials[cookieKey] || '').trim();
    const hasCurrentInput = p.auth_type === 'password'
        ? (Array.isArray(p.config_keys) ? p.config_keys : [cookieKey]).every(key => String(credentials[key] || '').trim())
        : p.auth_type === 'password_cookie'
        ? (!!cookie || (!!String(credentials[p.config_keys?.[1]] || '').trim() && !!String(credentials[p.config_keys?.[2]] || '').trim()))
        : !!cookie;
    const statusEl = document.getElementById('provider-health-' + name);
    if (statusEl) { statusEl.textContent = '检测中...'; statusEl.className = 'text-xs text-slate-500'; }
    if (!hasCurrentInput) {
        let result = null;
        if (typeof window.checkCookieHealthProvider === 'function') {
            result = await window.checkCookieHealthProvider(name);
        }
        if (statusEl) {
            const entry = latestCookieHealthState?.[name] || {};
            const tone = getCookieHealthResultTone(entry);
            const rawMessage = result && typeof result === 'object' && result.message
                ? String(result.message)
                : getCookieHealthResultText(entry, name);
            const labelPrefix = `${getCookieHealthProviderLabel(name)}：`;
            const message = rawMessage.startsWith(labelPrefix) ? rawMessage.slice(labelPrefix.length) : rawMessage;
            statusEl.textContent = message;
            statusEl.className = 'text-xs ' + (
                tone === 'success' ? 'text-emerald-400' :
                tone === 'error' ? 'text-red-400' :
                tone === 'warn' ? 'text-amber-300' : 'text-slate-500'
            );
        }
        return;
    }
    try {
        const resp = await window.MediaHubApi.postJson('/test_provider_cookie', { provider: name, cookie: cookie, credentials });
        if (statusEl) {
            statusEl.textContent = resp && resp.ok ? '✓ ' + ((resp && resp.message) || '当前输入可用，保存后生效') : '✗ ' + ((resp && resp.error) || '连接失败');
            statusEl.className = 'text-xs ' + (resp && resp.ok ? 'text-emerald-400' : 'text-red-400');
        }
    } catch (e) {
        if (statusEl) { statusEl.textContent = '✗ 请求失败'; statusEl.className = 'text-xs text-red-400'; }
    }
}

export function renderMagnetProviderSetting(cfg) {
    const container = document.getElementById('settings-magnet-provider-container');
    if (!container) return;
    const meta = window.providerMeta || [];
    const pan115 = meta.find(p => p.name === '115');
    const label = pan115?.label || '115网盘';
    const stagingRoot = String(cfg?.magnet_staging_root || '').trim() || '云下载/磁力中转';

    container.innerHTML = `
        <div class="provider-auth-block mb-3 bg-slate-800/50 rounded-xl border border-slate-700/50 overflow-hidden">
            <div class="flex items-center justify-between p-3">
                <div class="flex items-center gap-3">
                    <span class="text-sm text-slate-200">离线下载网盘</span>
                    <span class="text-xs text-slate-500">磁力、电驴链接仅支持</span>
                </div>
                <input id="default_magnet_provider" type="hidden" value="115">
                <span class="px-3 py-1.5 rounded-lg bg-slate-700 border border-slate-600 text-sm text-slate-200">${label}</span>
            </div>
            <label class="block p-3 pt-0">
                <span class="text-xs text-slate-500">磁力中转目录（115 离线下载先落到这里，命中文件再移动入库）</span>
                <div class="mt-1 flex flex-col sm:flex-row gap-2">
                    <input id="magnet_staging_root" class="w-full sm:flex-1 bg-slate-900 border-slate-700 rounded-xl p-3 text-sm" value="${escapeHtml(stagingRoot)}" placeholder="云下载/磁力中转">
                    <button type="button" onclick="pickMagnetStagingRoot()" class="px-4 py-3 rounded-xl bg-sky-600 hover:bg-sky-500 text-white text-sm font-bold whitespace-nowrap">选择目录</button>
                </div>
            </label>
        </div>
    `;
}

/* ---------------- 本地暂存目录（跨盘复制） ---------------- */

function formatStorageBytes(bytes) {
    const value = Number(bytes);
    if (!Number.isFinite(value) || value <= 0) return '未知';
    const units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];
    let size = value;
    let index = 0;
    while (size >= 1024 && index < units.length - 1) {
        size /= 1024;
        index += 1;
    }
    if (index <= 1) return `${Math.round(size)} ${units[index]}`;
    return `${size.toFixed(1)} ${units[index]}`;
}

function storageToast(message, tone = 'info', duration = 2800) {
    if (typeof window.showToast === 'function') {
        window.showToast(message, { tone, duration, placement: 'top-center' });
    }
}

function renderStorageFormStatus(message, tone = 'info') {
    const el = document.getElementById('settings-storage-form-status');
    if (!el) return;
    const text = String(message || '').trim();
    if (!text) {
        el.className = 'settings-storage-status';
        el.hidden = true;
        el.textContent = '';
        return;
    }
    el.hidden = false;
    el.className = tone === 'error'
        ? 'settings-storage-status is-bad'
        : (tone === 'success' ? 'settings-storage-status is-ok' : 'settings-storage-status');
    el.textContent = text;
}

function storageProbeMetaText(probe) {
    if (!probe) return '正在读取目录状态…';
    if (!probe.exists) return probe.error || '目录不存在（需先在宿主机挂载进容器）';
    if (!probe.writable) return probe.error || '目录不可写';
    if (!probe.ok) return probe.error || '目录不可用';
    return `可用 · 剩余 ${formatStorageBytes(probe.free_bytes)} / 共 ${formatStorageBytes(probe.total_bytes)}`;
}

// 接口返回统一装配到 latestStorageState；keepPending=true 保留用户尚未保存的选择
function applyStorageStatePayload(data, { keepPending = true } = {}) {
    const previousPending = keepPending ? String(latestStorageState.pendingPath || '').trim() : '';
    latestStorageState = {
        dir: String(data?.dir || '').trim(),
        isDefault: !!data?.is_default,
        defaultDir: String(data?.default_dir || latestStorageState.defaultDir || '').trim(),
        probe: data?.probe || null,
        tier: String(data?.tier || 'unknown'),
        warning: String(data?.warning || ''),
        candidates: Array.isArray(data?.candidates) ? data.candidates : [],
        scanSupported: data?.scan_supported !== false,
        containerLayer: data?.container_layer || null,
        pendingPath: previousPending,
    };
}

// 渲染容器里扫出来的候选目录：点一个选中，保存时提交
function renderStorageCandidates() {
    const box = document.getElementById('settings-storage-candidates');
    if (!box) return;
    const list = Array.isArray(latestStorageState.candidates) ? latestStorageState.candidates : [];
    if (!latestStorageState.scanSupported) {
        box.innerHTML = '<div class="settings-storage-empty">这个环境读不到容器挂载信息，只能用下面的方式手动填路径。</div>';
        return;
    }
    if (!list.length) {
        box.innerHTML = '<div class="settings-storage-empty">没扫到可用目录。刚挂载了新盘的话，重建容器后再点「重新扫描」。</div>';
        return;
    }
    const selected = String(latestStorageState.pendingPath || latestStorageState.dir || '').trim();
    box.innerHTML = list.map((item) => {
        const path = String(item?.path || '');
        const ok = item?.ok !== false;
        const isSelected = path === selected;
        const badges = [];
        if (item?.is_default) badges.push('<span class="settings-storage-badge is-default">默认</span>');
        if (item?.note === '当前正在使用的目录') badges.push('<span class="settings-storage-badge">正在使用</span>');
        if (item?.fs_type) badges.push(`<span class="settings-storage-badge">${escapeHtml(item.fs_type)}</span>`);
        const metaText = ok
            ? `剩余 ${formatStorageBytes(item?.free_bytes)} / 共 ${formatStorageBytes(item?.total_bytes)}`
            : (item?.error || '不可用');
        const noteText = item?.note && item.note !== '当前正在使用的目录' ? item.note : '';
        return `<button type="button" class="settings-storage-candidate${isSelected ? ' is-selected' : ''}${ok ? '' : ' is-bad'}"`
            + ` data-storage-path="${escapeHtml(path)}" onclick="selectStorageCandidate(this.dataset.storagePath)"${ok ? '' : ' disabled'}>`
            + '<div class="settings-storage-candidate-head">'
            + `<span class="settings-storage-candidate-path">${escapeHtml(path)}</span>${badges.join('')}`
            + '</div>'
            + `<div class="settings-storage-candidate-meta">${escapeHtml(metaText)}</div>`
            + (noteText ? `<div class="settings-storage-candidate-note">${escapeHtml(noteText)}</div>` : '')
            + '</button>';
    }).join('');
}

export function selectStorageCandidate(path) {
    const value = String(path || '').trim();
    if (!value) return;
    latestStorageState.pendingPath = value;
    renderStorageCandidates();
    renderStorageFormStatus(`已选中 ${value}，点「保存」生效`, 'info');
}

function renderStorageTempDir() {
    const pathEl = document.querySelector('#settings-storage-current .settings-storage-dir-path');
    const metaEl = document.querySelector('#settings-storage-current .settings-storage-meta');
    const resetBtn = document.getElementById('settings-storage-reset');
    const warningEl = document.getElementById('settings-storage-warning');
    const dir = String(latestStorageState.dir || '').trim();
    if (pathEl) pathEl.textContent = dir || '读取中…';
    if (metaEl) {
        const text = storageProbeMetaText(latestStorageState.probe);
        metaEl.textContent = text;
        metaEl.className = latestStorageState.probe?.ok
            ? 'settings-storage-meta'
            : 'settings-storage-meta is-bad';
    }
    if (warningEl) {
        const warning = String(latestStorageState.warning || '').trim();
        warningEl.hidden = !warning;
        warningEl.textContent = warning;
    }
    if (resetBtn) resetBtn.classList.toggle('hidden', !!latestStorageState.isDefault);
    refreshSettingsSectionSummaries();
}

export async function loadStorageTempDir({ silent = false } = {}) {
    const currentEl = document.getElementById('settings-storage-current');
    if (!currentEl) return false;
    try {
        const data = await window.MediaHubApi.getJson('/storage/temp-dir');
        applyStorageStatePayload(data, { keepPending: true });
        renderStorageTempDir();
        renderStorageCandidates();
        return true;
    } catch (error) {
        latestStorageState = {
            dir: '', isDefault: true, defaultDir: '', probe: null,
            tier: 'unknown', warning: '', candidates: [], scanSupported: true,
            containerLayer: null, pendingPath: '',
        };
        const pathEl = currentEl.querySelector('.settings-storage-dir-path');
        const metaEl = currentEl.querySelector('.settings-storage-meta');
        const warningEl = document.getElementById('settings-storage-warning');
        if (pathEl) pathEl.textContent = '读取失败';
        if (metaEl) {
            metaEl.textContent = String(error?.message || '请稍后重试');
            metaEl.className = 'settings-storage-meta is-bad';
        }
        if (warningEl) {
            warningEl.hidden = true;
            warningEl.textContent = '';
        }
        renderStorageCandidates();
        if (!silent) storageToast('读取暂存目录失败：' + (error?.message || '请稍后重试'), 'error');
        return false;
    }
}

export function toggleStorageTempDirForm() {
    const card = document.getElementById('settings-storage-form-card');
    const input = document.getElementById('settings-storage-dir-input');
    if (!card) return;
    const willShow = card.hidden;
    card.hidden = !willShow;
    if (willShow) {
        // 展开时清掉上次未保存的选择，默认落在当前目录上
        latestStorageState.pendingPath = String(latestStorageState.dir || '').trim();
        renderStorageCandidates();
        if (input && !String(input.value || '').trim()) {
            input.value = String(latestStorageState.dir || '').trim();
        }
        if (!latestStorageState.candidates.length) loadStorageTempDir({ silent: true });
    }
    if (!willShow) renderStorageFormStatus('');
}

// 提交一个具体路径；createMissing=true 允许在已挂载的盘里自动建子目录
async function submitStorageDir(path, { createMissing = true } = {}) {
    const target = String(path || '').trim();
    if (!target) {
        renderStorageFormStatus('请先选一个目录，或者手动填容器内的路径', 'error');
        return false;
    }
    if (!target.startsWith('/')) {
        renderStorageFormStatus('路径要以 / 开头，填容器内的绝对路径（不是宿主机路径）', 'error');
        return false;
    }
    storageActionBusy = true;
    renderStorageFormStatus('正在检查目录是否存在、能不能写、还剩多少空间...', 'info');
    try {
        const data = await window.MediaHubApi.postJson('/storage/temp-dir', { path: target, create: createMissing });
        applyStorageStatePayload(data, { keepPending: false });
        renderStorageTempDir();
        renderStorageCandidates();
        const warning = String(data?.warning || '').trim();
        if (warning) {
            // 存下来了但有风险（落在容器临时层），卡片留着让用户看见提示
            renderStorageFormStatus('已保存。' + warning, 'error');
            return true;
        }
        const card = document.getElementById('settings-storage-form-card');
        if (card) card.hidden = true;
        renderStorageFormStatus('');
        storageToast('暂存目录已保存', 'success');
        return true;
    } catch (error) {
        const message = String(error?.payload?.msg || error?.message || '请稍后重试');
        renderStorageFormStatus('保存失败：' + message, 'error');
        return false;
    } finally {
        storageActionBusy = false;
    }
}

// 保存当前选中的候选目录
export async function saveStorageTempDir() {
    if (storageActionBusy) return;
    const target = String(latestStorageState.pendingPath || latestStorageState.dir || '').trim();
    if (!target) {
        renderStorageFormStatus('请先从上面选一个目录', 'error');
        return;
    }
    await submitStorageDir(target);
}

// 保存手动填写的路径（扫描不到时的兜底）
export async function saveStorageTempDirFromInput() {
    if (storageActionBusy) return;
    const input = document.getElementById('settings-storage-dir-input');
    await submitStorageDir(String(input?.value || '').trim());
}

// 重新扫描挂载点（挂载新盘并重建容器后用）
export async function rescanStorageCandidates() {
    if (storageActionBusy) return;
    renderStorageFormStatus('正在重新扫描容器里的目录…', 'info');
    const ok = await loadStorageTempDir({ silent: true });
    renderStorageFormStatus(
        ok ? '已重新扫描，看到新挂载的盘再点一下选中' : '扫描失败，请稍后重试',
        ok ? 'info' : 'error'
    );
}

export async function resetStorageTempDir() {
    if (storageActionBusy) return;
    let confirmed = false;
    if (typeof window.showAppConfirm === 'function') {
        try {
            confirmed = await window.showAppConfirm(
                '确定恢复默认目录吗？跨盘复制的临时文件会改回 config 卷下的 cross_copy_tmp。',
                { title: '恢复默认目录', confirmText: '恢复默认' }
            );
        } catch (_) {
            confirmed = false;
        }
    }
    if (!confirmed) return;
    storageActionBusy = true;
    try {
        const data = await window.MediaHubApi.postJson('/storage/temp-dir', { path: '' });
        applyStorageStatePayload(data, { keepPending: false });
        renderStorageTempDir();
        renderStorageCandidates();
        const card = document.getElementById('settings-storage-form-card');
        if (card) card.hidden = true;
        renderStorageFormStatus('');
        storageToast('已恢复默认目录', 'success');
    } catch (error) {
        storageToast('恢复默认失败：' + (error?.message || '请稍后重试'), 'error');
    } finally {
        storageActionBusy = false;
    }
}

export async function reloadStorageTempDir() {
    const ok = await loadStorageTempDir({ silent: true });
    storageToast(ok ? '暂存目录状态已刷新' : '刷新失败，请稍后重试', ok ? 'success' : 'error');
}

export async function saveSettings({
    sensitiveSettingFields = [],
    getSensitiveConfigMeta,
    applySensitiveConfigMeta,
    applyCookieHealthState,
    refreshResourceState,
    refreshSign115Status,
    getMonitorTasks,
    showToast,
} = {}) {
    const cfg = collectSettingsPayload({
        sensitiveSettingFields,
        getMonitorTasks,
    });
    let data = null;
    try {
        data = await window.MediaHubApi.postJson('/save_settings', cfg);
    } catch (error) {
        if (typeof showToast === 'function') {
            showToast(`保存失败：${error?.message || '请稍后重试'}`, { tone: 'error', duration: 3200, placement: 'top-center' });
        }
        return false;
    }

    if (data?.ok) {
        if (data?.cookie_health && typeof applyCookieHealthState === 'function') {
            applyCookieHealthState(data.cookie_health);
        }
        const nextSensitiveMeta = {
            ...(typeof getSensitiveConfigMeta === 'function' ? getSensitiveConfigMeta() : {})
        };
        (Array.isArray(sensitiveSettingFields) ? sensitiveSettingFields : []).forEach((key) => {
            const value = String(document.getElementById(key)?.value || '').trim();
            if (value) nextSensitiveMeta[key] = true;
        });
        if (typeof applySensitiveConfigMeta === 'function') {
            applySensitiveConfigMeta(nextSensitiveMeta);
        }
        clearSettingsDirty();
        if (typeof window.clearSettingSecretCache === 'function') window.clearSettingSecretCache();
        if (typeof window.resetAutoFilledSettingSecrets === 'function') window.resetAutoFilledSettingSecrets();
        if (typeof showToast === 'function') {
            showToast('配置已保存', { tone: 'success', duration: 2400, placement: 'top-center' });
        }
        if (typeof refreshResourceState === 'function') void refreshResourceState({ allowSearch: false });
        if (typeof refreshSign115Status === 'function') void refreshSign115Status(false);
        refreshSettingsSectionSummaries();
        // 刷新间隔改完，库存索引状态里的「每 N 小时自动刷新」要跟着变。
        if (typeof window.loadJysInventoryStatus === 'function') void window.loadJysInventoryStatus();
        // 保存后重新拉一次配置，让库卡片的「密码已保存」提示更新（表单密码永远不回填）。
        if (typeof window.reloadMediaLibraries === 'function') void window.reloadMediaLibraries();
        return true;
    }

    if (typeof showToast === 'function') {
        showToast(`保存失败：${data?.msg || '请稍后重试'}`, { tone: 'error', duration: 3200, placement: 'top-center' });
    }
    return false;
}

function getCookieHealthDotColor(state) {
    if (state === 'valid') return '#10b981';
    if (state === 'invalid' || state === 'error') return '#ef4444';
    if (state === 'checking') return '#0ea5e9';
    if (state === 'missing') return '#f59e0b';
    if (state === 'disabled') return '#64748b';
    return '#64748b';
}

function getEnabledCookieHealthProviders(providers = null) {
    const meta = window.providerMeta || [];
    const enabledProviders = meta.filter(p => p.enabled !== false);
    const explicitProviders = Array.isArray(providers) && providers.length;
    const source = explicitProviders
        ? providers
        : enabledProviders.map(p => p.name);
    const names = [];
    source.forEach((item) => {
        const name = String(item || '').trim();
        if (!name || names.includes(name)) return;
        const provider = meta.find(p => p.name === name);
        if (provider && provider.enabled === false) return;
        names.push(name);
    });
    if (names.length) return names;
    return explicitProviders ? [] : ['115', 'quark'];
}

function getCookieHealthProviderLabel(name) {
    const provider = (window.providerMeta || []).find(p => p.name === name);
    return String(provider?.label || name || '').trim();
}

function getCookieHealthResultTone(entry) {
    const state = String(entry?.state || '').trim().toLowerCase();
    if (state === 'valid') return 'success';
    if (state === 'invalid' || state === 'error') return 'error';
    if (state === 'missing' || state === 'unknown') return 'warn';
    return 'info';
}

function getCookieHealthResultText(entry, providerName) {
    const label = getCookieHealthProviderLabel(providerName);
    const source = entry && typeof entry === 'object' ? entry : {};
    const message = String(source.message || '').trim();
    if (message) return message;
    const state = String(source.state || '').trim().toLowerCase();
    if (state === 'valid') return `${label} 认证信息可用`;
    if (state === 'invalid') return `${label} 认证信息可能已失效`;
    if (state === 'error') return `${label} 认证检测异常`;
    if (state === 'missing') return `未配置 ${label} 认证信息`;
    if (state === 'checking') return `正在检测 ${label} 认证信息...`;
    return `${label} 认证状态未知`;
}

function summarizeCookieHealthResults(cookieHealthState, providerNames) {
    const state = cookieHealthState && typeof cookieHealthState === 'object' ? cookieHealthState : {};
    const names = Array.isArray(providerNames) ? providerNames : [];
    const results = names.map((name) => {
        const entry = state[name] && typeof state[name] === 'object' ? state[name] : {};
        return {
            provider: name,
            label: getCookieHealthProviderLabel(name),
            state: String(entry.state || '').trim().toLowerCase(),
            tone: getCookieHealthResultTone(entry),
            message: getCookieHealthResultText(entry, name),
        };
    });
    const failing = results.filter(item => item.tone === 'error');
    const pending = results.filter(item => item.tone === 'warn');
    const valid = results.filter(item => item.tone === 'success');
    let tone = 'success';
    if (failing.length) tone = 'error';
    else if (pending.length) tone = 'warning';
    const detailItems = failing.length ? failing : (pending.length ? pending : results);
    const detail = detailItems
        .slice(0, 3)
        .map(item => item.message)
        .filter(Boolean)
        .join('；');
    const prefix = names.length === 1
        ? `${results[0]?.label || getCookieHealthProviderLabel(names[0])}：`
        : `健康检查：${valid.length} 个可用，${pending.length} 个待处理，${failing.length} 个异常。`;
    return {
        ok: failing.length === 0,
        tone,
        results,
        message: `${prefix}${detail}`,
    };
}

function getCookieHealthChipTone(state, provider) {
    if (provider?.enabled === false) return 'disabled';
    if (state === 'valid') return 'valid';
    if (state === 'invalid' || state === 'error') return 'error';
    if (state === 'checking') return 'checking';
    if (state === 'missing' || state === 'unknown') return 'pending';
    return 'idle';
}

function buildCookieHealthCheckingState(sourceState, providers) {
    const state = sourceState && typeof sourceState === 'object' ? sourceState : {};
    const nextState = { ...state };
    providers.forEach((name) => {
        const entry = state[name] && typeof state[name] === 'object' ? state[name] : {};
        const label = getCookieHealthProviderLabel(name);
        nextState[name] = {
            configured: !!entry.configured,
            state: 'checking',
            message: `正在检测 ${label} 认证信息...`,
            last_checked_at: String(entry.last_checked_at || ''),
            last_success_at: String(entry.last_success_at || ''),
            trigger: 'manual_check',
            fail_count: Math.max(0, Number(entry.fail_count || 0) || 0),
        };
    });
    return nextState;
}

export async function checkCookieHealthProviders({
    providers = null,
    force = true,
    isBusy = false,
    setBusy,
    renderCookieHealthCards,
    getCookieHealthState,
    applyCookieHealthState,
    showToast,
} = {}) {
    if (isBusy || cookieHealthBusyProviders.size > 0) return false;
    const providerNames = getEnabledCookieHealthProviders(providers);
    if (!providerNames.length) return false;
    providerNames.forEach(name => cookieHealthBusyProviders.add(name));
    const previousState = typeof getCookieHealthState === 'function'
        ? getCookieHealthState()
        : latestCookieHealthState;
    const checkingState = buildCookieHealthCheckingState(previousState, providerNames);
    if (typeof setBusy === 'function') setBusy(true);
    if (typeof applyCookieHealthState === 'function') applyCookieHealthState(checkingState);
    else updateCookieHealthBar(checkingState);
    if (typeof renderCookieHealthCards === 'function') renderCookieHealthCards();

    try {
        const data = await window.MediaHubApi.postJson('/settings/cookies/check', {
            providers: providerNames,
            force: !!force
        });
        const nextState = data?.cookie_health && typeof data.cookie_health === 'object'
            ? data.cookie_health
            : previousState;
        if (data?.cookie_health && typeof applyCookieHealthState === 'function') {
            applyCookieHealthState(data.cookie_health);
        } else if (data?.cookie_health) {
            updateCookieHealthBar(data.cookie_health);
        }
        const summary = summarizeCookieHealthResults(nextState, providerNames);
        if (typeof showToast === 'function') {
            showToast(summary.message, { tone: summary.tone, duration: summary.ok ? 2600 : 4200, placement: 'top-center' });
        }
        return { ...summary, cookie_health: nextState };
    } catch (err) {
        if (typeof applyCookieHealthState === 'function') applyCookieHealthState(previousState);
        else updateCookieHealthBar(previousState);
        if (typeof showToast === 'function') {
            showToast(`健康检查失败：${err?.message || '请稍后重试'}`, { tone: 'error', duration: 3000, placement: 'top-center' });
        }
        return {
            ok: false,
            tone: 'error',
            results: [],
            message: err?.message || '健康检查失败',
            cookie_health: previousState,
        };
    } finally {
        providerNames.forEach(name => cookieHealthBusyProviders.delete(name));
        if (typeof setBusy === 'function') setBusy(false);
        if (typeof renderCookieHealthCards === 'function') renderCookieHealthCards();
        updateCookieHealthBar(latestCookieHealthState);
    }
}

export function renderCookieHealthBar(cookieHealthState) {
    const container = document.getElementById('settings-provider-auth-container');
    if (!container) return;
    const meta = window.providerMeta || [];
    if (!meta.length) return;
    let bar = document.getElementById('cookie-health-bar');
    if (!bar) {
        bar = document.createElement('div');
        bar.id = 'cookie-health-bar';
        bar.className = 'cookie-health-bar';
        bar.innerHTML = '<div id="cookie-health-dots" class="cookie-health-chips"></div>' +
            '<button id="cookie-health-check-all-btn" type="button" class="cookie-health-check-all-btn">健康检查</button>';
        container.insertBefore(bar, container.firstChild);
        const chipsContainer = bar.querySelector('#cookie-health-dots');
        if (chipsContainer) {
            chipsContainer.addEventListener('click', (event) => {
                const chip = event.target.closest('[data-cookie-health-provider]');
                if (!chip || chip.disabled) return;
                const provider = chip.getAttribute('data-cookie-health-provider');
                if (typeof window.checkCookieHealthProvider === 'function') {
                    window.checkCookieHealthProvider(provider);
                }
            });
        }
        const checkBtn = bar.querySelector('#cookie-health-check-all-btn');
        if (checkBtn) {
            checkBtn.addEventListener('click', () => {
                if (typeof window.checkAllCookiesHealth === 'function') {
                    window.checkAllCookiesHealth();
                }
            });
        }
    }
    updateCookieHealthBar(cookieHealthState);
}

export function updateCookieHealthBar(cookieHealthState) {
    const dotsContainer = document.getElementById('cookie-health-dots');
    const checkBtn = document.getElementById('cookie-health-check-all-btn');
    if (!dotsContainer) return;
    const state = cookieHealthState && typeof cookieHealthState === 'object' ? cookieHealthState : {};
    latestCookieHealthState = state;
    refreshSettingsSectionSummaries();
    const meta = window.providerMeta || [];
    let busy = false;
    dotsContainer.innerHTML = meta.map(p => {
        const entry = state[p.name] || {};
        const dotState = cookieHealthBusyProviders.has(p.name)
            ? 'checking'
            : (entry.state || (entry.configured ? 'unknown' : 'missing'));
        const color = getCookieHealthDotColor(dotState);
        const tone = getCookieHealthChipTone(dotState, p);
        if (dotState === 'checking') busy = true;
        const label = escapeHtml(p.label || p.name);
        const title = escapeHtml(entry.message || (p.enabled === false ? `${p.label || p.name} 未启用` : '点击检查'));
        const disabled = p.enabled === false || cookieHealthBusyProviders.size > 0;
        return '<button type="button" class="cookie-health-chip cookie-health-chip--' + tone + '" ' +
            'data-cookie-health-provider="' + escapeHtml(p.name) + '" ' +
            'title="' + title + '" ' +
            'aria-label="检查 ' + label + ' 健康状态" ' +
            (disabled ? 'disabled' : '') + '>' +
            '<span class="cookie-health-chip-dot" style="background:' + color + ';' + (dotState === 'checking' ? 'animation:cookie-dot-pulse 1s ease-in-out infinite' : '') + '"></span>' +
            '<span class="cookie-health-chip-label">' + label + '</span>' +
            '</button>';
    }).join('');
    if (checkBtn) {
        checkBtn.disabled = busy;
        checkBtn.classList.toggle('is-busy', busy);
        checkBtn.innerText = busy ? '检查中…' : '健康检查';
    }
}

// Register functions to global scope for boot.js
if (typeof window !== 'undefined') {
    window.renderProviderAuthBlocks = renderProviderAuthBlocks;
    window.renderMagnetProviderSetting = renderMagnetProviderSetting;
    window.renderResourceFavoriteDirSettings = renderResourceFavoriteDirSettings;
    window.pickServarrSavepath = pickServarrSavepath;
    window.pickMagnetStagingRoot = pickMagnetStagingRoot;
    window.appendFavoriteDirFromPicker = appendFavoriteDirFromPicker;
    window.toggleProviderBlock = toggleProviderBlock;
    window.toggleProviderEnabled = toggleProviderEnabled;
    window.testProviderCookie = testProviderCookie;
    window.start115QrLogin = start115QrLogin;
    window.startAliyunQrLogin = startAliyunQrLogin;
    window.copyProviderCredential = copyProviderCredential;
    window.renderCookieHealthBar = renderCookieHealthBar;
    window.loadStorageTempDir = loadStorageTempDir;
    window.reloadStorageTempDir = reloadStorageTempDir;
    window.toggleStorageTempDirForm = toggleStorageTempDirForm;
    window.saveStorageTempDir = saveStorageTempDir;
    window.saveStorageTempDirFromInput = saveStorageTempDirFromInput;
    window.selectStorageCandidate = selectStorageCandidate;
    window.rescanStorageCandidates = rescanStorageCandidates;
    window.resetStorageTempDir = resetStorageTempDir;
    window.updateCookieHealthBar = updateCookieHealthBar;
    window.checkCookieHealthProviders = checkCookieHealthProviders;
    window.checkAllCookiesHealth = async function() {
        if (typeof window.checkCookiesNow === 'function') return window.checkCookiesNow(true);
        return checkCookieHealthProviders();
    };
    window.checkCookieHealthProvider = async function(provider) {
        if (typeof window.checkCookiesNow === 'function') return window.checkCookiesNow(true, [provider]);
        return checkCookieHealthProviders({ providers: [provider] });
    };
}
