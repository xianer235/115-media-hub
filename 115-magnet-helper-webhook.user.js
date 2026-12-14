// ==UserScript==
// @name         115-media-hub助手
// @namespace    http://tampermonkey.net/
// @version      2.8.0
// @description  检测网页 magnet / torrent / 115 / 夸克分享链接并生成快捷按钮（点 115 后的弹窗内可一键复制磁力）
// @author       仙儿
// @license      MIT
// @match        *://*/*
// @connect      *
// @grant        GM_xmlhttpRequest
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_registerMenuCommand
// @run-at       document-end
// ==/UserScript==

(function () {
    'use strict';

    const APP_NAME = '115-media-hub助手';
    const MAGNET_REGEX = /magnet:\?xt=urn:btih:[A-Za-z0-9]{32,40}[^\s<>'"]*/gi;
    const DETECTABLE_LINK_REGEX = /(magnet:\?xt=urn:btih:[A-Za-z0-9]{32,40}[^\s<>'"]*|https?:\/\/[^\s<>'"]+?\.torrent(?:\?[^\s<>'"]*)?|https?:\/\/(?:115cdn|115|anxia)\.com\/s\/[A-Za-z0-9]+[^\s<>'"]*|https?:\/\/(?:pan|www)\.quark\.cn\/s\/[A-Za-z0-9]+[^\s<>'"]*)/gi;
    const STORE_TASKS_KEY = 'magnet_push_tasks_v2';
    const STORE_SECRET_KEY = 'magnet_push_secret_v2';
    const STORE_EXCLUDE_HOSTS_KEY = 'magnet_push_exclude_hosts_v1';

    const BTN_CLASS = 'mh-push-btn';
    const COPY_BTN_CLASS = 'mh-copy-btn';
    const WRAP_CLASS = 'mh-magnet-wrap';
    const NODE_MARK = '__mh_magnet_scanned__';

    const BTN_STYLE = [
        'display:inline-flex',
        'align-items:center',
        'justify-content:center',
        'flex:0 0 auto',
        'min-width:32px',
        'width:auto',
        'height:26px',
        'padding:0 6px',
        'margin-left:6px',
        'border:none',
        'border-radius:999px',
        'background:#2777F8',
        'color:#fff',
        'font-size:11px',
        'line-height:1',
        'font-family:Arial,sans-serif',
        'font-weight:700',
        'white-space:nowrap',
        'word-break:normal',
        'overflow-wrap:normal',
        'writing-mode:horizontal-tb',
        'text-orientation:mixed',
        'cursor:pointer',
        'box-shadow:0 2px 5px rgba(0,0,0,0.22)',
        'transition:all .18s ease',
        'user-select:none'
    ].join(';');

    let tasks = [];
    let secret = '';
    let excludeHosts = [];
    let toastTimer = null;
    let managerEditorState = { mode: 'none', taskId: '' };

    const NO_GM_VALUE = {};

    function gmGetValue(key, fallback) {
        try {
            if (typeof GM_getValue === 'function') return GM_getValue(key, fallback);
            if (typeof GM !== 'undefined' && GM && typeof GM.getValue === 'function') {
                return GM.getValue(key, fallback);
            }
        } catch (err) {
            console.warn(`[${APP_NAME}] GM_getValue 读取失败`, err);
        }
        return NO_GM_VALUE;
    }

    // iOS 的 Userscripts 等管理器把 GM_getValue/GM_setValue 实现为异步 Promise，
    // Tampermonkey 桌面端是同步的；这里统一 await 兼容两种行为。
    async function readStore(key, fallback) {
        const gmVal = gmGetValue(key, fallback);
        if (gmVal !== NO_GM_VALUE) {
            try {
                const val = await Promise.resolve(gmVal);
                return typeof val === 'undefined' ? fallback : val;
            } catch (err) {
                console.warn(`[${APP_NAME}] GM_getValue 读取失败`, err);
            }
        }
        try {
            const raw = window.localStorage.getItem(key);
            return raw ? JSON.parse(raw) : fallback;
        } catch (err) {
            console.warn(`[${APP_NAME}] localStorage 读取失败`, err);
            return fallback;
        }
    }

    async function writeStore(key, value) {
        const writeWith = async (fn) => {
            const result = fn(key, value);
            if (result && typeof result.then === 'function') await result;
        };
        try {
            if (typeof GM_setValue === 'function') {
                await writeWith(GM_setValue);
                return;
            }
            if (typeof GM !== 'undefined' && GM && typeof GM.setValue === 'function') {
                await writeWith(GM.setValue);
                return;
            }
        } catch (err) {
            console.warn(`[${APP_NAME}] GM_setValue 写入失败`, err);
        }
        try {
            window.localStorage.setItem(key, JSON.stringify(value));
        } catch (err) {
            console.warn(`[${APP_NAME}] localStorage 写入失败`, err);
        }
    }

    async function loadPersistedState() {
        const [storedTasks, storedSecret, storedExcludeHosts] = await Promise.all([
            readStore(STORE_TASKS_KEY, []),
            readStore(STORE_SECRET_KEY, ''),
            readStore(STORE_EXCLUDE_HOSTS_KEY, [])
        ]);
        tasks = normalizeTaskList(storedTasks);
        secret = String(storedSecret || '').trim();
        excludeHosts = normalizeExcludeHostList(storedExcludeHosts);
    }

    function normalizeSavePath(path) {
        return String(path || '')
            .replace(/\\/g, '/')
            .split('/')
            .filter(Boolean)
            .join('/');
    }

    function isHttpUrl(url) {
        return /^https?:\/\//i.test(String(url || '').trim());
    }

    function normalizeWebhookUrl(url) {
        const text = String(url || '').trim();
        if (!text) return '';
        try {
            const parsed = new URL(text);
            if (!/^https?:$/i.test(parsed.protocol)) return text;
            // 返回原始输入以便在配置框中显示中文原文，避免用户看到 % 编码
            return text;
        } catch (err) {
            return text;
        }
    }

    // 「仅保存」任务统一走后台 /webhook/save：不绑定监控任务、不生成 STRM。
    // 用户仍只填一个像 http://host:端口/webhook/任意任务名 的地址，这里把 /webhook/ 之后替换成 save。
    function resolvePushUrl(task) {
        const raw = String(task && task.webhookUrl || '').trim();
        if (!raw) return '';
        if (!task.saveOnly) return raw;
        if (/\/webhook\/[^/?#]*\/?$/i.test(raw)) {
            return raw.replace(/\/webhook\/[^/?#]*\/?$/i, '/webhook/save');
        }
        return `${raw.replace(/\/+$/, '')}/webhook/save`;
    }

    function encodeUrlForRequest(url) {
        const text = String(url || '').trim();
        if (!text) return text;
        try {
            return new URL(text).href;
        } catch (_err) {
            return text.replace(/[^\x00-\x7F]/g, (ch) => encodeURIComponent(ch));
        }
    }

    function normalizeSourceLink(link) {
        let out = String(link || '').trim();
        while (out && /[)\],.;!?，。；！？）】》]$/.test(out)) {
            out = out.slice(0, -1).trim();
        }
        return out;
    }

    function isLikelyTorrentUrl(url) {
        const text = String(url || '').trim();
        if (!isHttpUrl(text)) return false;
        return /\.torrent(?:$|[?#])/i.test(text) || /[?&](?:info_hash|xt|btih)=/i.test(text);
    }

    function isLikely115ShareUrl(url) {
        const text = String(url || '').trim();
        if (!isHttpUrl(text)) return false;
        return /^https?:\/\/(?:115cdn|115|anxia)\.com\/s\/[A-Za-z0-9]+/i.test(text);
    }

    function isLikelyQuarkShareUrl(url) {
        const text = String(url || '').trim();
        if (!isHttpUrl(text)) return false;
        return /^https?:\/\/(?:pan|www)\.quark\.cn\/s\/[A-Za-z0-9]+/i.test(text);
    }

    function getShareLinkMeta(url) {
        if (isLikely115ShareUrl(url)) {
            return {
                provider: '115',
                copyTitle: '复制 115 分享链接',
                copiedMessage: '115 链接已复制',
                baseColor: '#16a34a'
            };
        }
        if (isLikelyQuarkShareUrl(url)) {
            return {
                provider: 'quark',
                copyTitle: '复制夸克分享链接',
                copiedMessage: '夸克链接已复制',
                baseColor: '#0891b2'
            };
        }
        return null;
    }

    function isLikelyShareUrl(url) {
        return !!getShareLinkMeta(url);
    }

    function hasDetectableSourceText(text) {
        const raw = String(text || '');
        return raw.includes('magnet:?')
            || /\.torrent/i.test(raw)
            || /(?:115cdn|115|anxia)\.com\/s\/[A-Za-z0-9]+/i.test(raw)
            || /(?:pan|www)\.quark\.cn\/s\/[A-Za-z0-9]+/i.test(raw);
    }

    async function copyTextToClipboard(text) {
        const value = String(text || '');
        if (!value) throw new Error('复制内容为空');
        if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
            await navigator.clipboard.writeText(value);
            return;
        }
        const area = document.createElement('textarea');
        area.value = value;
        area.setAttribute('readonly', 'readonly');
        area.style.cssText = 'position:fixed;left:-9999px;top:-9999px;opacity:0;';
        document.body.appendChild(area);
        area.focus();
        area.select();
        const copied = document.execCommand && document.execCommand('copy');
        if (area.parentNode) area.parentNode.removeChild(area);
        if (!copied) throw new Error('当前页面不支持自动复制');
    }

    function decodeBase32ToHex(base32Text) {
        const source = String(base32Text || '').trim().toUpperCase().replace(/=+$/g, '');
        if (!source || /[^A-Z2-7]/.test(source)) return '';
        const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
        let bits = 0;
        let value = 0;
        const bytes = [];
        for (const ch of source) {
            const idx = alphabet.indexOf(ch);
            if (idx < 0) return '';
            value = (value << 5) | idx;
            bits += 5;
            if (bits >= 8) {
                bits -= 8;
                bytes.push((value >> bits) & 0xff);
            }
        }
        return bytes.map((b) => b.toString(16).padStart(2, '0')).join('').toUpperCase();
    }

    function normalizeBtihHash(rawHash) {
        const cleaned = String(rawHash || '')
            .trim()
            .replace(/^urn:btih:/i, '')
            .replace(/[^A-Za-z0-9]/g, '');
        if (!cleaned) return '';
        if (/^[A-Fa-f0-9]{40}$/.test(cleaned)) return cleaned.toUpperCase();
        if (/^[A-Za-z2-7]{32}$/i.test(cleaned)) {
            const hex = decodeBase32ToHex(cleaned);
            return hex.length === 40 ? hex : '';
        }
        return '';
    }

    function tryExtractBtihFromUrl(url) {
        const text = String(url || '').trim();
        if (!text) return '';

        const direct = text.match(/btih:([A-Za-z0-9]{32,40})/i);
        if (direct && direct[1]) {
            const normalizedDirect = normalizeBtihHash(direct[1]);
            if (normalizedDirect) return normalizedDirect;
        }

        try {
            const parsed = new URL(text);
            const candidates = [
                parsed.searchParams.get('xt'),
                parsed.searchParams.get('btih'),
                parsed.searchParams.get('info_hash'),
                parsed.searchParams.get('hash')
            ].filter(Boolean);
            for (const item of candidates) {
                const normalized = normalizeBtihHash(item);
                if (normalized) return normalized;
                const embedded = String(item || '').match(/btih:([A-Za-z0-9]{32,40})/i);
                if (embedded && embedded[1]) {
                    const normalizedEmbedded = normalizeBtihHash(embedded[1]);
                    if (normalizedEmbedded) return normalizedEmbedded;
                }
            }

            const rawQuery = String(parsed.search || '').replace(/^\?/, '');
            for (const pair of rawQuery.split('&')) {
                if (!pair) continue;
                const eqIndex = pair.indexOf('=');
                const rawKey = eqIndex >= 0 ? pair.slice(0, eqIndex) : pair;
                let decodedKey = '';
                try {
                    decodedKey = decodeURIComponent(rawKey.replace(/\+/g, '%20')).toLowerCase();
                } catch (err) {
                    decodedKey = rawKey.toLowerCase();
                }
                if (decodedKey !== 'info_hash') continue;
                const rawVal = eqIndex >= 0 ? pair.slice(eqIndex + 1) : '';
                const normalizedRaw = normalizeBtihHash(rawVal);
                if (normalizedRaw) return normalizedRaw;
                try {
                    const decodedVal = decodeURIComponent(rawVal.replace(/\+/g, '%20'));
                    const normalizedDecoded = normalizeBtihHash(decodedVal);
                    if (normalizedDecoded) return normalizedDecoded;
                    const bytes = Array.from(decodedVal, (ch) => ch.charCodeAt(0) & 0xff);
                    if (bytes.length === 20) {
                        return bytes.map((b) => b.toString(16).padStart(2, '0')).join('').toUpperCase();
                    }
                } catch (err) {
                    // ignore decoding errors, continue probing
                }
            }
        } catch (err) {
            return '';
        }
        return '';
    }

    function makeTaskId() {
        return `task_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
    }

    function normalizeTask(raw) {
        const payload = raw && typeof raw === 'object' ? raw : {};
        return {
            id: String(payload.id || '').trim() || makeTaskId(),
            name: String(payload.name || '').trim(),
            webhookUrl: normalizeWebhookUrl(payload.webhookUrl || ''),
            savepath: normalizeSavePath(payload.savepath || ''),
            delaySeconds: Math.max(0, parseInt(payload.delaySeconds, 10) || 0),
            saveOnly: payload.saveOnly === true || payload.saveOnly === 1 || payload.saveOnly === '1' || payload.saveOnly === 'true',
            enabled: typeof payload.enabled === 'boolean' ? payload.enabled : true
        };
    }

    function normalizeTaskList(rawList) {
        const out = [];
        const seen = new Set();
        (Array.isArray(rawList) ? rawList : [])
            .map(normalizeTask)
            .forEach((task) => {
                if (!task.id || seen.has(task.id)) return;
                seen.add(task.id);
                out.push(task);
            });
        return out;
    }

    function saveTasks(nextTasks) {
        tasks = normalizeTaskList(nextTasks);
        writeStore(STORE_TASKS_KEY, tasks);
    }

    function getSecret() {
        return secret;
    }

    function setSecret(nextSecret) {
        secret = String(nextSecret || '').trim();
        writeStore(STORE_SECRET_KEY, secret);
    }

    // 排除域名：用户在“任务管理器”里维护，匹配到的域名下脚本不注入任何按钮。
    // 支持裸域名 / IP，以及带协议、端口、路径、通配符前缀的写法，统一归一化成 hostname。
    function normalizeExcludeHost(entry) {
        let text = String(entry || '').trim().toLowerCase();
        if (!text) return '';
        text = text.replace(/^[a-z][a-z0-9+.-]*:\/\//i, '');
        text = text.split(/[/?#]/, 1)[0];
        text = text.replace(/:\d+$/, '');
        text = text.replace(/^\*\./, '').replace(/^\./, '').trim();
        return text;
    }

    function normalizeExcludeHostList(list) {
        const lines = Array.isArray(list)
            ? list
            : String(list || '').split(/\r?\n/);
        const seen = new Set();
        const out = [];
        lines.forEach((line) => String(line || '').split(/\r?\n/).forEach((token) => {
            const normalized = normalizeExcludeHost(token);
            if (!normalized || seen.has(normalized)) return;
            seen.add(normalized);
            out.push(normalized);
        }));
        return out;
    }

    // 裸域名同时匹配其子域名（example.com 会匹配 a.example.com）；带 http/https 或通配符也能识别。
    function isHostExcluded(hostname, entries) {
        const host = String(hostname || '').trim().toLowerCase();
        if (!host) return false;
        return normalizeExcludeHostList(entries).some((entry) => {
            if (!entry) return false;
            return host === entry || host.endsWith('.' + entry);
        });
    }

    function currentHostname() {
        try {
            return (window.location && window.location.hostname) || '';
        } catch (err) {
            return '';
        }
    }

    function getExcludeHosts() {
        return excludeHosts.slice();
    }

    function saveExcludeHosts(next) {
        excludeHosts = normalizeExcludeHostList(next);
        writeStore(STORE_EXCLUDE_HOSTS_KEY, excludeHosts);
    }

    function showToast(message, tone = 'success') {
        const id = 'mh-core-toast';
        let el = document.getElementById(id);
        if (!el) {
            el = document.createElement('div');
            el.id = id;
            el.style.cssText = [
                'position:fixed',
                'top:18px',
                'right:18px',
                'z-index:10005',
                'padding:11px 13px',
                'border-radius:10px',
                'font:13px/1.4 Arial,sans-serif',
                'max-width:min(420px, calc(100vw - 24px))',
                'white-space:pre-wrap',
                'box-shadow:0 12px 28px rgba(0,0,0,.28)'
            ].join(';');
            document.body.appendChild(el);
        }
        const colors = tone === 'error'
            ? { bg: 'rgba(153,27,27,.96)', border: 'rgba(254,202,202,.3)', fg: '#fee2e2' }
            : (tone === 'warn'
                ? { bg: 'rgba(120,53,15,.96)', border: 'rgba(253,230,138,.3)', fg: '#fef3c7' }
                : { bg: 'rgba(6,95,70,.96)', border: 'rgba(167,243,208,.3)', fg: '#ecfdf5' });
        el.style.background = colors.bg;
        el.style.border = `1px solid ${colors.border}`;
        el.style.color = colors.fg;
        el.textContent = message;
        if (toastTimer) window.clearTimeout(toastTimer);
        toastTimer = window.setTimeout(() => {
            if (el && el.parentNode) el.parentNode.removeChild(el);
            toastTimer = null;
        }, tone === 'error' ? 3400 : 2300);
    }

    function showPageDialog({
        title = '提示',
        message = '',
        tone = 'info',
        confirmText = '确定',
        cancelText = '取消',
        showCancel = false
    } = {}) {
        return new Promise((resolve) => {
            const existed = document.getElementById('mh-core-dialog-overlay');
            if (existed && existed.parentNode) existed.parentNode.removeChild(existed);

            const overlay = document.createElement('div');
            overlay.id = 'mh-core-dialog-overlay';
            overlay.style.cssText = [
                'position:fixed',
                'inset:0',
                'z-index:2147483647',
                'background:rgba(2,6,23,.72)',
                'backdrop-filter:blur(2px)',
                'display:flex',
                'align-items:center',
                'justify-content:center',
                'padding:14px'
            ].join(';');
            const accent = tone === 'warn' ? '#f59e0b' : (tone === 'error' ? '#ef4444' : '#2777F8');
            overlay.innerHTML = `
                <div style="width:min(420px, calc(100vw - 24px));background:#020617;border:1px solid #334155;border-radius:14px;box-shadow:0 26px 60px rgba(0,0,0,.45);color:#e2e8f0;font:13px/1.55 Arial,sans-serif;overflow:hidden;">
                    <div style="padding:13px 14px;border-bottom:1px solid #334155;">
                        <div style="font-size:11px;font-weight:800;color:${accent};text-transform:uppercase;">Message</div>
                        <div style="margin-top:2px;font-size:16px;font-weight:800;color:#f8fafc;">${escapeHtml(title)}</div>
                    </div>
                    <div style="padding:14px;color:#cbd5e1;white-space:pre-wrap;word-break:break-word;">${escapeHtml(message)}</div>
                    <div style="padding:12px 14px;border-top:1px solid #334155;display:flex;justify-content:flex-end;gap:8px;background:#0b1220;">
                        ${showCancel ? `<button type="button" data-mh-dialog-action="cancel" style="padding:7px 12px;border-radius:9px;border:1px solid #475569;background:#1e293b;color:#e2e8f0;cursor:pointer;">${escapeHtml(cancelText)}</button>` : ''}
                        <button type="button" data-mh-dialog-action="confirm" style="padding:7px 12px;border-radius:9px;border:1px solid ${accent};background:${accent};color:#fff;cursor:pointer;font-weight:700;">${escapeHtml(confirmText)}</button>
                    </div>
                </div>
            `;

            const done = (value) => {
                document.removeEventListener('keydown', onKeydown, true);
                if (overlay.parentNode) overlay.parentNode.removeChild(overlay);
                resolve(value);
            };
            const onKeydown = (event) => {
                if (event.key === 'Escape') {
                    event.preventDefault();
                    done(false);
                }
                if (event.key === 'Enter' && !event.shiftKey) {
                    event.preventDefault();
                    done(true);
                }
            };

            document.addEventListener('keydown', onKeydown, true);
            overlay.addEventListener('click', (event) => {
                if (event.target === overlay) {
                    done(false);
                    return;
                }
                const btn = event.target.closest('[data-mh-dialog-action]');
                if (!btn) return;
                done(String(btn.dataset.mhDialogAction || '') === 'confirm');
            });
            document.body.appendChild(overlay);
            window.setTimeout(() => overlay.querySelector('[data-mh-dialog-action="confirm"]')?.focus(), 30);
        });
    }

    function showPageAlert(message, options = {}) {
        return showPageDialog({
            title: options.title || '提示',
            message,
            tone: options.tone || 'info',
            confirmText: options.confirmText || '知道了'
        });
    }

    function showPageConfirm(message, options = {}) {
        return showPageDialog({
            title: options.title || '确认操作',
            message,
            tone: options.tone || 'warn',
            showCancel: true,
            confirmText: options.confirmText || '确认',
            cancelText: options.cancelText || '取消'
        });
    }

    function escapeHtml(value) {
        return String(value || '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function parseMagnetTitle(magnet) {
        try {
            const idx = magnet.indexOf('?');
            if (idx < 0) return '';
            const params = new URLSearchParams(magnet.slice(idx + 1));
            const dn = params.get('dn');
            if (!dn) return '';
            return decodeURIComponent(dn.replace(/\+/g, ' '))
                .replace(/[\\/:*?"<>|]/g, '_')
                .replace(/[\x00-\x1F\x7F]/g, '')
                .trim()
                .slice(0, 200);
        } catch (err) {
            return '';
        }
    }

    function parseTorrentNameFromUrl(url) {
        try {
            const parsed = new URL(String(url || '').trim());
            const base = parsed.pathname.split('/').pop() || '';
            const decoded = decodeURIComponent(base.replace(/\+/g, ' '));
            const name = decoded
                .replace(/\.torrent$/i, '')
                .replace(/[\\/:*?"<>|]/g, '_')
                .replace(/[\x00-\x1F\x7F]/g, '')
                .trim();
            return name.slice(0, 200);
        } catch (err) {
            return '';
        }
    }

    function extractMagnetHash(magnet) {
        const match = String(magnet || '').match(/btih:([A-Za-z0-9]{32,40})/i);
        if (!match || !match[1]) return '';
        const normalized = normalizeBtihHash(match[1]);
        return normalized || String(match[1]).toUpperCase();
    }

    function parseBencodeStringMeta(bytes, index) {
        let cursor = index;
        let length = 0;
        if (cursor >= bytes.length || bytes[cursor] < 48 || bytes[cursor] > 57) {
            throw new Error('bencode 字符串长度无效');
        }
        while (cursor < bytes.length && bytes[cursor] >= 48 && bytes[cursor] <= 57) {
            length = (length * 10) + (bytes[cursor] - 48);
            cursor += 1;
        }
        if (cursor >= bytes.length || bytes[cursor] !== 58) {
            throw new Error('bencode 字符串缺少分隔符');
        }
        cursor += 1;
        const dataStart = cursor;
        const dataEnd = dataStart + length;
        if (dataEnd > bytes.length) {
            throw new Error('bencode 字符串越界');
        }
        return { dataStart, dataEnd, next: dataEnd };
    }

    function skipBencodeValue(bytes, index) {
        if (index >= bytes.length) throw new Error('bencode 值越界');
        const marker = bytes[index];
        if (marker === 105) { // i
            let cursor = index + 1;
            if (cursor >= bytes.length) throw new Error('bencode 整数无效');
            if (bytes[cursor] === 45) cursor += 1; // -
            if (cursor >= bytes.length || bytes[cursor] < 48 || bytes[cursor] > 57) {
                throw new Error('bencode 整数字面量无效');
            }
            while (cursor < bytes.length && bytes[cursor] !== 101) { // e
                if (bytes[cursor] < 48 || bytes[cursor] > 57) throw new Error('bencode 整数字面量无效');
                cursor += 1;
            }
            if (cursor >= bytes.length) throw new Error('bencode 整数缺少结束符');
            return cursor + 1;
        }
        if (marker === 108) { // l
            let cursor = index + 1;
            while (cursor < bytes.length && bytes[cursor] !== 101) {
                cursor = skipBencodeValue(bytes, cursor);
            }
            if (cursor >= bytes.length) throw new Error('bencode 列表缺少结束符');
            return cursor + 1;
        }
        if (marker === 100) { // d
            let cursor = index + 1;
            while (cursor < bytes.length && bytes[cursor] !== 101) {
                const keyMeta = parseBencodeStringMeta(bytes, cursor);
                cursor = keyMeta.next;
                cursor = skipBencodeValue(bytes, cursor);
            }
            if (cursor >= bytes.length) throw new Error('bencode 字典缺少结束符');
            return cursor + 1;
        }
        if (marker >= 48 && marker <= 57) {
            return parseBencodeStringMeta(bytes, index).next;
        }
        throw new Error('bencode 类型标记无效');
    }

    function bencodeKeyEquals(bytes, keyMeta, keyText) {
        const expectLen = keyText.length;
        if (!keyMeta || (keyMeta.dataEnd - keyMeta.dataStart) !== expectLen) return false;
        for (let i = 0; i < expectLen; i += 1) {
            if (bytes[keyMeta.dataStart + i] !== keyText.charCodeAt(i)) return false;
        }
        return true;
    }

    function extractTorrentInfoBytes(data) {
        const bytes = data instanceof Uint8Array ? data : new Uint8Array(data || []);
        if (!bytes.length) throw new Error('torrent 文件为空');
        if (bytes[0] !== 100) throw new Error('torrent 文件格式无效');
        let cursor = 1;
        let infoStart = -1;
        let infoEnd = -1;
        while (cursor < bytes.length && bytes[cursor] !== 101) {
            const keyMeta = parseBencodeStringMeta(bytes, cursor);
            cursor = keyMeta.next;
            const valueStart = cursor;
            cursor = skipBencodeValue(bytes, cursor);
            if (infoStart < 0 && bencodeKeyEquals(bytes, keyMeta, 'info')) {
                infoStart = valueStart;
                infoEnd = cursor;
            }
        }
        if (cursor >= bytes.length || bytes[cursor] !== 101) {
            throw new Error('torrent 元数据解析失败');
        }
        if (infoStart < 0 || infoEnd <= infoStart) {
            throw new Error('torrent 文件缺少 info 字段');
        }
        return bytes.slice(infoStart, infoEnd);
    }

    function gmRequestSupported() {
        return typeof GM_xmlhttpRequest === 'function'
            || (typeof GM !== 'undefined' && GM && typeof GM.xmlHttpRequest === 'function');
    }

    function fetchArrayBufferByGM(url) {
        return new Promise((resolve, reject) => {
            const gmReq = typeof GM_xmlhttpRequest === 'function' ? GM_xmlhttpRequest : GM.xmlHttpRequest;
            gmReq({
                method: 'GET',
                url,
                timeout: 26000,
                responseType: 'arraybuffer',
                onload: (res) => {
                    if (res.status < 200 || res.status >= 300) {
                        reject(new Error(`下载 torrent 失败: ${res.status || '网络错误'}`));
                        return;
                    }
                    const body = res.response;
                    if (body instanceof ArrayBuffer) {
                        resolve(body);
                        return;
                    }
                    if (ArrayBuffer.isView(body)) {
                        resolve(body.buffer.slice(body.byteOffset, body.byteOffset + body.byteLength));
                        return;
                    }
                    reject(new Error('torrent 返回内容不是二进制'));
                },
                onerror: () => reject(new Error('下载 torrent 失败: 网络错误')),
                ontimeout: () => reject(new Error('下载 torrent 失败: 请求超时'))
            });
        });
    }

    async function fetchArrayBufferByFetch(url) {
        const res = await fetch(url, {
            method: 'GET',
            mode: 'cors',
            cache: 'no-store'
        });
        if (!res.ok) {
            throw new Error(`下载 torrent 失败: ${res.status || '网络错误'}`);
        }
        return res.arrayBuffer();
    }

    async function fetchArrayBuffer(url) {
        if (gmRequestSupported()) {
            try {
                return await fetchArrayBufferByGM(url);
            } catch (err) {
                console.warn(
                    `[${APP_NAME}] GM 下载 torrent 失败，尝试 fetch 备用`,
                    err && err.message ? err.message : err
                );
            }
        }
        return fetchArrayBufferByFetch(url);
    }

    async function sha1Hex(data) {
        if (!window.crypto || !window.crypto.subtle) {
            throw new Error('当前页面不支持 WebCrypto SHA-1');
        }
        const bytes = data instanceof Uint8Array ? data : new Uint8Array(data || []);
        const digest = await window.crypto.subtle.digest('SHA-1', bytes);
        return arrayBufferToHex(digest).toUpperCase();
    }

    async function convertTorrentUrlToMagnet(torrentUrl) {
        const link = normalizeSourceLink(torrentUrl);
        if (!isLikelyTorrentUrl(link)) {
            throw new Error('当前链接不是可识别的 torrent 下载地址');
        }
        let hash = tryExtractBtihFromUrl(link);
        if (!hash) {
            const torrentBody = await fetchArrayBuffer(link);
            const infoBytes = extractTorrentInfoBytes(torrentBody);
            hash = await sha1Hex(infoBytes);
        }
        if (!hash) {
            throw new Error('无法从 torrent 解析出 infohash');
        }
        const dn = parseTorrentNameFromUrl(link);
        return `magnet:?xt=urn:btih:${hash}${dn ? `&dn=${encodeURIComponent(dn)}` : ''}`;
    }

    async function resolveMagnetFromSource(source) {
        const link = normalizeSourceLink(source);
        if (!link) throw new Error('链接为空');
        if (/^magnet:\?/i.test(link)) return link;
        if (isLikelyTorrentUrl(link)) return convertTorrentUrlToMagnet(link);
        throw new Error('仅支持 magnet 或 torrent 链接');
    }

    function buildPayload(task, magnet) {
        return {
            event: 'magnet',
            task_name: task.name,
            savepath: task.savepath,
            delayTime: task.delaySeconds,
            title: parseMagnetTitle(magnet),
            sharetitle: '',
            refresh_target_type: 'file',
            magnet,
            link_url: magnet,
            link_type: 'magnet',
            created_at: new Date().toISOString()
        };
    }

    function randomHex(bytesLength) {
        const bytes = new Uint8Array(bytesLength);
        if (window.crypto && typeof window.crypto.getRandomValues === 'function') {
            window.crypto.getRandomValues(bytes);
            return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
        }
        let fallback = '';
        for (let i = 0; i < bytesLength * 2; i += 1) fallback += Math.floor(Math.random() * 16).toString(16);
        return fallback;
    }

    function arrayBufferToHex(buffer) {
        const bytes = new Uint8Array(buffer);
        return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
    }

    // 纯 JS SHA-256/HMAC：http 页面没有 WebCrypto 时兜底签名（iOS 磁力站多为 http）
    function rotr32(value, bits) {
        return ((value >>> bits) | (value << (32 - bits))) >>> 0;
    }

    function jsSha256Words(bytes) {
        const K = [
            0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
            0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
            0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
            0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
            0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
            0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
            0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
            0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
        ];
        let h0 = 0x6a09e667, h1 = 0xbb67ae85, h2 = 0x3c6ef372, h3 = 0xa54ff53a;
        let h4 = 0x510e527f, h5 = 0x9b05688c, h6 = 0x1f83d9ab, h7 = 0x5be0cd19;
        const bitLen = bytes.length * 8;
        const padded = new Uint8Array(Math.ceil((bytes.length + 9) / 64) * 64);
        padded.set(bytes);
        padded[bytes.length] = 0x80;
        const dv = new DataView(padded.buffer);
        dv.setUint32(padded.length - 8, Math.floor(bitLen / 0x100000000));
        dv.setUint32(padded.length - 4, bitLen >>> 0);
        const w = new Array(64);
        let a, b, c, d, e, f, g, hh;
        for (let offset = 0; offset < padded.length; offset += 64) {
            for (let i = 0; i < 16; i += 1) w[i] = dv.getUint32(offset + i * 4);
            for (let i = 16; i < 64; i += 1) {
                const s0 = rotr32(w[i - 15], 7) ^ rotr32(w[i - 15], 18) ^ (w[i - 15] >>> 3);
                const s1 = rotr32(w[i - 2], 17) ^ rotr32(w[i - 2], 19) ^ (w[i - 2] >>> 10);
                w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
            }
            a = h0; b = h1; c = h2; d = h3; e = h4; f = h5; g = h6; hh = h7;
            for (let i = 0; i < 64; i += 1) {
                const S1 = rotr32(e, 6) ^ rotr32(e, 11) ^ rotr32(e, 25);
                const ch = (e & f) ^ (~e & g);
                const temp1 = (hh + S1 + ch + K[i] + w[i]) >>> 0;
                const S0 = rotr32(a, 2) ^ rotr32(a, 13) ^ rotr32(a, 22);
                const maj = (a & b) ^ (a & c) ^ (b & c);
                const temp2 = (S0 + maj) >>> 0;
                hh = g; g = f; f = e; e = (d + temp1) >>> 0; d = c; c = b; b = a; a = (temp1 + temp2) >>> 0;
            }
            h0 = (h0 + a) >>> 0; h1 = (h1 + b) >>> 0; h2 = (h2 + c) >>> 0; h3 = (h3 + d) >>> 0;
            h4 = (h4 + e) >>> 0; h5 = (h5 + f) >>> 0; h6 = (h6 + g) >>> 0; h7 = (h7 + hh) >>> 0;
        }
        return [h0, h1, h2, h3, h4, h5, h6, h7];
    }

    function jsWordsToBytes(words) {
        const out = new Uint8Array(words.length * 4);
        const dv = new DataView(out.buffer);
        words.forEach((word, index) => dv.setUint32(index * 4, word >>> 0));
        return out;
    }

    function jsSha256Bytes(bytes) {
        return jsWordsToBytes(jsSha256Words(bytes));
    }

    function jsHmacSha256Bytes(secretBytes, messageBytes) {
        const blockSize = 64;
        let key = secretBytes instanceof Uint8Array ? secretBytes : new Uint8Array(secretBytes);
        if (key.length > blockSize) key = jsSha256Bytes(key);
        const paddedKey = new Uint8Array(blockSize);
        paddedKey.set(key);
        const ipad = new Uint8Array(blockSize);
        const opad = new Uint8Array(blockSize);
        for (let i = 0; i < blockSize; i += 1) {
            ipad[i] = paddedKey[i] ^ 0x36;
            opad[i] = paddedKey[i] ^ 0x5c;
        }
        const inner = new Uint8Array(blockSize + messageBytes.length);
        inner.set(ipad);
        inner.set(messageBytes, blockSize);
        const innerHash = jsSha256Bytes(inner);
        const outer = new Uint8Array(blockSize + innerHash.length);
        outer.set(opad);
        outer.set(innerHash, blockSize);
        return jsSha256Bytes(outer);
    }

    function jsHmacSha256Hex(secret, message) {
        const secretBytes = secret instanceof Uint8Array ? secret : new Uint8Array(secret);
        const messageBytes = message instanceof Uint8Array ? message : new Uint8Array(message);
        return arrayBufferToHex(jsHmacSha256Bytes(secretBytes, messageBytes).buffer);
    }

    async function hmacSha256Hex(secret, message) {
        if (window.crypto && window.crypto.subtle && typeof TextEncoder !== 'undefined') {
            const encoder = new TextEncoder();
            const key = await window.crypto.subtle.importKey(
                'raw',
                encoder.encode(secret),
                { name: 'HMAC', hash: 'SHA-256' },
                false,
                ['sign']
            );
            const signBuffer = await window.crypto.subtle.sign('HMAC', key, encoder.encode(message));
            return arrayBufferToHex(signBuffer);
        }
        // 非安全上下文（http 页面）没有 WebCrypto，用纯 JS 实现兜底
        if (typeof TextEncoder === 'undefined') {
            throw new Error('当前页面不支持 HMAC 签名（缺少 TextEncoder）');
        }
        const encoder = new TextEncoder();
        return jsHmacSha256Hex(encoder.encode(String(secret || '')), encoder.encode(String(message || '')));
    }

    async function buildSignedHeaders(secret, bodyText) {
        const ts = String(Math.floor(Date.now() / 1000));
        const nonce = randomHex(16);
        const signatureBase = `${ts}.${nonce}.${bodyText}`;
        const sign = await hmacSha256Hex(secret, signatureBase);
        return {
            'X-Webhook-Ts': ts,
            'X-Webhook-Nonce': nonce,
            'X-Webhook-Sign': sign
        };
    }

    function postJsonByGM(requestUrl, headers, bodyText) {
        return new Promise((resolve) => {
            if (!gmRequestSupported()) {
                resolve({ ok: false, status: 0, body: 'GM_xmlhttpRequest 不可用，尝试 fetch 备用请求' });
                return;
            }
            try {
                const gmReq = typeof GM_xmlhttpRequest === 'function' ? GM_xmlhttpRequest : GM.xmlHttpRequest;
                gmReq({
                    method: 'POST',
                    url: requestUrl,
                    headers,
                    data: bodyText,
                    timeout: 18000,
                    onload: (res) => resolve({
                        ok: res.status >= 200 && res.status < 300,
                        status: res.status,
                        body: String(res.responseText || '')
                    }),
                    onerror: (err) => {
                        const detail = err && (err.error || err.message || err.type)
                            ? `: ${String(err.error || err.message || err.type)}`
                            : '';
                        resolve({ ok: false, status: 0, body: `网络错误${detail}` });
                    },
                    ontimeout: () => resolve({ ok: false, status: 0, body: `请求超时: ${requestUrl}` })
                });
            } catch (err) {
                resolve({ ok: false, status: 0, body: `GM 请求异常: ${err && err.message ? err.message : '未知错误'}` });
            }
        });
    }

    async function postJsonByFetch(requestUrl, headers, bodyText) {
        try {
            const res = await fetch(requestUrl, {
                method: 'POST',
                headers,
                body: bodyText,
                mode: 'cors',
                credentials: 'omit',
                cache: 'no-store'
            });
            return {
                ok: res.ok,
                status: res.status,
                body: await res.text()
            };
        } catch (err) {
            return {
                ok: false,
                status: 0,
                body: `fetch 备用请求失败: ${err && err.message ? err.message : '网络错误'}`
            };
        }
    }

    /**
     * headers 既可以是固定对象，也可以是「每次尝试都重新生成请求头」的异步函数。
     * 带签名的请求必须用函数形式：GM 通道失败后走 fetch 兜底时不能复用同一份 (ts, nonce)，
     * 否则服务端防重放会判「签名已被使用」（而第一份签名其实已经被受理）。
     */
    async function resolveRequestHeaders(headersOrFactory) {
        if (typeof headersOrFactory !== 'function') return headersOrFactory;
        return await headersOrFactory();
    }

    async function postJson(url, headersOrFactory, bodyText) {
        const requestUrl = encodeUrlForRequest(url);
        let gmResult;
        try {
            gmResult = await postJsonByGM(requestUrl, await resolveRequestHeaders(headersOrFactory), bodyText);
        } catch (err) {
            gmResult = { ok: false, status: 0, body: `GM 请求异常: ${err && err.message ? err.message : '未知错误'}` };
        }
        if (gmResult.ok || gmResult.status > 0) return gmResult;
        const fetchResult = await postJsonByFetch(requestUrl, await resolveRequestHeaders(headersOrFactory), bodyText);
        if (fetchResult.ok || fetchResult.status > 0) return fetchResult;
        return {
            ok: false,
            status: 0,
            body: `${gmResult.body || 'GM 请求失败'}；${fetchResult.body || 'fetch 备用请求失败'}`
        };
    }

    function activeTasks() {
        // 普通任务保存路径可留空（接收夹任务由后台默认落到接收夹）；仅保存任务必须填 115 目标目录。
        return tasks.filter((t) => t.enabled && t.name && t.webhookUrl && (t.saveOnly ? !!t.savepath : true));
    }

    async function chooseTask(candidates, sourceLink) {
        if (!candidates.length) return null;
        // 即使只有一个任务也弹出选择器：iOS 没有油猴菜单，任务管理器入口在选择器底部，
        // 直接推送会让用户无法再进入配置。
        const source = normalizeSourceLink(sourceLink);
        const currentTitle = parseMagnetTitle(source) || parseTorrentNameFromUrl(source);
        const currentHash = extractMagnetHash(source) || tryExtractBtihFromUrl(source);
        const torrentHint = isLikelyTorrentUrl(source) && !/^magnet:\?/i.test(source)
            ? '类型：torrent 链接（将自动转换为磁力）'
            : '';
        const previewLine = currentTitle
            ? `标题：${currentTitle}`
            : (currentHash ? `Hash：${currentHash.slice(0, 12)}...` : (torrentHint || '请点击一个任务'));

        return new Promise((resolve) => {
            const existed = document.getElementById('mh-task-picker-overlay');
            if (existed && existed.parentNode) existed.parentNode.removeChild(existed);

            const overlay = document.createElement('div');
            overlay.id = 'mh-task-picker-overlay';
            const canCopySource = !!source;
            const copyHint = torrentHint
                ? 'torrent 链接会先自动转成磁力，再复制到剪贴板'
                : '把这条磁力链接复制到剪贴板，不推送任务';
            overlay.style.cssText = [
                'position:fixed',
                'inset:0',
                'z-index:2147483647',
                'background:rgba(2,6,23,.72)',
                'backdrop-filter:blur(2px)',
                'display:flex',
                'align-items:center',
                'justify-content:center',
                'padding:14px'
            ].join(';');

            overlay.innerHTML = `
                <div style="width:min(620px, calc(100vw - 20px));max-height:calc(100vh - 24px);overflow:auto;background:#020617;border:1px solid #334155;border-radius:14px;box-shadow:0 26px 60px rgba(0,0,0,.45);padding:14px;color:#e2e8f0;font:13px/1.5 Arial,sans-serif;">
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
                        <div>
                            <div style="font-size:16px;font-weight:800;color:#f8fafc;">选择要推送的任务</div>
                            <div style="margin-top:2px;font-size:12px;color:#94a3b8;">${escapeHtml(previewLine)}</div>
                        </div>
                        <button type="button" data-mh-picker-action="cancel" style="padding:6px 11px;border-radius:9px;border:1px solid #475569;background:#1e293b;color:#e2e8f0;cursor:pointer;">取消</button>
                    </div>
                    <div style="margin-top:10px;display:flex;flex-direction:column;gap:8px;">
                        ${candidates.map((task) => `
                            <button type="button" data-mh-picker-action="pick" data-task-id="${escapeHtml(task.id)}" style="text-align:left;padding:10px 12px;border-radius:10px;border:1px solid #334155;background:#0f172a;color:#e2e8f0;cursor:pointer;transition:all .16s ease;">
                                <div style="display:flex;justify-content:space-between;gap:8px;align-items:center;flex-wrap:wrap;">
                                    <div style="font-size:13px;font-weight:700;color:#f8fafc;">${escapeHtml(task.name)}</div>
                                    ${task.saveOnly
                                        ? '<div style="font-size:11px;color:#fbbf24;">仅保存 · 不生成 STRM</div>'
                                        : `<div style="font-size:11px;color:#93c5fd;">+${Number(task.delaySeconds || 0)}s</div>`}
                                </div>
                                <div style="margin-top:4px;font-size:12px;color:#cbd5e1;">${escapeHtml(task.savepath || '')}</div>
                                <div style="margin-top:2px;font-size:11px;color:#94a3b8;">${escapeHtml(resolvePushUrl(task))}</div>
                            </button>
                        `).join('')}
                        ${canCopySource ? `
                            <button type="button" data-mh-picker-action="copy-magnet" style="text-align:left;padding:10px 12px;border-radius:10px;border:1px solid #7c3aed;background:#1e1b4b;color:#e2e8f0;cursor:pointer;transition:all .16s ease;">
                                <div style="display:flex;justify-content:space-between;gap:8px;align-items:center;flex-wrap:wrap;">
                                    <div style="font-size:13px;font-weight:700;color:#ddd6fe;">复制磁力链接</div>
                                    <div style="font-size:11px;color:#a5b4fc;">不推送</div>
                                </div>
                                <div style="margin-top:4px;font-size:12px;color:#cbd5e1;">${escapeHtml(copyHint)}</div>
                            </button>
                        ` : ''}
                    </div>
                    <div style="margin-top:12px;padding-top:12px;border-top:1px solid #334155;display:flex;justify-content:flex-end;">
                        <button type="button" data-mh-picker-action="manage" style="padding:7px 12px;border-radius:9px;border:1px solid #334155;background:#1e293b;color:#93c5fd;cursor:pointer;">任务管理</button>
                    </div>
                </div>
            `;

            const done = (task) => {
                document.removeEventListener('keydown', onKeydown, true);
                if (overlay.parentNode) overlay.parentNode.removeChild(overlay);
                resolve(task || null);
            };

            const onKeydown = (event) => {
                if (event.key !== 'Escape') return;
                event.preventDefault();
                done(null);
            };

            document.addEventListener('keydown', onKeydown, true);
            overlay.addEventListener('click', async (event) => {
                if (event.target === overlay) {
                    done(null);
                    return;
                }
                const btn = event.target.closest('[data-mh-picker-action]');
                if (!btn) return;
                const action = String(btn.dataset.mhPickerAction || '').trim();
                if (action === 'cancel') {
                    done(null);
                    return;
                }
                if (action === 'manage') {
                    done(null);
                    openTaskManager();
                    return;
                }
                if (action === 'copy-magnet') {
                    if (btn.disabled) return;
                    btn.disabled = true;
                    const originalHtml = btn.innerHTML;
                    btn.textContent = '正在复制...';
                    try {
                        await copyMagnetFromSource(source);
                        btn.textContent = '已复制磁力链接';
                        showToast('磁力链接已复制');
                        window.setTimeout(() => {
                            btn.innerHTML = originalHtml;
                            btn.disabled = false;
                        }, 900);
                    } catch (err) {
                        const message = err && err.message ? err.message : '未知错误';
                        btn.textContent = `复制失败：${message}`;
                        showToast(`复制失败: ${message}`, 'error');
                        window.setTimeout(() => {
                            btn.innerHTML = originalHtml;
                            btn.disabled = false;
                        }, 1400);
                    }
                    return;
                }
                if (action === 'pick') {
                    const taskId = String(btn.dataset.taskId || '').trim();
                    const picked = candidates.find((item) => item.id === taskId) || null;
                    done(picked);
                }
            });

            document.body.appendChild(overlay);
        });
    }

    function setButtonState(button, state) {
        if (!button) return;
        if (state === 'busy') {
            button.textContent = '...';
            button.style.background = '#f59e0b';
            button.disabled = true;
            return;
        }
        if (state === 'error') {
            button.textContent = '115';
            button.style.background = '#ef4444';
            button.disabled = false;
            window.setTimeout(() => {
                button.style.background = '#2777F8';
            }, 1300);
            return;
        }
        button.textContent = '115';
        button.style.background = '#2777F8';
        button.disabled = false;
    }

    async function pushMagnet(task, sourceLink, button) {
        const secret = getSecret();
        if (!secret) {
            await showPageAlert('请先配置签名密钥', { title: '需要配置' });
            setButtonState(button, 'idle');
            return;
        }
        setButtonState(button, 'busy');
        try {
            const source = normalizeSourceLink(sourceLink);
            const fromTorrent = isLikelyTorrentUrl(source) && !/^magnet:\?/i.test(source);
            const magnet = await resolveMagnetFromSource(source);
            const payload = buildPayload(task, magnet);
            const bodyText = JSON.stringify(payload);
            const pushUrl = resolvePushUrl(task);
            // 每次尝试（GM / fetch 兜底）都重新签名，避免重发同一份签名被服务端防重放挡下。
            const result = await postJson(pushUrl, async () => ({
                'Content-Type': 'application/json',
                'Accept': 'application/json, text/plain, */*',
                ...(await buildSignedHeaders(secret, bodyText))
            }), bodyText);
            if (!result.ok) {
                const tail = result.body ? `\n${String(result.body).slice(0, 200)}` : '';
                if (result.status === 409) {
                    // 同一条磁力 + 同一个保存路径会命中去重：多半是刚才那次点击其实已经提交成功。
                    showToast(`已提交过：这条磁力正在后台处理（上一次点击可能已经成功），请到任务中心确认${tail}`, 'warn');
                    setButtonState(button, 'idle');
                    return;
                }
                if (result.status === 401 && /签名已被使用/.test(String(result.body || ''))) {
                    showToast(`推送被拒绝：这份签名已经用过（多为重复点击或客户端重试）\n请到任务中心确认是否已经提交，确认没有收到再重推${tail}`, 'warn');
                    setButtonState(button, 'idle');
                    return;
                }
                showToast(`推送失败: ${result.status || '网络错误'}${tail}`, 'error');
                setButtonState(button, 'error');
                return;
            }
            const taskName = task && task.name ? task.name : '';
            const saveOnly = !!(task && task.saveOnly);
            if (saveOnly) {
                showToast(fromTorrent
                    ? `已转换 torrent 并提交仅保存任务: ${taskName}（不生成 STRM）`
                    : `已提交仅保存任务: ${taskName}（不生成 STRM）`);
            } else {
                showToast(fromTorrent ? `已转换 torrent 并推送到任务: ${taskName}` : `已推送到任务: ${taskName}`);
            }
            setButtonState(button, 'idle');
        } catch (err) {
            showToast(`推送失败: ${err.message || '未知错误'}`, 'error');
            setButtonState(button, 'error');
        }
    }

    function createPushButton(sourceLink) {
        const source = normalizeSourceLink(sourceLink);
        const fromTorrent = isLikelyTorrentUrl(source) && !/^magnet:\?/i.test(source);
        const button = document.createElement('button');
        button.type = 'button';
        button.className = BTN_CLASS;
        button.textContent = '115';
        button.title = fromTorrent ? '选择任务，自动转换 torrent 后推送 webhook' : '选择任务并推送 webhook';
        button.style.cssText = BTN_STYLE;

        button.addEventListener('mouseenter', () => {
            button.style.transform = 'scale(1.08)';
        });
        button.addEventListener('mouseleave', () => {
            button.style.transform = 'scale(1)';
        });

        button.addEventListener('click', async (event) => {
            event.preventDefault();
            event.stopPropagation();
            if (button.disabled) return;
            const list = activeTasks();
            if (!list.length) {
                showToast('尚未配置任务，正在打开任务管理器');
                openTaskManager();
                return;
            }
            const task = await chooseTask(list, source);
            if (!task) return;
            await pushMagnet(task, source, button);
        });

        return button;
    }

    function createCopyButton(sourceLink) {
        const source = normalizeSourceLink(sourceLink);
        const meta = getShareLinkMeta(source) || {
            copyTitle: '复制分享链接',
            copiedMessage: '链接已复制',
            baseColor: '#16a34a'
        };
        const button = document.createElement('button');
        button.type = 'button';
        button.className = COPY_BTN_CLASS;
        button.textContent = '复制';
        button.title = meta.copyTitle;
        button.style.cssText = BTN_STYLE
            .replace('background:#2777F8', `background:${meta.baseColor}`)
            .replace('min-width:32px', 'min-width:38px');

        button.addEventListener('mouseenter', () => {
            button.style.transform = 'scale(1.08)';
        });
        button.addEventListener('mouseleave', () => {
            button.style.transform = 'scale(1)';
        });

        button.addEventListener('click', async (event) => {
            event.preventDefault();
            event.stopPropagation();
            if (button.disabled) return;
            setButtonState(button, 'busy');
            button.textContent = '复制中';
            try {
                await copyTextToClipboard(source);
                button.style.background = meta.baseColor;
                button.textContent = '已复制';
                showToast(meta.copiedMessage);
                window.setTimeout(() => {
                    button.textContent = '复制';
                    button.style.background = meta.baseColor;
                    button.disabled = false;
                }, 900);
            } catch (err) {
                showToast(`复制失败: ${err.message || '未知错误'}`, 'error');
                button.textContent = '复制';
                button.style.background = '#ef4444';
                button.disabled = false;
                window.setTimeout(() => {
                    button.style.background = meta.baseColor;
                }, 1200);
            }
        });

        return button;
    }

    async function copyMagnetFromSource(sourceLink) {
        const source = normalizeSourceLink(sourceLink);
        if (!source) throw new Error('链接为空');
        // torrent 链接没有现成磁力，复用推送时的同一套解析逻辑。
        const magnet = await resolveMagnetFromSource(source);
        await copyTextToClipboard(magnet);
        return magnet;
    }

    function shouldSkipTextNode(node) {
        const parent = node.parentElement;
        if (!parent) return true;
        if (parent.closest(`.${WRAP_CLASS}`)) return true;
        const tag = parent.tagName;
        if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'NOSCRIPT' || tag === 'TEXTAREA') return true;
        if (tag === 'A') {
            const href = String(parent.getAttribute('href') || '');
            if (href.includes('magnet:?') || isLikelyTorrentUrl(href) || isLikelyShareUrl(href)) return true;
        }
        const style = window.getComputedStyle(parent);
        if (style.display === 'none' || style.visibility === 'hidden') return true;
        return false;
    }

    function processTextNode(node) {
        if (!node || node[NODE_MARK]) return;
        node[NODE_MARK] = true;
        if (shouldSkipTextNode(node)) return;
        const raw = String(node.textContent || '');
        if (!hasDetectableSourceText(raw)) return;
        DETECTABLE_LINK_REGEX.lastIndex = 0;

        const matches = Array.from(raw.matchAll(DETECTABLE_LINK_REGEX));
        if (!matches.length) return;

        const fragment = document.createDocumentFragment();
        let offset = 0;
        for (const match of matches) {
            const link = normalizeSourceLink(match[0]);
            if (!link) continue;
            const idx = match.index || 0;
            if (idx > offset) fragment.appendChild(document.createTextNode(raw.slice(offset, idx)));

            const wrap = document.createElement('span');
            wrap.className = WRAP_CLASS;
            wrap.style.cssText = 'display:inline-flex;align-items:center;white-space:nowrap;';

            const textSpan = document.createElement('span');
            textSpan.textContent = match[0];
            wrap.appendChild(textSpan);
            const actionBtn = isLikelyShareUrl(link) ? createCopyButton(link) : createPushButton(link);
            wrap.appendChild(actionBtn);
            fragment.appendChild(wrap);

            offset = idx + match[0].length;
        }
        if (offset < raw.length) fragment.appendChild(document.createTextNode(raw.slice(offset)));

        if (node.parentNode) node.parentNode.replaceChild(fragment, node);
    }

    function processAnchor(anchor) {
        if (!anchor || anchor.dataset.mhMagnetBound === '1' || anchor.dataset.mhLinkBound === '1') return;
        const href = String(anchor.getAttribute('href') || '');
        const matchedMagnet = href.match(MAGNET_REGEX);
        const source = matchedMagnet && matchedMagnet[0]
            ? normalizeSourceLink(matchedMagnet[0])
            : normalizeSourceLink(href);
        if (!source) return;
        let button = null;
        if (/^magnet:\?/i.test(source) || isLikelyTorrentUrl(source)) {
            button = createPushButton(source);
        } else if (isLikelyShareUrl(source)) {
            button = createCopyButton(source);
        }
        if (!button) return;
        anchor.insertAdjacentElement('afterend', button);
        anchor.dataset.mhMagnetBound = '1';
        anchor.dataset.mhLinkBound = '1';
    }

    function scanPage() {
        if (!document.body) return;

        const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
        const textNodes = [];
        while (walker.nextNode()) textNodes.push(walker.currentNode);
        textNodes.forEach(processTextNode);

        document.querySelectorAll(
            'a[href*="magnet:?"], a[href*=".torrent"], a[href*="info_hash="], a[href*="btih:"], a[href*="115.com/s/"], a[href*="115cdn.com/s/"], a[href*="anxia.com/s/"], a[href*="pan.quark.cn/s/"], a[href*="www.quark.cn/s/"]'
        ).forEach(processAnchor);
    }

    function managerElements() {
        return {
            overlay: document.getElementById('mh-manager-overlay'),
            secretInput: document.getElementById('mh-manager-secret'),
            secretSaveBtn: document.getElementById('mh-manager-secret-save'),
            addTaskBtn: document.getElementById('mh-manager-task-add'),
            summary: document.getElementById('mh-manager-summary'),
            list: document.getElementById('mh-manager-list'),
            excludeInput: document.getElementById('mh-manager-exclude'),
            excludeSaveBtn: document.getElementById('mh-manager-exclude-save'),
            closeBtn: document.getElementById('mh-manager-close')
        };
    }

    function validateManagerTask(task) {
        if (!task.name) return '任务名称不能为空';
        if (!task.webhookUrl || !isHttpUrl(task.webhookUrl)) return '请求地址必须是 http:// 或 https://';
        if (task.saveOnly && !task.savepath) return '仅保存任务必须填写 115 目标保存路径';
        // 保存路径允许留空：绑定接收夹任务时后台会默认落到接收夹（接收夹就是分类前的中转目录，
        // 不需要用户每次想路径）；绑定普通监控任务时后台会返回明确的 400，要求填任务目录内的路径。
        return '';
    }

    function resetManagerEditorState() {
        managerEditorState = { mode: 'none', taskId: '' };
    }

    function openNewTaskEditor() {
        managerEditorState = { mode: 'new', taskId: '' };
    }

    function openEditTaskEditor(taskId) {
        managerEditorState = { mode: 'edit', taskId: String(taskId || '') };
    }

    function isTaskEditorOpened(taskId) {
        return managerEditorState.mode === 'edit' && managerEditorState.taskId === String(taskId || '');
    }

    function renderTaskEditor(taskRaw, mode) {
        const task = normalizeTask(taskRaw || {});
        const safeTaskId = escapeHtml(task.id || '');
        const title = mode === 'new' ? '新增任务' : '编辑任务';
        const saveAction = mode === 'new' ? 'save-new' : 'save-edit';
        const cancelAction = mode === 'new' ? 'cancel-new' : 'cancel-edit';
        const taskIdAttr = mode === 'edit' ? ` data-task-id="${safeTaskId}"` : '';
        return `
            <div class="mh-task-editor" data-editor-mode="${mode}"${taskIdAttr} style="margin-top:10px;padding:10px;border:1px solid #334155;border-radius:10px;background:#020617;">
                <div style="font-size:12px;font-weight:700;color:#f8fafc;">${title}</div>
                <div style="margin-top:8px;display:grid;grid-template-columns:1fr 1fr;gap:8px;">
                    <input data-editor-field="name" type="text" placeholder="名称：只在脚本内显示，例如：自存电影" value="${escapeHtml(task.name || '')}" style="padding:8px 10px;border:1px solid #475569;border-radius:8px;background:#020617;color:#f8fafc;outline:none;">
                    <input data-editor-field="webhookUrl" type="text" placeholder="完整请求地址，如 http://192.168.1.100:18080/webhook/任务名（仅保存任务会改走 /webhook/save）" value="${escapeHtml(task.webhookUrl || '')}" style="padding:8px 10px;border:1px solid #475569;border-radius:8px;background:#020617;color:#f8fafc;outline:none;">
                    <input data-editor-field="savepath" type="text" placeholder="保存路径：监控任务填其扫描路径内；接收夹任务可留空；仅保存任务填 115 目标目录（必填）" value="${escapeHtml(task.savepath || '')}" style="padding:8px 10px;border:1px solid #475569;border-radius:8px;background:#020617;color:#f8fafc;outline:none;">
                    <input data-editor-field="delaySeconds" type="number" min="0" step="1" title="延迟：导入成功后等待几秒再刷新；0 使用监控任务默认延迟；仅保存任务忽略该项" value="${Number(task.delaySeconds || 0)}" style="padding:8px 10px;border:1px solid #475569;border-radius:8px;background:#020617;color:#f8fafc;outline:none;">
                </div>
                <div style="margin-top:8px;display:flex;align-items:center;gap:12px;flex-wrap:wrap;">
                    <label style="display:flex;align-items:center;gap:6px;color:#fbbf24;cursor:pointer;">
                        <input data-editor-field="saveOnly" type="checkbox" ${task.saveOnly ? 'checked' : ''}>
                        仅保存（不绑定监控任务，不生成 STRM）
                    </label>
                    <span style="font-size:12px;color:#94a3b8;">仅保存只把磁力离线到 115 目标目录，完成后不刷新监控、不生成 STRM；保存路径必填。</span>
                </div>
                <div style="margin-top:8px;display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
                    <label style="display:flex;align-items:center;gap:6px;color:#cbd5e1;cursor:pointer;">
                        <input data-editor-field="enabled" type="checkbox" ${task.enabled ? 'checked' : ''}>
                        启用该任务
                    </label>
                    <div style="display:flex;gap:8px;">
                        <button type="button" data-mh-action="${cancelAction}"${taskIdAttr} style="padding:7px 11px;border-radius:8px;border:1px solid #475569;background:#1e293b;color:#e2e8f0;cursor:pointer;">取消</button>
                        <button type="button" data-mh-action="${saveAction}"${taskIdAttr} style="padding:7px 11px;border-radius:8px;border:1px solid #334155;background:#0f766e;color:#ecfeff;cursor:pointer;">保存</button>
                    </div>
                </div>
            </div>
        `;
    }

    function collectTaskFromEditor(editorEl, fallbackRaw) {
        if (!editorEl) return null;
        const fallback = normalizeTask(fallbackRaw || {});
        const nameInput = editorEl.querySelector('[data-editor-field="name"]');
        const webhookInput = editorEl.querySelector('[data-editor-field="webhookUrl"]');
        const savepathInput = editorEl.querySelector('[data-editor-field="savepath"]');
        const delayInput = editorEl.querySelector('[data-editor-field="delaySeconds"]');
        const saveOnlyInput = editorEl.querySelector('[data-editor-field="saveOnly"]');
        const enabledInput = editorEl.querySelector('[data-editor-field="enabled"]');
        if (!nameInput || !webhookInput || !savepathInput || !delayInput) return null;
        return normalizeTask({
            id: fallback.id || makeTaskId(),
            name: nameInput.value,
            webhookUrl: webhookInput.value,
            savepath: savepathInput.value,
            delaySeconds: delayInput.value,
            saveOnly: saveOnlyInput ? !!saveOnlyInput.checked : fallback.saveOnly,
            enabled: enabledInput ? !!enabledInput.checked : fallback.enabled
        });
    }

    function upsertTask(taskRaw) {
        const task = normalizeTask(taskRaw || {});
        const next = [...tasks];
        const index = next.findIndex((item) => item.id === task.id);
        if (index >= 0) next[index] = task;
        else next.push(task);
        saveTasks(next);
    }

    function renderManagerTaskList() {
        const els = managerElements();
        if (!els.list || !els.summary) return;
        const total = tasks.length;
        const enabled = tasks.filter((task) => task.enabled).length;
        els.summary.textContent = total
            ? `共 ${total} 个任务，已启用 ${enabled} 个。默认只显示任务，点击“新增任务”或“编辑”才会展开编辑区。`
            : '暂无任务。点击“新增任务”可展开编辑区。';
        if (els.addTaskBtn) {
            const newMode = managerEditorState.mode === 'new';
            els.addTaskBtn.textContent = newMode ? '收起新增' : '新增任务';
            els.addTaskBtn.style.background = newMode ? '#1e293b' : '#0f766e';
            els.addTaskBtn.style.borderColor = newMode ? '#475569' : '#334155';
        }

        const blocks = [];
        if (managerEditorState.mode === 'new') {
            blocks.push(renderTaskEditor({ id: makeTaskId(), enabled: true }, 'new'));
        }

        if (!total) {
            blocks.push('<div style="padding:14px;border:1px dashed #475569;border-radius:10px;color:#94a3b8;background:#020617;">暂无任务</div>');
            els.list.innerHTML = blocks.join('');
            return;
        }

        blocks.push(tasks.map((task) => `
            <div style="border:1px solid #334155;border-radius:10px;padding:10px;background:#0f172a;color:#e2e8f0;">
                <div style="display:flex;justify-content:space-between;gap:8px;align-items:center;flex-wrap:wrap;">
                    <div style="font-size:13px;font-weight:700;">
                        ${escapeHtml(task.name)}
                        <span style="margin-left:8px;padding:2px 8px;border-radius:999px;font-size:11px;${task.enabled ? 'background:rgba(16,185,129,.16);color:#6ee7b7;border:1px solid rgba(16,185,129,.28);' : 'background:rgba(148,163,184,.16);color:#cbd5e1;border:1px solid rgba(148,163,184,.28);'}">${task.enabled ? '启用' : '停用'}</span>
                        ${task.saveOnly ? '<span style="margin-left:6px;padding:2px 8px;border-radius:999px;font-size:11px;background:rgba(251,191,36,.14);color:#fbbf24;border:1px solid rgba(251,191,36,.32);">仅保存 · 不生成 STRM</span>' : ''}
                    </div>
                    <div style="display:flex;gap:6px;flex-wrap:wrap;">
                        <button type="button" data-mh-action="edit" data-task-id="${escapeHtml(task.id)}" style="padding:4px 10px;border-radius:8px;border:1px solid #475569;background:#1e293b;color:#e2e8f0;cursor:pointer;">编辑</button>
                        <button type="button" data-mh-action="toggle" data-task-id="${escapeHtml(task.id)}" style="padding:4px 10px;border-radius:8px;border:1px solid #475569;background:#1e293b;color:#e2e8f0;cursor:pointer;">${task.enabled ? '停用' : '启用'}</button>
                        <button type="button" data-mh-action="delete" data-task-id="${escapeHtml(task.id)}" style="padding:4px 10px;border-radius:8px;border:1px solid rgba(248,113,113,.42);background:rgba(127,29,29,.28);color:#fecaca;cursor:pointer;">删除</button>
                    </div>
                </div>
                <div style="margin-top:8px;font-size:12px;line-height:1.6;color:#cbd5e1;">
                    <div>地址：${escapeHtml(resolvePushUrl(task))}</div>
                    <div>路径：${escapeHtml(task.savepath)} | ${task.saveOnly ? '仅保存：不生成 STRM（忽略延时）' : `延时：${Number(task.delaySeconds || 0)} 秒`}</div>
                </div>
                ${isTaskEditorOpened(task.id) ? renderTaskEditor(task, 'edit') : ''}
            </div>
        `).join(''));
        els.list.innerHTML = blocks.join('');
    }

    function ensureManagerModal() {
        if (document.getElementById('mh-manager-overlay')) return;
        const overlay = document.createElement('div');
        overlay.id = 'mh-manager-overlay';
        overlay.style.cssText = [
            'position:fixed',
            'inset:0',
            'z-index:2147483646',
            'background:rgba(2,6,23,.75)',
            'backdrop-filter:blur(2px)',
            'display:none',
            'padding:18px'
        ].join(';');
        overlay.innerHTML = `
            <div style="width:min(900px, calc(100vw - 24px));max-height:calc(100vh - 36px);overflow:auto;margin:0 auto;background:#020617;border:1px solid #334155;border-radius:14px;box-shadow:0 26px 60px rgba(0,0,0,.45);padding:16px 16px 18px 16px;color:#e2e8f0;font:13px/1.5 Arial,sans-serif;">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
                    <div style="font-size:16px;font-weight:800;color:#f8fafc;">115-media-hub助手 · 任务管理器</div>
                    <button id="mh-manager-close" type="button" style="padding:6px 11px;border-radius:9px;border:1px solid #475569;background:#1e293b;color:#e2e8f0;cursor:pointer;">关闭</button>
                </div>
                <div style="margin-top:10px;padding:10px;border-radius:10px;background:rgba(30,41,59,.55);border:1px solid rgba(71,85,105,.5);color:#cbd5e1;">
                    用途：把网页里的 magnet / torrent 推送到 115-media-hub。“请求地址”必填，“保存路径”看任务类型（普通监控任务填其扫描路径内的目录，接收夹任务可留空）；“延迟”可选，“名称”只用于脚本内识别。签名密钥只有一个：填后台「参数配置 → 后台安全管理」里的 Webhook 签名密钥，全部任务共用同一把。
                    <br>关系：请求地址里的 /webhook/任务名 决定绑定哪条任务。绑定普通监控任务时，保存路径是磁力离线到 115 的目标目录，要落在该任务的扫描路径内，导入完成后才会自动刷新并生成 strm。
                    <br>绑定接收夹任务时，保存路径填接收夹本身或它的子目录（留空即接收夹）。接收夹是分类前的中转文件夹，也是新增的可选便捷入口：先统一落这里，下载完成后自动识别是电影还是电视剧，再按接收夹自己的整理选项重命名并搬到同一个网盘的目标文件夹，所以不用每次保存前先挑分类目录；不用它也能照旧绑定分类监控任务、把保存路径填到那个任务的目录。
                    <br>“仅保存”模式：不需要监控文件夹——勾选“仅保存”后提交地址自动改走 /webhook/save，磁力只离线到 115 的目标保存目录（保存路径必填），下载完成后标记完成，不刷新监控、不生成 STRM；请求地址照旧填形如 http://地址:端口/webhook/任意名 的完整地址即可。
                </div>

                <div style="margin-top:12px;padding:12px;border-radius:10px;border:1px solid #334155;background:#0b1220;">
                    <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
                        <input id="mh-manager-secret" type="text" placeholder="签名密钥（留空可清空）" style="flex:1;min-width:220px;padding:8px 10px;border:1px solid #475569;border-radius:8px;background:#020617;color:#f8fafc;outline:none;">
                        <button id="mh-manager-secret-save" type="button" style="padding:8px 12px;border-radius:8px;border:1px solid #334155;background:#2563eb;color:#fff;cursor:pointer;">保存密钥</button>
                    </div>
                </div>

                <div style="margin-top:12px;padding:12px;border-radius:10px;border:1px solid #334155;background:#0b1220;">
                    <div style="font-size:13px;font-weight:700;color:#f8fafc;">不生效的网页（排除域名）</div>
                    <div style="margin-top:4px;font-size:12px;line-height:1.6;color:#94a3b8;">在这些域名下脚本将停止识别链接、不生成任何按钮。每行一个域名；支持带协议、端口、路径或通配符（如 example.com 同时排除它的子域名）。留空表示所有网页都生效。</div>
                    <textarea id="mh-manager-exclude" rows="3" placeholder="例如：hub.example.com&#10;127.0.0.1:18080&#10;*.nas.local" style="margin-top:8px;width:100%;box-sizing:border-box;resize:vertical;padding:8px 10px;border:1px solid #475569;border-radius:8px;background:#020617;color:#f8fafc;outline:none;font:12px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;"></textarea>
                    <div style="margin-top:8px;display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
                        <button id="mh-manager-exclude-save" type="button" style="padding:8px 12px;border-radius:8px;border:1px solid #334155;background:#2563eb;color:#fff;cursor:pointer;">保存排除域名</button>
                        <span style="font-size:12px;color:#94a3b8;">当前页面：<span id="mh-manager-exclude-current">${escapeHtml(currentHostname())}</span></span>
                    </div>
                </div>

                <div style="margin-top:12px;padding:12px;border-radius:10px;border:1px solid #334155;background:#0b1220;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
                    <div style="font-size:12px;color:#cbd5e1;">默认只显示任务和新增按钮，编辑区按需展开。</div>
                    <button id="mh-manager-task-add" type="button" style="padding:8px 12px;border-radius:8px;border:1px solid #334155;background:#0f766e;color:#ecfeff;cursor:pointer;">新增任务</button>
                </div>

                <div style="margin-top:12px;font-size:12px;color:#94a3b8;" id="mh-manager-summary"></div>
                <div id="mh-manager-list" style="margin-top:8px;display:flex;flex-direction:column;gap:8px;"></div>
            </div>
        `;
        document.body.appendChild(overlay);

        overlay.addEventListener('click', (event) => {
            if (event.target === overlay) closeTaskManager();
        });
        document.addEventListener('keydown', (event) => {
            if (event.key !== 'Escape') return;
            const els = managerElements();
            if (!els.overlay || els.overlay.style.display === 'none') return;
            closeTaskManager();
        });

        const els = managerElements();
        if (els.closeBtn) {
            els.closeBtn.addEventListener('click', closeTaskManager);
        }
        if (els.secretSaveBtn && els.secretInput) {
            els.secretSaveBtn.addEventListener('click', () => {
                const next = String(els.secretInput.value || '').trim();
                setSecret(next);
                showToast(next ? '签名密钥已保存' : '签名密钥已清空');
            });
        }
        if (els.excludeSaveBtn && els.excludeInput) {
            els.excludeSaveBtn.addEventListener('click', () => {
                const lines = String(els.excludeInput.value || '').trim();
                saveExcludeHosts(normalizeExcludeHostList(lines));
                els.excludeInput.value = excludeHosts.join('\n');
                const count = excludeHosts.length;
                showToast(count ? `已保存 ${count} 个排除域名` : '已清空排除域名，所有网页将生效');
            });
        }
        if (els.addTaskBtn) {
            els.addTaskBtn.addEventListener('click', () => {
                if (managerEditorState.mode === 'new') resetManagerEditorState();
                else openNewTaskEditor();
                renderManagerTaskList();
            });
        }
        if (els.list) {
            els.list.addEventListener('click', async (event) => {
                const btn = event.target.closest('[data-mh-action]');
                if (!btn) return;
                const action = String(btn.dataset.mhAction || '').trim();
                const taskId = String(btn.dataset.taskId || '').trim();
                if (action === 'save-new') {
                    const editor = btn.closest('.mh-task-editor');
                    const draft = collectTaskFromEditor(editor, { id: makeTaskId(), enabled: true });
                    if (!draft) {
                        showToast('读取新增表单失败', 'error');
                        return;
                    }
                    const validationError = validateManagerTask(draft);
                    if (validationError) {
                        showToast(validationError, 'error');
                        return;
                    }
                    upsertTask(draft);
                    resetManagerEditorState();
                    renderManagerTaskList();
                    showToast(`任务已新增: ${draft.name}`);
                    return;
                }
                if (action === 'cancel-new') {
                    resetManagerEditorState();
                    renderManagerTaskList();
                    return;
                }
                if (action === 'save-edit') {
                    const task = tasks.find((item) => item.id === taskId);
                    if (!task) {
                        showToast('任务不存在或已删除', 'error');
                        resetManagerEditorState();
                        renderManagerTaskList();
                        return;
                    }
                    const editor = btn.closest('.mh-task-editor');
                    const draft = collectTaskFromEditor(editor, task);
                    if (!draft) {
                        showToast('读取编辑表单失败', 'error');
                        return;
                    }
                    const validationError = validateManagerTask(draft);
                    if (validationError) {
                        showToast(validationError, 'error');
                        return;
                    }
                    upsertTask(draft);
                    resetManagerEditorState();
                    renderManagerTaskList();
                    showToast(`任务已更新: ${draft.name}`);
                    return;
                }
                if (action === 'cancel-edit') {
                    resetManagerEditorState();
                    renderManagerTaskList();
                    return;
                }

                const task = tasks.find((item) => item.id === taskId);
                if (!task) return;
                if (action === 'edit') {
                    if (isTaskEditorOpened(task.id)) resetManagerEditorState();
                    else openEditTaskEditor(task.id);
                    renderManagerTaskList();
                    return;
                }
                if (action === 'toggle') {
                    upsertTask({ ...task, enabled: !task.enabled });
                    renderManagerTaskList();
                    showToast(`任务已${task.enabled ? '停用' : '启用'}: ${task.name}`);
                    return;
                }
                if (action === 'delete') {
                    if (!(await showPageConfirm(`确认删除任务“${task.name}”？`))) return;
                    saveTasks(tasks.filter((item) => item.id !== task.id));
                    if (isTaskEditorOpened(task.id)) resetManagerEditorState();
                    renderManagerTaskList();
                    showToast(`任务已删除: ${task.name}`);
                }
            });
        }
    }

    function openTaskManager() {
        ensureManagerModal();
        const els = managerElements();
        if (!els.overlay || !els.secretInput) return;
        els.overlay.style.display = 'block';
        els.secretInput.value = getSecret();
        if (els.excludeInput) els.excludeInput.value = excludeHosts.join('\n');
        resetManagerEditorState();
        renderManagerTaskList();
    }

    function closeTaskManager() {
        const els = managerElements();
        if (!els.overlay) return;
        els.overlay.style.display = 'none';
    }

    function registerMenus() {
        if (typeof GM_registerMenuCommand !== 'function') return;
        GM_registerMenuCommand(`${APP_NAME}：打开任务管理器`, openTaskManager);
    }

    async function init() {
        await loadPersistedState();
        registerMenus();

        // 匹配到“排除域名”时，不在该网页注入任何按钮；仍保留油猴菜单/任务管理器以便用户修改排除名单。
        const excluded = isHostExcluded(currentHostname(), excludeHosts);
        if (excluded) {
            console.info(`[${APP_NAME}] 当前域名已在排除名单中，跳过：${currentHostname()}`);
            return;
        }

        if (!getSecret() || !activeTasks().length) {
            showToast('尚未配置签名密钥和任务，点击任意“115”按钮或油猴菜单即可配置', 'error');
        }

        scanPage();

        let timer = null;
        const observer = new MutationObserver(() => {
            if (timer) window.clearTimeout(timer);
            timer = window.setTimeout(scanPage, 260);
        });
        observer.observe(document.body, { childList: true, subtree: true, characterData: true });
    }

    // node 测试环境（tests/test_magnet_helper_userscript.py）只导出内部 API，不初始化 DOM
    if (typeof module !== 'undefined' && module && module.exports) {
        module.exports = {
            __mhTest: {
                readStore,
                writeStore,
                loadPersistedState,
                getSecret,
                setSecret,
                saveTasks,
                getExcludeHosts,
                saveExcludeHosts,
                normalizeExcludeHost,
                normalizeExcludeHostList,
                isHostExcluded,
                currentHostname,
                getTasks: () => tasks,
                normalizeTaskList,
                resolvePushUrl,
                validateManagerTask,
                gmRequestSupported,
                fetchArrayBuffer,
                postJson,
                postJsonByGM,
                postJsonByFetch,
                hmacSha256Hex,
                jsHmacSha256Hex,
                jsSha256Hex: (bytes) => arrayBufferToHex(jsSha256Bytes(bytes).buffer),
                buildSignedHeaders,
                pushMagnet,
                registerMenus,
                createPushButton,
                copyMagnetFromSource,
                chooseTask
            }
        };
        return;
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init, { once: true });
    } else {
        init();
    }
})();
