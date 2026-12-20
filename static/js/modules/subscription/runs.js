/**
 * 订阅运行记录：列表 + 筛选 + 详情抽屉。
 *
 * 取代原来那条「一条全局文本时间轴」：一次订阅执行就是一条运行记录，日志行变成
 * 可筛选的事件。文本日志仍在写盘，只作为兜底入口（页面底部的「查看原始文本日志」）。
 *
 * 依赖 index.js 暴露的全局函数：showLockedModal / hideLockedModal / showToast /
 * showAppConfirm，以及 window.MediaHubApi。
 */
(function () {
    // 与文件夹监控保持一致：每页 5 条，翻页走「页码 + 游标栈」，不用 OFFSET——
    // 新记录插入时 OFFSET 会让相邻两页重复或漏行。
    const PAGE_LIMIT = 5;
    const REFRESH_THROTTLE_MS = 5000;
    const AUTO_REFRESH_MS = 15000;

    const state = {
        runs: [],
        page: 1,
        cursors: [''],
        hasMore: false,
        total: 0,
        stats: {},
        retention: { mode: 'days', days: 30 },
        loading: false,
        loaded: false,
        detailRunId: '',
        detailData: null,
        detailTab: 'overview',
        eventFilter: 'all',
        detailLoading: false,
        autoTimer: null,
        lastRefreshAt: 0,
        taskNames: new Set(),
        taskNamesLoaded: false,
    };

    function el(id) {
        return document.getElementById(id);
    }

    function esc(value) {
        return String(value ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function pad2(value) {
        return String(value).padStart(2, '0');
    }

    function parseDate(text) {
        const raw = String(text || '').trim();
        if (!raw) return null;
        const date = new Date(raw);
        return Number.isNaN(date.getTime()) ? null : date;
    }

    function formatClock(text) {
        const date = parseDate(text);
        if (!date) return String(text || '--');
        return `${pad2(date.getMonth() + 1)}-${pad2(date.getDate())} ${pad2(date.getHours())}:${pad2(date.getMinutes())}:${pad2(date.getSeconds())}`;
    }

    function formatDuration(ms) {
        const totalMs = Math.max(0, Number(ms || 0));
        if (!totalMs) return '--';
        const seconds = Math.round(totalMs / 1000);
        if (seconds < 60) return `${seconds} 秒`;
        const minutes = Math.floor(seconds / 60);
        const restSeconds = seconds % 60;
        if (minutes < 60) return restSeconds ? `${minutes} 分 ${restSeconds} 秒` : `${minutes} 分`;
        const hours = Math.floor(minutes / 60);
        const restMinutes = minutes % 60;
        return restMinutes ? `${hours} 小时 ${restMinutes} 分` : `${hours} 小时`;
    }

    function toIsoLiteral(date) {
        return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}T${pad2(date.getHours())}:${pad2(date.getMinutes())}:${pad2(date.getSeconds())}`;
    }

    function buildSince(days) {
        if (!days) return '';
        const date = new Date();
        if (Number(days) === 1) {
            date.setHours(0, 0, 0, 0);
        } else {
            date.setDate(date.getDate() - Number(days));
        }
        return toIsoLiteral(date);
    }

    function statusTone(status) {
        switch (String(status || '').toLowerCase()) {
            case 'completed':
                return 'tone-success';
            case 'failed':
                return 'tone-error';
            case 'cancelled':
            case 'interrupted':
                return 'tone-warning';
            case 'running':
                return 'tone-active';
            default:
                return 'tone-muted';
        }
    }

    /**
     * 列表主标签：跑完一次任务，用户真正想知道的是「这次有没有拿到新东西、拿到哪几集」，
     * 而不是「进程有没有报错」。「执行成功」里绝大多数其实是「跑完了但没新集」。
     */
    function outcomeOf(run) {
        const status = String(run?.status || '').toLowerCase();
        if (status === 'running') return { label: '运行中', tone: 'tone-active' };
        if (status !== 'completed') {
            return { label: run?.status_label || '已结束', tone: statusTone(status) };
        }
        const hitState = String(run?.hit_state || '').toLowerCase();
        if (hitState === 'hit') return { label: run?.hit_label || '命中', tone: 'tone-success' };
        if (hitState === 'miss') return { label: run?.hit_label || '未命中', tone: 'tone-muted' };
        return { label: run?.status_label || '执行成功', tone: 'tone-success' };
    }

    function currentFilters() {
        return {
            task: String(el('subscription-run-task-filter')?.value || '').trim(),
            status: String(el('subscription-run-status-filter')?.value || '').trim(),
            range: String(el('subscription-run-range-filter')?.value || '').trim(),
            keyword: String(el('subscription-run-keyword')?.value || '').trim(),
        };
    }

    function hasActiveFilter(filters) {
        return !!(filters.task || filters.status || filters.range || filters.keyword);
    }

    function syncFilterResetButton() {
        const button = el('subscription-run-filter-reset');
        if (!button) return;
        button.classList.toggle('hidden', !hasActiveFilter(currentFilters()));
    }

    function renderSummary() {
        const summary = el('subscription-run-summary');
        if (!summary) return;
        if (!state.loaded) {
            summary.innerText = '正在读取运行记录…';
            return;
        }
        if (!state.total) {
            summary.innerText = '暂无运行记录；任务跑过一次后，这里会按次列出结果。';
            return;
        }
        const parts = [`共 ${state.total} 次运行`];
        if (state.stats.hit) parts.push(`命中 ${state.stats.hit}`);
        if (state.stats.miss) parts.push(`未命中 ${state.stats.miss}`);
        if (state.stats.attention) parts.push(`需处理 ${state.stats.attention}`);
        if (state.stats.running) parts.push(`运行中 ${state.stats.running}`);
        parts.push(
            String(state.retention?.mode || '') === 'longterm'
                ? '长期保留'
                : `保留 ${Number(state.retention?.days || 0) || 30} 天`
        );
        summary.innerText = parts.join(' · ');
    }

    function renderRunRow(run) {
        const counters = run.counters || {};
        const outcome = outcomeOf(run);
        const metaParts = [formatClock(run.started_at)];
        if (run.status === 'running') {
            metaParts.push('进行中');
        } else {
            metaParts.push(`用时 ${formatDuration(run.duration_ms)}`);
        }
        if (counters.failed) metaParts.push(`失败 ${counters.failed}`);
        const hint = String(run.error_text || '').trim();
        const hintHtml = hint
            ? `<span class="monitor-run-result tone-error">${esc(hint.slice(0, 160))}</span>`
            : '';
        return `
            <button type="button" class="monitor-run-row" onclick="openSubscriptionRunDetail('${esc(run.id)}')">
                <span class="monitor-run-main">
                    <span class="monitor-run-title">${esc(run.task_name || '未知任务')} <i>·</i> ${esc(run.media_type === 'tv' ? '剧集' : '电影')}</span>
                    <span class="monitor-run-meta">${esc(metaParts.join(' · '))}</span>
                    ${hintHtml}
                </span>
                <span class="monitor-run-side">
                    <span class="monitor-run-status ${outcome.tone}">${esc(outcome.label)}</span>
                    <span class="monitor-run-kind-chip">${esc(run.trigger_label || '--')}</span>
                </span>
            </button>
        `;
    }

    function renderList() {
        const box = el('subscription-run-list');
        if (!box) return;
        if (!state.runs.length) {
            box.innerHTML = state.loading
                ? '<div class="monitor-run-empty">正在读取运行记录…</div>'
                : '<div class="monitor-run-empty">还没有运行记录。任务执行过一次后，这里会出现它的结果、耗时和失败原因。</div>';
        } else {
            box.innerHTML = state.runs.map(renderRunRow).join('');
        }
        renderPagination();
        renderSummary();
        syncFilterResetButton();
        syncTaskFilterOptions();
    }

    /** 顶栏与底部两处分页同步：页码取当前页，按钮可用态按前后是否有内容。 */
    function renderPagination() {
        const hasRuns = state.runs.length > 0;
        const previous = [el('subscription-run-prev'), el('subscription-run-prev-bottom')];
        const next = [el('subscription-run-next'), el('subscription-run-next-bottom')];
        const labels = [el('subscription-run-page-label'), el('subscription-run-page-label-bottom')];
        labels.forEach((node) => {
            if (node) node.innerText = `第 ${state.page} 页`;
        });
        previous.forEach((node) => {
            if (node) node.disabled = state.loading || state.page <= 1;
        });
        next.forEach((node) => {
            if (node) node.disabled = state.loading || !state.hasMore;
        });
        const bottom = el('subscription-run-pagination-bottom');
        if (bottom) bottom.classList.toggle('hidden', !hasRuns);
    }

    function syncTaskFilterOptions() {
        const select = el('subscription-run-task-filter');
        if (!select) return;
        const current = String(select.value || '');
        const names = new Set(state.taskNames);
        state.runs.forEach((run) => {
            const name = String(run.task_name || '').trim();
            if (name) names.add(name);
        });
        if (!names.size) return;
        const options = ['<option value="">全部订阅任务</option>'].concat(
            Array.from(names).sort().map((name) => `<option value="${esc(name)}">${esc(name)}</option>`)
        );
        const nextHtml = options.join('');
        if (select.dataset.optionKey === nextHtml) return;
        select.dataset.optionKey = nextHtml;
        select.innerHTML = nextHtml;
        if (current) select.value = current;
    }

    async function ensureTaskFilterOptions() {
        if (state.taskNamesLoaded) return;
        state.taskNamesLoaded = true;
        try {
            const data = await window.MediaHubApi.getJson('/subscription/status?compact=1');
            const tasks = Array.isArray(data?.tasks) ? data.tasks : [];
            tasks.forEach((task) => {
                const name = String(task?.name || '').trim();
                if (name) state.taskNames.add(name);
            });
            syncTaskFilterOptions();
        } catch (error) {
            // 任务列表拉不到不影响运行记录本身，下次进页面再试。
            state.taskNamesLoaded = false;
        }
    }

    async function fetchRuns({ reset = false, page = null } = {}) {
        if (state.loading) return;
        const targetPage = reset ? 1 : Number(page || state.page + 1);
        if (targetPage < 1) return;
        if (!reset && targetPage > state.page && !state.hasMore) return;
        const cursor = reset ? '' : String(state.cursors[targetPage - 1] || '');
        state.loading = true;
        renderList();
        const filters = currentFilters();
        const params = new URLSearchParams();
        if (filters.task) params.set('task', filters.task);
        if (filters.status) params.set('status', filters.status);
        if (filters.keyword) params.set('q', filters.keyword);
        const since = buildSince(filters.range);
        if (since) params.set('since', since);
        if (cursor) params.set('cursor', cursor);
        params.set('limit', String(PAGE_LIMIT));
        try {
            const data = await window.MediaHubApi.getJson(`/subscription/runs?${params.toString()}`);
            const incoming = Array.isArray(data?.runs) ? data.runs : [];
            if (reset) state.cursors = [''];
            state.runs = incoming;
            state.page = targetPage;
            state.cursors[targetPage] = String(data?.next_cursor || '');
            state.hasMore = !!data?.has_more;
            state.total = Number(data?.total || 0) || 0;
            state.stats = data?.stats || {};
            state.retention = normalizeRetention(data?.retention, data?.retention_days);
            state.loaded = true;
        } catch (error) {
            if (reset) {
                state.runs = [];
                state.hasMore = false;
                state.page = 1;
                state.cursors = [''];
            }
            window.showToast?.('读取运行记录失败，请稍后重试', { tone: 'warn', placement: 'top-center' });
        } finally {
            state.loading = false;
            state.lastRefreshAt = Date.now();
            renderList();
        }
    }

    function normalizeRetention(retention, fallbackDays) {
        const item = retention && typeof retention === 'object' ? retention : {};
        const mode = String(item.mode || '').toLowerCase() === 'longterm' ? 'longterm' : 'days';
        const days = Math.max(1, Math.min(3650, Number(item.days || fallbackDays || 30) || 30));
        return { mode, days };
    }

    function refreshSubscriptionRuns({ reset = true } = {}) {
        return fetchRuns({ reset });
    }

    function loadSubscriptionRunPage(direction) {
        const nextPage = state.page + (Number(direction) < 0 ? -1 : 1);
        if (state.loading || nextPage < 1) return undefined;
        if (Number(direction) > 0 && !state.hasMore) return undefined;
        return fetchRuns({ page: nextPage });
    }

    function applySubscriptionRunFilters() {
        void fetchRuns({ reset: true });
    }

    function resetSubscriptionRunFilters() {
        ['subscription-run-task-filter', 'subscription-run-status-filter', 'subscription-run-range-filter'].forEach((id) => {
            const node = el(id);
            if (node) node.value = '';
        });
        const keyword = el('subscription-run-keyword');
        if (keyword) keyword.value = '';
        void fetchRuns({ reset: true });
    }

    function scheduleSubscriptionRunsRefresh() {
        const now = Date.now();
        if (now - state.lastRefreshAt < REFRESH_THROTTLE_MS) return;
        // 有详情弹窗时不动列表，避免把用户正在看的位置刷掉；翻到第 2 页以后也不自动回到第 1 页。
        if (state.detailRunId || state.page > 1) return;
        void fetchRuns({ reset: true });
    }

    function pageVisible() {
        const panel = el('page-subscription');
        return !!panel && !panel.classList.contains('hidden');
    }

    function startAutoRefresh() {
        if (state.autoTimer) return;
        state.autoTimer = window.setInterval(() => {
            if (document.hidden || !pageVisible()) return;
            if (state.detailRunId || state.loading) return;
            if (state.page > 1) return;
            if (Date.now() - state.lastRefreshAt < REFRESH_THROTTLE_MS) return;
            void fetchRuns({ reset: true });
        }, AUTO_REFRESH_MS);
    }

    function startFromPage() {
        startAutoRefresh();
        void ensureTaskFilterOptions();
        // 首次进入必拉；从别的页面切回来时，距上次拉取超过 30 秒也补一次。
        const stale = Date.now() - state.lastRefreshAt > 30000;
        if (!state.loaded || stale) void fetchRuns({ reset: true });
    }

    /* ---------- 详情 ---------- */

    function detailTabs(data) {
        const eventCount = Number(data?.event_total || 0);
        return [
            { key: 'overview', label: '概要' },
            { key: 'events', label: `事件 ${eventCount}` },
            { key: 'raw', label: '原始输出' },
        ];
    }

    function renderDetailTabs() {
        const box = el('subscription-run-modal-tabs');
        if (!box) return;
        const tabs = detailTabs(state.detailData);
        box.innerHTML = tabs
            .map(
                (tab) =>
                    `<button type="button" role="tab" class="monitor-run-tab ${state.detailTab === tab.key ? 'is-active' : ''}" aria-selected="${state.detailTab === tab.key}" onclick="switchSubscriptionRunTab('${tab.key}')">${esc(tab.label)}</button>`
            )
            .join('');
    }

    function switchSubscriptionRunTab(tab) {
        state.detailTab = tab;
        renderDetail();
    }

    function eventHasIssue(event) {
        const level = String(event?.level || '').toLowerCase();
        return level === 'warn' || level === 'error';
    }

    function eventTone(level, title) {
        const normalizedLevel = String(level || 'info').toLowerCase();
        if (normalizedLevel === 'error') return 'is-error';
        if (normalizedLevel === 'warn') return 'is-warn';
        const text = String(title || '');
        if (/(未命中|失败|错误|异常|超时|跳过|无法|未找到)/.test(text)) return '';
        if (/(导入成功|已移动命中文件|已触发监控精准刷新|已原地改名|执行成功|本轮新增\s*\d+\s*集|已完成|已写入)/.test(text)) {
            return 'is-success';
        }
        return '';
    }

    /** 把日志里「键: 值 | 键: 值」拆成可换行对齐的字段；普通句子返回 null。 */
    function splitLogFields(text) {
        const raw = String(text || '').trim();
        if (!raw) return null;
        const parsePart = (part) => {
            const match = part.match(/^([^:：|]{1,20})[:：]\s*(.+)$/);
            if (!match) return { value: part };
            const key = match[1].trim();
            if (!key || /^https?$/i.test(key) || /^\d+$/.test(key)) return { value: part };
            return { key, value: match[2].trim() };
        };
        const parts = raw.split(/\s*\|\s*/).map((part) => part.trim()).filter(Boolean);
        if (parts.length > 1) {
            const fields = parts.map(parsePart);
            if (fields.some((field) => field.key)) return fields;
        }
        const single = parsePart(raw);
        if (single.key && single.key.length <= 12 && single.value) return [single];
        return null;
    }

    /** 原始日志结构：━━【订阅开始 | 任务 | 触发】━━、·· 分节 ··、普通字段行。 */
    function parseLogEvent(event) {
        const raw = String(event?.title || '').trim();
        const level = String(event?.level || '').toLowerCase();
        const divider = raw.match(/^[━─—=~\-·\s]*【(.+?)】[━─—=~\-·\s]*$/);
        if (divider) {
            const parts = divider[1].split('|').map((part) => part.trim()).filter(Boolean);
            return { kind: 'divider', parts: parts.length ? parts : [divider[1].trim()] };
        }
        const marker = raw.match(/^[·•]{1,3}\s*(.+?)\s*[·•]{1,3}$/);
        if (marker) return { kind: 'marker', title: marker[1].trim() };
        if (level === 'task-divider' || level === 'section-divider') {
            return { kind: 'marker', title: raw || '分节' };
        }
        return { kind: 'line', raw };
    }

    function dividerTone(parts) {
        const text = Array.isArray(parts) ? parts.join(' ') : '';
        if (/执行失败/.test(text)) return 'is-error';
        if (/已中断|异常/.test(text)) return 'is-warn';
        if (/执行成功/.test(text)) return 'is-success';
        return '';
    }

    function renderStageTimeline(timeline) {
        const stages = Array.isArray(timeline) ? timeline : [];
        if (!stages.length) return '<p class="monitor-run-simple-meta">这次运行没有分阶段记录。</p>';
        const maxDuration = stages.reduce((max, item) => Math.max(max, Number(item.duration_ms || 0)), 0) || 1;
        return `
            <div class="subscription-stage-timeline">
                ${stages
                    .map((stage) => {
                        const width = Math.max(4, Math.round((Number(stage.duration_ms || 0) / maxDuration) * 100));
                        const tone = stage.errors ? 'is-error' : stage.warnings ? 'is-warn' : '';
                        const extra = [
                            `${stage.count} 条`,
                            stage.errors ? `错误 ${stage.errors}` : '',
                            stage.warnings ? `警告 ${stage.warnings}` : '',
                        ]
                            .filter(Boolean)
                            .join(' · ');
                        return `
                            <div class="subscription-stage-row ${tone}">
                                <span class="subscription-stage-label">${esc(stage.label)}</span>
                                <span class="subscription-stage-bar"><span style="width:${width}%"></span></span>
                                <span class="subscription-stage-meta">${esc(extra)} · ${esc(formatDuration(stage.duration_ms))}</span>
                            </div>
                        `;
                    })
                    .join('')}
            </div>
        `;
    }

    function renderOverview(data) {
        const run = data?.run || {};
        const counters = data?.counters || {};
        const outcome = outcomeOf(run);
        const errorLine = String(run.error_text || '').trim();
        const unit = run.media_type === 'tv' ? '集' : '部';
        const hitCount = Number(run.hit_count || 0);
        const hitText = hitCount > 0 ? `${hitCount} ${unit}` : '—';
        const hitEpisodes = String(run.hit_episodes || '').trim();
        const statusLine =
            run.status === 'completed' && run.status_label
                ? `执行状态：${run.status_label}`
                : '';
        const metrics = [
            { label: `命中${unit}`, value: hitText, hint: hitEpisodes, tone: hitCount > 0 ? 'is-accent' : '' },
            { label: '入库事件', value: Number(counters.imported || 0), hint: '', tone: '' },
            { label: '导入失败', value: Number(counters.failed || 0), hint: '', tone: Number(counters.failed || 0) > 0 ? 'is-error' : '' },
            { label: '错误日志', value: Number(counters.errors || 0), hint: '', tone: Number(counters.errors || 0) > 0 ? 'is-error' : '' },
            { label: '警告日志', value: Number(counters.warnings || 0), hint: '', tone: Number(counters.warnings || 0) > 0 ? 'is-warn' : '' },
            { label: '总用时', value: formatDuration(run.duration_ms), hint: '', tone: '' },
        ];
        return `
            <div class="subscription-overview">
                <section class="subscription-overview-hero ${outcome.tone}">
                    <div class="subscription-overview-hero-main">
                        <span class="subscription-overview-outcome">${esc(outcome.label)}</span>
                        ${statusLine && String(run.hit_state || '') ? `<span class="subscription-overview-status">${esc(statusLine)}</span>` : ''}
                        ${hitEpisodes ? `<span class="subscription-overview-episodes">${esc(hitEpisodes)}</span>` : ''}
                    </div>
                    <div class="subscription-overview-hero-meta">
                        <span>触发 ${esc(run.trigger_label || '--')}</span>
                        <span>${esc(formatClock(run.started_at))}</span>
                    </div>
                    ${errorLine ? `<p class="subscription-overview-error">失败原因：${esc(errorLine)}</p>` : ''}
                </section>
                <dl class="subscription-metric-grid">
                    ${metrics
                        .map(
                            (item) => `
                                <div class="subscription-metric-card ${item.tone}">
                                    <dt>${esc(item.label)}</dt>
                                    <dd>${esc(item.value)}</dd>
                                    ${item.hint ? `<span class="subscription-metric-hint">${esc(item.hint)}</span>` : ''}
                                </div>
                            `
                        )
                        .join('')}
                </dl>
                <section class="subscription-stage-card">
                    <div class="subscription-stage-card-head">
                        <h4>阶段时间线</h4>
                        <span>按该阶段首末日志的时间差估算</span>
                    </div>
                    ${renderStageTimeline(data?.timeline)}
                </section>
            </div>
        `;
    }

    function renderLogEvent(event) {
        const level = String(event?.level || 'info').toLowerCase();
        const parsed = parseLogEvent(event);
        const time = formatClock(event.created_at).split(' ')[1] || '';
        if (parsed.kind === 'divider') {
            const tone = dividerTone(parsed.parts);
            return `
                <div class="subscription-log-divider ${tone}">
                    <span class="subscription-log-time">${esc(time)}</span>
                    <div class="subscription-log-divider-body">
                        <span class="subscription-log-divider-title">${esc(parsed.parts[0] || '')}</span>
                        ${parsed.parts
                            .slice(1)
                            .map((part) => `<span class="subscription-log-tag">${esc(part)}</span>`)
                            .join('')}
                    </div>
                </div>
            `;
        }
        if (parsed.kind === 'marker') {
            return `
                <div class="subscription-log-marker">
                    <span class="subscription-log-time">${esc(time)}</span>
                    <div class="subscription-log-marker-body">
                        <span>${esc(parsed.title)}</span>
                        <i class="subscription-log-marker-line" aria-hidden="true"></i>
                    </div>
                </div>
            `;
        }
        const rawTitle = parsed.raw || '';
        const fields = splitLogFields(rawTitle);
        const body = fields
            ? `<div class="subscription-log-fields">${fields
                  .map((field) =>
                      field.key
                          ? `<span class="subscription-log-field"><span class="subscription-log-kv-key">${esc(field.key)}</span><span class="subscription-log-kv-value">${esc(field.value)}</span></span>`
                          : `<span class="subscription-log-field"><span class="subscription-log-kv-value">${esc(field.value)}</span></span>`
                  )
                  .join('')}</div>`
            : `<div class="subscription-log-text">${esc(rawTitle)}</div>`;
        const tone = eventTone(level, rawTitle);
        const stageLabel = String(event?.stage_label || '').trim();
        const stageChip = stageLabel && stageLabel !== '其他'
            ? `<span class="subscription-event-stage">${esc(stageLabel)}</span>`
            : '';
        return `
            <div class="subscription-log-row ${tone}">
                <span class="subscription-log-time">${esc(time)}</span>
                <span class="subscription-log-dot" aria-hidden="true"></span>
                <div class="subscription-log-card ${tone}">
                    ${stageChip}
                    <div class="subscription-log-main">${body}</div>
                </div>
            </div>
        `;
    }

    function renderEvents(data) {
        const events = Array.isArray(data?.events) ? data.events : [];
        if (!events.length) return '<div class="monitor-run-empty">这次运行没有留下事件。</div>';
        const issueCount = events.filter(eventHasIssue).length;
        const filter = state.eventFilter === 'issues' && issueCount > 0 ? 'issues' : 'all';
        const visible = filter === 'issues' ? events.filter(eventHasIssue) : events;
        const rows = visible.map(renderLogEvent).join('');
        const truncated = data?.event_truncated
            ? `<p class="monitor-run-simple-meta">仅显示前 ${events.length} 条，共 ${Number(data.event_total || 0)} 条。</p>`
            : '';
        return `
            <div class="subscription-event-toolbar">
                <div class="subscription-event-summary">
                    <span><strong>${events.length}</strong> 条事件</span>
                    ${
                        issueCount
                            ? `<span class="subscription-event-summary-warn">警告 / 错误 <strong>${issueCount}</strong></span>`
                            : '<span>没有警告或错误</span>'
                    }
                </div>
                <div class="subscription-event-filters" role="group" aria-label="筛选事件">
                    <button type="button" class="subscription-event-filter ${filter === 'all' ? 'is-active' : ''}" onclick="setSubscriptionEventFilter('all')">全部</button>
                    <button type="button" class="subscription-event-filter ${filter === 'issues' ? 'is-active' : ''}" onclick="setSubscriptionEventFilter('issues')" ${issueCount ? '' : 'disabled'}>仅看问题${issueCount ? ` ${issueCount}` : ''}</button>
                </div>
            </div>
            <div class="subscription-event-list">${rows}</div>
            ${truncated}
        `;
    }

    function setSubscriptionEventFilter(filter) {
        state.eventFilter = filter === 'issues' ? 'issues' : 'all';
        renderDetail();
    }

    function renderRaw(data) {
        const events = Array.isArray(data?.events) ? data.events : [];
        const lines = events.map((event) => {
            const stamp = String(event.created_at || '').replace('T', ' ');
            const level = String(event.level || 'info').toUpperCase();
            const prefix = level === 'INFO' || level === 'TASK-DIVIDER' || level === 'SECTION-DIVIDER' ? '' : `[${level}] `;
            return `${stamp} ${prefix}${event.title || ''}`;
        });
        return `<pre class="subscription-run-raw">${esc(lines.join('\n') || '没有可显示的原始输出')}</pre>`;
    }

    function renderDetail() {
        const body = el('subscription-run-modal-body');
        const title = el('subscription-run-modal-title');
        const meta = el('subscription-run-modal-meta');
        if (!body) return;
        renderDetailTabs();
        if (!state.detailData) {
            body.innerHTML = `<div class="monitor-run-empty">${state.detailLoading ? '正在读取运行详情…' : '运行记录已不存在，可能已被清理。'}</div>`;
            if (title) title.innerText = '运行记录';
            if (meta) meta.innerText = '';
            return;
        }
        const run = state.detailData.run || {};
        if (title) title.innerText = `${run.task_name || '未知任务'} · ${outcomeOf(run).label}`;
        if (meta) {
            meta.innerText = [
                formatClock(run.started_at),
                `用时 ${formatDuration(run.duration_ms)}`,
                `触发 ${run.trigger_label || '--'}`,
                `ID ${run.id || ''}`,
            ].join(' · ');
        }
        if (state.detailTab === 'events') body.innerHTML = renderEvents(state.detailData);
        else if (state.detailTab === 'raw') body.innerHTML = renderRaw(state.detailData);
        else body.innerHTML = renderOverview(state.detailData);
    }

    async function refreshSubscriptionRunDetail() {
        if (!state.detailRunId) return;
        state.detailLoading = true;
        renderDetail();
        try {
            state.detailData = await window.MediaHubApi.getJson(`/subscription/runs/${encodeURIComponent(state.detailRunId)}`);
        } catch (error) {
            state.detailData = null;
        } finally {
            state.detailLoading = false;
            renderDetail();
        }
    }

    function openSubscriptionRunDetail(runId) {
        const normalized = String(runId || '').trim();
        if (!normalized) return;
        state.detailRunId = normalized;
        state.detailData = null;
        state.detailTab = 'overview';
        state.eventFilter = 'all';
        window.showLockedModal('subscription-run-modal');
        void refreshSubscriptionRunDetail();
    }

    function closeSubscriptionRunDetail() {
        state.detailRunId = '';
        state.detailData = null;
        window.hideLockedModal('subscription-run-modal');
    }

    /* ---------- 兜底：原始文本日志 ---------- */

    async function openSubscriptionLegacyLogs() {
        window.showLockedModal('subscription-legacy-log-modal');
        await loadSubscriptionLegacyLogs();
    }

    async function loadSubscriptionLegacyLogs() {
        const body = el('subscription-legacy-log-body');
        const status = el('subscription-legacy-log-status');
        if (body) body.innerText = '正在加载…';
        if (status) status.innerText = '';
        try {
            // 兜底入口只承诺「最近几次运行」：翻更早的历史走运行记录（结构化、可分页），
            // 而这里依赖的旧接口每次都要全量解析日志文件，不适合反复翻页。
            const data = await window.MediaHubApi.getJson('/subscription/logs?limit=3');
            const logs = Array.isArray(data?.logs) ? data.logs : [];
            const blocks = Number(data?.task_block_count || 0);
            if (body) body.innerText = logs.length ? logs.map((item) => item.text || '').join('\n') : '暂无文本日志。';
            if (status) {
                status.innerText = logs.length
                    ? `最近 ${blocks || 1} 次运行 · ${logs.length} 行；更早的内容请用上方「运行记录」`
                    : '';
            }
        } catch (error) {
            if (body) body.innerText = '读取文本日志失败。';
        }
    }

    function closeSubscriptionLegacyLogs() {
        window.hideLockedModal('subscription-legacy-log-modal');
    }

    async function clearSubscriptionLegacyLogs() {
        if (!(await window.showAppConfirm('将清空文本日志（含轮转备份），运行记录不受影响。是否继续？', { title: '清空文本日志', confirmText: '清空', tone: 'warn' }))) return;
        try {
            await window.MediaHubApi.postJson('/subscription/logs/clear');
            await loadSubscriptionLegacyLogs();
            window.showToast?.('文本日志已清空', { tone: 'success', placement: 'top-center' });
        } catch (error) {
            window.showToast?.('清空文本日志失败', { tone: 'warn', placement: 'top-center' });
        }
    }

    /* ---------- 记录管理：保留策略 + 手动清理 ---------- */

    function setRetentionResult(text, isError = false) {
        const node = el('subscription-run-retention-result');
        if (!node) return;
        node.innerText = text || '';
        node.classList.toggle('is-error', !!isError);
    }

    function retentionDaysFromInput() {
        const raw = Number(el('subscription-run-retention-days-input')?.value || 0);
        return Math.max(1, Math.min(3650, raw || Number(state.retention?.days || 0) || 30));
    }

    function syncSubscriptionRunRetentionUI() {
        const useDays = !!el('subscription-run-retention-days')?.checked;
        el('subscription-run-retention-days-wrap')?.classList.toggle('is-disabled', !useDays);
        const input = el('subscription-run-retention-days-input');
        if (input) input.disabled = !useDays;
    }

    function openSubscriptionRunRetention() {
        const policy = normalizeRetention(state.retention);
        const longterm = el('subscription-run-retention-longterm');
        const daysRadio = el('subscription-run-retention-days');
        const input = el('subscription-run-retention-days-input');
        if (longterm) longterm.checked = policy.mode === 'longterm';
        if (daysRadio) daysRadio.checked = policy.mode !== 'longterm';
        if (input) input.value = String(policy.days);
        setRetentionResult('');
        syncSubscriptionRunRetentionUI();
        window.showLockedModal('subscription-run-retention-modal');
    }

    function closeSubscriptionRunRetention() {
        window.hideLockedModal('subscription-run-retention-modal');
    }

    async function saveSubscriptionRunRetention() {
        const mode = el('subscription-run-retention-longterm')?.checked ? 'longterm' : 'days';
        const days = retentionDaysFromInput();
        try {
            const data = await window.MediaHubApi.postJson('/subscription/runs/retention', { mode, days });
            state.retention = normalizeRetention(data?.retention, days);
            renderSummary();
            setRetentionResult(
                state.retention.mode === 'longterm'
                    ? '已保存：长期保留，系统不再自动清理。'
                    : `已保存：保留最近 ${state.retention.days} 天的已结束记录。`
            );
            window.showToast?.('保留策略已保存', { tone: 'success', placement: 'top-center' });
        } catch (error) {
            setRetentionResult('保存失败，请稍后重试。', true);
        }
    }

    async function previewSubscriptionRunCleanup() {
        const days = retentionDaysFromInput();
        try {
            const data = await window.MediaHubApi.postJson('/subscription/runs/cleanup', {
                scope: 'expired',
                days,
                preview: true,
            });
            const count = Number(data?.count || 0);
            setRetentionResult(
                count
                    ? `按保留 ${days} 天计算，有 ${count} 条已结束记录会被清理。`
                    : `按保留 ${days} 天计算，没有过期记录。`
            );
        } catch (error) {
            setRetentionResult('预览失败，请稍后重试。', true);
        }
    }

    async function runSubscriptionRunCleanup() {
        const days = retentionDaysFromInput();
        const confirmed = await window.showAppConfirm(
            `将删除 ${days} 天前的已结束运行记录（运行中的会保留），订阅任务和媒体文件不受影响。是否继续？`,
            { title: '清理过期记录', confirmText: '清理', tone: 'warn' }
        );
        if (!confirmed) return;
        try {
            const data = await window.MediaHubApi.postJson('/subscription/runs/cleanup', { scope: 'expired', days });
            const deleted = Number(data?.deleted || 0);
            setRetentionResult(deleted ? `已清理 ${deleted} 条过期记录。` : `没有 ${days} 天前的过期记录。`);
            window.showToast?.(deleted ? `已清理 ${deleted} 条运行记录` : '没有过期记录', {
                tone: 'success',
                placement: 'top-center',
            });
            if (deleted) await fetchRuns({ reset: true });
        } catch (error) {
            setRetentionResult('清理失败，请稍后重试。', true);
        }
    }

    async function runSubscriptionRunCleanupAll() {
        const confirmed = await window.showAppConfirm(
            '将删除全部已结束的运行记录（运行中的会保留），订阅任务和媒体文件不受影响。是否继续？',
            { title: '清除全部已结束记录', confirmText: '全部清除', tone: 'warn' }
        );
        if (!confirmed) return;
        try {
            const data = await window.MediaHubApi.postJson('/subscription/runs/cleanup', { scope: 'all_finished' });
            const deleted = Number(data?.deleted || 0);
            setRetentionResult(deleted ? `已清除 ${deleted} 条已结束记录。` : '没有可清除的已结束记录。');
            window.showToast?.(`已清除 ${deleted} 条运行记录`, { tone: 'success', placement: 'top-center' });
            await fetchRuns({ reset: true });
        } catch (error) {
            setRetentionResult('清除失败，请稍后重试。', true);
        }
    }

    /* ---------- 清空运行记录 ---------- */

    /** 删除一条后原地移除，不整表重拉——否则翻到第 3 页删一条会被弹回顶部。 */
    function removeRunLocally(run) {
        const status = String(run.status || '').toLowerCase();
        state.runs = state.runs.filter((item) => item.id !== run.id);
        state.total = Math.max(0, state.total - 1);
        const stats = { ...(state.stats || {}) };
        if (status === 'completed') {
            stats.completed = Math.max(0, Number(stats.completed || 0) - 1);
            const hitState = String(run.hit_state || '').toLowerCase();
            if (hitState === 'hit') stats.hit = Math.max(0, Number(stats.hit || 0) - 1);
            else if (hitState === 'miss') stats.miss = Math.max(0, Number(stats.miss || 0) - 1);
        } else if (status === 'running') {
            stats.running = Math.max(0, Number(stats.running || 0) - 1);
        } else {
            stats.attention = Math.max(0, Number(stats.attention || 0) - 1);
        }
        state.stats = stats;
        renderList();
        // 当前页被删空：后面还有就补同一页（游标指向本页起点），否则退回上一页。
        if (!state.runs.length) {
            if (state.hasMore) void fetchRuns({ page: state.page });
            else if (state.page > 1) void fetchRuns({ page: state.page - 1 });
        }
    }

    async function deleteSubscriptionRun() {
        const run = state.detailData?.run || {};
        const runId = String(run.id || state.detailRunId || '').trim();
        if (!runId) return;
        if (String(run.status || '').toLowerCase() === 'running') {
            window.showToast?.('运行中的记录还不能删，等这次跑完再来', { tone: 'warn', placement: 'top-center' });
            return;
        }
        const label = run.task_name ? `「${run.task_name}」` : '';
        const when = run.started_at ? ` ${formatClock(run.started_at)} ` : '';
        const confirmed = await window.showAppConfirm(
            `将删除${label}${when}这条运行记录，订阅任务与已入库的媒体文件都不受影响。是否继续？`,
            { title: '删除运行记录', confirmText: '删除', tone: 'warn' }
        );
        if (!confirmed) return;
        try {
            await window.MediaHubApi.postJson('/subscription/runs/delete', { id: runId });
            closeSubscriptionRunDetail();
            removeRunLocally(run);
            window.showToast?.('已删除该条运行记录', { tone: 'success', placement: 'top-center' });
        } catch (error) {
            window.showToast?.('删除失败，请稍后重试', { tone: 'warn', placement: 'top-center' });
        }
    }

    async function clearSubscriptionRuns() {
        const filters = currentFilters();
        const scopeText = filters.task ? `「${filters.task}」的` : '全部任务的';
        // 后端只按任务范围删除，状态/时间/关键词筛选不参与——不写清楚会被当成「只删筛出来的」。
        const narrowNote =
            filters.status || filters.range || filters.keyword
                ? '注意：只按任务范围清空，状态/时间/关键词筛选不会缩小删除范围。'
                : '';
        const confirmed = await window.showAppConfirm(
            `将删除${scopeText}已结束运行记录（运行中的会保留），磁盘上的媒体文件不受影响。${narrowNote}是否继续？`,
            { title: '清空运行记录', confirmText: '清空记录', tone: 'warn' }
        );
        if (!confirmed) return;
        try {
            const data = await window.MediaHubApi.postJson('/subscription/runs/delete', {
                scope: 'finished',
                task_name: filters.task,
            });
            window.showToast?.(`已删除 ${Number(data?.deleted || 0)} 条运行记录`, { tone: 'success', placement: 'top-center' });
            await fetchRuns({ reset: true });
        } catch (error) {
            window.showToast?.('清空运行记录失败，请稍后重试', { tone: 'warn', placement: 'top-center' });
        }
    }

    window.refreshSubscriptionRuns = refreshSubscriptionRuns;
    window.loadSubscriptionRunPage = loadSubscriptionRunPage;
    window.applySubscriptionRunFilters = applySubscriptionRunFilters;
    window.resetSubscriptionRunFilters = resetSubscriptionRunFilters;
    window.scheduleSubscriptionRunsRefresh = scheduleSubscriptionRunsRefresh;
    window.openSubscriptionRunDetail = openSubscriptionRunDetail;
    window.closeSubscriptionRunDetail = closeSubscriptionRunDetail;
    window.refreshSubscriptionRunDetail = refreshSubscriptionRunDetail;
    window.switchSubscriptionRunTab = switchSubscriptionRunTab;
    window.setSubscriptionEventFilter = setSubscriptionEventFilter;
    window.openSubscriptionLegacyLogs = openSubscriptionLegacyLogs;
    window.closeSubscriptionLegacyLogs = closeSubscriptionLegacyLogs;
    window.clearSubscriptionLegacyLogs = clearSubscriptionLegacyLogs;
    window.clearSubscriptionRuns = clearSubscriptionRuns;
    window.deleteSubscriptionRun = deleteSubscriptionRun;
    window.openSubscriptionRunRetention = openSubscriptionRunRetention;
    window.closeSubscriptionRunRetention = closeSubscriptionRunRetention;
    window.syncSubscriptionRunRetentionUI = syncSubscriptionRunRetentionUI;
    window.saveSubscriptionRunRetention = saveSubscriptionRunRetention;
    window.previewSubscriptionRunCleanup = previewSubscriptionRunCleanup;
    window.runSubscriptionRunCleanup = runSubscriptionRunCleanup;
    window.runSubscriptionRunCleanupAll = runSubscriptionRunCleanupAll;
    window.startSubscriptionRunsModule = startFromPage;
})();
