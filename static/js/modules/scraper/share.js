// 文件管理「分享」弹窗：把勾选的条目打包成一个网盘分享链接。
// 只负责「创建 → 展示 → 复制」，不在本地留分享记录（历史分享去网盘网页端看）。
// 各家网盘的有效期档位、提取码规则不同，全部由后端 share_options 下发，这里不硬编码。

const STORAGE_KEY = 'mh:scraper:share-prefs';
const CODE_MODES = ['random', 'custom', 'none'];

function escapeHtml(value) {
    return String(value ?? '')
        .replaceAll('&', '&amp;')
        .replaceAll('<', '&lt;')
        .replaceAll('>', '&gt;')
        .replaceAll('"', '&quot;')
        .replaceAll("'", '&#39;');
}

function expireLabel(days) {
    const value = Number(days);
    if (!Number.isFinite(value)) return '';
    return value < 0 ? '长期有效' : `${value} 天`;
}

function formatExpireTime(expiresAt) {
    const seconds = Number(expiresAt);
    if (!Number.isFinite(seconds) || seconds <= 0) return '';
    const date = new Date(seconds * 1000);
    if (Number.isNaN(date.getTime())) return '';
    const pad = (n) => String(n).padStart(2, '0');
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function readPrefs(provider) {
    try {
        const raw = window.localStorage.getItem(STORAGE_KEY);
        const all = raw ? JSON.parse(raw) : null;
        const item = all && typeof all === 'object' ? all[String(provider || '')] : null;
        return item && typeof item === 'object' ? item : null;
    } catch (error) {
        return null;
    }
}

function writePrefs(provider, prefs) {
    try {
        const raw = window.localStorage.getItem(STORAGE_KEY);
        const all = raw ? JSON.parse(raw) : null;
        const next = all && typeof all === 'object' ? all : {};
        next[String(provider || '')] = prefs;
        window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    } catch (error) {
        // 隐私模式下 localStorage 可能直接抛错，记忆失败不影响分享本身。
    }
}

async function copyText(text) {
    const value = String(text ?? '');
    if (!value) return false;
    try {
        if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
            await navigator.clipboard.writeText(value);
            return true;
        }
    } catch (error) {
        // 落到下面的 execCommand 兜底。
    }
    try {
        const textarea = document.createElement('textarea');
        textarea.value = value;
        textarea.setAttribute('readonly', 'readonly');
        textarea.style.position = 'fixed';
        textarea.style.opacity = '0';
        document.body.appendChild(textarea);
        textarea.select();
        const ok = document.execCommand('copy');
        textarea.remove();
        return !!ok;
    } catch (error) {
        return false;
    }
}

export function createShareDialog({ getProvider, showToast } = {}) {
    const toast = typeof showToast === 'function' ? showToast : () => {};
    let modal = null;

    function close() {
        if (modal) {
            modal.remove();
            modal = null;
        }
    }

    function renderOptions(options, prefs) {
        const expireDays = Array.isArray(options?.expireDays) ? options.expireDays : [];
        const savedExpire = Number(prefs?.expire);
        const expire = expireDays.includes(savedExpire) ? savedExpire : (expireDays.includes(7) ? 7 : expireDays[0]);
        const expireOptions = expireDays
            .map(day => `<option value="${day}"${day === expire ? ' selected' : ''}>${escapeHtml(expireLabel(day))}</option>`)
            .join('');
        const savedMode = CODE_MODES.includes(prefs?.mode) ? prefs.mode : 'random';
        const modeAllowed = (mode) => {
            if (mode === 'custom') return !!options?.customCode;
            if (mode === 'none') return !!options?.allowNoCode;
            return true;
        };
        const mode = modeAllowed(savedMode) ? savedMode : 'random';
        const customCode = String(prefs?.code || '').trim().toUpperCase();
        return {
            expire,
            expireOptions,
            mode,
            customCode,
            codeLength: Number(options?.codeLength || 4),
            media: !!prefs?.media,
        };
    }

    function modeRadios(mode, options) {
        const items = [
            ['random', '随机生成', '生成后展示给你'],
            ['custom', '自定义', '用自己的提取码'],
            ['none', '不要提取码', '链接打开即可访问'],
        ];
        return items
            .filter(([value]) => {
                if (value === 'custom') return !!options?.customCode;
                if (value === 'none') return !!options?.allowNoCode;
                return true;
            })
            .map(([value, label, hint]) => `
                <label class="scraper-share-mode">
                    <input type="radio" name="scraper-share-mode" value="${value}"${value === mode ? ' checked' : ''}>
                    <span class="scraper-share-mode-text">${escapeHtml(label)}<small>${escapeHtml(hint)}</small></span>
                </label>
            `)
            .join('');
    }

    function open({ entries = [], provider = '', options = {} } = {}) {
        close();
        const list = Array.isArray(entries) ? entries : [];
        if (!list.length) return;
        const providerName = String(provider || getProvider?.() || '');
        const prefs = readPrefs(providerName);
        const form = renderOptions(options, prefs);
        const folderCount = list.filter(item => item?.is_dir).length;
        const fileCount = list.length - folderCount;
        const scopeText = [
            folderCount ? `${folderCount} 个文件夹` : '',
            fileCount ? `${fileCount} 个文件` : '',
        ].filter(Boolean).join(' + ');

        modal = document.createElement('div');
        modal.className = 'scraper-prompt-modal scraper-share-modal';
        modal.innerHTML = `
            <div class="scraper-prompt-shell scraper-share-shell" role="dialog" aria-modal="true" aria-label="分享">
                <div class="scraper-prompt-title">分享</div>
                <div class="scraper-prompt-message">已选 ${list.length} 个条目（${escapeHtml(scopeText)}）· 只生成链接，不改动、不删除原文件</div>
                <div class="scraper-share-form" data-share-form>
                    <label class="scraper-share-field">
                        <span class="scraper-share-label">有效期</span>
                        <select class="scraper-input" data-share-expire>${form.expireOptions}</select>
                    </label>
                    <div class="scraper-share-field">
                        <span class="scraper-share-label">提取码</span>
                        <div class="scraper-share-modes">${modeRadios(form.mode, options)}</div>
                        <input class="scraper-input scraper-share-code${form.mode === 'custom' ? '' : ' hidden'}"
                            data-share-code maxlength="${form.codeLength}"
                            placeholder="${form.codeLength} 位字母或数字"
                            value="${escapeHtml(form.customCode)}">
                    </div>
                    <div class="scraper-share-field scraper-share-media">
                        <label class="scraper-share-toggle">
                            <input type="checkbox" data-share-media${form.media ? ' checked' : ''}>
                            <span class="scraper-share-toggle-text">带上影视信息<small>识别片名 / 年份 / TMDB，复制时一起带上</small></span>
                        </label>
                        <div class="scraper-share-media-body hidden" data-share-media-body></div>
                    </div>
                </div>
                <div class="scraper-share-result hidden" data-share-result></div>
                <div class="scraper-prompt-actions">
                    <button type="button" class="scraper-compact-btn" data-share-cancel>关闭</button>
                    <button type="button" class="scraper-compact-btn scraper-primary-soft" data-share-submit>生成链接</button>
                </div>
            </div>
        `;

        const formEl = modal.querySelector('[data-share-form]');
        const resultEl = modal.querySelector('[data-share-result]');
        const codeInput = modal.querySelector('[data-share-code]');
        const submitButton = modal.querySelector('[data-share-submit]');
        const cancelButton = modal.querySelector('[data-share-cancel]');
        const mediaToggle = modal.querySelector('[data-share-media]');
        const mediaBody = modal.querySelector('[data-share-media-body]');

        // 影视信息只用于弹窗展示和复制文案。两家网盘都不允许自定义分享标题
        // （115 的 updateshare 拒绝 share_title，夸克创建时的 title 被忽略），别指望能改网盘里的名字。
        const mediaState = {
            info: null,
            binding: null,
            busy: false,
            panelOpen: false,
            searchBusy: false,
            searched: false,
            results: [],
            query: '',
            type: 'movie',
        };

        function mediaEffective() {
            const binding = mediaState.binding || {};
            const info = mediaState.info || {};
            return {
                id: Number(binding.tmdb_id || info.tmdb_id || 0) || 0,
                title: String(binding.title || info.query || '').trim(),
                year: String(binding.year || info.year || '').trim(),
                type: String(binding.media_type || info.media_type || 'movie') === 'tv' ? 'tv' : 'movie',
            };
        }

        function mediaTitleLine() {
            const item = mediaEffective();
            if (!item.title) return '';
            const episodes = Number((mediaState.info || {}).episode_count || 0) || 0;
            const suffix = item.type === 'tv' && episodes > 0 ? ` · 共 ${episodes} 集` : '';
            return `${item.title}${item.year ? ` (${item.year})` : ''}${item.id > 0 ? ` [tmdbid-${item.id}]` : ''}${suffix}`;
        }

        function renderMediaCandidates() {
            if (mediaState.searchBusy) return '<div class="scraper-share-media-hint">搜索中…</div>';
            const results = Array.isArray(mediaState.results) ? mediaState.results : [];
            if (!results.length) {
                return mediaState.searched ? '<div class="scraper-share-media-hint">没找到，换个关键词试试</div>' : '';
            }
            return results.slice(0, 8).map((item, index) => `
                <button type="button" class="scraper-share-media-item" data-share-media-pick="${index}">
                    <span>${escapeHtml(item.title || '')}</span>
                    <small>${escapeHtml(String(item.year || ''))}${item.year ? ' · ' : ''}${item.media_type === 'tv' ? '剧集' : '电影'} · #${Number(item.id || 0)}</small>
                </button>
            `).join('');
        }

        function renderMedia() {
            if (!mediaToggle || !mediaBody) return;
            if (!mediaToggle.checked) {
                mediaBody.classList.add('hidden');
                mediaBody.innerHTML = '';
                return;
            }
            mediaBody.classList.remove('hidden');
            if (mediaState.busy) {
                mediaBody.innerHTML = '<div class="scraper-share-media-hint">正在识别影视信息…</div>';
                return;
            }
            const info = mediaState.info || {};
            const line = mediaTitleLine();
            const missing = Array.isArray(info.missing) ? info.missing : [];
            const missingHint = missing.length
                ? `缺 ${missing.slice(0, 4).map(no => `E${String(no).padStart(2, '0')}`).join('、')}${missing.length > 4 ? '…' : ''}`
                : '';
            const typeLabel = mediaEffective().type === 'tv' ? '电视剧' : '电影';
            const meta = line ? [typeLabel, missingHint].filter(Boolean).join(' · ') : '';
            const panel = mediaState.panelOpen ? `
                <div class="scraper-share-media-panel" data-share-media-panel>
                    <div class="scraper-share-media-searchrow">
                        <input class="scraper-input" data-share-media-query placeholder="输入片名或原名"
                            value="${escapeHtml(mediaState.query || info.query || '')}">
                        <select class="scraper-input scraper-share-media-type" data-share-media-type>
                            <option value="tv"${mediaState.type === 'tv' ? ' selected' : ''}>剧集</option>
                            <option value="movie"${mediaState.type === 'movie' ? ' selected' : ''}>电影</option>
                        </select>
                        <button type="button" class="scraper-compact-btn" data-share-media-go>搜索</button>
                    </div>
                    <div class="scraper-share-media-results">${renderMediaCandidates()}</div>
                </div>` : '';
            mediaBody.innerHTML = `
                <div class="scraper-share-media-line">${line ? escapeHtml(line) : '没识别到影视信息，可手动搜索绑定'}</div>
                ${meta ? `<div class="scraper-share-media-meta">${escapeHtml(meta)}</div>` : ''}
                <button type="button" class="scraper-compact-btn scraper-share-media-edit" data-share-media-search>${line ? '修改绑定' : '搜索影视'}</button>
                ${panel}
            `;
        }

        async function loadMediaInfo() {
            mediaState.busy = true;
            mediaState.info = null;
            mediaState.binding = null;
            renderMedia();
            try {
                mediaState.info = await window.MediaHubApi.postJson(
                    `/scraper/${encodeURIComponent(providerName)}/share/inspect`,
                    {
                        entries: list.map(item => ({
                            id: item.id,
                            name: item.name,
                            path: item.path,
                            is_dir: !!item.is_dir,
                        })),
                    },
                );
                const info = mediaState.info || {};
                mediaState.type = info.media_type === 'tv' ? 'tv' : 'movie';
                mediaState.query = String(info.query || '');
            } catch (error) {
                mediaState.info = null;
                toast(`识别影视信息失败：${error?.message || '未知错误'}`, {
                    tone: 'error',
                    duration: 3400,
                    placement: 'top-center',
                });
            } finally {
                mediaState.busy = false;
                renderMedia();
            }
        }

        async function searchMedia() {
            const query = String(modal.querySelector('[data-share-media-query]')?.value || '').trim();
            const type = String(modal.querySelector('[data-share-media-type]')?.value || 'movie') === 'tv' ? 'tv' : 'movie';
            if (!query) {
                toast('请输入影视名称', { tone: 'warn', duration: 2200, placement: 'top-center' });
                return;
            }
            mediaState.query = query;
            mediaState.type = type;
            mediaState.searchBusy = true;
            mediaState.searched = true;
            renderMedia();
            try {
                const params = new URLSearchParams({ q: query, media_type: type });
                const data = await window.MediaHubApi.getJson(`/tmdb/search?${params.toString()}`);
                mediaState.results = Array.isArray(data.items) ? data.items : [];
            } catch (error) {
                mediaState.results = [];
                toast(`TMDB 搜索失败：${error?.message || '未知错误'}`, {
                    tone: 'error',
                    duration: 3400,
                    placement: 'top-center',
                });
            } finally {
                mediaState.searchBusy = false;
                renderMedia();
            }
        }

        function pickMedia(index) {
            const item = (mediaState.results || [])[Number(index || 0)];
            if (!item) return;
            mediaState.binding = {
                tmdb_id: Number(item.id || 0) || 0,
                title: String(item.title || ''),
                year: String(item.year || ''),
                media_type: item.media_type === 'tv' ? 'tv' : 'movie',
            };
            mediaState.panelOpen = false;
            renderMedia();
        }

        const currentMode = () => {
            const checked = modal.querySelector('input[name="scraper-share-mode"]:checked');
            return checked ? String(checked.value || 'random') : 'random';
        };
        const syncCodeInput = () => {
            codeInput.classList.toggle('hidden', currentMode() !== 'custom');
        };
        const savePrefs = () => {
            writePrefs(providerName, {
                mode: currentMode(),
                code: currentMode() === 'custom' ? String(codeInput.value || '').trim().toUpperCase() : '',
                expire: Number(modal.querySelector('[data-share-expire]')?.value || 7),
                media: !!mediaToggle?.checked,
            });
        };
        modal.addEventListener('change', (event) => {
            if (event.target?.name === 'scraper-share-mode') syncCodeInput();
            if (event.target?.matches?.('[data-share-media]')) {
                savePrefs();
                if (event.target.checked) void loadMediaInfo();
                else renderMedia();
            }
        });

        let busy = false;
        const setBusy = (next) => {
            busy = !!next;
            submitButton.disabled = busy;
            submitButton.textContent = busy ? '生成中...' : '生成链接';
            submitButton.classList.toggle('btn-disabled', busy);
        };

        const showResult = (data) => {
            const url = String(data?.share_url || '').trim();
            const code = String(data?.receive_code || '').trim();
            const expireText = formatExpireTime(data?.expires_at);
            const mediaLine = mediaToggle?.checked ? mediaTitleLine() : '';
            formEl.classList.add('hidden');
            resultEl.classList.remove('hidden');
            submitButton.classList.add('hidden');
            cancelButton.textContent = '关闭';
            resultEl.innerHTML = `
                ${mediaLine ? `
                    <div class="scraper-share-result-label">影视信息</div>
                    <input class="scraper-input scraper-share-medialine" readonly value="${escapeHtml(mediaLine)}">
                ` : ''}
                <div class="scraper-share-result-label">分享链接</div>
                <input class="scraper-input scraper-share-link" readonly value="${escapeHtml(url)}">
                ${code ? `
                    <div class="scraper-share-result-label">提取码</div>
                    <input class="scraper-input scraper-share-codepreview" readonly value="${escapeHtml(code)}">
                ` : ''}
                <div class="scraper-share-meta">${escapeHtml(expireLabel(data?.expire_days))}${expireText ? ` · ${escapeHtml(expireText)} 到期` : ''}</div>
                <div class="scraper-share-copyrow">
                    <button type="button" class="scraper-compact-btn" data-share-copy="url">复制链接</button>
                    ${code ? '<button type="button" class="scraper-compact-btn" data-share-copy="full">复制链接 + 提取码</button>' : ''}
                    ${mediaLine ? '<button type="button" class="scraper-compact-btn scraper-primary-soft" data-share-copy="media">复制影视信息 + 链接</button>' : ''}
                </div>
            `;
        };

        const submit = async () => {
            if (busy) return;
            const expireDays = Number(modal.querySelector('[data-share-expire]')?.value || 7);
            const mode = currentMode();
            const customCode = String(codeInput.value || '').trim().toUpperCase();
            if (mode === 'custom') {
                const length = Number(options?.codeLength || 4) || 4;
                if (customCode.length !== length || !/^[A-Za-z0-9]+$/.test(customCode)) {
                    toast(`提取码需要 ${length} 位字母或数字`, { tone: 'warn', duration: 2600, placement: 'top-center' });
                    codeInput.focus();
                    return;
                }
            }
            savePrefs();
            setBusy(true);
            try {
                const data = await window.MediaHubApi.postJson(
                    `/scraper/${encodeURIComponent(providerName)}/share`,
                    {
                        entry_ids: list.map(item => item.id),
                        expire_days: expireDays,
                        code_mode: mode,
                        custom_code: mode === 'custom' ? customCode : '',
                    },
                );
                showResult(data || {});
            } catch (error) {
                toast(`生成分享失败：${error?.message || '未知错误'}`, { tone: 'error', duration: 3600, placement: 'top-center' });
            } finally {
                setBusy(false);
            }
        };

        const cleanup = () => {
            document.removeEventListener('keydown', onKeydown);
            close();
        };
        const onKeydown = (event) => {
            if (event.key === 'Escape') cleanup();
            if (event.key !== 'Enter' || event.isComposing) return;
            // 影视信息面板里的回车是「搜索」，不能冒泡成「提交分享」。
            if (event.target?.closest?.('[data-share-media-panel]')) {
                event.preventDefault();
                if (event.target.matches?.('[data-share-media-query]')) void searchMedia();
                return;
            }
            if (!submitButton.classList.contains('hidden')) {
                event.preventDefault();
                void submit();
            }
        };

        modal.addEventListener('pointerdown', (event) => {
            if (event.target === modal) cleanup();
        });
        modal.addEventListener('click', (event) => {
            if (!modal || !modal.isConnected) return;
            if (event.target.closest('[data-share-cancel]')) {
                cleanup();
                return;
            }
            if (event.target.closest('[data-share-submit]')) {
                void submit();
                return;
            }
            if (event.target.closest('[data-share-media-search]')) {
                mediaState.panelOpen = !mediaState.panelOpen;
                renderMedia();
                if (mediaState.panelOpen) {
                    setTimeout(() => modal?.querySelector('[data-share-media-query]')?.focus(), 20);
                }
                return;
            }
            if (event.target.closest('[data-share-media-go]')) {
                void searchMedia();
                return;
            }
            const mediaPick = event.target.closest('[data-share-media-pick]');
            if (mediaPick) {
                pickMedia(mediaPick.dataset.shareMediaPick);
                return;
            }
            const copyButton = event.target.closest('[data-share-copy]');
            if (copyButton) {
                const linkInput = resultEl.querySelector('.scraper-share-link');
                const codeInputEl = resultEl.querySelector('.scraper-share-codepreview');
                const mediaInputEl = resultEl.querySelector('.scraper-share-medialine');
                const url = String(linkInput?.value || '').trim();
                const code = String(codeInputEl?.value || '').trim();
                const mediaLine = String(mediaInputEl?.value || '').trim();
                const kind = copyButton.dataset.shareCopy;
                let text = url;
                if (kind === 'full' && code) {
                    text = `${url} 提取码: ${code}`;
                } else if (kind === 'media') {
                    text = [mediaLine, url, code ? `提取码：${code}` : ''].filter(Boolean).join('\n');
                }
                void copyText(text).then(ok => {
                    toast(ok ? '已复制' : '复制失败，请手动选中复制', {
                        tone: ok ? 'success' : 'warn',
                        duration: 2200,
                        placement: 'top-center',
                    });
                });
            }
        });
        document.addEventListener('keydown', onKeydown);
        document.body.appendChild(modal);
        renderMedia();
        if (form.media) void loadMediaInfo();
        setTimeout(() => {
            if (currentMode() === 'custom') codeInput.focus();
        }, 20);
        syncCodeInput();
    }

    return { open, close };
}
