        let isRunning = false;
        let monitorState = { running: false, current_task: '', tasks: [], logs: [], log_segments: [], log_segment_total: 0, log_segment_has_more: false, runs: [], run_page: 1, run_has_more: false, run_next_cursor: '', run_retention: { mode: 'longterm', days: 30 }, summary: { step: '空闲', detail: '等待监控任务' }, queued: [], next_runs: {}, change_counts: {} };
        let subscriptionState = { running: false, current_task: '', tasks: [], logs: [], summary: { step: '空闲', detail: '等待订阅任务' }, queued: [], next_runs: {} };
        let sign115State = {
            enabled: false,
            cron_time: '09:00',
            next_run: '',
            running: false,
            state: 'idle',
            message: '尚未检查签到状态',
            signed_today: null,
            reward_leaf: 0,
            balance_leaf: null,
            last_checked_at: '',
            last_sign_at: '',
            last_trigger: ''
        };
        let cookieHealthState = {
            '115': { configured: false, state: 'missing', message: '未配置 115 Cookie', last_checked_at: '', last_success_at: '', trigger: '', fail_count: 0 },
            quark: { configured: false, state: 'missing', message: '未配置 Quark Cookie', last_checked_at: '', last_success_at: '', trigger: '', fail_count: 0 }
        };
        let cookieHealthCheckBusy = false;
        let resourceState = { sources: [], quick_links: [], favorite_dirs: { '115': [], quark: [] }, items: [], jobs: [], active_jobs: [], job_counts: {}, job_pagination: {}, channel_sections: [], channel_profiles: {}, subscription_channel_support: {}, search_sections: [], last_syncs: {}, channel_sync: {}, monitor_tasks: [], stats: { source_count: 0, item_count: 0, filtered_item_count: 0, completed_job_count: 0 }, cookie_configured: false, quark_cookie_configured: false, cookie_health: null, setup_status: null, search: '', search_source: 'tg', provider_filter: 'all', default_magnet_provider: '115', search_meta: {} };
        let editingMonitorName = null;
        // 任务类型不再由弹窗里的下拉决定：从「接收夹整理」列表进来就是 inbox，从「文件夹监控」列表进来就是 scan。
        let monitorFormType = 'scan';
        let editingSubscriptionName = null;
        // 新建订阅默认用「每部影视一个文件夹」的新落点；编辑老任务时沿用任务自己的值（空 = 旧布局），
        // 这样升级不会把已有任务的目录结构改掉。
        let subscriptionFormMediaLayout = 'folder';
        let editingResourceSourceIndex = null;
        let selectedResourceId = null;
        let selectedResourceItem = null;
        let resourceModalMode = 'detail';
        let resourceFolderTrail = [{ id: '0', name: '根目录' }];
        let resourceFolderEntries = [];
        let resourceFolderSummary = { folder_count: 0, file_count: 0 };
        let resourceFolderLoading = false;
        let resourceFolderFilesLoading = false;
        let resourceFolderEntriesComplete = false;
        let resourceFolderShowAllFiles = false;
        let resourceFolderCreateBusy = false;
        let resourceFolderRequestToken = 0;
        let resourceFolderNextOffset = 0;
        let resourceFolderHasMore = false;
        let resourceFolderLoadingMore = false;
        let resourceFolderBranchCache = {};
        let resourceFolderFetchInFlight = {};
        let subscriptionFolderTrail = [{ id: '0', name: '根目录' }];
        let subscriptionFolderEntries = [];
        let subscriptionFolderSummary = { folder_count: 0, file_count: 0 };
        let subscriptionFolderLoading = false;
        let subscriptionFolderCreateBusy = false;
        let subscriptionFolderNextOffset = 0;
        let subscriptionFolderHasMore = false;
        let subscriptionFolderLoadingMore = false;
        let subscriptionShareFolderTrail = [{ cid: '0', name: '分享根目录' }];
        let subscriptionShareFolderEntriesByParent = { '0': [] };
        let subscriptionShareFolderCurrentCid = '0';
        let subscriptionShareFolderLoading = false;
        let subscriptionShareFolderLoadingParents = {};
        let subscriptionShareFolderLoadingMoreParents = {};
        let subscriptionShareFolderNextOffsetByParent = { '0': 0 };
        let subscriptionShareFolderHasMoreByParent = {};
        let subscriptionShareFolderError = '';
        let subscriptionShareFolderInfo = { title: '', count: 0, share_code: '', receive_code: '' };
        let subscriptionShareFolderRootLoaded = false;
        let subscriptionShareFolderRequestToken = 0;
        let subscriptionShareFolderLinkFingerprint = '';
        let subscriptionTmdbSearchBusy = false;
        let subscriptionTmdbSearchToken = 0;
        let subscriptionTmdbResults = [];
        let subscriptionEpisodeViewTaskName = '';
        let subscriptionEpisodeViewLoading = false;
        let subscriptionEpisodeViewError = '';
        let subscriptionEpisodeViewData = null;
        let subscriptionEpisodeViewCache = {};
        let subscriptionEpisodeViewMode = 'absolute';
        let subscriptionIntroEpisodeLookupLoading = {};
        let subscriptionIntroEpisodeLookupFailedAt = {};
        let resourceFolderValidationPromise = null;
        let resourceTargetPreviewEntries = [];
        let resourceTargetPreviewSummary = { folder_count: 0, file_count: 0 };
        let resourceTargetPreviewLoading = false;
        let resourceTargetPreviewError = '';
        let monitorFolderTrail = [{ id: '0', name: '根目录' }];
        // 文件夹选择弹窗当前要写回哪个输入框（监控扫描路径 / 快捷导入接收夹）。
        // 传空字符串表示「不写输入框，改走 monitorFolderPickerCallback」（设置页的路径选择器）。
        let monitorFolderPickerTargetId = 'monitor_scan_path';
        // 设置页等外部调用方传入的回调：({ provider, path, relative_path, trail }) => void
        let monitorFolderPickerCallback = null;
        // 文件夹选择弹窗当前浏览的网盘（扫描任务固定 115，接收夹跟随所选 provider）。
        let monitorFolderProvider = '115';
        let monitorFolderEntries = [];
        let monitorFolderSummary = { folder_count: 0, file_count: 0 };
        let monitorFolderLoading = false;
        let monitorFolderRequestToken = 0;
        let monitorFolderNextOffset = 0;
        let monitorFolderHasMore = false;
        let monitorFolderLoadingMore = false;
        let monitorFolderCreateBusy = false;
        let resourceModalLinkType = '';
        // 资源中心「跨盘保存」时用户选的目标网盘；空字符串表示跟源盘一致（直接转存到源盘）。
        let resourceTargetProvider = '';
        let resourceShareEntriesByParent = { '0': [] };
        let resourceShareEntryIndex = {};
        let resourceShareExpanded = {};
        let resourceShareLoadingParents = {};
        let resourceShareLoadingMoreParents = {};
        let resourceShareNextOffsetByParent = { '0': 0 };
        let resourceShareHasMoreByParent = {};
        let resourceShareSelected = {};
        let resourceShareLoading = false;
        let resourceShareError = '';
        let resourceShareRootLoaded = false;
        let resourceShareInfo = { title: '', count: 0, share_code: '', receive_code: '' };
        let resourceShareDiagnosticsByParent = {};
        let resourceShareSearchKeyword = '';
        let resourceShareReceiveCode = '';
        let resourceShareTrail = [{ cid: '0', name: '分享根目录' }];
        let resourceShareCurrentCid = '0';
        let resourceShareRequestToken = 0;
        let resourceShareBranchCache = {};
        let resourceShareFetchInFlight = {};
        let subscriptionShareFolderFetchInFlight = {};
        let resourceSectionCollapsed = {};
        let resourceSearchSource = 'tg';
        let resourceProviderFilter = 'all';
        let resourceSearchBusy = false;
        let resourceSearchAbortController = null;
        let resourceActiveSearchId = '';
        let resourceSearchCancelRequested = false;
        let resourceRestartSearchAfterCancel = false;
        let resourceSyncBusy = false;
        let resourceSyncCancelBusy = false;
        let resourceChannelExtraItems = {};
        let resourceChannelLoadingMore = {};
        let resourceChannelNextBefore = {};
        let resourceChannelNoMore = {};
        let resourceTempIdSeed = -1;
        let resourceBatchImportItems = [];
        let resourceEd2kState = {
            active: false,
            loading: false,
            error: '',
            requestToken: 0,
            sourceUrl: '',
            pageTitle: '',
            titleText: '',
            titleTokens: [],
            selectedTitleIndexes: [],
            titleExpanded: true,
            items: [],
            selectedItemIds: [],
            createFolder: true,
            folderName: '',
        };
        let resourceEd2kTitleGesture = null;
        let resourceClientIdSeed = -100000;
        let resourceClientIdsByIdentity = {};
        let resourceJobModalOpen = false;
        let resourceJobClearMenuOpen = false;
        let resourceJobLoadingMore = false;
        let resourceJobLoadError = '';
        let resourceJobCalibrationPending = false;
        let taskCenterTab = 'resource';
        let scraperJobState = { jobs: [], job_counts: {}, active_jobs: [], pagination: {} };
        let scraperJobFilter = 'all';
        let scraperJobExpanded = new Set();
        let scraperJobLoading = false;
        let resourceQuickLinkModalOpen = false;
        let resourceSourceModalOpen = false;
        let resourceSourceImportModalOpen = false;
        let resourceSourceManagerOpen = false;
        let resourceChannelManageModalOpen = false;
        let resourceChannelManageSourceIndex = -1;
        let resourceChannelManageChannelId = '';
        let resourceChannelManageDirty = false;
        let resourceQuickLinks = [];
        let resourceQuickLinksMigrationChecked = false;
        let editingResourceQuickLinkId = '';
        let resourceSourceFilter = 'all';
        let resourceSourceEnabledFilter = 'all';
        let resourceSourceActivityFilter = 'all';
        let resourceSourceKeyword = '';
        let resourceSourceSortMode = 'manual';
        let resourceSourceSortSessionActive = false;
        let resourceSourceSortDraftIndexes = [];
        let resourceSourceSortDragIndex = -1;
        let resourceSourceSortPointerActive = false;
        let resourceSourceSortPointerId = null;
        let resourceSourceSortPointerIndex = -1;
        let resourceSourceSortPointerClientX = 0;
        let resourceSourceSortPointerClientY = 0;
        let resourceSourceSortDropTargetIndex = -1;
        let resourceSourceSortDropAfter = false;
        let resourceSourceSortAutoScrollRafId = 0;
        let resourceSourceBulkSelected = {};
        let resourceSourceManagerMobilePanel = 'list';
        let resourceSourcePersistToken = 0;
        let resourceSourcePersistTimer = null;
        let resourceSourcePersistInFlight = false;
        let resourceSourcePersistQueuedSources = null;
        let resourceSourcePersistQueuedToken = 0;
        let resourceSourcePersistPending = [];
        let resourceSourcePersistRollbackSources = null;
        let resourceSourceTestBusy = false;
        let resourceSourceNameSyncBusy = false;
        let resourceSourceTestResult = { total: 0, done: 0, success: 0, failed: 0, running: false, last_name: '', error: '' };
        let resourceHeavyRenderRafId = null;
        let resourceSubmitBusy = false;
        let resourceSubmitBusyToken = 0;
        let resourceJobFilter = 'all';
        let appMountPoints = [];
        let tgProxyTestState = { loading: false, ok: null, message: '', latency_ms: 0, mode: '', proxy_url: '', target_url: '' };
        let pansouTestState = { loading: false, ok: null, message: '', latency_ms: 0, auth_enabled: false, auth_configured: false, auth_logged_in: false, plugin_count: 0, channels_count: 0 };
        let aiMatchTestState = { loading: false, ok: null, message: '', latency_ms: 0, base_url: '', model: '', keyword: '', year: '', media_type: '', thinking_disabled: false, usage: null };
        let notifyTestState = { loading: false, ok: null, message: '', channel: '', target_desc: '', webhook_host: '', sent_at: '' };
        let resourceBoardHintText = '';
        let resourceActiveSearchRuntime = null;
        let resourceTgHealthState = { visible: false, tone: 'loading', title: '', meta: '', note: '' };
        let resourceTgLastLatencyMs = 0;
        let lastLogSignature = '';
        let lastMonitorLogSignature = '';
        let monitorLogLoadBusy = false;
        let monitorRunLoadBusy = false;
        let monitorRunActionBusy = false;
        let monitorRunPage = 1;
        let monitorRunPageCursors = [''];
        let monitorRunPageHasMore = false;
        let activeMonitorRunId = '';
        let activeMonitorRunCategory = '';
        let monitorRunRequestRevision = 0;
        let monitorRunDetailRevision = 0;
        let monitorRunDetailData = null;
        let monitorRunDetailTimer = null;
        let monitorRunReturnFocus = null;
        let lastSubscriptionLogSignature = '';
        let lastMonitorRenderKey = '';
        let lastMonitorRunRenderKey = '';
        let lastSubscriptionRenderKey = '';
        let monitorTaskIntroExpanded = {};
        let subscriptionTaskIntroExpanded = {};
        let statusEventSource = null;
        let sseReconnectAttempt = 0;
        const SSE_RECONNECT_BASE_MS = 1000;
        const SSE_RECONNECT_MAX_MS = 30000;
        let statusStreamHealthy = false;
        let statusFallbackTimer = null;
        let resourcePollTimer = null;
        let resourcePollInFlight = false;
        let resourceJobsSignalState = { revision: 0, updated_at: '', reason: '', latest_job: {} };
        let lastResourceChannelSyncFinishNotifiedAt = '';
        let sensitiveConfigMeta = {};
        const monitorActionLocks = new Set();
        let versionInfo = { local: null, latest: null, has_update: false, checked_at: 0, error: '', source: '' };
        let versionBannerDismissed = false;
        let currentTab = 'resource';
        let resourceStateHydrated = false;
        const moduleScrollTopState = {
            resource: 0,
            recommendation: 0,
            subscription: 0,
            scraper: 0,
            monitor: 0,
            task: 0,
            settings: 0,
            about: 0
        };
        const tabRuntimeState = {
            tabModuleCache: {},
            shellTabRouterPromise: null
        };
        let tabSwitchTicket = 0;
        let suppressHashTabSync = false;
        let tabRuntimeModulePromise = null;
        let shellMoreMenuOpen = false;
        let shellRailExpanded = false;
        let modalScrollLockCount = 0;
        let modalScrollLockY = 0;
        let viewportMetricsRafId = 0;
        const moduleVisitState = {
            resource: true,
            recommendation: false,
            subscription: false,
            scraper: false,
            monitor: false,
            task: false,
            settings: false,
            about: false
        };
        const SHELL_TAB_META = {
            resource: { title: '资源中心' },
            recommendation: { title: '资源推荐' },
            subscription: { title: '影视订阅' },
            scraper: { title: '文件管理' },
            monitor: { title: '文件夹监控' },
            task: { title: '目录树同步' },
            settings: { title: '参数配置' },
            about: { title: '关于与版本' }
        };
        const btnTexts = ["🌐 联网增量写入", "🛠 本地调试解析", "🔥 强制全量重写"];
        let strmOrphanPreviewState = { root: '', candidates: [], empty_dirs: [], manual_check: [] };
        let strmOrphanScanBusy = false;
        let strmOrphanHasScanned = false;
        let strmOrphanFilter = 'all';
        let strmOrphanSelectedPaths = new Set();
        let strmCleanupActiveRoot = '';
        let strmCleanupConfirmedRoot = '';
        let strmCleanupDefaultRoot = '';
        let strmCleanupRootBrowserPath = '';
        let strmCleanupRootBrowserParent = '';
        let strmCleanupRootBrowserEntries = [];
        let strmCleanupRootBrowserBusy = false;
        let strmCleanupRootBrowserError = '';
        let strmCleanupMainTab = 'browse';
        const DEFAULT_EXTENSIONS = "mp4,mkv,avi,mov,wmv,flv,webm,vob,mpg,mpeg,ts,m2ts,mts,rmvb,rm,asf,3gp,m4v,f4v,iso";
        function getSensitiveSettingFields() {
            const fields = [
                'password',
                'cookie_115',
                'cookie_quark',
                'notify_wecom_webhook',
                'notify_wecom_app_secret',
                'tmdb_api_key',
                'ai_match_api_key',
                'pansou_password',
                'webhook_secret',
                'servarr_api_key',
                'emby_bridge_password',
            ];
            const meta = window.providerMeta || [];
            meta.forEach(p => {
                (p.config_keys || []).forEach(ck => {
                    if (ck && fields.indexOf(ck) === -1) fields.push(ck);
                });
            });
            return fields;
        }
        const STATUS_FALLBACK_INTERVAL = 15000;
        const RESOURCE_SYNC_POLL_INTERVAL = 3000;
        const RESOURCE_POLL_ACTIVE_INTERVAL = 15000;
        const RESOURCE_POLL_SSE_INTERVAL = 30000;
        const RESOURCE_POLL_IDLE_INTERVAL = 60000;
        const VERSION_REFRESH_INTERVAL = 1000 * 60 * 15;
        const SIGN115_REFRESH_INTERVAL = 1000 * 60;
        const VERSION_FALLBACK_PROJECT_URL = 'https://github.com/xianer235/115-media-hub';
        const VERSION_FALLBACK_CHANGELOG_URL = 'https://github.com/xianer235/115-media-hub/blob/main/CHANGELOG.md';
        const RESOURCE_FOLDER_MEMORY_LEGACY_KEY = 'resource-folder-selection-v1';
        const RESOURCE_FOLDER_MEMORY_KEY = 'resource-folder-selection-v2';
        const RESOURCE_IMPORT_DELAY_MEMORY_KEY = 'resource-import-delay-seconds-v1';
        const RESOURCE_QUICK_LINKS_MEMORY_KEY = 'resource-quick-links-v1';
        const RESOURCE_QUICK_LINKS_LIMIT = 60;
        const MAIN_TAB_ROW_HINT_MEMORY_KEY = 'main-tab-row-hint-v1';
        const SHELL_RAIL_EXPANDED_MEMORY_KEY = 'shell-rail-expanded-v1';
        const TOAST_DEFAULT_DURATION_MS = 3000;
        const SUBSCRIPTION_EPISODE_CACHE_TTL_MS = 1000 * 60 * 3;
        const SUBSCRIPTION_INTRO_EPISODE_RETRY_MS = 1000 * 60;
        const RESOURCE_FOLDER_BRANCH_CACHE_TTL_MS = 1000 * 60 * 5;
        const RESOURCE_FOLDER_FILE_PREVIEW_LIMIT = 120;
        const RESOURCE_FOLDER_PAGE_LIMIT = 300;
        const RESOURCE_SHARE_BRANCH_CACHE_TTL_MS = 1000 * 60 * 10;
        const RESOURCE_SHARE_BROWSE_PAGE_LIMIT = 40;
        const RESOURCE_JOB_PAGE_SIZE = 10;
        const RESOURCE_JOB_PAGE_MAX_SIZE = 100;
        const SUBSCRIPTION_WEEKDAY_LABELS = {
            1: '周一',
            2: '周二',
            3: '周三',
            4: '周四',
            5: '周五',
            6: '周六',
            7: '周日'
        };
        const SUBSCRIPTION_DEFAULT_WEEKDAYS = [1, 2, 3, 4, 5, 6, 7];
        const SUBSCRIPTION_DEFAULT_SCHEDULE_INTERVAL_MINUTES = 120;
        const CURRENT_ASSET_IMPORT_QUERY = (() => {
            try {
                const script = document.currentScript
                    || Array.from(document.scripts || []).find(item => String(item?.src || '').includes('/static/js/index.js'));
                const url = new URL(String(script?.src || ''), window.location.origin);
                const version = String(url.searchParams.get('v') || '').trim();
                return version ? `?v=${encodeURIComponent(version)}` : '';
            } catch (e) {
                return '';
            }
        })();

        function withCurrentAssetImportQuery(path) {
            const value = String(path || '').trim();
            if (!value || !CURRENT_ASSET_IMPORT_QUERY || value.includes('?')) return value;
            return `${value}${CURRENT_ASSET_IMPORT_QUERY}`;
        }

        const TAB_RUNTIME_IMPORT_PATH = withCurrentAssetImportQuery('/static/js/modules/tabs/runtime.js');

        function getWindowScrollTop() {
            if (document.body.classList.contains('body-scroll-lock')) {
                return Math.max(0, Number(modalScrollLockY || 0));
            }
            return Math.max(0, window.scrollY || window.pageYOffset || 0);
        }

        function restoreWindowScrollTop(value = 0) {
            const target = Math.max(0, Number(value || 0));
            if (document.body.classList.contains('body-scroll-lock')) {
                modalScrollLockY = target;
                document.body.style.top = `-${target}px`;
                return;
            }
            window.scrollTo(0, target);
        }

        function restoreTabScrollPosition(tab) {
            const targetScrollTop = Math.max(0, Number(moduleScrollTopState[tab] || 0));
            restoreWindowScrollTop(targetScrollTop);
            window.requestAnimationFrame(() => {
                restoreWindowScrollTop(Math.max(0, Number(moduleScrollTopState[tab] || 0)));
                syncResourceBackTopButton();
                window.syncScraperBackTopButton?.();
            });
        }

        async function loadTabRuntimeModule() {
            if (tabRuntimeModulePromise) return tabRuntimeModulePromise;
            tabRuntimeModulePromise = import(TAB_RUNTIME_IMPORT_PATH).catch(() => null);
            return tabRuntimeModulePromise;
        }

        function buildTabModuleContext() {
            return {
                moduleVisitState,
                refreshResourceState,
                refreshSubscriptionState,
                refreshMonitorState,
                refreshMainLogs,
                refreshVersionInfo,
                getVersionInfo: () => versionInfo,
                isResourceStateHydrated: () => resourceStateHydrated,
            };
        }

        async function loadTabModule(tab) {
            const runtime = await loadTabRuntimeModule();
            if (!runtime?.loadTabModule) return null;
            return runtime.loadTabModule(tab, { tabModuleCache: tabRuntimeState.tabModuleCache });
        }

        async function createTabModuleContext() {
            const runtime = await loadTabRuntimeModule();
            if (runtime?.createTabModuleContext) {
                return runtime.createTabModuleContext(buildTabModuleContext());
            }
            const fallback = buildTabModuleContext();
            return {
                moduleVisitState: fallback.moduleVisitState,
                refreshResourceState: fallback.refreshResourceState,
                refreshSubscriptionState: fallback.refreshSubscriptionState,
                refreshMonitorState: fallback.refreshMonitorState,
                refreshMainLogs: fallback.refreshMainLogs,
                refreshVersionInfo: fallback.refreshVersionInfo,
                versionInfo,
                isResourceStateHydrated: fallback.isResourceStateHydrated,
            };
        }

        async function loadTaskTabModule() {
            return loadTabModule('task');
        }

        async function loadSettingsTabModule() {
            return loadTabModule('settings');
        }

        async function loadMonitorTabModule() {
            return loadTabModule('monitor');
        }

        async function loadSubscriptionTabModule() {
            return loadTabModule('subscription');
        }

        async function loadScraperTabModule() {
            return loadTabModule('scraper');
        }

        async function loadResourceTabModule() {
            return loadTabModule('resource');
        }

        async function loadRecommendationTabModule() {
            return loadTabModule('recommendation');
        }

        async function loadAboutTabModule() {
            return loadTabModule('about');
        }

        async function readTabFromLocationHash() {
            const runtime = await loadTabRuntimeModule();
            if (!runtime?.readTabFromLocationHash) return '';
            return runtime.readTabFromLocationHash({
                state: tabRuntimeState,
                shellTabMeta: SHELL_TAB_META,
                currentHash: window.location.hash,
            });
        }

        async function syncLocationHashWithTab(tab, { replace = false } = {}) {
            const runtime = await loadTabRuntimeModule();
            if (!runtime?.syncLocationHashWithTab) return;
            await runtime.syncLocationHashWithTab(tab, {
                state: tabRuntimeState,
                currentHash: window.location.hash,
                pathname: window.location.pathname,
                search: window.location.search,
                replace,
                setHash: (nextHash) => {
                    window.location.hash = nextHash;
                },
                replaceUrl: (url) => {
                    history.replaceState(null, '', url);
                },
                onBeforeHashWrite: () => {
                    suppressHashTabSync = true;
                },
                onAfterHashWrite: () => {
                    window.setTimeout(() => {
                        suppressHashTabSync = false;
                    }, 0);
                }
            });
        }

        function lockPageScroll() {
            if (modalScrollLockCount === 0) {
                modalScrollLockY = Math.max(0, window.scrollY || window.pageYOffset || 0);
                document.body.classList.add('body-scroll-lock');
                document.body.style.top = `-${modalScrollLockY}px`;
            }
            modalScrollLockCount += 1;
            // 滚动锁状态变了要重算可视视口平移量（--app-vv-offset-top 只在锁住时生效）。
            requestViewportMetricsSync();
            syncResourceBackTopButton();
            window.syncScraperBackTopButton?.();
        }

        function unlockPageScroll() {
            if (modalScrollLockCount <= 0) return;
            modalScrollLockCount -= 1;
            if (modalScrollLockCount > 0) return;

            const restoreY = modalScrollLockY;
            modalScrollLockY = 0;
            document.body.classList.remove('body-scroll-lock');
            document.body.style.top = '';
            window.scrollTo(0, restoreY);
            requestViewportMetricsSync();
            syncResourceBackTopButton();
            window.syncScraperBackTopButton?.();
        }

        function scrollResourceToTop() {
            window.scrollTo({ top: 0, behavior: 'smooth' });
        }

        function syncResourceBackTopButton() {
            const btn = document.getElementById('resource-back-top-btn');
            const resourcePage = document.getElementById('page-resource');
            if (!btn || !resourcePage) return;
            const isResourceVisible = !resourcePage.classList.contains('hidden');
            const isModalLocked = document.body.classList.contains('body-scroll-lock');
            const scrollTop = getWindowScrollTop();
            const shouldShow = isResourceVisible && !isModalLocked && scrollTop > 360;
            btn.classList.toggle('hidden', !shouldShow);
        }

        function syncViewportMetrics() {
            const viewport = window.visualViewport;
            const layoutHeight = Math.max(0, window.innerHeight || 0, document.documentElement.clientHeight || 0);
            const viewportHeight = Math.max(
                0,
                viewport?.height || window.innerHeight || document.documentElement.clientHeight || 0,
            );
            if (!viewportHeight) return;
            document.documentElement.style.setProperty('--app-vh', `${viewportHeight}px`);
            // 手机软键盘弹出时可视视口会矮掉接近一个键盘的高度；此时浏览器会为露出输入框
            // 平移可视视口，固定定位的弹窗会被顶出屏幕，这里记下状态并用 offsetTop 抵消平移。
            const active = document.activeElement;
            const editing = !!active && (
                active.tagName === 'INPUT'
                || active.tagName === 'TEXTAREA'
                || active.tagName === 'SELECT'
                || active.isContentEditable
            );
            const keyboardOpen = editing && (layoutHeight - viewportHeight) > 120;
            document.documentElement.classList.toggle('keyboard-open', keyboardOpen);
            // 只有整页滚动被锁住（弹窗打开）时才用 offsetTop 抵消平移：页面正常滚动时
            // iOS 的 offsetTop 含页面滚动量，直接套上去反而会把弹窗推下去。
            const locked = document.body.classList.contains('body-scroll-lock');
            const viewportOffsetTop = (keyboardOpen && locked)
                ? Math.max(0, Math.round(viewport?.offsetTop || 0))
                : 0;
            document.documentElement.style.setProperty('--app-vv-offset-top', `${viewportOffsetTop}px`);
            // 设置页顶部吸顶分区条需要避开 shell 工具栏，工具栏高度随断点变化，这里统一量一次。
            const toolbar = document.querySelector('.shell-toolbar');
            if (toolbar) {
                const toolbarHeight = Math.round(toolbar.getBoundingClientRect().height);
                if (toolbarHeight > 0) {
                    document.documentElement.style.setProperty('--shell-toolbar-h', `${toolbarHeight}px`);
                }
            }
        }

        function requestViewportMetricsSync() {
            if (viewportMetricsRafId) return;
            viewportMetricsRafId = window.requestAnimationFrame(() => {
                viewportMetricsRafId = 0;
                syncViewportMetrics();
            });
        }

        function syncShellHeader(tab = currentTab) {
            const meta = SHELL_TAB_META[tab] || SHELL_TAB_META.resource;
            const titleEl = document.getElementById('shell-current-title');
            if (titleEl) titleEl.innerText = meta.title;
        }

        function readShellRailExpandedFromStorage() {
            try {
                return localStorage.getItem(SHELL_RAIL_EXPANDED_MEMORY_KEY) === '1';
            } catch (e) {
                return false;
            }
        }

        function applyShellRailState(expanded = shellRailExpanded) {
            shellRailExpanded = !!expanded;
            const shell = document.querySelector('[data-app-shell]');
            const toggle = document.getElementById('shell-rail-toggle');
            if (shell) shell.dataset.shellExpanded = shellRailExpanded ? 'true' : 'false';
            document.body.classList.toggle('shell-rail-expanded', shellRailExpanded);
            if (toggle) {
                const label = shellRailExpanded ? '收起侧边栏' : '展开侧边栏';
                toggle.setAttribute('aria-expanded', shellRailExpanded ? 'true' : 'false');
                toggle.setAttribute('aria-label', label);
                toggle.title = label;
            }
        }

        function toggleShellRail(force = null) {
            shellRailExpanded = typeof force === 'boolean' ? force : !shellRailExpanded;
            try {
                localStorage.setItem(SHELL_RAIL_EXPANDED_MEMORY_KEY, shellRailExpanded ? '1' : '0');
            } catch (e) {}
            applyShellRailState(shellRailExpanded);
        }

        function syncShellMoreMenuState() {
            const menu = document.getElementById('shell-more-menu');
            const toggle = document.getElementById('shell-more-toggle');
            if (menu) menu.classList.toggle('hidden', !shellMoreMenuOpen);
            if (toggle) toggle.setAttribute('aria-expanded', shellMoreMenuOpen ? 'true' : 'false');
        }

        function closeShellMoreMenu() {
            if (!shellMoreMenuOpen) return;
            shellMoreMenuOpen = false;
            syncShellMoreMenuState();
        }

        function toggleShellMoreMenu(force = null) {
            shellMoreMenuOpen = typeof force === 'boolean' ? force : !shellMoreMenuOpen;
            syncShellMoreMenuState();
        }

        // 「支持这个项目」入口：切到关于页并滚到赞赏区块，不新占一个一级导航位
        function openAboutSupport() {
            void switchTab('about').then(() => {
                const target = document.getElementById('about-support');
                if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
            });
        }

        function syncMainTabRowState() {
            document.querySelectorAll('[data-tab-target]').forEach((button) => {
                const target = String(button.dataset.tabTarget || '').trim();
                const active = target === currentTab;
                button.classList.toggle('is-active', active);
                button.setAttribute('aria-current', active ? 'page' : 'false');
            });
            syncShellHeader(currentTab);
        }

        function focusMainTab(tab, behavior = 'smooth') {
            const button = document.getElementById(`tab-${tab}`) || document.querySelector(`[data-tab-target="${tab}"]`);
            if (!button) return;
            button.scrollIntoView({ inline: 'nearest', block: 'nearest', behavior });
        }

        function scrollMainTabs() {}

        function nudgeMainTabRowOnFirstVisit() {}

        function initMainTabRow() {
            shellRailExpanded = readShellRailExpandedFromStorage();
            applyShellRailState(shellRailExpanded);
            syncMainTabRowState();
            syncShellMoreMenuState();
            focusMainTab('resource', 'auto');
        }

        // 弹窗层级：模板里的 z-[N] 只当基线用，真正生效的层级在每次打开时按「当前可见弹窗的基线 + 1」
        // 重新算。历史上各处 z 值是手写的，二级弹窗（「选择文件夹」这类）只要被 z 值更高的父弹窗打开
        // 就会被盖住——统一在这里抬升，避免每个调用点各自记层级。
        const MODAL_LAYER_FLOOR = 40;
        const MODAL_LAYER_CEILING = 94; // 95 是盖住所有弹窗的应用对话框（showAppDialog）

        function readModalLayerBase(modal) {
            const cached = Number.parseInt(modal?.dataset?.modalLayer || '', 10);
            if (Number.isFinite(cached) && cached > 0) return cached;
            const computed = Number.parseInt(window.getComputedStyle(modal).zIndex || '', 10);
            return Number.isFinite(computed) && computed > 0 ? computed : MODAL_LAYER_FLOOR;
        }

        function isModalOpen(modal) {
            if (!modal || modal.classList.contains('hidden')) return false;
            const style = window.getComputedStyle(modal);
            return style.display !== 'none' && style.visibility !== 'hidden';
        }

        function stackModalLayer(modal) {
            if (!modal) return;
            const base = readModalLayerBase(modal);
            // 登记基线：只有经过这里的弹窗才参与层序，其他直接改 class 的浮层（如帮助弹窗）维持原样。
            modal.dataset.modalLayer = String(base);
            let topBase = 0;
            document.querySelectorAll('div[id$="-modal"]').forEach((candidate) => {
                if (candidate === modal || !candidate.dataset.modalLayer || !isModalOpen(candidate)) return;
                topBase = Math.max(topBase, readModalLayerBase(candidate));
            });
            const layer = Math.min(Math.max(base, topBase + 1, MODAL_LAYER_FLOOR), MODAL_LAYER_CEILING);
            modal.style.zIndex = String(layer);
        }

        function showLockedModal(modalId) {
            const modal = document.getElementById(modalId);
            if (!modal) return;
            const isHidden = modal.classList.contains('hidden');
            modal.classList.remove('hidden');
            if (isHidden) lockPageScroll();
            stackModalLayer(modal);
        }

        function hideLockedModal(modalId) {
            const modal = document.getElementById(modalId);
            if (!modal) return;
            const wasVisible = !modal.classList.contains('hidden');
            modal.classList.add('hidden');
            if (wasVisible) unlockPageScroll();
        }

        async function ensureTabData(tab) {
            const tabModule = await loadTabModule(tab);
            if (tabModule && typeof tabModule.ensureTabData === 'function') {
                await tabModule.ensureTabData(await createTabModuleContext());
                return;
            }
            if (tab === 'resource') {
                moduleVisitState.resource = true;
                if (!resourceStateHydrated) await refreshResourceState();
                return;
            }
            if (tab === 'subscription' && !moduleVisitState.subscription) {
                await refreshSubscriptionState();
                moduleVisitState.subscription = true;
                return;
            }
            if (tab === 'scraper') {
                moduleVisitState.scraper = true;
                return;
            }
            if (tab === 'monitor' && !moduleVisitState.monitor) {
                await refreshMonitorState();
                moduleVisitState.monitor = true;
                return;
            }
            if (tab === 'task' && !moduleVisitState.task) {
                await refreshMainLogs();
                moduleVisitState.task = true;
                return;
            }
            if (tab === 'settings') {
                moduleVisitState.settings = true;
                void loadJysInventoryStatus();
                return;
            }
            if (tab === 'about') {
                if (!versionInfo?.checked_at) await refreshVersionInfo(false);
                moduleVisitState.about = true;
            }
        }

        async function switchTab(tab, { syncHash = true, replaceHash = false } = {}) {
            const nextTab = SHELL_TAB_META[tab] ? tab : 'resource';
            const prevTab = currentTab;
            if (nextTab === prevTab) {
                if (syncHash) await syncLocationHashWithTab(nextTab, { replace: replaceHash });
                syncMainTabRowState();
                focusMainTab(nextTab);
                scheduleResourcePolling();
                return;
            }
            moduleScrollTopState[prevTab] = getWindowScrollTop();
            currentTab = nextTab;
            const switchTicket = ++tabSwitchTicket;
            Object.keys(SHELL_TAB_META).forEach(name => {
                const page = document.getElementById(`page-${name}`);
                if (page) page.classList.toggle('hidden', nextTab !== name);
            });
            if (nextTab !== 'resource') toggleResourceJobModal(false);
            closeShellMoreMenu();
            syncMainTabRowState();
            if (syncHash) await syncLocationHashWithTab(nextTab, { replace: replaceHash });
            await ensureTabData(nextTab);
            if (switchTicket !== tabSwitchTicket || currentTab !== nextTab) return;
            restoreTabScrollPosition(nextTab);
            focusMainTab(nextTab);
            scheduleResourcePolling(500);
        }

        function normalizeToastPlacement(placement) {
            const normalized = String(placement || '').trim().toLowerCase();
            if (normalized === 'top-center') return 'top-center';
            return 'bottom-right';
        }

        function randomAlphaNumericSecret(length = 32) {
            const size = Math.max(16, Math.min(Number(length || 32), 96));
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

        function generateWebhookSecret() {
            const settingsModule = tabRuntimeState.tabModuleCache.settings;
            if (settingsModule?.generateWebhookSecret) {
                settingsModule.generateWebhookSecret({ showToast });
                return;
            }
            void loadSettingsTabModule().then((mod) => {
                mod?.generateWebhookSecret?.({ showToast });
            });
        }

        function generateServarrApiKey() {
            const settingsModule = tabRuntimeState.tabModuleCache.settings;
            if (settingsModule?.generateServarrApiKey) {
                settingsModule.generateServarrApiKey({ showToast });
                return;
            }
            void loadSettingsTabModule().then((mod) => {
                mod?.generateServarrApiKey?.({ showToast });
            });
        }

        function expandAllSettingsSections() {
            const settingsModule = tabRuntimeState.tabModuleCache.settings;
            if (settingsModule?.expandAllSettingsSections) {
                settingsModule.expandAllSettingsSections();
                return;
            }
            void loadSettingsTabModule().then((mod) => {
                mod?.expandAllSettingsSections?.();
            });
        }

        function collapseAllSettingsSections() {
            const settingsModule = tabRuntimeState.tabModuleCache.settings;
            if (settingsModule?.collapseAllSettingsSections) {
                settingsModule.collapseAllSettingsSections();
                return;
            }
            void loadSettingsTabModule().then((mod) => {
                mod?.collapseAllSettingsSections?.();
            });
        }

        function getGlobalToastStack(placement = 'bottom-right') {
            const normalizedPlacement = normalizeToastPlacement(placement);
            const stackId = `global-toast-stack-${normalizedPlacement}`;
            let stack = document.getElementById(stackId);
            if (stack) return stack;
            stack = document.createElement('div');
            stack.id = stackId;
            stack.className = `global-toast-stack global-toast-stack-${normalizedPlacement}`;
            stack.setAttribute('aria-live', 'polite');
            stack.setAttribute('aria-atomic', 'false');
            document.body.appendChild(stack);
            return stack;
        }

        function showToast(message, { tone = 'info', duration = TOAST_DEFAULT_DURATION_MS, placement = 'bottom-right' } = {}) {
            const text = String(message || '').trim();
            if (!text) return;

            const normalizedTone = ['success', 'error', 'warn', 'info'].includes(String(tone || '').toLowerCase())
                ? String(tone || '').toLowerCase()
                : 'info';
            const stack = getGlobalToastStack(placement);
            const toast = document.createElement('div');
            toast.className = `global-toast global-toast-${normalizedTone}`;
            toast.setAttribute('role', normalizedTone === 'error' ? 'alert' : 'status');
            toast.textContent = text;
            stack.appendChild(toast);

            requestAnimationFrame(() => {
                toast.classList.add('is-visible');
            });

            const removeToast = () => {
                if (!toast.parentNode) return;
                toast.classList.remove('is-visible');
                window.setTimeout(() => {
                    if (toast.parentNode) toast.remove();
                }, 180);
            };

            const ttl = Math.max(1200, Number(duration || TOAST_DEFAULT_DURATION_MS));
            const timer = window.setTimeout(removeToast, ttl);
            toast.addEventListener('click', () => {
                window.clearTimeout(timer);
                removeToast();
            });
        }

        function ensureAppDialogModal() {
            let modal = document.getElementById('app-dialog-modal');
            if (modal) return modal;
            modal = document.createElement('div');
            modal.id = 'app-dialog-modal';
            modal.className = 'app-dialog-modal hidden';
            modal.innerHTML = `
                <div class="app-dialog-shell" role="dialog" aria-modal="true" aria-labelledby="app-dialog-title">
                    <div class="app-dialog-header">
                        <div>
                            <div id="app-dialog-eyebrow" class="app-dialog-eyebrow">提示</div>
                            <div id="app-dialog-title" class="app-dialog-title">提示</div>
                        </div>
                        <button id="app-dialog-close" type="button" class="app-dialog-close" aria-label="关闭">关闭</button>
                    </div>
                    <div class="app-dialog-body">
                        <div id="app-dialog-message" class="app-dialog-message"></div>
                        <textarea id="app-dialog-text" class="app-dialog-text hidden" readonly></textarea>
                    </div>
                    <div class="app-dialog-footer">
                        <button id="app-dialog-copy" type="button" class="app-dialog-btn app-dialog-btn-secondary hidden">复制内容</button>
                        <button id="app-dialog-cancel" type="button" class="app-dialog-btn app-dialog-btn-secondary hidden">取消</button>
                        <button id="app-dialog-confirm" type="button" class="app-dialog-btn app-dialog-btn-primary">确定</button>
                    </div>
                </div>
            `;
            document.body.appendChild(modal);
            return modal;
        }

        function showAppDialog({
            title = '提示',
            message = '',
            eyebrow = '提示',
            tone = 'info',
            confirmText = '确定',
            cancelText = '取消',
            showCancel = false,
            text = '',
            copyText = '',
        } = {}) {
            return new Promise((resolve) => {
                const modal = ensureAppDialogModal();
                const shell = modal.querySelector('.app-dialog-shell');
                const eyebrowEl = modal.querySelector('#app-dialog-eyebrow');
                const titleEl = modal.querySelector('#app-dialog-title');
                const messageEl = modal.querySelector('#app-dialog-message');
                const textEl = modal.querySelector('#app-dialog-text');
                const closeBtn = modal.querySelector('#app-dialog-close');
                const copyBtn = modal.querySelector('#app-dialog-copy');
                const cancelBtn = modal.querySelector('#app-dialog-cancel');
                const confirmBtn = modal.querySelector('#app-dialog-confirm');
                const normalizedTone = ['success', 'error', 'warn', 'info'].includes(String(tone || '').toLowerCase())
                    ? String(tone || '').toLowerCase()
                    : 'info';
                shell.className = `app-dialog-shell app-dialog-${normalizedTone}`;
                eyebrowEl.textContent = String(eyebrow || '提示');
                titleEl.textContent = String(title || '提示');
                messageEl.textContent = String(message || '');
                const displayText = String(text || copyText || '');
                textEl.value = displayText;
                textEl.classList.toggle('hidden', !displayText);
                copyBtn.classList.toggle('hidden', !displayText);
                cancelBtn.classList.toggle('hidden', !showCancel);
                confirmBtn.textContent = String(confirmText || '确定');
                cancelBtn.textContent = String(cancelText || '取消');

                let settled = false;
                const cleanup = (value) => {
                    if (settled) return;
                    settled = true;
                    modal.classList.add('hidden');
                    unlockPageScroll();
                    confirmBtn.removeEventListener('click', onConfirm);
                    cancelBtn.removeEventListener('click', onCancel);
                    closeBtn.removeEventListener('click', onCancel);
                    copyBtn.removeEventListener('click', onCopy);
                    modal.removeEventListener('click', onBackdrop);
                    document.removeEventListener('keydown', onKeydown);
                    resolve(value);
                };
                const onConfirm = () => cleanup(true);
                const onCancel = () => cleanup(false);
                const onCopy = async () => {
                    try {
                        await navigator.clipboard.writeText(displayText);
                        showToast('内容已复制', { tone: 'success', duration: 1800, placement: 'top-center' });
                    } catch (e) {
                        showToast('复制失败，请手动选中文本复制', { tone: 'warn', duration: 2400, placement: 'top-center' });
                        textEl.focus();
                        textEl.select();
                    }
                };
                const onBackdrop = (event) => {
                    if (event.target === modal) cleanup(false);
                };
                const onKeydown = (event) => {
                    if (event.key === 'Escape') cleanup(false);
                    if (event.key === 'Enter' && !event.shiftKey && document.activeElement !== textEl) cleanup(true);
                };

                confirmBtn.addEventListener('click', onConfirm);
                cancelBtn.addEventListener('click', onCancel);
                closeBtn.addEventListener('click', onCancel);
                copyBtn.addEventListener('click', onCopy);
                modal.addEventListener('click', onBackdrop);
                document.addEventListener('keydown', onKeydown);
                modal.classList.remove('hidden');
                lockPageScroll();
                window.setTimeout(() => confirmBtn.focus(), 30);
            });
        }

        function showAppAlert(message, options = {}) {
            const text = String(message || '').trim();
            return showAppDialog({
                title: options.title || (text.startsWith('❌') ? '操作失败' : text.startsWith('✅') ? '操作成功' : '提示'),
                message: text,
                eyebrow: options.eyebrow || 'Message',
                tone: options.tone || (text.startsWith('❌') ? 'error' : text.startsWith('✅') ? 'success' : 'info'),
                confirmText: options.confirmText || '知道了',
            });
        }

        function showAppConfirm(message, options = {}) {
            return showAppDialog({
                title: options.title || '确认操作',
                message,
                eyebrow: options.eyebrow || 'Confirm',
                tone: options.tone || 'warn',
                showCancel: true,
                confirmText: options.confirmText || '确认',
                cancelText: options.cancelText || '取消',
            });
        }

        function showAppPrompt(message, defaultValue = '', options = {}) {
            return showAppDialog({
                title: options.title || '请手动复制',
                message,
                eyebrow: options.eyebrow || 'Copy',
                tone: options.tone || 'info',
                text: defaultValue,
                copyText: defaultValue,
                confirmText: options.confirmText || '关闭',
            });
        }

        window.showToast = showToast;
        window.showAppDialog = showAppDialog;
        window.showAppAlert = showAppAlert;
        window.showAppConfirm = showAppConfirm;
        window.showAppPrompt = showAppPrompt;

        window.alert = (message) => {
            void showAppAlert(message);
        };
        window.confirm = (message) => {
            void showAppConfirm(message);
            return false;
        };
        window.prompt = (message, defaultValue = '') => {
            void showAppPrompt(message, defaultValue);
            return '';
        };

        function escapeHtml(str) {
            return String(str || '')
                .replaceAll('&', '&amp;')
                .replaceAll('<', '&lt;')
                .replaceAll('>', '&gt;')
                .replaceAll('"', '&quot;')
                .replaceAll("'", '&#39;');
        }

        function truncateMiddleText(text, maxLength = 48, keepHead = 26, keepTail = 21) {
            const raw = String(text || '').trim();
            const chars = Array.from(raw);
            if (chars.length <= maxLength) return raw;
            const head = Math.max(1, Math.min(Math.floor(keepHead), maxLength - 1));
            const tail = Math.max(1, Math.min(Math.floor(keepTail), maxLength - head - 1));
            if (head + tail >= chars.length) return raw;
            return `${chars.slice(0, head).join('')}…${chars.slice(-tail).join('')}`;
        }

        function uniquePreserveOrder(values) {
            const seen = new Set();
            const result = [];
            (Array.isArray(values) ? values : []).forEach(value => {
                const token = String(value || '').trim();
                if (!token || seen.has(token)) return;
                seen.add(token);
                result.push(token);
            });
            return result;
        }

        function normalizeSensitiveConfigMeta(meta) {
            const source = meta && typeof meta === 'object' ? meta : {};
            const result = {};
            getSensitiveSettingFields().forEach((key) => {
                result[key] = !!source[key];
            });
            return result;
        }

        function applySensitiveConfigMeta(meta) {
            const suffix = '（已配置，留空不覆盖）';
            sensitiveConfigMeta = normalizeSensitiveConfigMeta(meta);
            getSensitiveSettingFields().forEach((key) => {
                const el = document.getElementById(key);
                if (!el) return;
                let raw = String(el.getAttribute('placeholder') || '');
                if (raw.endsWith(suffix)) raw = raw.slice(0, -suffix.length);
                if (!Object.prototype.hasOwnProperty.call(el.dataset, 'originPlaceholder')) {
                    el.dataset.originPlaceholder = raw;
                }
                const configured = !!sensitiveConfigMeta[key];
                const originPlaceholder = String(el.dataset.originPlaceholder || '');
                if (configured) {
                    el.setAttribute('placeholder', originPlaceholder ? `${originPlaceholder}${suffix}` : suffix);
                    el.dataset.sensitiveConfigured = '1';
                } else {
                    el.setAttribute('placeholder', originPlaceholder);
                    el.dataset.sensitiveConfigured = '0';
                }
            });
        }

        // ---- 已保存密钥的按需查看 / 复制 ----
        // /get_settings 下发时敏感值一律为空；这里只在用户点击「显示 / 复制」时
        // 按字段名向后端取单个值，避免把所有密钥一次性塞进页面 DOM。
        const SECRET_VALUE_CACHE = new Map();

        function settingsSecretToolsHtml(key, { libraryId = '', configured = null } = {}) {
            const safeKey = escapeHtml(String(key || ''));
            const safeLib = escapeHtml(String(libraryId || ''));
            const configuredAttr = configured === true ? ' data-secret-configured="1"' : (configured === false ? ' data-secret-configured="0"' : '');
            return '<span class="settings-secret-tools"' + configuredAttr + '>' +
                '<button type="button" class="settings-secret-btn" data-secret-action="toggle" data-secret-key="' + safeKey +
                '" data-secret-library-id="' + safeLib + '" onclick="toggleSettingSecretVisibility(this)">显示</button>' +
                '<button type="button" class="settings-secret-btn" data-secret-action="copy" data-secret-key="' + safeKey +
                '" data-secret-library-id="' + safeLib + '" onclick="copySettingSecret(this)">复制</button>' +
                '</span>';
        }

        function findSettingSecretInput(key, libraryId = '') {
            const token = String(key || '').trim();
            const libId = String(libraryId || '').trim();
            if (token === 'media_library_password') {
                const cards = document.querySelectorAll('#media-library-list [data-media-library]');
                for (let i = 0; i < cards.length; i += 1) {
                    if (String(cards[i].dataset.libraryId || '') !== libId) continue;
                    return cards[i].querySelector('[data-media-library-field="password"]');
                }
                return null;
            }
            return document.getElementById(token);
        }

        async function fetchSettingSecretValue(key, libraryId = '') {
            const cacheKey = String(key || '') + '|' + String(libraryId || '');
            if (SECRET_VALUE_CACHE.has(cacheKey)) return SECRET_VALUE_CACHE.get(cacheKey);
            const url = '/settings/secret/' + encodeURIComponent(String(key || '')) +
                (libraryId ? '?library_id=' + encodeURIComponent(String(libraryId)) : '');
            const data = await window.MediaHubApi.getJson(url);
            if (!data || data.ok === false) throw new Error(data?.error || '读取失败');
            const value = String(data.value || '');
            SECRET_VALUE_CACHE.set(cacheKey, value);
            return value;
        }

        function clearSettingSecretCache() {
            SECRET_VALUE_CACHE.clear();
        }

        async function toggleSettingSecretVisibility(button) {
            if (!button || button.disabled) return;
            const key = String(button.dataset.secretKey || '').trim();
            const libraryId = String(button.dataset.secretLibraryId || '').trim();
            const input = findSettingSecretInput(key, libraryId);
            if (!key || !input) return;
            if (input.type === 'text') {
                if (input.dataset.secretAutoFilled === '1') {
                    input.value = '';
                    delete input.dataset.secretAutoFilled;
                }
                input.type = 'password';
                button.textContent = '显示';
                return;
            }
            if (!String(input.value || '').trim()) {
                const originText = button.textContent;
                button.disabled = true;
                button.textContent = '读取中…';
                try {
                    const value = await fetchSettingSecretValue(key, libraryId);
                    if (!value) {
                        showToast('尚未保存内容，填入后点「保存全部配置」即可', { tone: 'info', duration: 2400, placement: 'top-center' });
                        return;
                    }
                    input.value = value;
                    input.dataset.secretAutoFilled = '1';
                } catch (error) {
                    showToast('读取失败：' + (error?.message || '请稍后重试'), { tone: 'error', duration: 3000, placement: 'top-center' });
                    return;
                } finally {
                    button.disabled = false;
                    button.textContent = originText;
                }
            }
            input.type = 'text';
            button.textContent = '隐藏';
        }

        async function copySettingSecret(button) {
            if (!button || button.disabled) return;
            const key = String(button.dataset.secretKey || '').trim();
            const libraryId = String(button.dataset.secretLibraryId || '').trim();
            const input = findSettingSecretInput(key, libraryId);
            if (!key) return;
            let value = String(input?.value || '').trim();
            const originText = button.textContent;
            if (!value) {
                button.disabled = true;
                button.textContent = '读取中…';
                try {
                    value = String(await fetchSettingSecretValue(key, libraryId) || '').trim();
                } catch (error) {
                    showToast('读取失败：' + (error?.message || '请稍后重试'), { tone: 'error', duration: 3000, placement: 'top-center' });
                    return;
                } finally {
                    button.disabled = false;
                    button.textContent = originText;
                }
            }
            if (!value) {
                showToast('尚未保存内容，无法复制', { tone: 'info', duration: 2400, placement: 'top-center' });
                return;
            }
            try {
                if (!navigator.clipboard?.writeText) throw new Error('当前浏览器不支持剪贴板接口');
                await navigator.clipboard.writeText(value);
                button.textContent = '已复制';
                window.setTimeout(() => {
                    if (button.textContent === '已复制') button.textContent = originText;
                }, 1600);
                showToast('已复制到剪贴板', { tone: 'success', duration: 2000, placement: 'top-center' });
            } catch (clipError) {
                if (typeof showAppPrompt === 'function') {
                    showAppPrompt('复制失败，请手动复制：', value);
                } else {
                    showToast('复制失败：' + (clipError?.message || '请稍后重试'), { tone: 'error', duration: 3000, placement: 'top-center' });
                }
            }
        }

        function bindSettingSecretEditCleanup() {
            if (window.__settingsSecretEditBound) return;
            window.__settingsSecretEditBound = true;
            document.addEventListener('input', (event) => {
                const input = event.target;
                if (input && input.dataset && input.dataset.secretAutoFilled === '1') {
                    delete input.dataset.secretAutoFilled;
                }
            }, true);
        }

        function applySecretFieldDecorators() {
            const page = document.getElementById('page-settings');
            if (!page) return;
            bindSettingSecretEditCleanup();
            page.querySelectorAll('input[type="password"]').forEach((input) => {
                if (!input || input.id === 'password') return; // 管理密码是哈希，不可查看
                if (input.closest('[data-media-library]')) return; // 库卡片自行带工具按钮
                const key = String(input.id || '').trim();
                if (!key || input.dataset.secretDecorated === '1') return;
                input.dataset.secretDecorated = '1';
                const holder = document.createElement('span');
                holder.innerHTML = settingsSecretToolsHtml(key);
                const tools = holder.firstElementChild;
                if (tools) input.insertAdjacentElement('afterend', tools);
            });
        }

        function resetAutoFilledSettingSecrets() {
            const page = document.getElementById('page-settings');
            if (!page) return;
            page.querySelectorAll('input[data-secret-auto-filled="1"]').forEach((input) => {
                input.value = '';
                delete input.dataset.secretAutoFilled;
                input.type = 'password';
                const tools = input.parentElement?.querySelector('.settings-secret-tools');
                const toggle = tools?.querySelector('[data-secret-action="toggle"]');
                if (toggle) toggle.textContent = '显示';
            });
        }

        function normalizeCookieHealthEntry(raw, provider = '115') {
            const source = raw && typeof raw === 'object' ? raw : {};
            const meta = (window.providerMeta || []).find(p => p.name === provider);
            const providerLabel = meta?.label || provider;
            const enabled = Object.prototype.hasOwnProperty.call(source, 'enabled')
                ? source.enabled !== false
                : meta?.enabled !== false;
            const configured = !!source.configured;
            const rawState = String(source.state || (configured ? 'unknown' : 'missing')).trim().toLowerCase();
            const state = ['disabled', 'missing', 'unknown', 'checking', 'valid', 'invalid', 'error'].includes(rawState)
                ? rawState
                : (configured ? 'unknown' : 'missing');
            let message = String(source.message || '').trim();
            if (!message) {
                if (state === 'disabled') message = `${providerLabel} 未启用`;
                else if (state === 'missing') message = `未配置 ${providerLabel} Cookie`;
                else if (state === 'checking') message = `正在检测 ${providerLabel} Cookie...`;
                else if (state === 'valid') message = `${providerLabel} Cookie 可用`;
                else if (state === 'invalid') message = `${providerLabel} Cookie 可能已失效`;
                else if (state === 'error') message = `${providerLabel} Cookie 检测异常`;
                else message = `已配置 ${providerLabel} Cookie，等待检测`;
            }
            return {
                enabled,
                configured,
                state,
                message,
                last_checked_at: String(source.last_checked_at || ''),
                last_success_at: String(source.last_success_at || ''),
                trigger: String(source.trigger || ''),
                fail_count: Math.max(0, Number(source.fail_count || 0) || 0),
            };
        }

        function normalizeCookieHealthState(raw) {
            const source = raw && typeof raw === 'object' ? raw : {};
            const result = {};
            Object.keys(source).forEach((key) => {
                result[key] = normalizeCookieHealthEntry(source[key], key);
            });
            return result;
        }

        function getCookieHealthTone(entry) {
            const state = String(entry?.state || '').trim().toLowerCase();
            if (state === 'valid') return 'success';
            if (state === 'invalid') return 'error';
            if (state === 'error') return 'error';
            if (state === 'checking') return 'checking';
            if (state === 'missing') return 'warn';
            if (state === 'disabled') return 'idle';
            return 'idle';
        }

        function applyCookieHealthCardTone(cardEl, tone) {
            if (!cardEl) return;
            cardEl.classList.remove(
                'border-slate-700/70', 'bg-slate-950/70',
                'border-sky-500/40', 'bg-sky-500/10',
                'border-emerald-500/40', 'bg-emerald-500/10',
                'border-amber-500/40', 'bg-amber-500/10',
                'border-rose-500/45', 'bg-rose-500/10'
            );
            if (tone === 'checking') {
                cardEl.classList.add('border-sky-500/40', 'bg-sky-500/10');
                return;
            }
            if (tone === 'success') {
                cardEl.classList.add('border-emerald-500/40', 'bg-emerald-500/10');
                return;
            }
            if (tone === 'warn') {
                cardEl.classList.add('border-amber-500/40', 'bg-amber-500/10');
                return;
            }
            if (tone === 'error') {
                cardEl.classList.add('border-rose-500/45', 'bg-rose-500/10');
                return;
            }
            cardEl.classList.add('border-slate-700/70', 'bg-slate-950/70');
        }

        function renderCookieHealthCards() {
            const meta = window.providerMeta || [];
            meta.forEach((p) => {
                const entry = cookieHealthState?.[p.name] || normalizeCookieHealthEntry({}, p.name);
                const cardEl = document.getElementById(`cookie-health-${p.name}-card`);
                const textEl = document.getElementById(`cookie-health-${p.name}-text`);
                const tone = getCookieHealthTone(entry);
                if (cardEl) applyCookieHealthCardTone(cardEl, tone);
                if (!textEl) return;
                const bits = [entry.message];
                if (entry.last_checked_at) bits.push(`上次检测 ${entry.last_checked_at}`);
                if (entry.last_success_at && entry.state !== 'valid') bits.push(`上次成功 ${entry.last_success_at}`);
                if (entry.fail_count > 0 && entry.state !== 'valid') bits.push(`连续失败 ${entry.fail_count} 次`);
                textEl.innerText = bits.filter(Boolean).join('；');
                textEl.classList.remove('text-slate-400', 'text-sky-200', 'text-emerald-200', 'text-amber-200', 'text-rose-200');
                if (tone === 'checking') textEl.classList.add('text-sky-200');
                else if (tone === 'success') textEl.classList.add('text-emerald-200');
                else if (tone === 'warn') textEl.classList.add('text-amber-200');
                else if (tone === 'error') textEl.classList.add('text-rose-200');
                else textEl.classList.add('text-slate-400');
            });

            const checkBtn = document.getElementById('cookie-health-check-btn');
            if (checkBtn) {
                checkBtn.disabled = cookieHealthCheckBusy;
                checkBtn.classList.toggle('btn-disabled', cookieHealthCheckBusy);
                checkBtn.innerText = cookieHealthCheckBusy ? '检测中...' : '立即检测 Cookie';
            }
        }

        function applyCookieHealthState(payload) {
            if (!payload || typeof payload !== 'object') return;
            cookieHealthState = normalizeCookieHealthState(payload);
            resourceState = {
                ...resourceState,
                cookie_health: cookieHealthState
            };
            renderCookieHealthCards();
            renderResourceCookieHint();
            if (typeof updateCookieHealthBar === 'function') {
                updateCookieHealthBar(cookieHealthState);
            }
        }

        async function refreshCookieHealthStatus(force = false) {
            const settingsModule = await loadSettingsTabModule();
            if (settingsModule?.refreshCookieHealthStatus) {
                await settingsModule.refreshCookieHealthStatus({
                    force,
                    applyCookieHealthState,
                });
            }
        }

        async function checkCookiesNow(force = true, providers = null) {
            const settingsModule = await loadSettingsTabModule();
            if (settingsModule?.checkCookiesNow) {
                return await settingsModule.checkCookiesNow({
                    force,
                    providers,
                    isBusy: cookieHealthCheckBusy,
                    setBusy: (nextValue) => {
                        cookieHealthCheckBusy = !!nextValue;
                    },
                    renderCookieHealthCards,
                    getCookieHealthState: () => cookieHealthState,
                    applyCookieHealthState,
                    showToast,
                });
            }
            return false;
        }

        function buildLogSignature(logs, formatter) {
            const list = Array.isArray(logs) ? logs : [];
            const tail = list.length ? formatter(list[list.length - 1]) : '';
            return `${list.length}:${tail}`;
        }

        function decorateSummaryMetric(segment) {
            const raw = String(segment || '').trim();
            const parenMatch = raw.match(/^(.*?)\s*（(.*)）$/);
            if (parenMatch) {
                const head = decorateSummaryMetric(parenMatch[1]);
                const inner = String(parenMatch[2] || '')
                    .split(/[/，]/)
                    .map(part => String(part || '').trim())
                    .filter(Boolean)
                    .map(decorateSummaryMetric)
                    .join('<span class="text-slate-500"> / </span>');
                return `${head}<span class="text-slate-400">（</span>${inner}<span class="text-slate-400">）</span>`;
            }
            const match = raw.match(/^(.*?)(\d+)$/);
            if (!match) return escapeHtml(raw);

            const label = match[1].trim();
            const value = Number(match[2]);
            const classMap = {
                '新增/更新': 'summary-positive',
                '保持不变': 'summary-skip',
                '跳过文件': 'summary-skip',
                '跳过目录': 'summary-skip',
                '总扫描': 'summary-info',
                '过期记录': 'summary-skip',
                '失败目录': 'summary-fail',
                '删除文件': 'summary-delete',
                '删除目录': 'summary-delete',
                '删除 STRM': 'summary-delete',
                '删除空目录': 'summary-delete',
                '删除失败': 'summary-fail',
                '索引清理': 'summary-delete',
                '事件': 'summary-info',
                '完成': 'summary-positive',
                '失败': 'summary-fail',
                '生成': 'summary-positive',
                '删除': 'summary-delete',
                '生成 STRM': 'summary-positive',
                '删除 STRM': 'summary-delete',
                '局部读取目录': 'summary-info',
                '文件': 'summary-info',
                '需手动监控': 'summary-fail',
                '需补扫': 'summary-fail',
                '丢弃': 'summary-skip'
            };
            const colorClass = classMap[label];
            if (!colorClass) return escapeHtml(raw);

            const zeroClass = value === 0 ? ' summary-zero' : '';
            return `<span class="summary-metric ${colorClass}${zeroClass}">${escapeHtml(raw)}</span>`;
        }

        function decorateMonitorSummaryText(text) {
            const raw = String(text || '');
            const match = raw.match(/^(\d{2}-\d{2} \d{2}:\d{2}:\d{2}\s+)?(生成汇总:|清理汇总:|首层汇总:|变更同步汇总:)\s*(.*)$/);
            if (!match) return escapeHtml(raw);

            const timestamp = escapeHtml(match[1] || '');
            const prefix = escapeHtml(match[2]);
            const metrics = String(match[3] || '')
                .split(/[|，]/)
                .map(part => String(part || '').trim())
                .filter(Boolean)
                .map(decorateSummaryMetric)
                .join('<span class="text-slate-500"> | </span>');

            return `<span class="text-slate-400">${timestamp}${prefix} </span>${metrics}`;
        }

        function parseTaskDividerText(text) {
            const raw = String(text || '').trim();
            const match = raw.match(/^(\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})\s+[-—━]{3,}\s*(.*?)\s*[-—━]{3,}\s*$/u);
            if (!match) return null;
            return {
                timestamp: String(match[1] || ''),
                label: String(match[2] || '')
            };
        }

        function getTaskDividerTone(label) {
            const raw = String(label || '').trim();
            if (!raw) return '';
            if (/(任务开始|订阅开始)/.test(raw)) return 'start';
            if (/(执行失败|失败|异常|错误)/.test(raw)) return 'error';
            if (/(已中断|中断|取消)/.test(raw)) return 'warn';
            if (/(任务结束|订阅结束|执行成功|订阅成功|MD5 校验命中|已完成|完成|已结束)/.test(raw)) return 'success';
            return '';
        }

        function getLogEntryClass(item) {
            const level = item?.level || 'info';
            if (level !== 'task-divider') return `log-${level}`;
            const parsed = parseTaskDividerText(item?.text || '');
            const tone = getTaskDividerTone(parsed?.label || item?.text || '');
            return ['log-task-divider', tone ? `log-task-divider-${tone}` : ''].filter(Boolean).join(' ');
        }

        function formatMonitorTaskDividerHtml(text) {
            const raw = String(text || '').trim();
            const parsed = parseTaskDividerText(raw);
            if (!parsed) return escapeHtml(raw);

            const timestamp = escapeHtml(parsed.timestamp || '');
            const label = escapeHtml(parsed.label || '');
            return `
                <span class="log-task-divider-time">${timestamp}</span>
                <span class="log-task-divider-rule" aria-hidden="true"></span>
                <span class="log-task-divider-label">${label}</span>
                <span class="log-task-divider-rule" aria-hidden="true"></span>
            `;
        }

        function formatMonitorLogHtml(item) {
            const level = item?.level || 'info';
            const text = String(item?.text || '');
            if (level === 'task-divider') return formatMonitorTaskDividerHtml(text);
            if (text.includes('生成汇总:') || text.includes('清理汇总:') || text.includes('首层汇总:') || text.includes('变更同步汇总:')) {
                return decorateMonitorSummaryText(text);
            }
            return escapeHtml(text);
        }

        function monitorActionToken(action, name) {
            return `${action}::${String(name || '').trim()}`;
        }

        function isMonitorActionLocked(action, name) {
            return monitorActionLocks.has(monitorActionToken(action, name));
        }

        function setMonitorActionLock(action, name, locked) {
            const token = monitorActionToken(action, name);
            if (locked) monitorActionLocks.add(token);
            else monitorActionLocks.delete(token);
            renderMonitorTasks();
            lastMonitorRenderKey = buildMonitorRenderKey(monitorState);
        }

        function buildMonitorRenderKey(state) {
            return JSON.stringify({
                running: !!state?.running,
                current_task: state?.current_task || '',
                queued: Array.isArray(state?.queued) ? state.queued : [],
                next_runs: state?.next_runs || {},
                tasks: Array.isArray(state?.tasks) ? state.tasks : [],
                change_counts: state?.change_counts || {},
                locks: Array.from(monitorActionLocks).sort()
            });
        }

        // 运行记录列表在每次状态推送时都会重绘，重绘会打断键盘焦点和悬停；
        // 这里只比较真正影响列表的字段，内容没变就跳过整块 innerHTML 重建。
        function buildMonitorRunRenderKey(state) {
            return JSON.stringify({
                runs: (Array.isArray(state?.runs) ? state.runs : []).map(run => [
                    run?.id || '', run?.status || '', run?.summary || '', run?.subject || '',
                    run?.updated_at || run?.finished_at || '', Number(run?.child_count || 0),
                    Number(run?.children_done || 0),
                    // 合并行会把上游变更同步的结论显示在副行，它变了也要重绘。
                    [run?.upstream_change?.id || '', run?.upstream_change?.status || '',
                     run?.upstream_change?.summary || ''],
                    (Array.isArray(run?.children) ? run.children : [])
                        .map(item => [item?.id || '', item?.status || '', item?.subject || '']),
                ]),
                page: Number(state?.run_page || 1),
                has_more: !!state?.run_has_more,
                filtered: !!state?.run_filtered,
                loading: !!state?.run_loading,
                tasks: (Array.isArray(state?.tasks) ? state.tasks : [])
                    .map(task => [task?.name || '', task?.task_type || 'scan']),
            });
        }

        function pruneTaskIntroExpanded(expandedMap, tasks) {
            const validNames = new Set(
                (Array.isArray(tasks) ? tasks : [])
                    .map(item => String(item?.name || '').trim())
                    .filter(Boolean)
            );
            const next = {};
            Object.keys(expandedMap || {}).forEach((name) => {
                if (validNames.has(name) && expandedMap[name]) next[name] = true;
            });
            return next;
        }

        function isTaskIntroExpanded(expandedMap, taskName) {
            const normalizedName = String(taskName || '').trim();
            if (!normalizedName) return false;
            return !!expandedMap?.[normalizedName];
        }

        function toggleTaskIntroExpanded(expandedMap, taskName) {
            const normalizedName = String(taskName || '').trim();
            if (!normalizedName) return expandedMap;
            const next = { ...(expandedMap || {}) };
            if (next[normalizedName]) delete next[normalizedName];
            else next[normalizedName] = true;
            return next;
        }

        function normalizeSign115State(data) {
            const payload = data || {};
            return {
                ...sign115State,
                ...payload,
                enabled: !!payload?.enabled,
                running: !!payload?.running,
                state: String(payload?.state || sign115State.state || 'idle'),
                message: String(payload?.message || sign115State.message || ''),
                cron_time: String(payload?.cron_time || sign115State.cron_time || '09:00'),
                next_run: String(payload?.next_run || ''),
                reward_leaf: Math.max(0, Number(payload?.reward_leaf || 0) || 0),
                balance_leaf: payload?.balance_leaf === null || payload?.balance_leaf === undefined
                    ? null
                    : Math.max(0, Number(payload?.balance_leaf || 0) || 0),
                signed_today: payload?.signed_today === null || payload?.signed_today === undefined
                    ? null
                    : !!payload?.signed_today,
                last_checked_at: String(payload?.last_checked_at || ''),
                last_sign_at: String(payload?.last_sign_at || ''),
                last_trigger: String(payload?.last_trigger || '')
            };
        }

        function renderSign115Indicator() {
            const chip = document.getElementById('sign115-indicator');
            const textEl = document.getElementById('sign115-indicator-text');
            const menuLabelEl = document.getElementById('shell-more-sign-label');
            if (!chip || !textEl) return;

            const state = String(sign115State.state || 'idle');
            const enabled = !!sign115State.enabled;
            const running = !!sign115State.running;
            const rewardLeaf = Math.max(0, Number(sign115State.reward_leaf || 0) || 0);
            const balanceLeaf = sign115State.balance_leaf === null || sign115State.balance_leaf === undefined
                ? null
                : Math.max(0, Number(sign115State.balance_leaf || 0) || 0);

            const toneClasses = [
                'bg-slate-700/50',
                'text-slate-100',
                'border-slate-500/40',
                'hover:bg-slate-600'
            ];
            let label = '签到';
            let tone = 'idle';
            if (running || state === 'checking') {
                label = '签中';
                tone = 'checking';
                toneClasses.splice(0, toneClasses.length, 'bg-sky-500/20', 'text-sky-200', 'border-sky-400/40', 'hover:bg-sky-500/30');
            } else if (state === 'signed' || sign115State.signed_today === true) {
                label = '已签';
                tone = 'signed';
                toneClasses.splice(0, toneClasses.length, 'bg-emerald-500/20', 'text-emerald-200', 'border-emerald-400/40', 'hover:bg-emerald-500/30');
            } else if (state === 'unsigned' || sign115State.signed_today === false) {
                label = '未签';
                tone = 'unsigned';
                toneClasses.splice(0, toneClasses.length, 'bg-amber-500/20', 'text-amber-200', 'border-amber-400/40', 'hover:bg-amber-500/30');
            } else if (state === 'error') {
                label = '异常';
                tone = 'error';
                toneClasses.splice(0, toneClasses.length, 'bg-rose-500/20', 'text-rose-200', 'border-rose-400/40', 'hover:bg-rose-500/30');
            }

            textEl.innerText = label;
            if (menuLabelEl) menuLabelEl.innerText = label;
            chip.dataset.signTone = tone;
            chip.classList.remove(
                'bg-slate-700/50', 'text-slate-100', 'border-slate-500/40', 'hover:bg-slate-600',
                'bg-sky-500/20', 'text-sky-200', 'border-sky-400/40', 'hover:bg-sky-500/30',
                'bg-emerald-500/20', 'text-emerald-200', 'border-emerald-400/40', 'hover:bg-emerald-500/30',
                'bg-amber-500/20', 'text-amber-200', 'border-amber-400/40', 'hover:bg-amber-500/30',
                'bg-rose-500/20', 'text-rose-200', 'border-rose-400/40', 'hover:bg-rose-500/30'
            );
            chip.classList.add(...toneClasses);

            const titleBits = [];
            if (sign115State.message) titleBits.push(sign115State.message);
            if (rewardLeaf > 0) titleBits.push(`本次获得：${rewardLeaf} 枫叶`);
            if (balanceLeaf !== null) titleBits.push(`当前枫叶：${balanceLeaf}`);
            if (sign115State.next_run) titleBits.push(`下次自动签到：${sign115State.next_run}`);
            if (!enabled) titleBits.push('定时签到未启用，可手动点击签到');
            chip.title = titleBits.join(' | ') || '115 每日签到状态';
        }

        function renderSign115SettingsHint() {
            const hintEl = document.getElementById('sign115-settings-hint');
            const cardEl = document.getElementById('sign115-settings-status-card');
            if (!hintEl) return;
            const bits = [];
            let tone = 'idle';
            if (sign115State.running || sign115State.state === 'checking') {
                bits.push('正在执行签到...');
                tone = 'checking';
            } else if (sign115State.state === 'signed' || sign115State.signed_today === true) {
                bits.push('今天已签到');
                tone = 'signed';
            } else if (sign115State.state === 'unsigned' || sign115State.signed_today === false) {
                bits.push('今天未签到');
                tone = 'unsigned';
            } else if (sign115State.state === 'error') {
                bits.push('签到异常');
                tone = 'error';
            }
            if (!sign115State.enabled) bits.push('未启用定时签到（可手动签到）');
            if (sign115State.reward_leaf > 0) bits.push(`本次获得 ${Math.max(0, Number(sign115State.reward_leaf || 0))} 枫叶`);
            if (sign115State.balance_leaf !== null && sign115State.balance_leaf !== undefined) {
                bits.push(`当前枫叶 ${Math.max(0, Number(sign115State.balance_leaf || 0))}`);
            }
            if (sign115State.next_run) bits.push(`下次自动签到 ${sign115State.next_run}`);
            if (sign115State.message) bits.push(sign115State.message);
            if (cardEl) cardEl.dataset.signTone = tone;
            hintEl.innerText = bits.join('；') || '尚未检查签到状态';
        }

        function applySign115State(data) {
            if (!data) return;
            sign115State = normalizeSign115State(data);
            renderSign115Indicator();
            renderSign115SettingsHint();
        }

        async function refreshSign115Status(force = false) {
            const settingsModule = await loadSettingsTabModule();
            if (settingsModule?.refreshSign115Status) {
                await settingsModule.refreshSign115Status({
                    force,
                    applySign115State,
                });
            }
        }

        async function manualSign115(notify = false) {
            const settingsModule = await loadSettingsTabModule();
            if (settingsModule?.manualSign115) {
                await settingsModule.manualSign115({
                    notify,
                    sign115State,
                    applySign115State,
                    showToast,
                });
            }
        }

        function applyMainState(data) {
            const taskModule = tabRuntimeState.tabModuleCache.task;
            if (taskModule?.applyMainState) {
                taskModule.applyMainState(data, {
                    getIsRunning: () => isRunning,
                    btnTexts,
                    setIsRunning: (nextValue) => {
                        isRunning = !!nextValue;
                    },
                    getLastLogSignature: () => lastLogSignature,
                    setLastLogSignature: (nextValue) => {
                        lastLogSignature = String(nextValue || '');
                    },
                    buildLogSignature,
                    getLogEntryClass,
                    formatLogHtml: formatMonitorLogHtml,
                });
                return;
            }
            if (!data) return;
            if (data.running !== isRunning) updateButtonState(!!data.running);

            const logBox = document.getElementById('log-box');
            const logs = Array.isArray(data.logs) ? data.logs : [];
            const logSignature = buildLogSignature(logs, (item) => `${item?.level || 'info'}:${item?.text || ''}`);
            if (logSignature !== lastLogSignature) {
                logBox.innerHTML = logs.map(item => `<div class="${getLogEntryClass(item)}">${formatMonitorLogHtml(item)}</div>`).join('');
                logBox.scrollTop = logBox.scrollHeight;
                lastLogSignature = logSignature;
            }

            const p = data.progress || {};
            document.getElementById('prog-step').innerText = p.step || '空闲';
            document.getElementById('prog-percent').innerText = `${Number(p.percent || 0)}%`;
            document.getElementById('prog-bar').style.width = `${Number(p.percent || 0)}%`;
            document.getElementById('prog-detail').innerText = p.detail || '等待指令';

            if (data.next_run) {
                document.getElementById('next-run-container').classList.remove('hidden');
                document.getElementById('next-run-time').innerText = data.next_run;
            } else {
                document.getElementById('next-run-container').classList.add('hidden');
            }
        }

        function setMonitorSummary(summary) {
            const step = String(summary?.step || '空闲').trim() || '空闲';
            const detail = String(summary?.detail || '等待监控任务').trim() || '等待监控任务';
            const fullText = `当前状态：${step} / ${detail}`;

            const summaryStep = document.getElementById('monitor-summary-step');
            if (summaryStep) summaryStep.innerText = step;
            const summaryDetail = document.getElementById('monitor-summary-detail');
            if (summaryDetail) {
                summaryDetail.innerText = detail;
                summaryDetail.setAttribute('title', detail);
            }
            const summaryPill = document.getElementById('monitor-summary-pill');
            if (summaryPill) {
                summaryPill.setAttribute('title', fullText);
                summaryPill.setAttribute('aria-label', fullText);
            }
        }

        function applyMonitorState(data, { forceRender = false } = {}) {
            if (data && (monitorState.run_filtered || monitorState.run_loading || monitorState.run_page > 1)) {
                data = {
                    ...data,
                    runs: monitorState.runs,
                    run_has_more: monitorState.run_has_more,
                    run_next_cursor: monitorState.run_next_cursor,
                };
            }
            const monitorModule = tabRuntimeState.tabModuleCache.monitor;
            if (monitorModule?.applyMonitorState) {
                monitorModule.applyMonitorState(data, {
                    forceRender,
                    getMonitorState: () => monitorState,
                    setMonitorState: (nextValue) => {
                        monitorState = { ...nextValue };
                    },
                    getIntroExpanded: () => monitorTaskIntroExpanded,
                    setIntroExpanded: (nextValue) => {
                        monitorTaskIntroExpanded = { ...(nextValue || {}) };
                    },
                    pruneTaskIntroExpanded,
                    buildMonitorRenderKey,
                    getLastMonitorRenderKey: () => lastMonitorRenderKey,
                    setLastMonitorRenderKey: (nextValue) => {
                        lastMonitorRenderKey = String(nextValue || '');
                    },
                    buildMonitorRunRenderKey,
                    getLastMonitorRunRenderKey: () => lastMonitorRunRenderKey,
                    setLastMonitorRunRenderKey: (nextValue) => {
                        lastMonitorRunRenderKey = String(nextValue || '');
                    },
                    renderMonitorTasks,
                    renderMonitorLogs,
                    afterApply: (nextState) => {
                        resourceState.monitor_tasks = nextState.tasks || resourceState.monitor_tasks || [];
                        syncResourceMonitorTaskOptions(document.getElementById('resource_job_savepath')?.value || '');
                        maybeRefreshInboxTaskStatus();
                    },
                });
                return;
            }
            if (!data) return;
            const incomingSegments = Array.isArray(data.log_segments) ? data.log_segments : null;
            const currentSegments = Array.isArray(monitorState.log_segments) ? monitorState.log_segments : [];
            let logSegments = currentSegments;
            if (incomingSegments) {
                const previousTotal = Number(monitorState.log_segment_total || 0) || currentSegments.length;
                const nextTotal = Number(data.log_segment_total || 0) || incomingSegments.length;
                if (nextTotal < previousTotal || currentSegments.length <= incomingSegments.length) {
                    logSegments = incomingSegments;
                } else {
                    const incomingIds = new Set(incomingSegments.map(segment => String(segment?.id || '')).filter(Boolean));
                    const olderSegments = currentSegments.filter(segment => {
                        const id = String(segment?.id || '');
                        return id && !incomingIds.has(id);
                    });
                    logSegments = [...olderSegments, ...incomingSegments];
                }
            }
            monitorState = {
                ...monitorState,
                ...data,
                tasks: Array.isArray(data.tasks) ? data.tasks : (monitorState.tasks || []),
                logs: Array.isArray(data.logs) ? data.logs : (monitorState.logs || []),
                log_segments: logSegments,
                log_segment_total: Number(data.log_segment_total || monitorState.log_segment_total || logSegments.length) || logSegments.length,
                log_segment_has_more: logSegments.length < (Number(data.log_segment_total || monitorState.log_segment_total || logSegments.length) || logSegments.length),
                runs: monitorState.run_page > 1 ? (monitorState.runs || []) : (Array.isArray(data.runs) ? data.runs : (monitorState.runs || [])),
                run_has_more: data.run_has_more !== undefined ? !!data.run_has_more : !!monitorState.run_has_more,
                run_next_cursor: data.run_next_cursor ?? monitorState.run_next_cursor ?? '',
                run_retention: data.run_retention || monitorState.run_retention || { mode: 'longterm', days: 30 },
                queued: Array.isArray(data.queued) ? data.queued : (monitorState.queued || []),
                next_runs: data.next_runs || monitorState.next_runs || {},
                summary: data.summary || monitorState.summary || { step: '空闲', detail: '等待监控任务' }
            };
            monitorTaskIntroExpanded = pruneTaskIntroExpanded(monitorTaskIntroExpanded, monitorState.tasks);

            setMonitorSummary(monitorState.summary);

            const renderKey = buildMonitorRenderKey(monitorState);
            if (forceRender || renderKey !== lastMonitorRenderKey) {
                renderMonitorTasks();
                lastMonitorRenderKey = renderKey;
            }
            const runRenderKey = buildMonitorRunRenderKey(monitorState);
            if (forceRender || runRenderKey !== lastMonitorRunRenderKey) renderMonitorLogs();
            resourceState.monitor_tasks = monitorState.tasks || resourceState.monitor_tasks || [];
            syncResourceMonitorTaskOptions(document.getElementById('resource_job_savepath')?.value || '');
            maybeRefreshInboxTaskStatus();
        }

        function startStatusFallbackPolling() {
            if (statusFallbackTimer) return;
            statusFallbackTimer = window.setInterval(async () => {
                try {
                    const payload = await window.MediaHubApi.getJson('/status-summary');
                    applyMainState(payload.main);
                    applyMonitorState(payload.monitor);
                    applySubscriptionState(payload.subscription);
                    applySign115State(payload.sign115);
                    applyCookieHealthState(payload.cookie_health);
                    applyResourceChannelSyncState(payload.resource_channel_sync);
                    applyResourceJobsSignalState(payload.resource_jobs);
                } catch (e) {}
            }, STATUS_FALLBACK_INTERVAL);
        }

        function stopStatusFallbackPolling() {
            if (!statusFallbackTimer) return;
            window.clearInterval(statusFallbackTimer);
            statusFallbackTimer = null;
        }

        function normalizeResourceChannelSyncState(value) {
            const source = value && typeof value === 'object' ? value : {};
            return {
                submitted: !!source.submitted,
                running: !!source.running,
                cancel_requested: !!source.cancel_requested,
                cancelled: !!source.cancelled,
                started_at: String(source.started_at || ''),
                started_ts: Number(source.started_ts || 0) || 0,
                finished_at: String(source.finished_at || ''),
                finished_ts: Number(source.finished_ts || 0) || 0,
                duration_ms: Math.max(0, Number(source.duration_ms || source.last_result?.duration_ms || 0) || 0),
                last_updated_at: String(source.last_updated_at || ''),
                last_result: source.last_result && typeof source.last_result === 'object' ? source.last_result : {},
                last_error: String(source.last_error || '')
            };
        }

        function isResourceChannelSyncActive(state = resourceState.channel_sync) {
            const syncState = normalizeResourceChannelSyncState(state);
            return !!syncState.submitted || !!syncState.running;
        }

        function handleResourceChannelSyncStateChange(previousState, nextState, { refreshOnComplete = true } = {}) {
            const prev = normalizeResourceChannelSyncState(previousState);
            const next = normalizeResourceChannelSyncState(nextState);
            const wasActive = !!prev.submitted || !!prev.running;
            const isActive = !!next.submitted || !!next.running;
            if (isActive) {
                if (currentTab === 'resource' && !document.hidden) {
                    scheduleResourcePolling(RESOURCE_SYNC_POLL_INTERVAL);
                }
                if (!resourceSyncBusy && !resourceSyncCancelBusy) {
                    setResourceTgHealthState({
                        visible: true,
                        tone: 'loading',
                        title: next.cancel_requested ? '频道同步停止中' : '频道同步后台运行中',
                        meta: next.cancel_requested ? '等待当前批次收尾' : '',
                        note: '',
                    });
                }
                return;
            }
            if (!wasActive || !next.finished_at || next.finished_at === lastResourceChannelSyncFinishNotifiedAt) return;
            lastResourceChannelSyncFinishNotifiedAt = next.finished_at;

            const result = next.last_result && typeof next.last_result === 'object' ? next.last_result : {};
            const durationMs = Math.max(0, Number(next.duration_ms || result.duration_ms || 0) || 0);
            if (next.cancelled || result.cancelled) {
                applyResourceTgHealthFromSyncResult(
                    { ...result, queued: false, cancelled: true },
                    durationMs,
                    resourceTgLastLatencyMs,
                );
            } else if (next.last_error) {
                setResourceTgHealthResult({
                    tone: 'error',
                    title: '频道同步失败',
                    detail: next.last_error,
                    durationMs,
                    includeLatency: false,
                    detailFirst: true,
                });
            } else {
                applyResourceTgHealthFromSyncResult({ ...result, queued: false }, durationMs, resourceTgLastLatencyMs);
            }
            const searchInputKeyword = String(document.getElementById('resource-search-input')?.value || '').trim();
            const searchKeyword = searchInputKeyword || String(resourceState.search || '').trim();
            if (
                refreshOnComplete
                && currentTab === 'resource'
                && !document.hidden
                && !searchKeyword
                && typeof refreshResourceState === 'function'
            ) {
                void refreshResourceState({ allowSearch: false });
            }
        }

        function applyResourceChannelSyncState(payload, options = {}) {
            if (!payload || typeof payload !== 'object') return;
            const previous = resourceState.channel_sync || {};
            const next = normalizeResourceChannelSyncState(payload);
            resourceState = { ...resourceState, channel_sync: next };
            handleResourceChannelSyncStateChange(previous, next, options);
            if (typeof window.syncResourceActionButtons === 'function') {
                window.syncResourceActionButtons();
            } else if (typeof window.renderResourceBoardHint === 'function') {
                window.renderResourceBoardHint();
            }
        }

        function normalizeResourceItemStatusFromJob(status) {
            const normalized = String(status || '').trim().toLowerCase();
            if (normalized === 'running') return 'importing';
            if (normalized === 'pending') return 'queued';
            if (['queued', 'importing', 'submitted', 'completed', 'failed'].includes(normalized)) return normalized;
            return '';
        }

        function getResourceJobId(job = {}) {
            return Number(job?.id || 0) || 0;
        }

        function normalizeResourceJobStatus(status) {
            return String(status || '').trim().toLowerCase();
        }

        function isResourceJobActiveStatus(status) {
            return ['pending', 'running', 'submitted'].includes(normalizeResourceJobStatus(status));
        }

        function normalizeResourceJobListFilter(value = 'all') {
            const normalized = String(value || 'all').trim().toLowerCase();
            return ['all', 'active', 'submitted', 'completed', 'failed'].includes(normalized) ? normalized : 'all';
        }

        function doesResourceJobMatchFilter(job = {}, filter = 'all') {
            const normalizedFilter = normalizeResourceJobListFilter(filter);
            const status = normalizeResourceJobStatus(job?.status || '');
            if (normalizedFilter === 'active') return isResourceJobActiveStatus(status);
            if (normalizedFilter === 'submitted') return status === 'submitted';
            if (normalizedFilter === 'completed') return status === 'completed';
            if (normalizedFilter === 'failed') return status === 'failed';
            return true;
        }

        function hasResourceJobSignalDiff(previousJob = {}, nextJob = {}) {
            return ['id', 'resource_id', 'status', 'status_detail', 'updated_at', 'finished_at', 'last_triggered_at']
                .some(key => String(previousJob?.[key] ?? '') !== String(nextJob?.[key] ?? ''));
        }

        function mergeResourceJobSignalIntoList(jobs = [], latestJob = {}, { filter = 'all', addWhenMatched = false } = {}) {
            const sourceJobs = Array.isArray(jobs) ? jobs : [];
            const jobId = getResourceJobId(latestJob);
            if (!jobId) return { jobs: sourceJobs, changed: false };

            const signalJob = {
                ...latestJob,
                id: jobId,
                resource_id: Number(latestJob?.resource_id || 0) || 0,
                status: normalizeResourceJobStatus(latestJob?.status || ''),
            };
            const matchedFilter = doesResourceJobMatchFilter(signalJob, filter);
            let changed = false;
            let found = false;
            const nextJobs = [];
            sourceJobs.forEach((job) => {
                if (getResourceJobId(job) !== jobId) {
                    nextJobs.push(job);
                    return;
                }
                found = true;
                if (!matchedFilter) {
                    changed = true;
                    return;
                }
                const mergedJob = { ...job, ...signalJob };
                if (hasResourceJobSignalDiff(job, mergedJob)) changed = true;
                nextJobs.push(mergedJob);
            });
            if (!found && addWhenMatched && matchedFilter) {
                nextJobs.unshift(signalJob);
                changed = true;
            }
            return { jobs: changed ? nextJobs : sourceJobs, changed };
        }

        function applyResourceJobStatusToItems(items = [], resourceId = 0, status = '') {
            if (!resourceId || !status || !Array.isArray(items)) return items;
            let changed = false;
            const nextItems = items.map((item) => {
                if (Number(item?.id || 0) !== resourceId || String(item?.status || '') === status) return item;
                changed = true;
                return { ...item, status };
            });
            return changed ? nextItems : items;
        }

        function applyResourceJobStatusToSections(sections = [], resourceId = 0, status = '') {
            if (!resourceId || !status || !Array.isArray(sections)) return sections;
            let changed = false;
            const nextSections = sections.map((section) => {
                const items = Array.isArray(section?.items) ? section.items : [];
                const nextItems = applyResourceJobStatusToItems(items, resourceId, status);
                if (nextItems === items) return section;
                changed = true;
                return { ...section, items: nextItems };
            });
            return changed ? nextSections : sections;
        }

        function applyResourceJobSignalToResourceState(job = {}) {
            const resourceId = Number(job?.resource_id || 0) || 0;
            const status = normalizeResourceItemStatusFromJob(job?.status || '');
            const jobId = getResourceJobId(job);
            if ((!resourceId || !status) && !jobId) return false;
            const currentItems = Array.isArray(resourceState.items) ? resourceState.items : [];
            const currentChannelSections = Array.isArray(resourceState.channel_sections) ? resourceState.channel_sections : [];
            const currentSearchSections = Array.isArray(resourceState.search_sections) ? resourceState.search_sections : [];
            const nextItems = applyResourceJobStatusToItems(currentItems, resourceId, status);
            const nextChannelSections = applyResourceJobStatusToSections(currentChannelSections, resourceId, status);
            const nextSearchSections = applyResourceJobStatusToSections(currentSearchSections, resourceId, status);
            const jobPageFilter = normalizeResourceJobListFilter(resourceState?.job_pagination?.status || resourceJobFilter || 'all');
            const nextJobsResult = mergeResourceJobSignalIntoList(resourceState.jobs || [], job, {
                filter: jobPageFilter,
                addWhenMatched: false,
            });
            const nextActiveJobsResult = mergeResourceJobSignalIntoList(resourceState.active_jobs || [], job, {
                filter: 'active',
                addWhenMatched: isResourceJobActiveStatus(job?.status || ''),
            });
            const selectedChanged = selectedResourceItem && Number(selectedResourceItem?.id || 0) === resourceId;
            const pageSize = Math.max(1, Number(resourceState?.job_pagination?.page_size || 10) || 10);
            const nextPageJobs = nextJobsResult.jobs.slice(0, pageSize);
            const changed = nextItems !== currentItems
                || nextChannelSections !== currentChannelSections
                || nextSearchSections !== currentSearchSections
                || nextJobsResult.changed
                || nextPageJobs.length !== nextJobsResult.jobs.length
                || nextActiveJobsResult.changed
                || selectedChanged;
            if (!changed) return false;
            resourceState = {
                ...resourceState,
                items: nextItems,
                jobs: nextPageJobs,
                active_jobs: nextActiveJobsResult.jobs,
                channel_sections: nextChannelSections,
                search_sections: nextSearchSections,
            };
            if (selectedChanged) {
                selectedResourceItem = { ...selectedResourceItem, status };
            }
            if (currentTab === 'resource') {
                if (typeof renderResourceJobs === 'function') renderResourceJobs();
                if (typeof syncResourceJobModalTrigger === 'function') syncResourceJobModalTrigger();
                renderResourceBoard();
                renderResourceBoardHint();
            }
            return true;
        }

        function normalizeResourceJobsSignalState(value) {
            const source = value && typeof value === 'object' ? value : {};
            return {
                revision: Number(source.revision || 0) || 0,
                updated_at: String(source.updated_at || ''),
                reason: String(source.reason || ''),
                latest_job: source.latest_job && typeof source.latest_job === 'object' ? source.latest_job : {},
            };
        }

        function applyResourceJobsSignalState(payload) {
            if (!payload || typeof payload !== 'object') return;
            const previous = resourceJobsSignalState || { revision: 0 };
            const next = normalizeResourceJobsSignalState(payload);
            resourceJobsSignalState = next;
            if (next.revision <= 0 || next.revision === Number(previous.revision || 0)) return;
            applyResourceJobSignalToResourceState(next.latest_job);
            if (!document.hidden) {
                scheduleResourcePolling(1000);
            }
        }

        function getResourcePollingDelay() {
            const resourceTabVisible = currentTab === 'resource' && !document.hidden;
            if (resourceTabVisible && isResourceChannelSyncActive()) {
                return RESOURCE_SYNC_POLL_INTERVAL;
            }
            if (resourceTabVisible) {
                return statusStreamHealthy ? RESOURCE_POLL_SSE_INTERVAL : RESOURCE_POLL_ACTIVE_INTERVAL;
            }
            if (hasActiveResourceJobs()) {
                return RESOURCE_POLL_ACTIVE_INTERVAL;
            }
            return statusStreamHealthy ? RESOURCE_POLL_IDLE_INTERVAL : RESOURCE_POLL_SSE_INTERVAL;
        }

        async function runResourcePollingTick() {
            if (resourcePollInFlight) {
                scheduleResourcePolling();
                return;
            }
            resourcePollInFlight = true;
            try {
                const keyword = String(document.getElementById('resource-search-input')?.value || resourceState.search || '').trim();
                const resourceTabVisible = currentTab === 'resource' && !document.hidden;
                const scraperJobsActive = typeof hasActiveScraperJobs === 'function' && hasActiveScraperJobs();
                const scraperJobsVisible = resourceJobModalOpen && taskCenterTab === 'scraper';
                if (resourceTabVisible) {
                    if (isResourceChannelSyncActive()) {
                        await refreshResourceState({ allowSearch: false, compact: true });
                    } else if (keyword && !isDirectImportInput(keyword)) {
                        await refreshResourceJobsOnly();
                    } else {
                        await refreshResourceState({ compact: true });
                    }
                    if ((scraperJobsActive || scraperJobsVisible) && typeof fetchScraperJobsState === 'function') {
                        await fetchScraperJobsState({ silent: true });
                    }
                } else if (hasActiveResourceJobs() || scraperJobsVisible || !statusStreamHealthy) {
                    if (typeof refreshTaskCenterJobsOnly === 'function' && (scraperJobsActive || scraperJobsVisible)) {
                        await refreshTaskCenterJobsOnly();
                    } else {
                        await refreshResourceJobsOnly();
                    }
                }
            } finally {
                resourcePollInFlight = false;
                scheduleResourcePolling();
            }
        }

        let resourcePollingPaused = false;

        function pauseResourcePolling() {
            resourcePollingPaused = true;
            if (resourcePollTimer) {
                window.clearTimeout(resourcePollTimer);
                resourcePollTimer = null;
            }
        }

        function resumeResourcePolling(delay = 500) {
            resourcePollingPaused = false;
            scheduleResourcePolling(delay);
        }

        function scheduleResourcePolling(delayOverride = null) {
            if (resourcePollingPaused) return;
            if (resourcePollTimer) {
                window.clearTimeout(resourcePollTimer);
                resourcePollTimer = null;
            }
            const parsedDelay = Number(delayOverride);
            const delay = Number.isFinite(parsedDelay) && parsedDelay >= 0
                ? parsedDelay
                : getResourcePollingDelay();
            resourcePollTimer = window.setTimeout(() => {
                void runResourcePollingTick();
            }, Math.max(1000, delay));
        }
        window.scheduleResourcePolling = scheduleResourcePolling;

        function connectStatusStream() {
            if (!window.EventSource) {
                statusStreamHealthy = false;
                startStatusFallbackPolling();
                scheduleResourcePolling(RESOURCE_POLL_ACTIVE_INTERVAL);
                return;
            }
            if (statusEventSource) statusEventSource.close();
            statusStreamHealthy = false;
            statusEventSource = new EventSource('/events');
            statusEventSource.addEventListener('state', (event) => {
                try {
                    const payload = JSON.parse(event.data || '{}');
                    stopStatusFallbackPolling();
                    const changed = Array.isArray(payload._changed) ? payload._changed : null;
                    if (changed) {
                        if (changed.includes('main') && payload.main) applyMainState(payload.main);
                        if (changed.includes('monitor') && payload.monitor) applyMonitorState(payload.monitor);
                        if (changed.includes('subscription') && payload.subscription) applySubscriptionState(payload.subscription);
                        if (changed.includes('sign115') && payload.sign115) applySign115State(payload.sign115);
                        if (changed.includes('cookie_health') && payload.cookie_health) applyCookieHealthState(payload.cookie_health);
                        if (changed.includes('resource_channel_sync') && payload.resource_channel_sync) applyResourceChannelSyncState(payload.resource_channel_sync);
                        if (changed.includes('resource_jobs') && payload.resource_jobs) applyResourceJobsSignalState(payload.resource_jobs);
                    } else {
                        if (payload.main) applyMainState(payload.main);
                        if (payload.monitor) applyMonitorState(payload.monitor);
                        if (payload.subscription) applySubscriptionState(payload.subscription);
                        if (payload.sign115) applySign115State(payload.sign115);
                        if (payload.cookie_health) applyCookieHealthState(payload.cookie_health);
                        if (payload.resource_channel_sync) applyResourceChannelSyncState(payload.resource_channel_sync);
                        if (payload.resource_jobs) applyResourceJobsSignalState(payload.resource_jobs);
                    }
                } catch (err) {
                    console.warn('Status stream parse failed', err);
                }
            });
            statusEventSource.onopen = () => {
                statusStreamHealthy = true;
                sseReconnectAttempt = 0;
                stopStatusFallbackPolling();
                scheduleResourcePolling();
            };
            statusEventSource.onerror = () => {
                statusStreamHealthy = false;
                startStatusFallbackPolling();
                scheduleResourcePolling(RESOURCE_POLL_ACTIVE_INTERVAL);
                statusEventSource.close();
                sseReconnectAttempt += 1;
                const delay = Math.min(
                    SSE_RECONNECT_MAX_MS,
                    SSE_RECONNECT_BASE_MS * Math.pow(2, sseReconnectAttempt - 1)
                );
                window.setTimeout(() => {
                    connectStatusStream();
                }, delay);
            };
        }

        (function wrapPostJsonForRequestPriority() {
            if (!window.MediaHubApi || typeof window.MediaHubApi.postJson !== 'function') return;
            var originalPostJson = window.MediaHubApi.postJson.bind(window.MediaHubApi);
            window.MediaHubApi.postJson = async function () {
                pauseResourcePolling();
                try {
                    return await originalPostJson.apply(this, arguments);
                } finally {
                    resumeResourcePolling();
                }
            };
        })();

        function formatTimeText(value) {
            if (!value) return '--';
            const d = new Date(value);
            if (Number.isNaN(d.getTime())) return String(value);
            return d.toLocaleString();
        }

        async function renderVersionInfoPanel() {
            const aboutModule = await loadAboutTabModule();
            if (!aboutModule?.renderVersionInfoPanel) return;
            aboutModule.renderVersionInfoPanel({
                versionInfo,
                fallbackProjectUrl: VERSION_FALLBACK_PROJECT_URL,
                fallbackChangelogUrl: VERSION_FALLBACK_CHANGELOG_URL,
                formatTimeText,
                escapeHtml,
            });
        }

        function showHelp(text) {
            const normalized = String(text || '').replace(/\\n/g, '\n');
            const titleEl = document.getElementById('help-modal-title');
            if (titleEl) titleEl.textContent = '参数说明';
            const body = document.getElementById('help-modal-body');
            if (body) {
                body.classList.remove('help-rich');
                body.classList.add('help-text');
                body.textContent = normalized;
            }
            document.getElementById('help-modal').classList.remove('hidden');
        }

        // 富文本版说明：内容较长、需要分节和示例时用（如设置页的批量整理过滤词）。
        function showHelpHtml(title, html) {
            const titleEl = document.getElementById('help-modal-title');
            if (titleEl) titleEl.textContent = String(title || '参数说明');
            const body = document.getElementById('help-modal-body');
            if (body) {
                body.classList.remove('help-text');
                body.classList.add('help-rich');
                body.innerHTML = String(html || '');
            }
            document.getElementById('help-modal').classList.remove('hidden');
        }

        // 设置页「STRM 设置 / Seerr 与影视库」的分区说明：内容较长，收进 i 按钮，
        // 一级界面只留字段名，不再平铺大段说明。
        const STRM_SETTINGS_HELP_HTML = `
            <div class="help-rich-section">
                <div class="help-rich-title">这块管什么</div>
                <div class="help-rich-text">给媒体服务器（极影视 / Emby / Jellyfin）生成 <code>.strm</code> 播放文件：网盘里只放这个几百字节的文本，播放器打开它时再来面板要真实播放地址。</div>
                <div class="help-rich-text">不生成 .strm 也能用面板下载、复制、整理；这块只影响「媒体服务器能不能直接播网盘里的片」。</div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">对外访问地址</div>
                <div class="help-rich-text">填媒体服务器能访问到本容器的地址，例如 <code>http://192.168.1.20:18080</code>。生成的链接形如 <code>http://该地址/strm/proxy?path=...</code>。</div>
                <div class="help-rich-text">播放器读 .strm 时先问面板，面板解析 115 下载地址后 302 跳转给播放器跟随。填 <code>localhost</code> / <code>127.0.0.1</code> 会让媒体服务器打不开。</div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">限频与缓存</div>
                <div class="help-rich-row">
                    <span class="help-rich-key">115 API 最小间隔</span>
                    <span class="help-rich-text">全局请求间隔。越大越稳、越小越快，建议 0.25~0.6 秒。</span>
                </div>
                <div class="help-rich-row">
                    <span class="help-rich-key">目录缓存 TTL</span>
                    <span class="help-rich-text">115 目录列表缓存多久。设 0 表示每次都直连 115。</span>
                </div>
                <div class="help-rich-row">
                    <span class="help-rich-key">下载链接缓存 TTL</span>
                    <span class="help-rich-text">同一个文件的下载地址缓存多久。设 0 表示每次重新解析。</span>
                </div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">扫描后缀名</div>
                <div class="help-rich-text">只给这些后缀的文件生成 .strm，其它文件跳过（也会计入批量任务的跳过数）。一般只填视频后缀。</div>
            </div>
        `;

        function showStrmHelp() {
            showHelpHtml('STRM 设置说明', STRM_SETTINGS_HELP_HTML);
        }

        const SEERR_SETTINGS_HELP_HTML = `
            <div class="help-rich-section">
                <div class="help-rich-title">干什么用的</div>
                <div class="help-rich-text">让 Seerr（Jellyseerr / Overseerr）把本面板当成一台 Radarr（电影）和一台 Sonarr（剧集）。家人在点播门户点一下，这里就自动建订阅并开始找资源。</div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">怎么接</div>
                <div class="help-rich-text">Seerr「设置 → 服务」里分别添加 Radarr 和 Sonarr：地址填 <code>http://面板地址</code>，API Key 填这一页生成的同一个密钥。两条都加，Radarr 管电影、Sonarr 管剧集，保存后显示连接成功即可。</div>
                <div class="help-rich-text">密钥留空等于关闭点播接口，Seerr 会连不上。</div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">点播之后会怎样</div>
                <div class="help-rich-text">自动建订阅任务 → 搜索资源 → 转存 → 入库 → 生成 STRM，和手动订阅同一条链路。</div>
                <div class="help-rich-text">只有在 Seerr 里勾选「从 Sonarr / Radarr 中删除」时才会删掉这里的订阅任务；只删点播请求不会删。</div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">保存目录</div>
                <div class="help-rich-text">电影与剧集各一个落点，和推荐页订阅共用。电影自动建「片名 (年份) [tmdbid-编号]」，剧集建「剧名 (年份) [tmdbid-编号]/Season NN」。留空则回退到旧版默认保存目录。</div>
            </div>
        `;

        function showSeerrHelp() {
            showHelpHtml('Seerr 点播说明', SEERR_SETTINGS_HELP_HTML);
        }

        const JYS_BRIDGE_HELP_HTML = `
            <div class="help-rich-section">
                <div class="help-rich-title">干什么用的</div>
                <div class="help-rich-text">复用影视库里已经建好的索引（极影视 / Emby / Jellyfin 都能接），做两件事：</div>
                <div class="help-rich-row">
                    <span class="help-rich-key">① 库存判重</span>
                    <span class="help-rich-text">「资源推荐」页标出哪部片你库里已经有了，避免重复订阅。</span>
                </div>
                <div class="help-rich-row">
                    <span class="help-rich-key">② Emby 桥</span>
                    <span class="help-rich-text">Seerr 不认的库（如极影视）在这里转成 Emby 协议，让它能读索引判重。</span>
                </div>
                <div class="help-rich-text">全程只读：不写回影视库、不代理播放。</div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">能接哪些库</div>
                <div class="help-rich-text"><b>极影视</b>（极空间）、<b>Emby</b>、<b>Jellyfin</b> 都走 Emby 协议，填地址和账号即可。</div>
                <div class="help-rich-text">Seerr 本身就能直连 Emby / Jellyfin / Plex，这时候接进来只是为了「资源推荐」页的已有角标与库存索引，不必再让 Seerr 走桥。</div>
                <div class="help-rich-text">飞牛影视<b>没有</b> Emby 兼容接口（它走私有 API，第三方接入要单独适配），直接填 <code>http://IP:5666</code> 连不上；推荐在飞牛上装一个 Emby / Jellyfin 读同一批媒体文件，再把它填进来。飞牛原生接口排在后续。</div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">首次配置顺序</div>
                <div class="help-rich-text">1）点「添加影视库」，选类型并填地址与媒体库账号密码（极影视通常 <code>http://极空间内网IP:8021</code>，账号不是极空间登录号；Emby / Jellyfin 默认 8096 端口）。</div>
                <div class="help-rich-text">2）点该库的「测试连通性」确认能登录并读到媒体库列表。</div>
                <div class="help-rich-text">3）保存配置，再点「立即刷新库存索引」。首次启用必须点一次，之后按「库存索引自动刷新间隔」定时刷新（默认每 24 小时一次）。</div>
                <div class="help-rich-text">可以添加多个库，库存判重按「任一库有就算已有」合并；不想参与索引的库取消勾选「参与库存索引」即可。</div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">Seerr 侧怎么接</div>
                <div class="help-rich-text">Seerr「设置 → 媒体服务器」添加一台 <code>Emby</code> 服务器：地址填本面板地址，URL Base 填 <code>emby-bridge</code>，账号密码填<b>第一个启用的库</b>的媒体库账号（Seerr 一台服务器只能指一个地址，多库里由第一条承担判重）。同步后库里已有的片会显示「可获得」而不是「可请求」。</div>
                <div class="help-rich-text">Seerr 本身就能直连 Emby / Jellyfin，那种情况下桥可以不启用。桥只负责判重，下载与补源仍走上面的 Radarr / Sonarr 点播对接；关掉总开关后桥与推荐页判重立即失效，不影响其它功能。</div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">影视文件夹里要不要放 NFO</div>
                <div class="help-rich-text"><b>最好不要放</b>。判重只认媒体库条目上的 TMDB ID，而极影视遇到本地 NFO 就以 NFO 为准、不再联网识别。大量 NFO 里只有片名和年份，没有 TMDB 编号，条目上就没有 TMDB ID，面板这边一律认不出来——推荐页不标「已有」，Seerr 也不认为已有。</div>
                <div class="help-rich-text">想让极影视自己识别，就别在影视文件夹里塞 NFO，交给它按文件夹名 / 文件名去 TMDB 刮削。</div>
                <div class="help-rich-text">确实要用 NFO 的话，至少补上 TMDB 编号：<code>&lt;uniqueid type="tmdb"&gt;12345&lt;/uniqueid&gt;</code>，或者 <code>&lt;tmdbid&gt;12345&lt;/tmdbid&gt;</code>。改完在极影视里打开该片详情，能看到 TMDB 链接 / 编号才算生效。</div>
                <div class="help-rich-text">改完记得回这里重新点一次「立即刷新库存索引」，旧的索引不会自己更新。</div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">安全开关</div>
                <div class="help-rich-text">默认只放行内网来源。Seerr 从公网访问时才需要打开「允许非内网来源访问」；推荐页判重不受它影响。</div>
            </div>
        `;

        function showJysBridgeHelp() {
            showHelpHtml('影视库接入说明', JYS_BRIDGE_HELP_HTML);
        }

        // 内容为固定文案（无用户输入），因此这里用 innerHTML 渲染分节结构。
        const SCRAPER_FILTER_HELP_HTML = `
            <div class="help-rich-section">
                <div class="help-rich-title">用在哪里</div>
                <div class="help-rich-text">批量整理（刮削页）、接收夹分发整理、订阅入库后的整理，都会先从文件名里提取片名，再拿片名去搜 TMDB；提取这一步用的就是这份词表。</div>
                <div class="help-rich-text">提取结果还会用于：TMDB 搜索关键词、识别不到时按清理后的名字兜底命名、刮削页的关键词建议，以及「这个候选词算不算通用词」的判断（整个文件夹名就叫「国语音轨」时不会被当成片名）。</div>
                <div class="help-rich-text">它只影响识别与命名判断，不会改动网盘里的源文件；删除广告文件是整理选项里的另一个开关。</div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">两类词的区别</div>
                <div class="help-rich-row">
                    <span class="help-rich-key">复合过滤词</span>
                    <span class="help-rich-text">在文件名里任意位置出现就删掉。适合「国语音轨」「无水印」「夸克网盘」这类整块信息。</span>
                </div>
                <div class="help-rich-row">
                    <span class="help-rich-key">独立过滤词</span>
                    <span class="help-rich-text">只有它是独立一段时才删（前后是分隔符或中英文边界）。适合「国语」「中文」这类短词，不会误伤「我的中文老师」。</span>
                </div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">怎么配置</div>
                <div class="help-rich-text">1）每行一个词，行内不要写逗号、引号，也不用一次写多个。</div>
                <div class="help-rich-text">2）内置词表始终生效，这里只做追加；常见站点名、发布页、网盘、字幕 / 音轨等信息已经内置，不用重复填。</div>
                <div class="help-rich-text">3）改完点设置页顶部悬浮条里的「保存全部配置」，保存后立即生效；回到刮削页「重新扫描 / 生成预览」就能看到效果。</div>
                <div class="help-rich-text">4）单个词 50 字以内，每个输入框最多 200 条，重复的会自动去重。</div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">案例（按上面的规则提取到的片名）</div>
                <div class="help-rich-example">
                    <div>监狱星级餐厅.国语音轨.2024.1080p.mkv<b> → 片名：监狱星级餐厅</b></div>
                    <div>我的中文老师.2024.1080p.mkv<b> → 片名：我的中文老师</b>（短词只在词边界删，不误伤）</div>
                    <div>自定义复合词「测试广告词」：片名.测试广告词.2024.1080p.mkv<b> → 片名：片名</b></div>
                    <div>自定义独立词「测试」：测试尾缀.2024.mkv<b> → 片名：测试尾缀</b></div>
                    <div>自定义独立词「测试」：测试.2024.mkv<b> → 整条就是过滤词，不产生片名</b></div>
                </div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">什么时候需要加</div>
                <div class="help-rich-text">识别不准、片名里混进音轨 / 字幕 / 网盘 / 站点词时，就把那个词加进来。只影响个别名字时优先加「复合过滤词」；1~2 个字的词一定加「独立过滤词」。</div>
                <div class="help-rich-text">注意别加得太宽（例如把「电影」加进去），会把真实片名里的字一起删掉；加完建议先「重新扫描」看预览，再执行整理。</div>
            </div>
        `;

        function showScraperFilterHelp() {
            showHelpHtml('批量整理过滤词说明', SCRAPER_FILTER_HELP_HTML);
        }

        // 监控页头部说明：内容为固定文案（无用户输入），改用信息按钮 + 弹窗，正文只留标题。
        const MONITOR_HELP_HTML = `
            <div class="help-rich-section">
                <div class="help-rich-title">这块在做什么</div>
                <div class="help-rich-text">只扫描 115 网盘目录、生成 / 刷新本地 <code>/strm</code> 播放文件，<b>不整理、不搬运</b>网盘里的文件。</div>
                <div class="help-rich-text">媒体服务器（Emby / Jellyfin / Infuse 等）读本地 strm，播放时再由服务端解析 115 链接回源。</div>
                <div class="help-rich-text">资源导入 / Webhook 命中 savepath 时会优先局部刷新——只处理这次变动涉及的目录，不必等下一次全量扫描。</div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">什么时候会跑</div>
                <div class="help-rich-row">
                    <span class="help-rich-key">定时</span>
                    <span class="help-rich-text">任务自己的「定时执行」（按分钟，0 为关闭）。</span>
                </div>
                <div class="help-rich-row">
                    <span class="help-rich-key">手动</span>
                    <span class="help-rich-text">任务卡片上的「立即扫描」，改完配置后马上生效。</span>
                </div>
                <div class="help-rich-row">
                    <span class="help-rich-key">自动</span>
                    <span class="help-rich-text">Webhook / 资源导入命中 savepath、订阅导入完成、接收夹分发后的目录同步、网盘变更同步，都会自动排队刷新。</span>
                </div>
                <div class="help-rich-text">任务停用后，定时和所有自动触发都会停，只保留手动运行（用于排查或临时冻结）。</div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">路径怎么匹配（最容易踩坑）</div>
                <div class="help-rich-row">
                    <span class="help-rich-key">扫描路径</span>
                    <span class="help-rich-text">115 网盘里要监控的源目录，手动运行会从这里递归扫描。</span>
                </div>
                <div class="help-rich-row">
                    <span class="help-rich-key">保存路径</span>
                    <span class="help-rich-text">资源导入 / 磁力离线下载落到 115 的目标目录，填 115 根目录下的相对路径（例如 <code>电影/新片</code>）。</span>
                </div>
                <div class="help-rich-text">savepath 必须落在某条任务的扫描路径内（会先映射到 115 挂载前缀再比较），导入成功后才会自动刷新并生成 strm；不在任何扫描路径内就不会自动生成。</div>
                <div class="help-rich-text">最终路径是 <code>/strm/目标路径/扫描路径末级/...</code>，扫描路径和保存路径末级重名时会自动去重，不会出现 <code>/自存影视/自存影视</code>。</div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">什么时候不会生成</div>
                <div class="help-rich-text">后缀名不在「参数配置 → STRM 设置 → 播放地址与扫描参数」的「扫描后缀名」列表内，或文件小于任务里的「文件大小过滤 (MB)」，会被跳过并计入运行记录的跳过数。</div>
                <div class="help-rich-text">没有纳入任何监控任务、任务被停用、网盘目录读取失败时也不会生成；跳过与失败原因都会写进运行记录和 Web 日志。</div>
            </div>
        `;

        // 接收夹整理是另一套链路（识别 → 整理 → 分发），和文件夹监控（纯扫描生成 STRM）不是一回事，
        // 两个「i」各自弹自己的说明，不要共用同一份文案。
        const INBOX_HELP_HTML = `
            <div class="help-rich-section">
                <div class="help-rich-title">这块在做什么</div>
                <div class="help-rich-text">接收夹是<b>分类前的中转文件夹</b>：磁力 / 分享先统一落进来，系统识别类型后按本任务的整理选项重命名，再搬进同盘的电影 / 电视剧文件夹。</div>
                <div class="help-rich-text">它只是可选入口，不是强制流程：照旧把保存路径填到分类监控任务的目录也完全有效。</div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">什么时候会跑</div>
                <div class="help-rich-row">
                    <span class="help-rich-key">手动</span>
                    <span class="help-rich-text">任务里的「立即整理并分发」，不受整理节流的等待时间限制。</span>
                </div>
                <div class="help-rich-row">
                    <span class="help-rich-key">定时</span>
                    <span class="help-rich-text">任务自己的「定时执行」（按分钟，0 为关闭）。</span>
                </div>
                <div class="help-rich-row">
                    <span class="help-rich-key">推送</span>
                    <span class="help-rich-text">115 接收夹的 Webhook（油猴脚本上报保存路径后整理一次）；其他网盘的接收夹不能开 webhook，只能用上面的手动 / 定时。</span>
                </div>
                <div class="help-rich-row">
                    <span class="help-rich-key">自动</span>
                    <span class="help-rich-text">115 离线下载完成后的回调。</span>
                </div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">整理与分发规则</div>
                <div class="help-rich-text">每个网盘只能有一个接收夹；电影 / 电视剧的分发目标必须和接收夹在<b>同一个网盘</b>，v1 不做跨盘分发。</div>
                <div class="help-rich-text">同一部影视的多个条目 / 多个版本会合并进同一个媒体文件夹：文件夹撞名只保留一次改名，文件同名给后面的加 <code>(2)</code>；某个条目自己的冲突不会连累同批其他条目。</div>
                <div class="help-rich-text">只有 115 上、且目标落在某条目录同步任务扫描范围内的条目才会刷新 STRM；其他网盘只搬运文件，不生成 STRM。</div>
                <div class="help-rich-text">识别不准、重名冲突、搬运失败会留在接收夹并写明原因，不会被强行塞进库里。</div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">整理节流</div>
                <div class="help-rich-row">
                    <span class="help-rich-key">无新文件等待</span>
                    <span class="help-rich-text">有新保存就重新计时，连续这段时间没有新文件才统一整理，避免边下边搬。</span>
                </div>
                <div class="help-rich-row">
                    <span class="help-rich-key">单批条目数</span>
                    <span class="help-rich-text">只控制同一轮内的执行批次，不会重新扫描接收夹。</span>
                </div>
                <div class="help-rich-row">
                    <span class="help-rich-key">轮间暂停</span>
                    <span class="help-rich-text">批次之间的额外缓冲，降低网盘风控概率。</span>
                </div>
            </div>
            <div class="help-rich-section">
                <div class="help-rich-title">不做什么</div>
                <div class="help-rich-text">不下载、不转存（磁力 / 分享的落盘还是走原有的导入链路）；自己不是扫描目录，也不会顺手扫描别的目录；文件夹监控是纯扫描，不会替你整理文件——自动整理只有接收夹（分类归档）和订阅（电视剧新集原地改名）两个入口。</div>
            </div>
        `;

        function showMonitorHelp(kind = 'scan') {
            if (String(kind || '').trim() === 'inbox') {
                showHelpHtml('接收夹整理说明', INBOX_HELP_HTML);
                return;
            }
            showHelpHtml('文件夹监控说明', MONITOR_HELP_HTML);
        }

        function closeHelpModal() {
            document.getElementById('help-modal').classList.add('hidden');
        }

        window.showScraperFilterHelp = showScraperFilterHelp;
        window.showMonitorHelp = showMonitorHelp;

        function normalizeMountProviderInput(value) {
            const raw = String(value || '').trim().toLowerCase();
            if (!raw) return '';
            if (['115share', 'magnet115'].includes(raw)) return '115';
            if (['pan.quark', 'quarkshare', 'quark_pan'].includes(raw)) return 'quark';
            return raw.replace(/[^a-z0-9_.-]/g, '');
        }

        const BUILTIN_MOUNT_POINTS = Object.freeze([
            Object.freeze({ provider: '115', prefix: '/115' }),
            Object.freeze({ provider: 'quark', prefix: '/quark' }),
        ]);

        function getBuiltinMountPoints() {
            return BUILTIN_MOUNT_POINTS.map(item => ({ provider: item.provider, prefix: item.prefix }));
        }

        function normalizeMountPointsInput(value) {
            const source = Array.isArray(value) ? value : [];
            const seen = new Set();
            const normalized = [];
            source.forEach((item) => {
                const provider = normalizeMountProviderInput(item?.provider || '');
                const prefix = normalizeRemotePathInput(item?.prefix || '');
                if (!provider || !prefix || prefix === '/' || seen.has(provider)) return;
                seen.add(provider);
                normalized.push({ provider, prefix });
            });
            getBuiltinMountPoints().forEach((item) => {
                const provider = normalizeMountProviderInput(item.provider);
                const prefix = normalizeRemotePathInput(item.prefix);
                if (!provider || !prefix || prefix === '/' || seen.has(provider)) return;
                seen.add(provider);
                normalized.push({ provider, prefix });
            });
            return normalized;
        }

        function setAppMountPoints(value) {
            appMountPoints = normalizeMountPointsInput(value);
        }

        function getMountPrefixByProvider(provider) {
            const providerKey = normalizeMountProviderInput(provider);
            if (!providerKey) return '';
            const points = Array.isArray(appMountPoints) && appMountPoints.length
                ? appMountPoints
                : normalizeMountPointsInput([]);
            const matched = points.find(item => normalizeMountProviderInput(item.provider) === providerKey);
            return matched ? normalizeRemotePathInput(matched.prefix || '') : '';
        }

        function getProviderLabel(provider) {
            const providerKey = normalizeMountProviderInput(provider) || '115';
            const matched = (window.providerMeta || []).find(item => String(item?.name || '') === providerKey);
            return String(matched?.label || providerKey).trim() || providerKey;
        }

        function isProviderAuthConfigured(provider) {
            // 与 applyConfig 里计算 cookie_configured_<provider> 的口径保持一致。
            const providerKey = normalizeMountProviderInput(provider) || '115';
            const matched = (window.providerMeta || []).find(item => String(item?.name || '') === providerKey);
            const configKeys = Array.isArray(matched?.config_keys) && matched.config_keys.length
                ? matched.config_keys
                : ['cookie_' + providerKey];
            const authType = String(matched?.auth_type || '').trim();
            if (authType === 'password') {
                return configKeys.every((key) => !!sensitiveConfigMeta[key]);
            }
            if (authType === 'password_cookie') {
                const cookieKey = configKeys[0] || '';
                const usernameKey = configKeys[1] || '';
                const passwordKey = configKeys[2] || '';
                return !!sensitiveConfigMeta[cookieKey]
                    || (!!sensitiveConfigMeta[usernameKey] && !!sensitiveConfigMeta[passwordKey]);
            }
            return !!sensitiveConfigMeta[configKeys[0] || ('cookie_' + providerKey)];
        }

        async function resetExtensions() {
            if (await showAppConfirm("确定要恢复默认扫描后缀名吗？\n(恢复后请手动点击设置页顶部悬浮条里的保存全部配置)")) {
                document.getElementById('extensions').value = DEFAULT_EXTENSIONS;
            }
        }

        async function triggerTask(local, full) {
            const taskModule = await loadTaskTabModule();
            if (taskModule?.triggerTask) {
                await taskModule.triggerTask({
                    local,
                    full,
                    isRunning,
                    btnTexts,
                    setIsRunning: (nextValue) => {
                        isRunning = !!nextValue;
                    }
                });
                return;
            }
            if (isRunning) return;
            const data = await window.MediaHubApi.postJson('/tree/sync-all', {}).catch(() => null);
            if (data?.status === 'started') updateButtonState(true);
        }

        function formatOrphanExtensions(item) {
            const extensions = Array.isArray(item?.extensions) ? item.extensions : [];
            const unknown = Array.isArray(item?.unknown_extensions) ? item.unknown_extensions : [];
            const knownText = extensions.filter(ext => ext !== '.strm').slice(0, 8).join('、') || '--';
            if (!unknown.length) return knownText;
            return `${knownText}；未知：${unknown.slice(0, 6).join('、')}`;
        }

        function getOrphanKindMeta(kind) {
            if (kind === 'empty') {
                return { label: '空文件夹', tone: 'empty', selectable: true };
            }
            if (kind === 'manual') {
                return { label: '需手动检查', tone: 'manual', selectable: false };
            }
            return { label: '仅剩元数据', tone: 'metadata', selectable: true };
        }

        function getStrmCleanupRootInput() {
            return document.getElementById('strm-cleanup-root-input');
        }

        function getStrmCleanupRootInputValue() {
            return String(getStrmCleanupRootInput()?.value || '').trim();
        }

        function setStrmCleanupRootInputValue(value) {
            const input = getStrmCleanupRootInput();
            if (!input) return;
            input.value = String(value || '').trim();
        }

        function buildStrmCleanupPathSegments(path) {
            const normalized = normalizeStrmCleanupRoot(path);
            const defaultRoot = normalizeStrmCleanupRoot(strmCleanupDefaultRoot);
            if (!normalized) return [];
            const relative = defaultRoot && normalized.startsWith(defaultRoot)
                ? normalized.slice(defaultRoot.length).replace(/^\/+/, '')
                : '';
            const segments = [];
            if (defaultRoot) {
                segments.push({ label: defaultRoot.split('/').filter(Boolean).pop() || defaultRoot || '/', path: defaultRoot });
            } else {
                segments.push({ label: normalized.split('/').filter(Boolean).pop() || normalized || '/', path: normalized });
            }
            if (!relative) return segments;
            let current = defaultRoot || normalized;
            relative.split('/').filter(Boolean).forEach((part) => {
                current = `${current.replace(/\/+$/, '')}/${part}`;
                segments.push({ label: part, path: current });
            });
            return segments;
        }

        function renderStrmCleanupPathbar(path = '') {
            const pathbarEl = document.getElementById('strm-cleanup-root-pathbar');
            if (!pathbarEl) return;
            const targetPath = normalizeStrmCleanupRoot(path || getStrmCleanupRootInputValue() || strmCleanupRootBrowserPath || strmCleanupDefaultRoot);
            if (!targetPath) {
                pathbarEl.innerHTML = '<span class="strm-cleanup-root-pathbar-empty">未选择目录</span>';
                return;
            }
            const segments = buildStrmCleanupPathSegments(targetPath);
            pathbarEl.innerHTML = segments.map((segment, index) => {
                const isLast = index === segments.length - 1;
                const label = escapeHtml(segment.label || '--');
                const button = `<button type="button" class="strm-cleanup-root-crumb ${isLast ? 'is-current' : ''}" data-strm-cleanup-root-path="${escapeHtml(segment.path)}" ${isLast ? 'aria-current="page"' : ''} onclick="openStrmCleanupRootChild(this.dataset.strmCleanupRootPath)">${label}</button>`;
                const separator = isLast ? '' : '<span class="strm-cleanup-root-crumb-sep">/</span>';
                return `${button}${separator}`;
            }).join('');
        }

        function getStrmCleanupRequestedRoot() {
            return getStrmCleanupRootInputValue();
        }

        function getStrmCleanupRequestedRootLabel() {
            return getStrmCleanupRequestedRoot() || strmCleanupDefaultRoot || '默认 STRM 目录';
        }

        function getStrmCleanupConfirmedRoot() {
            return normalizeStrmCleanupRoot(strmCleanupConfirmedRoot);
        }

        function hasConfirmedStrmCleanupRoot() {
            return !!getStrmCleanupConfirmedRoot();
        }

        function normalizeStrmCleanupRoot(root) {
            return String(root || '').trim();
        }

        function getStrmCleanupComparableRequestedRoot() {
            return normalizeStrmCleanupRoot(getStrmCleanupRequestedRoot() || strmCleanupDefaultRoot);
        }

        function buildStrmCleanupPreviewUrl(root) {
            const normalized = normalizeStrmCleanupRoot(root);
            if (!normalized) return '/strm/orphan-metadata/preview';
            return `/strm/orphan-metadata/preview?root=${encodeURIComponent(normalized)}`;
        }

        function buildStrmCleanupLocalDirsUrl(path) {
            const normalized = normalizeStrmCleanupRoot(path);
            if (!normalized) return '/strm/orphan-metadata/local-dirs';
            return `/strm/orphan-metadata/local-dirs?path=${encodeURIComponent(normalized)}`;
        }

        async function fetchStrmCleanupLocalDirs(path = '') {
            return await window.MediaHubApi.getJson(buildStrmCleanupLocalDirsUrl(path));
        }

        async function ensureStrmCleanupDefaultRoot({ syncSelection = true, silent = true } = {}) {
            if (!strmCleanupDefaultRoot) {
                try {
                    const data = await fetchStrmCleanupLocalDirs('');
                    strmCleanupDefaultRoot = String(data?.default_root || data?.path || '').trim();
                } catch (error) {
                    if (!silent) {
                        showToast(`默认目录读取失败：${error?.message || '请稍后重试'}`, {
                            tone: 'error',
                            duration: 3200,
                            placement: 'top-center'
                        });
                    }
                }
            }
            if (syncSelection && strmCleanupDefaultRoot && !getStrmCleanupRequestedRoot()) {
                setStrmCleanupRootInputValue(strmCleanupDefaultRoot);
            }
            updateStrmCleanupRootHint();
            return strmCleanupDefaultRoot;
        }

        function resetStrmCleanupResultsForPendingScan(root) {
            const normalizedRoot = normalizeStrmCleanupRoot(root || strmCleanupDefaultRoot);
            strmCleanupActiveRoot = '';
            strmOrphanHasScanned = false;
            strmOrphanSelectedPaths = new Set();
            renderOrphanMetadataPreview({
                root: normalizedRoot,
                default_root: strmCleanupDefaultRoot,
                candidates: [],
                empty_dirs: [],
                manual_check: []
            });
        }

        function isStrmCleanupBrowseTabActive() {
            return strmCleanupMainTab === 'browse';
        }

        function updateStrmCleanupModeView() {
            const browserPanel = document.getElementById('strm-cleanup-browser-panel');
            const resultsPanel = document.getElementById('strm-cleanup-results-panel');
            const browseTabBtn = document.getElementById('strm-cleanup-tab-browse');
            const resultsTabBtn = document.getElementById('strm-cleanup-tab-results');
            const browsing = isStrmCleanupBrowseTabActive();
            const resultsLocked = !hasConfirmedStrmCleanupRoot();
            if (browserPanel) {
                browserPanel.classList.toggle('hidden', !browsing);
                browserPanel.setAttribute('aria-hidden', browsing ? 'false' : 'true');
            }
            if (resultsPanel) {
                resultsPanel.classList.toggle('hidden', browsing);
                resultsPanel.setAttribute('aria-hidden', browsing ? 'true' : 'false');
            }
            if (browseTabBtn) {
                browseTabBtn.classList.toggle('is-active', browsing);
                browseTabBtn.setAttribute('aria-selected', browsing ? 'true' : 'false');
                browseTabBtn.tabIndex = browsing ? 0 : -1;
            }
            if (resultsTabBtn) {
                resultsTabBtn.classList.toggle('is-active', !browsing);
                resultsTabBtn.setAttribute('aria-selected', browsing ? 'false' : 'true');
                resultsTabBtn.tabIndex = browsing ? -1 : 0;
                resultsTabBtn.disabled = resultsLocked && browsing;
                resultsTabBtn.classList.toggle('btn-disabled', resultsLocked && browsing);
            }
        }

        function setStrmCleanupScopePanelExpanded(expanded, { loadBrowser = false } = {}) {
            if (!expanded && !hasConfirmedStrmCleanupRoot()) {
                showToast('请先在“选择目录”里确认待处理目录', {
                    tone: 'warn',
                    duration: 2200,
                    placement: 'top-center'
                });
                strmCleanupMainTab = 'browse';
                updateStrmCleanupModeView();
                return;
            }
            strmCleanupMainTab = expanded ? 'browse' : 'results';
            updateStrmCleanupModeView();
            if (!expanded || !loadBrowser) return;
            const targetPath = getStrmCleanupRequestedRoot() || strmCleanupRootBrowserPath || strmCleanupDefaultRoot;
            if (targetPath) {
                void loadStrmCleanupRootBrowser(targetPath);
                return;
            }
            void ensureStrmCleanupDefaultRoot({ syncSelection: true, silent: true }).then((defaultRoot) => {
                if (isStrmCleanupBrowseTabActive() && defaultRoot) {
                    void loadStrmCleanupRootBrowser(defaultRoot);
                }
            });
        }

        function updateStrmCleanupScanButton() {
            const scanBtn = document.getElementById('strm-orphan-scan-btn');
            if (!scanBtn) return;
            const disabled = strmOrphanScanBusy || !hasConfirmedStrmCleanupRoot();
            scanBtn.disabled = disabled;
            scanBtn.classList.toggle('btn-disabled', disabled);
            if (strmOrphanScanBusy) {
                scanBtn.innerText = '扫描中...';
                return;
            }
            if (!hasConfirmedStrmCleanupRoot()) {
                scanBtn.innerText = '请先确认目录';
                return;
            }
            scanBtn.innerText = strmOrphanHasScanned ? '重新扫描当前目录' : '扫描当前目录';
        }

        function isStrmCleanupRootChangedSinceScan() {
            if (!strmOrphanHasScanned) return false;
            return getStrmCleanupConfirmedRoot() !== normalizeStrmCleanupRoot(strmCleanupActiveRoot);
        }

        function updateStrmCleanupRootHint() {
            const input = getStrmCleanupRootInput();
            if (input && strmCleanupDefaultRoot) {
                input.placeholder = strmCleanupDefaultRoot;
            }
            const requestedRoot = getStrmCleanupRequestedRoot() || strmCleanupDefaultRoot;
            const confirmedRoot = getStrmCleanupConfirmedRoot();
            if (requestedRoot && !getStrmCleanupRequestedRoot()) {
                setStrmCleanupRootInputValue(requestedRoot);
            }
            renderStrmCleanupPathbar(requestedRoot);
        }

        function renderStrmCleanupRootBrowser() {
            const listEl = document.getElementById('strm-cleanup-root-browser-list');
            const parentBtn = document.getElementById('strm-cleanup-root-parent-btn');
            const refreshBtn = document.getElementById('strm-cleanup-root-refresh-btn');
            const useBtn = document.getElementById('strm-cleanup-root-use-btn');
            const requestedRoot = getStrmCleanupComparableRequestedRoot();
            const confirmedRoot = getStrmCleanupConfirmedRoot();
            const activeRoot = normalizeStrmCleanupRoot(strmCleanupActiveRoot);
            const rootChanged = isStrmCleanupRootChangedSinceScan();
            if (parentBtn) {
                parentBtn.disabled = strmCleanupRootBrowserBusy || !strmCleanupRootBrowserParent;
                parentBtn.classList.toggle('btn-disabled', parentBtn.disabled);
            }
            if (refreshBtn) {
                refreshBtn.disabled = strmCleanupRootBrowserBusy || !strmCleanupRootBrowserPath;
                refreshBtn.classList.toggle('btn-disabled', refreshBtn.disabled);
            }
            if (useBtn) {
                const alreadySelected = !!confirmedRoot && confirmedRoot === normalizeStrmCleanupRoot(strmCleanupRootBrowserPath);
                useBtn.disabled = strmCleanupRootBrowserBusy || !strmCleanupRootBrowserPath;
                useBtn.classList.toggle('btn-disabled', useBtn.disabled);
                useBtn.innerText = alreadySelected ? '继续处理当前目录' : '确认目录并进入扫描处理';
            }
            renderStrmCleanupPathbar(strmCleanupRootBrowserPath || requestedRoot);
            if (!listEl) return;
            if (strmCleanupRootBrowserBusy && !strmCleanupRootBrowserEntries.length) {
                listEl.innerHTML = '<div class="strm-cleanup-root-empty">正在读取目录...</div>';
                return;
            }
            if (strmCleanupRootBrowserError) {
                listEl.innerHTML = `<div class="strm-cleanup-root-empty">${escapeHtml(strmCleanupRootBrowserError)}</div>`;
                return;
            }
            if (!strmCleanupRootBrowserEntries.length) {
                listEl.innerHTML = '<div class="strm-cleanup-root-empty">当前目录下没有子目录，可以直接使用当前目录扫描。</div>';
                return;
            }
            const manager = window.MediaHubFileManager;
            const entries = strmCleanupRootBrowserEntries.map((entry) => {
                const path = String(entry?.path || '').trim();
                const name = String(entry?.name || path || '--').trim();
                const modified = String(entry?.last_modified || '') || '--';
                const normalizedPath = normalizeStrmCleanupRoot(path);
                const isRequested = !!requestedRoot && requestedRoot === normalizedPath;
                const isConfirmed = !!confirmedRoot && confirmedRoot === normalizedPath;
                const badgeText = isConfirmed
                    ? (!rootChanged && strmOrphanHasScanned && activeRoot === normalizedPath ? '当前扫描目录' : '已确认目录')
                    : (isRequested ? '当前显示目录' : '');
                return {
                    ...entry,
                    id: path,
                    name,
                    path,
                    modified_at: modified,
                    is_dir: true,
                    is_current: isRequested || isConfirmed,
                    secondaryText: badgeText,
                };
            });
            const columns = [
                {
                    key: 'name',
                    label: '名称',
                    sortable: true,
                    cellClass: 'file-manager-cell--name',
                    render: (entry) => manager.renderNameCell(entry, {
                        nameHtml: `<span class="strm-cleanup-root-row-name" title="${escapeHtml(entry.path || entry.name || '')}">${escapeHtml(entry.name || '--')}</span>`,
                        iconClass: 'strm-cleanup-folder-icon',
                        mainClass: 'strm-cleanup-root-row-main',
                    }),
                },
                {
                    key: 'modified_at',
                    label: '修改时间',
                    sortable: true,
                    cellClass: 'file-manager-cell--modified',
                    render: (entry) => escapeHtml(entry.modified_at || '--'),
                },
            ];
            listEl.innerHTML = manager.renderTable({
                entries,
                columns,
                sort: { key: 'name', direction: 'asc' },
                sortable: true,
                entryFilter: 'folders',
                foldersFirst: true,
                tableClass: 'strm-cleanup-root-manager',
                emptyText: '当前目录下没有子目录，可以直接使用当前目录扫描。',
                gridTemplate: 'minmax(220px, 1fr) 142px',
                minWidth: '520px',
                rowTag: 'button',
                rowClass: (entry) => `strm-cleanup-root-row ${entry.is_current ? 'is-current' : ''}`,
                rowAttrs: (entry) => `data-strm-cleanup-root-path="${escapeHtml(entry.path)}" onclick="openStrmCleanupRootChild(this.dataset.strmCleanupRootPath)"`,
            });
        }

        async function loadStrmCleanupRootBrowser(path = '') {
            if (strmCleanupRootBrowserBusy) return;
            strmCleanupRootBrowserBusy = true;
            strmCleanupRootBrowserError = '';
            strmCleanupRootBrowserEntries = [];
            strmCleanupRootBrowserParent = '';
            strmCleanupRootBrowserPath = normalizeStrmCleanupRoot(path || strmCleanupRootBrowserPath);
            renderStrmCleanupRootBrowser();
            try {
                const data = await fetchStrmCleanupLocalDirs(path);
                strmCleanupRootBrowserPath = String(data?.path || '').trim();
                strmCleanupRootBrowserParent = String(data?.parent || '').trim();
                strmCleanupRootBrowserEntries = Array.isArray(data?.entries) ? data.entries : [];
                if (data?.default_root) strmCleanupDefaultRoot = String(data.default_root || '').trim();
                if (strmCleanupRootBrowserPath) {
                    setStrmCleanupRootInputValue(strmCleanupRootBrowserPath);
                }
            } catch (error) {
                strmCleanupRootBrowserError = `目录读取失败：${error?.message || '请检查路径是否存在且可访问'}`;
                strmCleanupRootBrowserPath = '';
                strmCleanupRootBrowserParent = '';
                strmCleanupRootBrowserEntries = [];
            } finally {
                strmCleanupRootBrowserBusy = false;
                renderStrmCleanupRootBrowser();
                updateStrmCleanupRootHint();
                updateOrphanMetadataSelection();
            }
        }

        function openStrmCleanupRootChild(path) {
            const normalized = normalizeStrmCleanupRoot(path);
            if (!normalized) return;
            void loadStrmCleanupRootBrowser(normalized);
        }

        function goStrmCleanupRootParent() {
            if (!strmCleanupRootBrowserParent) return;
            void loadStrmCleanupRootBrowser(strmCleanupRootBrowserParent);
        }

        function refreshStrmCleanupRootBrowser() {
            void loadStrmCleanupRootBrowser(strmCleanupRootBrowserPath || getStrmCleanupRootInputValue());
        }

        async function confirmStrmCleanupRootSelection() {
            const confirmedRoot = normalizeStrmCleanupRoot(strmCleanupRootBrowserPath || getStrmCleanupRequestedRoot() || strmCleanupDefaultRoot);
            if (!confirmedRoot) {
                showToast('请先在 STRM 根目录内选择一个待处理目录', {
                    tone: 'warn',
                    duration: 2600,
                    placement: 'top-center'
                });
                return;
            }
            setStrmCleanupRootInputValue(confirmedRoot);
            strmCleanupConfirmedRoot = confirmedRoot;
            resetStrmCleanupResultsForPendingScan(confirmedRoot);
            setStrmCleanupScopePanelExpanded(false);
            renderStrmCleanupRootBrowser();
            updateStrmCleanupRootHint();
            updateOrphanMetadataSelection();
            showToast('目录已确认，开始扫描当前目录', {
                tone: 'success',
                duration: 1800,
                placement: 'top-center'
            });
            await scanOrphanMetadataDirs();
        }

        async function resetStrmCleanupRoot() {
            const defaultRoot = await ensureStrmCleanupDefaultRoot({ syncSelection: true, silent: false });
            if (!defaultRoot) return;
            setStrmCleanupRootInputValue(defaultRoot);
            if (isStrmCleanupBrowseTabActive() || !strmCleanupRootBrowserPath) {
                await loadStrmCleanupRootBrowser(defaultRoot);
            }
            updateStrmCleanupRootHint();
            updateOrphanMetadataSelection();
        }

        function getNormalizedOrphanItems() {
            const metadataItems = Array.isArray(strmOrphanPreviewState.candidates) ? strmOrphanPreviewState.candidates : [];
            const emptyItems = Array.isArray(strmOrphanPreviewState.empty_dirs) ? strmOrphanPreviewState.empty_dirs : [];
            const manualItems = Array.isArray(strmOrphanPreviewState.manual_check) ? strmOrphanPreviewState.manual_check : [];
            return [
                ...metadataItems.map(item => ({ ...item, cleanup_kind: 'metadata' })),
                ...emptyItems.map(item => ({ ...item, cleanup_kind: 'empty' })),
                ...manualItems.map(item => ({ ...item, cleanup_kind: 'manual' })),
            ];
        }

        function getVisibleOrphanItems() {
            const items = getNormalizedOrphanItems();
            if (strmOrphanFilter === 'all') return items;
            return items.filter(item => String(item.cleanup_kind || '') === strmOrphanFilter);
        }

        function getSelectableOrphanPaths(items = getNormalizedOrphanItems()) {
            return items
                .filter(item => getOrphanKindMeta(item.cleanup_kind).selectable)
                .map(item => String(item?.path || '').trim())
                .filter(Boolean);
        }

        function getSelectedOrphanMetadataPaths() {
            const selectable = new Set(getSelectableOrphanPaths());
            return Array.from(strmOrphanSelectedPaths)
                .map(path => String(path || '').trim())
                .filter(path => path && selectable.has(path));
        }

        function updateOrphanMetadataSelection() {
            const selectedCount = getSelectedOrphanMetadataPaths().length;
            const rootChanged = isStrmCleanupRootChangedSinceScan();
            const btn = document.getElementById('strm-orphan-delete-btn');
            const visibleSelectablePaths = getSelectableOrphanPaths(getVisibleOrphanItems());
            const checkedVisibleCount = visibleSelectablePaths.filter(path => strmOrphanSelectedPaths.has(path)).length;
            if (btn) {
                btn.disabled = selectedCount <= 0 || strmOrphanScanBusy || rootChanged;
                btn.classList.toggle('btn-disabled', btn.disabled);
                btn.innerText = rootChanged ? '请先重新扫描' : (selectedCount > 0 ? `删除选中 ${selectedCount} 项` : '删除选中');
            }
            const checkAll = document.getElementById('strm-orphan-check-all');
            if (checkAll) {
                checkAll.disabled = !visibleSelectablePaths.length || strmOrphanScanBusy || rootChanged;
                checkAll.checked = visibleSelectablePaths.length > 0 && checkedVisibleCount === visibleSelectablePaths.length;
                checkAll.indeterminate = checkedVisibleCount > 0 && checkedVisibleCount < visibleSelectablePaths.length;
            }
            document.querySelectorAll('.strm-orphan-checkbox').forEach(input => {
                const path = String(input.value || '').trim();
                input.checked = !!path && strmOrphanSelectedPaths.has(path);
                input.disabled = strmOrphanScanBusy || rootChanged;
            });
            updateStrmCleanupScanButton();
            updateStrmCleanupRootHint();
        }

        function closeStrmCleanupTool() {
            setStrmCleanupScopePanelExpanded(true);
            hideLockedModal('strm-cleanup-modal');
        }

        function openStrmCleanupTool() {
            setStrmCleanupScopePanelExpanded(true);
            updateStrmCleanupModeView();
            updateStrmCleanupRootHint();
            renderOrphanMetadataPreview(strmOrphanPreviewState, { preserveSelection: true });
            showLockedModal('strm-cleanup-modal');
            void ensureStrmCleanupDefaultRoot({ syncSelection: true, silent: true }).then((defaultRoot) => {
                if (!defaultRoot) return;
                const targetPath = getStrmCleanupRequestedRoot() || defaultRoot;
                void loadStrmCleanupRootBrowser(targetPath);
                if (!strmOrphanHasScanned && !getNormalizedOrphanItems().length) {
                    resetStrmCleanupResultsForPendingScan(targetPath);
                }
                updateStrmCleanupRootHint();
                updateOrphanMetadataSelection();
            });
        }

        function setStrmCleanupFilter(filter) {
            const normalized = ['all', 'metadata', 'empty', 'manual'].includes(filter) ? filter : 'all';
            strmOrphanFilter = normalized;
            renderOrphanMetadataPreview(strmOrphanPreviewState, { preserveSelection: true });
        }

        function toggleOrphanMetadataPath(path, checked) {
            const normalized = String(path || '').trim();
            if (!normalized) return;
            const selectable = new Set(getSelectableOrphanPaths());
            if (!selectable.has(normalized)) return;
            if (checked) {
                strmOrphanSelectedPaths.add(normalized);
            } else {
                strmOrphanSelectedPaths.delete(normalized);
            }
            renderOrphanMetadataPreview(strmOrphanPreviewState, { preserveSelection: true });
        }

        function selectVisibleOrphanMetadata() {
            const paths = getSelectableOrphanPaths(getVisibleOrphanItems());
            if (!paths.length) return;
            paths.forEach(path => strmOrphanSelectedPaths.add(path));
            renderOrphanMetadataPreview(strmOrphanPreviewState, { preserveSelection: true });
        }

        function clearSelectedOrphanMetadata() {
            if (!strmOrphanSelectedPaths.size) return;
            strmOrphanSelectedPaths = new Set();
            renderOrphanMetadataPreview(strmOrphanPreviewState, { preserveSelection: true });
        }

        function handleOrphanRowClick(event, path) {
            const target = event?.target;
            if (target?.closest('input, button, a, label')) return;
            const normalized = String(path || '').trim();
            if (!normalized || strmOrphanScanBusy || isStrmCleanupRootChangedSinceScan()) return;
            const selectable = new Set(getSelectableOrphanPaths());
            if (!selectable.has(normalized)) return;
            if (strmOrphanSelectedPaths.has(normalized)) {
                strmOrphanSelectedPaths.delete(normalized);
            } else {
                strmOrphanSelectedPaths.add(normalized);
            }
            renderOrphanMetadataPreview(strmOrphanPreviewState, { preserveSelection: true });
        }

        function setVisibleOrphanMetadataChecked(checked) {
            const paths = getSelectableOrphanPaths(getVisibleOrphanItems());
            paths.forEach(path => {
                if (checked) {
                    strmOrphanSelectedPaths.add(path);
                } else {
                    strmOrphanSelectedPaths.delete(path);
                }
            });
            renderOrphanMetadataPreview(strmOrphanPreviewState, { preserveSelection: true });
        }

        function renderStrmCleanupFilterCounts() {
            const items = getNormalizedOrphanItems();
            const counts = {
                all: items.length,
                metadata: items.filter(item => item.cleanup_kind === 'metadata').length,
                empty: items.filter(item => item.cleanup_kind === 'empty').length,
                manual: items.filter(item => item.cleanup_kind === 'manual').length,
            };
            Object.entries(counts).forEach(([key, count]) => {
                const el = document.querySelector(`[data-strm-filter-count="${key}"]`);
                if (el) el.innerText = String(count);
            });
            document.querySelectorAll('[data-strm-orphan-filter]').forEach(btn => {
                const active = String(btn.dataset.strmOrphanFilter || 'all') === strmOrphanFilter;
                btn.classList.toggle('is-active', active);
                btn.setAttribute('aria-pressed', active ? 'true' : 'false');
            });
        }

        function buildOrphanItemDetail(item) {
            const kind = String(item.cleanup_kind || 'metadata');
            if (kind === 'empty') return '目录为空';
            const fileCount = Number(item?.file_count || 0) || 0;
            const detail = formatOrphanExtensions(item);
            const reason = String(item?.reason || '').trim();
            const base = `文件 ${fileCount} 个 · ${detail}`;
            return reason ? `${base} · ${reason}` : base;
        }

        function renderOrphanEmptyState(listEl, message) {
            if (!listEl) return;
            listEl.innerHTML = `<div class="resource-browser-empty">${escapeHtml(message)}</div>`;
        }

        function renderOrphanMetadataPreview(data, { preserveSelection = false } = {}) {
            if (data?.default_root) {
                strmCleanupDefaultRoot = String(data.default_root || '').trim();
            }
            strmOrphanPreviewState = {
                root: String(data?.root || strmOrphanPreviewState.root || ''),
                candidates: Array.isArray(data?.candidates) ? data.candidates : [],
                empty_dirs: Array.isArray(data?.empty_dirs) ? data.empty_dirs : [],
                manual_check: Array.isArray(data?.manual_check) ? data.manual_check : []
            };
            if (!preserveSelection) {
                strmOrphanSelectedPaths = new Set();
            } else {
                const selectable = new Set(getSelectableOrphanPaths());
                strmOrphanSelectedPaths = new Set(Array.from(strmOrphanSelectedPaths).filter(path => selectable.has(path)));
            }
            const items = getNormalizedOrphanItems();
            const visibleItems = getVisibleOrphanItems();
            const allSelectablePaths = getSelectableOrphanPaths(items);
            const visibleSelectablePaths = getSelectableOrphanPaths(visibleItems);
            const rootChanged = isStrmCleanupRootChangedSinceScan();
            const summaryEl = document.getElementById('strm-orphan-summary');
            const listEl = document.getElementById('strm-orphan-list');
            if (summaryEl) {
                if (strmOrphanScanBusy) {
                    summaryEl.innerText = `正在扫描 ${getStrmCleanupRequestedRootLabel()}，请稍候...`;
                } else if (!hasConfirmedStrmCleanupRoot()) {
                    summaryEl.innerText = '请先确认待处理目录。';
                } else if (!strmOrphanHasScanned && !items.length) {
                    summaryEl.innerText = `待处理目录已确认：${getStrmCleanupConfirmedRoot()}。`;
                } else {
                    const selectedCount = getSelectedOrphanMetadataPaths().length;
                    const activeRoot = strmOrphanPreviewState.root || getStrmCleanupRequestedRootLabel();
                    if (rootChanged) {
                        summaryEl.innerText = `目录已变更，请先重新扫描 ${getStrmCleanupRequestedRootLabel()}。`;
                    } else if (!allSelectablePaths.length) {
                        summaryEl.innerText = `已扫描 ${activeRoot}，当前没有可直接删除的目录。`;
                    } else {
                        const scopeLabel = strmOrphanFilter === 'all' ? '全部结果' : '当前筛选';
                        summaryEl.innerText = `已扫描 ${activeRoot}，共 ${items.length} 项；${scopeLabel}可清理 ${visibleSelectablePaths.length} 项，已选 ${selectedCount} 项。`;
                    }
                }
            }
            renderStrmCleanupFilterCounts();
            updateStrmCleanupModeView();
            if (!listEl) {
                updateOrphanMetadataSelection();
                return;
            }
            if (!hasConfirmedStrmCleanupRoot()) {
                renderOrphanEmptyState(listEl, '先在“选择目录”里确认待处理目录。确认后会自动扫描并在这里显示结果。');
                updateOrphanMetadataSelection();
                return;
            }
            if (!strmOrphanHasScanned && !items.length) {
                renderOrphanEmptyState(listEl, '正在等待扫描结果...');
                updateOrphanMetadataSelection();
                return;
            }
            if (!visibleItems.length) {
                renderOrphanEmptyState(listEl, strmOrphanFilter === 'all' ? '没有发现 STRM 残留目录。' : '当前分类没有扫描结果，可以切换到其他分类查看。');
                updateOrphanMetadataSelection();
                return;
            }
            const manager = window.MediaHubFileManager;
            const rows = visibleItems.map((item) => {
                const path = String(item?.path || '');
                const modified = String(item?.last_modified || '') || '--';
                const kind = String(item.cleanup_kind || 'metadata');
                const meta = getOrphanKindMeta(kind);
                const checked = meta.selectable && strmOrphanSelectedPaths.has(path);
                const checkboxHtml = meta.selectable
                    ? `<input type="checkbox" class="ui-checkbox ui-checkbox-sm strm-orphan-checkbox" value="${escapeHtml(path)}" onchange="toggleOrphanMetadataPath(this.value, this.checked)" ${checked ? 'checked' : ''}>`
                    : '<span class="strm-cleanup-readonly-marker" title="目录内含未知或非元数据文件，需要手动检查">!</span>';
                const detailText = buildOrphanItemDetail(item);
                return {
                    ...item,
                    id: path,
                    name: path || '--',
                    path,
                    modified_at: modified,
                    is_dir: true,
                    checked,
                    selectable: meta.selectable,
                    tone: meta.tone,
                    kindLabel: meta.label,
                    checkboxHtml,
                    detailText,
                };
            });
            const columns = [
                {
                    key: 'name',
                    label: '目录路径',
                    cellClass: 'file-manager-cell--name',
                    render: (entry) => manager.renderNameCell(entry, {
                        checkboxHtml: entry.checkboxHtml,
                        nameHtml: `<span class="resource-browser-entry-name file-manager-entry-name" title="${escapeHtml(entry.path || '')}">${escapeHtml(entry.path || '--')}</span>`,
                        iconClass: 'strm-cleanup-folder-icon',
                        mainClass: 'resource-browser-entry-main',
                    }),
                },
                {
                    key: 'kind',
                    label: '类型',
                    cellClass: 'strm-cleanup-col-kind file-manager-cell--kind',
                    render: (entry) => `<span class="strm-cleanup-kind strm-cleanup-kind-${escapeHtml(entry.tone)}">${escapeHtml(entry.kindLabel)}</span>`,
                },
                {
                    key: 'detail',
                    label: '内容',
                    cellClass: 'strm-cleanup-col-detail',
                    render: (entry) => escapeHtml(entry.detailText),
                },
                {
                    key: 'modified_at',
                    label: '修改时间',
                    cellClass: 'strm-cleanup-col-time file-manager-cell--modified',
                    render: (entry) => escapeHtml(entry.modified_at || '--'),
                },
            ];
            listEl.innerHTML = manager.renderRows(rows, columns, {
                emptyText: strmOrphanFilter === 'all' ? '没有发现 STRM 残留目录。' : '当前分类没有扫描结果，可以切换到其他分类查看。',
                rowClass: (entry) => [
                    'resource-browser-row',
                    'strm-cleanup-row',
                    `strm-cleanup-row-${entry.tone}`,
                    entry.checked ? 'is-selected' : '',
                    entry.selectable ? '' : 'is-readonly',
                ].filter(Boolean).join(' '),
                rowAttrs: (entry) => `data-strm-orphan-path="${escapeHtml(entry.path)}" onclick="handleOrphanRowClick(event, this.dataset.strmOrphanPath)" style="--file-manager-columns:minmax(0, 1.5fr) 138px minmax(220px, 0.9fr) 152px;--file-manager-min-width:760px"`,
            });
            updateOrphanMetadataSelection();
        }

        async function scanOrphanMetadataDirs() {
            if (strmOrphanScanBusy) return;
            const requestedRoot = getStrmCleanupConfirmedRoot();
            if (!requestedRoot) {
                showToast('请先确认待处理目录', { tone: 'warn', duration: 2400, placement: 'top-center' });
                return;
            }
            strmOrphanScanBusy = true;
            setStrmCleanupScopePanelExpanded(false);
            const summaryEl = document.getElementById('strm-orphan-summary');
            if (summaryEl) summaryEl.innerText = `正在扫描 ${requestedRoot || strmCleanupDefaultRoot || '默认 STRM 目录'} 的残留目录...`;
            updateOrphanMetadataSelection();
            try {
                const data = await window.MediaHubApi.getJson(buildStrmCleanupPreviewUrl(requestedRoot));
                strmOrphanHasScanned = true;
                const scannedRoot = String(data?.root || requestedRoot || '').trim();
                if (data?.default_root) strmCleanupDefaultRoot = String(data.default_root || '').trim();
                strmCleanupActiveRoot = scannedRoot;
                if (scannedRoot) setStrmCleanupRootInputValue(scannedRoot);
                renderOrphanMetadataPreview(data);
            } catch (error) {
                showToast(`扫描失败：${error?.message || '请稍后重试'}`, { tone: 'error', duration: 3200, placement: 'top-center' });
            } finally {
                strmOrphanScanBusy = false;
                renderOrphanMetadataPreview(strmOrphanPreviewState, { preserveSelection: true });
                updateOrphanMetadataSelection();
            }
        }

        async function deleteSelectedOrphanMetadataDirs() {
            if (isStrmCleanupRootChangedSinceScan()) {
                showToast('扫描根目录已变化，请先重新扫描后再删除', { tone: 'warn', duration: 2800, placement: 'top-center' });
                updateOrphanMetadataSelection();
                return;
            }
            const paths = getSelectedOrphanMetadataPaths();
            if (!paths.length) {
                showToast('请先勾选要清理的目录', { tone: 'warn', duration: 2400, placement: 'top-center' });
                return;
            }
            const confirmed = await showAppConfirm(
                `将从 ${strmCleanupActiveRoot || strmOrphanPreviewState.root || '当前扫描目录'} 删除 ${paths.length} 个 STRM 残留目录。后端会再次校验：只删除没有 .strm 且为空，或只包含已知刮削元数据的目录。继续吗？`,
                { title: '确认删除残留目录', tone: 'error', confirmText: '删除选中' }
            );
            if (!confirmed) return;
            try {
                const result = await window.MediaHubApi.postJson('/strm/orphan-metadata/delete', {
                    paths,
                    root: strmCleanupActiveRoot || strmOrphanPreviewState.root || getStrmCleanupRootInputValue()
                });
                const deletedCount = Number(result?.deleted_count || 0) || 0;
                const skippedCount = Number(result?.skipped_count || 0) || 0;
                showToast(`清理完成：删除 ${deletedCount} 个，跳过 ${skippedCount} 个`, {
                    tone: skippedCount > 0 ? 'warn' : 'success',
                    duration: 3200,
                    placement: 'top-center'
                });
                await scanOrphanMetadataDirs();
            } catch (error) {
                showToast(`清理失败：${error?.message || '请稍后重试'}`, { tone: 'error', duration: 3200, placement: 'top-center' });
            }
        }

        function updateButtonState(running) {
            const taskModule = tabRuntimeState.tabModuleCache.task;
            if (taskModule?.updateButtonState) {
                taskModule.updateButtonState({
                    running,
                    btnTexts,
                    setIsRunning: (nextValue) => {
                        isRunning = !!nextValue;
                    }
                });
                return;
            }
            isRunning = running;
            document.querySelectorAll('.btn-ctrl').forEach((btn, i) => {
                btn.classList.toggle('btn-disabled', running);
                btn.innerText = running ? "⏳ 任务运行中..." : btnTexts[i];
            });
        }

        function getCurrentTgProxyConfig() {
            return {
                tg_proxy_enabled: document.getElementById('tg_proxy_enabled').checked,
                tg_proxy_protocol: document.getElementById('tg_proxy_protocol').value.trim(),
                tg_proxy_host: document.getElementById('tg_proxy_host').value.trim(),
                tg_proxy_port: document.getElementById('tg_proxy_port').value.trim()
            };
        }

        function getCurrentNotifyConfig() {
            return {
                notify_push_enabled: document.getElementById('notify_push_enabled').checked,
                notify_monitor_enabled: document.getElementById('notify_monitor_enabled').checked,
                cross_copy_notify_subscription: document.getElementById('cross_copy_notify_subscription').checked,
                cross_copy_notify_manual: document.getElementById('cross_copy_notify_manual').checked,
                notify_channel: document.getElementById('notify_channel').value.trim(),
                notify_wecom_webhook: document.getElementById('notify_wecom_webhook').value.trim(),
                notify_wecom_app_corp_id: document.getElementById('notify_wecom_app_corp_id').value.trim(),
                notify_wecom_app_agent_id: document.getElementById('notify_wecom_app_agent_id').value.trim(),
                notify_wecom_app_secret: document.getElementById('notify_wecom_app_secret').value.trim(),
                notify_wecom_app_touser: document.getElementById('notify_wecom_app_touser').value.trim(),
                notify_wecom_app_api_base: document.getElementById('notify_wecom_app_api_base').value.trim()
            };
        }

        function getCurrentPansouConfig() {
            return {
                pansou_enabled: !!document.getElementById('pansou_enabled')?.checked,
                pansou_base_url: document.getElementById('pansou_base_url')?.value?.trim() || '',
                pansou_username: document.getElementById('pansou_username')?.value?.trim() || '',
                pansou_password: document.getElementById('pansou_password')?.value?.trim() || '',
                pansou_src: document.getElementById('pansou_src')?.value?.trim() || 'all',
                pansou_channels: document.getElementById('pansou_channels')?.value?.trim() || '',
                pansou_plugins: document.getElementById('pansou_plugins')?.value?.trim() || ''
            };
        }

        function notifyChannelLabel(value) {
            const key = String(value || '').trim().toLowerCase();
            if (key === 'wecom_app') return '企业微信应用 API';
            return '企业微信群机器人';
        }

        function syncNotifyChannelUI() {
            const settingsModule = tabRuntimeState.tabModuleCache.settings;
            if (settingsModule?.syncNotifyChannelUI) {
                settingsModule.syncNotifyChannelUI();
                return;
            }
            void loadSettingsTabModule().then((mod) => {
                mod?.syncNotifyChannelUI?.();
            });
        }

        function getCurrentTgChannelThreads() {
            const inputRaw = parseInt(document.getElementById('tg_channel_threads')?.value || '', 10);
            const stateRaw = parseInt(resourceState?.search_meta?.thread_limit || '', 10);
            const candidate = Number.isFinite(inputRaw)
                ? inputRaw
                : (Number.isFinite(stateRaw) ? stateRaw : 6);
            return Math.min(20, Math.max(1, candidate));
        }

        function getCurrentTgChannelSyncLimit() {
            const inputRaw = parseInt(document.getElementById('tg_channel_sync_limit')?.value || '', 10);
            const stateRaw = parseInt(
                resourceState?.search_meta?.sync_limit_per_channel
                    || resourceState?.channel_sync?.last_result?.limit_per_channel
                    || '',
                10
            );
            const candidate = Number.isFinite(inputRaw)
                ? inputRaw
                : (Number.isFinite(stateRaw) ? stateRaw : 10);
            return Math.min(30, Math.max(1, candidate));
        }

        function formatDurationText(durationMs, label = '总耗时') {
            const value = Number(durationMs || 0);
            if (!Number.isFinite(value) || value <= 0) return '';
            if (value < 1000) return `${label} ${Math.max(1, Math.round(value))} ms`;
            return `${label} ${(value / 1000).toFixed(value >= 10000 ? 0 : 1)} s`;
        }

        function formatLatencyText(latencyMs, label = 'TG 延迟') {
            const value = Number(latencyMs || 0);
            if (!Number.isFinite(value) || value <= 0) return `${label} --`;
            return `${label} ${Math.max(1, Math.round(value))} ms`;
        }

        async function probeResourceTgLatency() {
            try {
                const data = await window.MediaHubApi.postJson('/settings/tg_proxy/test', getCurrentTgProxyConfig());
                const latencyMs = Number(data.latency_ms || 0);
                if (Number.isFinite(latencyMs) && latencyMs > 0) {
                    resourceTgLastLatencyMs = Math.max(1, Math.round(latencyMs));
                }
                return { ok: true, latency_ms: resourceTgLastLatencyMs };
            } catch (e) {
                return { ok: false, latency_ms: 0 };
            }
        }

        async function resolveResourceTgLatencyMs(probePromise, timeoutMs = 6500) {
            if (!probePromise) return Number(resourceTgLastLatencyMs || 0);
            try {
                const result = await Promise.race([
                    probePromise,
                    new Promise(resolve => setTimeout(() => resolve({ ok: false, latency_ms: 0 }), timeoutMs))
                ]);
                const latencyMs = Number(result?.latency_ms || 0);
                if (Number.isFinite(latencyMs) && latencyMs > 0) {
                    resourceTgLastLatencyMs = Math.max(1, Math.round(latencyMs));
                }
            } catch (e) {}
            return Number(resourceTgLastLatencyMs || 0);
        }

        function renderTgProxyTestStatus() {
            const settingsModule = tabRuntimeState.tabModuleCache.settings;
            if (settingsModule?.renderTgProxyTestStatus) {
                settingsModule.renderTgProxyTestStatus({
                    tgProxyTestState,
                    escapeHtml,
                    formatDurationText,
                });
                return;
            }
            void loadSettingsTabModule().then((mod) => {
                mod?.renderTgProxyTestStatus?.({
                    tgProxyTestState,
                    escapeHtml,
                    formatDurationText,
                });
            });
        }

        async function testTgProxyLatency() {
            const settingsModule = await loadSettingsTabModule();
            if (settingsModule?.testTgProxyLatency) {
                await settingsModule.testTgProxyLatency({
                    getCurrentTgProxyConfig,
                    getTgProxyTestState: () => tgProxyTestState,
                    setTgProxyTestState: (nextValue) => {
                        tgProxyTestState = { ...nextValue };
                    },
                    renderTgProxyTestStatus,
                });
            }
        }

        function renderPansouTestStatus() {
            const settingsModule = tabRuntimeState.tabModuleCache.settings;
            if (settingsModule?.renderPansouTestStatus) {
                settingsModule.renderPansouTestStatus({
                    pansouTestState,
                    escapeHtml,
                    formatDurationText,
                });
                return;
            }
            void loadSettingsTabModule().then((mod) => {
                mod?.renderPansouTestStatus?.({
                    pansouTestState,
                    escapeHtml,
                    formatDurationText,
                });
            });
        }

        async function testPansouConnection() {
            const settingsModule = await loadSettingsTabModule();
            if (settingsModule?.testPansouConnection) {
                await settingsModule.testPansouConnection({
                    getCurrentPansouConfig,
                    getPansouTestState: () => pansouTestState,
                    setPansouTestState: (nextValue) => {
                        pansouTestState = { ...nextValue };
                    },
                    renderPansouTestStatus,
                });
                return;
            }
            showToast('PanSou 测试模块加载失败，请刷新页面后重试', { tone: 'error', duration: 3200, placement: 'top-center' });
        }

        // ---------------------------------------------------------------- 影视库列表
        // 配置结构：[{id, name, type, upstream, username, password, enabled}]。
        // 密码不回填：输入框留空 = 沿用已保存的那份（后端按 id 匹配保留）。
        const MEDIA_LIBRARY_TYPE_META = {
            jys: { label: '极影视', hint: '极空间内网地址，通常是 http://192.168.x.x:8021；账号是极影视的媒体库账号，不是极空间登录号' },
            emby: { label: 'Emby', hint: '例如 http://192.168.x.x:8096（Emby 默认端口）' },
            jellyfin: { label: 'Jellyfin', hint: '例如 http://192.168.x.x:8096（Jellyfin 默认端口）' },
            fnos: { label: '飞牛影视', hint: '飞牛影视只有私有接口（5666 端口），没有 Emby 兼容层，填这里连不上。可先在飞牛上装 Emby / Jellyfin 读同一批文件，再填那个地址；飞牛原生接口待后续适配' },
        };

        function mediaLibraryTypeMeta(type) {
            return MEDIA_LIBRARY_TYPE_META[String(type || '').toLowerCase()] || MEDIA_LIBRARY_TYPE_META.emby;
        }

        function newMediaLibraryId() {
            return 'ml_' + Math.random().toString(36).slice(2, 10);
        }

        function mediaLibraryCardHtml(lib) {
            const rawType = String(lib.type || '').toLowerCase();
            const type = MEDIA_LIBRARY_TYPE_META[rawType] ? rawType : 'emby';
            const rawLibId = String(lib.id || '') || newMediaLibraryId();
            const libId = escapeHtml(rawLibId);
            const name = escapeHtml(String(lib.name || mediaLibraryTypeMeta(type).label));
            const upstream = escapeHtml(String(lib.upstream || ''));
            const username = escapeHtml(String(lib.username || ''));
            const passwordConfigured = !!lib.password_configured || !!String(lib.password || '');
            const typeOptions = Object.keys(MEDIA_LIBRARY_TYPE_META).map((value) =>
                `<option value="${value}"${value === type ? ' selected' : ''}>${MEDIA_LIBRARY_TYPE_META[value].label}</option>`
            ).join('');
            return `
                <div class="rounded-xl border border-slate-700 p-3 space-y-3" data-media-library data-library-id="${libId}">
                    <div class="flex flex-col sm:flex-row sm:items-center gap-2">
                        <input data-media-library-field="name" value="${name}" class="flex-1 bg-slate-900 border-slate-700 rounded-xl p-3 text-sm" placeholder="名称（自己看得懂就行）">
                        <select data-media-library-field="type" onchange="syncMediaLibraryTypeHint(this)" class="bg-slate-900 border-slate-700 rounded-xl p-3 text-sm">
                            ${typeOptions}
                        </select>
                        <label class="flex items-center gap-2 cursor-pointer text-xs text-slate-400 whitespace-nowrap">
                            <input type="checkbox" data-media-library-field="enabled" class="toggle-checkbox"${lib.enabled === false ? '' : ' checked'}>
                            参与库存索引
                        </label>
                        <button type="button" onclick="removeMediaLibrary(this)" class="px-3 py-3 rounded-xl bg-slate-700 hover:bg-slate-600 text-xs leading-5 text-slate-300 whitespace-nowrap">删除</button>
                    </div>
                    <div class="block">
                        <span class="text-xs text-slate-500" data-media-library-hint>${escapeHtml(mediaLibraryTypeMeta(type).hint)}</span>
                        <input data-media-library-field="upstream" value="${upstream}" class="w-full bg-slate-900 border-slate-700 rounded-xl p-3 text-sm mt-1" placeholder="http://IP:端口">
                    </div>
                    <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
                        <input data-media-library-field="username" value="${username}" class="w-full bg-slate-900 border-slate-700 rounded-xl p-3 text-sm" placeholder="媒体库账号">
                        <div class="min-w-0">
                            <input data-media-library-field="password" type="password" autocomplete="new-password" value="" class="w-full bg-slate-900 border-slate-700 rounded-xl p-3 text-sm" placeholder="${passwordConfigured ? '密码已保存，留空不修改' : '媒体库密码'}">
                            ${settingsSecretToolsHtml('media_library_password', { libraryId: rawLibId, configured: passwordConfigured })}
                        </div>
                    </div>
                    <div class="flex flex-col sm:flex-row sm:items-center gap-2">
                        <button type="button" onclick="testMediaLibrary(this)" class="px-4 py-3 rounded-xl bg-sky-600 hover:bg-sky-500 disabled:opacity-60 text-white text-xs leading-5 font-bold whitespace-nowrap">测试连通性</button>
                        <span class="text-[11px] text-slate-500">只读不写，不影响已保存的配置</span>
                    </div>
                    <div data-media-library-status class="hidden"></div>
                </div>`;
        }

        function renderMediaLibraries(libraries) {
            const list = document.getElementById('media-library-list');
            const empty = document.getElementById('media-library-empty');
            if (!list) return;
            const items = Array.isArray(libraries)
                ? libraries.filter((lib) => lib && typeof lib === 'object')
                : [];
            list.innerHTML = items.map(mediaLibraryCardHtml).join('');
            if (empty) empty.classList.toggle('hidden', items.length > 0);
        }

        function addMediaLibrary() {
            const list = document.getElementById('media-library-list');
            if (!list) return;
            const holder = document.createElement('div');
            holder.innerHTML = mediaLibraryCardHtml({
                id: newMediaLibraryId(),
                name: '极影视',
                type: 'jys',
                enabled: true,
            });
            const card = holder.firstElementChild;
            if (!card) return;
            list.appendChild(card);
            const empty = document.getElementById('media-library-empty');
            if (empty) empty.classList.add('hidden');
            card.querySelector('[data-media-library-field="upstream"]')?.focus();
            if (typeof window.markSettingsDirty === 'function') window.markSettingsDirty();
        }

        function removeMediaLibrary(button) {
            const card = button?.closest('[data-media-library]');
            if (card) card.remove();
            const list = document.getElementById('media-library-list');
            const empty = document.getElementById('media-library-empty');
            if (empty && list) empty.classList.toggle('hidden', list.children.length > 0);
            if (typeof window.markSettingsDirty === 'function') window.markSettingsDirty();
            if (typeof showToast === 'function') {
                showToast('已移除，点「保存全部配置」生效', { tone: 'success', duration: 2400, placement: 'top-center' });
            }
        }

        function syncMediaLibraryTypeHint(select) {
            const card = select?.closest('[data-media-library]');
            const hintEl = card?.querySelector('[data-media-library-hint]');
            if (hintEl) hintEl.textContent = mediaLibraryTypeMeta(select.value).hint;
        }

        function collectMediaLibraries() {
            const list = document.getElementById('media-library-list');
            if (!list) return [];
            return Array.from(list.querySelectorAll('[data-media-library]')).map((card) => {
                const field = (name) => card.querySelector('[data-media-library-field="' + name + '"]');
                return {
                    id: String(card.dataset.libraryId || ''),
                    name: String(field('name')?.value || '').trim(),
                    type: String(field('type')?.value || 'emby'),
                    upstream: String(field('upstream')?.value || '').trim(),
                    username: String(field('username')?.value || '').trim(),
                    password: String(field('password')?.value || ''),
                    enabled: !!field('enabled')?.checked,
                };
            });
        }

        // 用一个库的当前表单值登录一次、读一次库列表；不影响已保存配置。
        async function testMediaLibrary(button) {
            const card = button?.closest('[data-media-library]');
            const statusEl = card?.querySelector('[data-media-library-status]');
            if (!card || !statusEl || button.disabled) return;
            const field = (name) => card.querySelector('[data-media-library-field="' + name + '"]');
            button.disabled = true;
            button.textContent = '测试中…';
            statusEl.classList.remove('hidden');
            statusEl.className = 'tg-proxy-status mt-1';
            statusEl.innerHTML = '<div class="tg-proxy-status-title">正在连接影视库…</div>';
            try {
                const data = await window.MediaHubApi.postJson('/settings/emby_bridge/test', {
                    library_id: String(card.dataset.libraryId || ''),
                    upstream: String(field('upstream')?.value || '').trim(),
                    username: String(field('username')?.value || '').trim(),
                    password: String(field('password')?.value || ''),
                });
                const libraries = Array.isArray(data.libraries) ? data.libraries : [];
                const latency = formatDurationText(Number(data.latency_ms || 0));
                statusEl.className = 'tg-proxy-status mt-1 tg-proxy-status--success';
                statusEl.innerHTML = `
                    <div class="tg-proxy-status-title">${escapeHtml(String(data.msg || '连接成功'))}${latency ? ` · ${escapeHtml(latency)}` : ''}</div>
                    <div class="tg-proxy-status-meta">${libraries.length ? `媒体库：${escapeHtml(libraries.join(' / '))}` : '未返回媒体库列表'}</div>
                `;
                showToast('影视库连接正常', { tone: 'success', duration: 2200, placement: 'top-center' });
            } catch (e) {
                statusEl.className = 'tg-proxy-status mt-1 tg-proxy-status--error';
                statusEl.innerHTML = `
                    <div class="tg-proxy-status-title">连接失败</div>
                    <div class="tg-proxy-status-meta">${escapeHtml(e instanceof Error ? e.message : String(e || '未知错误'))}</div>
                `;
            } finally {
                button.disabled = false;
                button.textContent = '测试连通性';
            }
        }

        // 保存成功后重新拉配置：密码不回填，靠 password_configured 更新「已保存」提示。
        async function reloadMediaLibraries() {
            try {
                const cfg = await window.MediaHubApi.getJson('/get_settings');
                renderMediaLibraries(cfg.media_libraries || []);
            } catch (e) {
                // 读不到就保留当前表单，别打断保存成功的提示。
            }
        }

        // 模板 onclick 与 modules/app/boot.js 都在别的执行上下文里，显式挂到 window。
        window.renderMediaLibraries = renderMediaLibraries;
        window.reloadMediaLibraries = reloadMediaLibraries;
        window.collectMediaLibraries = collectMediaLibraries;
        window.addMediaLibrary = addMediaLibrary;
        window.removeMediaLibrary = removeMediaLibrary;
        window.syncMediaLibraryTypeHint = syncMediaLibraryTypeHint;
        window.testMediaLibrary = testMediaLibrary;
        window.loadJysInventoryStatus = loadJysInventoryStatus;
        window.refreshJysInventory = refreshJysInventory;

        // 影视库库存索引：加载当前状态（条数 / 上次刷新时间 / 错误 / 每个库的明细）。
        async function loadJysInventoryStatus() {
            const statusEl = document.getElementById('jys-inventory-status');
            if (!statusEl) return;
            try {
                const data = await window.MediaHubApi.getJson('/recommendation/inventory/status');
                renderJysInventoryStatus(data);
            } catch (e) {
                renderJysInventoryStatus({ error: e instanceof Error ? e.message : String(e || '') });
            }
        }

        function renderJysInventoryStatus(data = {}) {
            const statusEl = document.getElementById('jys-inventory-status');
            if (!statusEl) return;
            statusEl.classList.remove('hidden');
            const indexed = Number(data.indexed_count ?? data.last_indexed ?? 0);
            const lastRun = String(data.last_run_at || '').trim();
            const lastError = String(data.last_error || data.error || '').trim();
            if (lastError) {
                statusEl.className = 'mt-2 tg-proxy-status tg-proxy-status--error';
                statusEl.innerHTML = '<div class="tg-proxy-status-title">库存索引异常</div>' +
                    '<div class="tg-proxy-status-meta">' + escapeHtml(lastError) + '</div>';
                return;
            }
            statusEl.className = 'mt-2 tg-proxy-status tg-proxy-status--success';
            const parts = [];
            parts.push('已索引 ' + indexed + ' 条');
            const seasonCount = Number(data.season_count || 0);
            if (seasonCount > 0) parts.push('其中剧集季 ' + seasonCount + ' 条');
            if (lastRun) parts.push('上次刷新 ' + escapeHtml(lastRun));
            const refreshHours = Number(data.refresh_hours || 0);
            if (refreshHours > 0) parts.push('每 ' + refreshHours + ' 小时自动刷新');
            const libraries = Array.isArray(data.libraries) ? data.libraries : [];
            const libraryLine = libraries.length
                ? libraries.map((lib) => escapeHtml(
                    String(lib.name || '影视库') + ' ' + Number(lib.indexed || 0) + ' 条' +
                    (Number(lib.seasons || 0) > 0 ? ' / ' + Number(lib.seasons || 0) + ' 季' : '') +
                    (lib.enabled === false ? '（不参与）' : '')
                )).join(' · ')
                : '';
            statusEl.innerHTML = '<div class="tg-proxy-status-title">库存索引</div>' +
                '<div class="tg-proxy-status-meta">' + escapeHtml(parts.join(' · ')) + '</div>' +
                (libraryLine ? '<div class="tg-proxy-status-note">' + libraryLine + '</div>' : '');
        }

        // 影视库库存索引：手动刷新（逐库重建本地索引，用于推荐页「已有」判重）。
        async function refreshJysInventory() {
            const btn = document.getElementById('jys-inventory-refresh-btn');
            const statusEl = document.getElementById('jys-inventory-status');
            if (!statusEl) return;
            if (btn && btn.disabled) return;
            if (btn) {
                btn.disabled = true;
                btn.textContent = '刷新中…';
            }
            statusEl.classList.remove('hidden');
            statusEl.className = 'mt-2 tg-proxy-status';
            statusEl.innerHTML = '<div class="tg-proxy-status-title">正在拉取所有启用的影视库…</div>';
            try {
                const data = await window.MediaHubApi.postJson('/recommendation/inventory/refresh', {});
                if (data && data.ok) {
                    statusEl.className = 'mt-2 tg-proxy-status tg-proxy-status--success';
                    statusEl.innerHTML = '<div class="tg-proxy-status-title">刷新完成</div>' +
                        '<div class="tg-proxy-status-meta">' + escapeHtml(data.msg || '') + '</div>';
                    if (typeof window.showToast === 'function') {
                        window.showToast('库存索引已刷新', { tone: 'success', duration: 2200, placement: 'top-center' });
                    }
                } else {
                    statusEl.className = 'mt-2 tg-proxy-status tg-proxy-status--error';
                    statusEl.innerHTML = '<div class="tg-proxy-status-title">刷新失败</div>' +
                        '<div class="tg-proxy-status-meta">' + escapeHtml(String(data?.msg || data?.error || '未知错误')) + '</div>';
                }
            } catch (e) {
                statusEl.className = 'mt-2 tg-proxy-status tg-proxy-status--error';
                statusEl.innerHTML = '<div class="tg-proxy-status-title">刷新失败</div>' +
                    '<div class="tg-proxy-status-meta">' + escapeHtml(e instanceof Error ? e.message : String(e || '未知错误')) + '</div>';
            } finally {
                if (btn) {
                    btn.disabled = false;
                    btn.textContent = '立即刷新库存索引';
                }
            }
        }

        function renderNotifyTestStatus() {
            const settingsModule = tabRuntimeState.tabModuleCache.settings;
            if (settingsModule?.renderNotifyTestStatus) {
                settingsModule.renderNotifyTestStatus({
                    notifyTestState,
                    escapeHtml,
                    notifyChannelLabel,
                });
                return;
            }
            void loadSettingsTabModule().then((mod) => {
                mod?.renderNotifyTestStatus?.({
                    notifyTestState,
                    escapeHtml,
                    notifyChannelLabel,
                });
            });
        }

        async function testNotifyPush() {
            const settingsModule = await loadSettingsTabModule();
            if (settingsModule?.testNotifyPush) {
                await settingsModule.testNotifyPush({
                    getCurrentNotifyConfig,
                    getNotifyTestState: () => notifyTestState,
                    setNotifyTestState: (nextValue) => {
                        notifyTestState = { ...nextValue };
                    },
                    renderNotifyTestStatus,
                });
            }
        }

        function getCurrentAiMatchConfig() {
            const num = (id, fallback) => {
                const raw = parseFloat(document.getElementById(id)?.value || '');
                return Number.isFinite(raw) ? raw : fallback;
            };
            return {
                ai_match_enabled: !!document.getElementById('ai_match_enabled')?.checked,
                ai_match_base_url: String(document.getElementById('ai_match_base_url')?.value || '').trim(),
                ai_match_api_key: String(document.getElementById('ai_match_api_key')?.value || ''),
                ai_match_model: String(document.getElementById('ai_match_model')?.value || '').trim(),
                ai_match_timeout_seconds: num('ai_match_timeout_seconds', 20),
                ai_match_temperature: num('ai_match_temperature', 0),
                ai_match_max_concurrency: num('ai_match_max_concurrency', 3),
                ai_match_thinking_mode: String(document.getElementById('ai_match_thinking_mode')?.value || 'auto'),
                ai_match_min_confidence: num('ai_match_min_confidence', 60),
                ai_match_cache_ttl_hours: num('ai_match_cache_ttl_hours', 24),
            };
        }

        function renderAiMatchTestStatus() {
            const settingsModule = tabRuntimeState.tabModuleCache.settings;
            if (settingsModule?.renderAiMatchTestStatus) {
                settingsModule.renderAiMatchTestStatus({ aiMatchTestState });
                return;
            }
            void loadSettingsTabModule().then((mod) => {
                mod?.renderAiMatchTestStatus?.({ aiMatchTestState });
            });
        }

        async function testAiMatchConnection() {
            const settingsModule = await loadSettingsTabModule();
            if (settingsModule?.testAiMatchConnection) {
                await settingsModule.testAiMatchConnection({
                    getCurrentAiMatchConfig,
                    getAiMatchTestState: () => aiMatchTestState,
                    setAiMatchTestState: (nextValue) => {
                        aiMatchTestState = { ...nextValue };
                    },
                    renderAiMatchTestStatus,
                });
                return;
            }
            showToast('AI 测试模块加载失败，请刷新页面后重试', { tone: 'error', duration: 3200, placement: 'top-center' });
        }

        async function loadAiMatchUsage() {
            const settingsModule = await loadSettingsTabModule();
            if (settingsModule?.loadAiMatchUsage) {
                await settingsModule.loadAiMatchUsage();
                return;
            }
            showToast('用量模块加载失败，请刷新页面后重试', { tone: 'error', duration: 3200, placement: 'top-center' });
        }

        async function resetAiMatchUsage() {
            const settingsModule = await loadSettingsTabModule();
            if (settingsModule?.resetAiMatchUsage) {
                await settingsModule.resetAiMatchUsage({ showToast });
                return;
            }
            showToast('用量模块加载失败，请刷新页面后重试', { tone: 'error', duration: 3200, placement: 'top-center' });
        }

        // 接收夹任务的状态缓存：任务卡片和编辑弹窗共用一份最近动态。
        let inboxTaskStatusCache = {};
        let inboxStatusFetchedAt = 0;
        const INBOX_STATUS_REFRESH_INTERVAL_MS = 30000;
        const INBOX_STATUS_RUNNING_REFRESH_INTERVAL_MS = 5000;

        function monitorTaskWebhookUrl(taskName = '') {
            const origin = String(window.location?.origin || '').replace(/\/+$/, '');
            return `${origin}/webhook/${String(taskName || '').trim()}`;
        }

        function currentMonitorFormTaskName() {
            return String(document.getElementById('monitor_name')?.value || '').trim();
        }

        function renderMonitorWebhookUrl() {
            const input = document.getElementById('monitor_inbox_webhook_url');
            if (!input) return;
            const name = currentMonitorFormTaskName();
            input.value = name ? monitorTaskWebhookUrl(name) : '填写任务名后生成';
        }

        async function copyMonitorWebhookUrl() {
            const name = currentMonitorFormTaskName();
            if (!name) {
                showToast('请先填写任务名', { tone: 'warn', duration: 2600, placement: 'top-center' });
                return;
            }
            const url = monitorTaskWebhookUrl(name);
            try {
                if (!navigator.clipboard?.writeText) throw new Error('当前浏览器不支持剪贴板接口');
                await navigator.clipboard.writeText(url);
                showToast('已复制 webhook 地址，粘贴到油猴脚本的“请求地址”即可', {
                    tone: 'success',
                    duration: 2600,
                    placement: 'top-center',
                });
            } catch (e) {
                if (typeof showAppPrompt === 'function') {
                    showAppPrompt('复制失败，请手动复制 webhook 地址：', url);
                    return;
                }
                showToast(`复制失败：${(e && e.message) || e}`, { tone: 'error', duration: 3200, placement: 'top-center' });
            }
        }

        function formatInboxJobStatus(status = '') {
            const key = String(status || '').trim().toLowerCase();
            if (key === 'completed') return { icon: '✓', label: '已完成' };
            if (key === 'failed') return { icon: '✗', label: '失败' };
            if (key === 'pending' || key === 'running' || key === 'submitted') return { icon: '⏳', label: '下载中' };
            return { icon: '•', label: key || '未知' };
        }

        function renderInboxTaskStatus(status = {}) {
            const statusEl = document.getElementById('inbox-task-status');
            if (!statusEl) return;
            const data = status && typeof status === 'object' ? status : {};
            const runBtn = document.getElementById('inbox-task-run-btn');
            const applyRunButton = (busy = false, cancelling = false) => {
                if (!runBtn) return;
                runBtn.textContent = busy ? (cancelling ? '正在中断…' : '中断整理') : '立即整理并分发';
                runBtn.disabled = cancelling;
                runBtn.classList.toggle('btn-disabled', cancelling);
                runBtn.classList.toggle('bg-amber-500', busy);
                runBtn.classList.toggle('hover:bg-amber-400', busy);
                runBtn.classList.toggle('bg-emerald-600', !busy);
                runBtn.classList.toggle('hover:bg-emerald-500', !busy);
            };
            const showStatus = (modifier, html) => {
                statusEl.className = modifier
                    ? `tg-proxy-status quick-import-result ${modifier}`
                    : 'tg-proxy-status quick-import-result';
                statusEl.innerHTML = html;
                statusEl.classList.remove('quick-import-result--enter');
                void statusEl.offsetWidth;
                statusEl.classList.add('quick-import-result--enter');
            };
            if (!String(data.task_name || '').trim()) {
                // 新建接收夹还没有任务名：这里不能显示任何已有接收夹的运行状态，只给占位说明。
                applyRunButton(false, false);
                showStatus(
                    '',
                    '<div class="tg-proxy-status-title">最近动态</div>'
                    + '<div class="tg-proxy-status-meta">保存任务后，这里会显示这个接收夹最近的接收与整理记录。</div>',
                );
                return;
            }
            applyRunButton(!!data.running, !!data.cancelling);
            if (data.running) {
                showStatus(
                    'tg-proxy-status--loading',
                    '<div class="tg-proxy-status-title">正在整理接收夹</div>'
                    + '<div class="tg-proxy-status-meta">正在识别、重命名并按类型分发，请稍候...</div>',
                );
                return;
            }

            const recentJobs = Array.isArray(data.recent_jobs) ? data.recent_jobs : [];
            const count24h = Math.max(0, Number(data.recent_job_count_24h || 0) || 0);
            const recentHtml = recentJobs.length
                ? recentJobs.slice(0, 3).map((job) => {
                    const info = formatInboxJobStatus(job?.status);
                    const title = String(job?.title || job?.savepath || '--').trim();
                    const when = String(job?.updated_at || job?.created_at || '').trim();
                    return `<div class="tg-proxy-status-note">${escapeHtml(info.icon)} ${escapeHtml(title)}`
                        + ` · ${escapeHtml(info.label)}${when ? ` · ${escapeHtml(when)}` : ''}</div>`;
                }).join('')
                : '<div class="tg-proxy-status-note">最近 24 小时没有新的接收记录。</div>';

            const latest = data.latest && typeof data.latest === 'object' ? data.latest : {};
            const detail = data.latest_detail && typeof data.latest_detail === 'object' ? data.latest_detail : {};
            const moved = Array.isArray(detail.moved) ? detail.moved : [];
            const left = Array.isArray(detail.left) ? detail.left : [];
            const movedHtml = moved.length
                ? moved.slice(0, 8).map((item) => `<li>${escapeHtml(item.name || '--')} → ${escapeHtml(item.target || '--')}</li>`).join('')
                : '<li>无</li>';
            const leftHtml = left.length
                ? left.slice(0, 8).map((item) => `<li>${escapeHtml(item.name || '--')}：${escapeHtml(item.reason || '')}</li>`).join('')
                : '<li>无</li>';
            const triggerLabel = String(latest.trigger || '').trim() === 'manual'
                ? '手动'
                : (String(latest.trigger || '').trim() || '--');
            const latestHtml = latest.id
                ? `<div class="tg-proxy-status-title">最近整理：${escapeHtml(String(latest.summary || '--'))}</div>`
                    + `<div class="tg-proxy-status-meta">${escapeHtml(String(latest.finished_at || latest.started_at || ''))} · 触发：${escapeHtml(triggerLabel)}</div>`
                    + `<div class="tg-proxy-status-note">已分发：<ul class="list-disc ml-5">${movedHtml}</ul></div>`
                    + `<div class="tg-proxy-status-note">留在接收夹：<ul class="list-disc ml-5">${leftHtml}</ul></div>`
                : '<div class="tg-proxy-status-title">还没有整理记录</div>'
                    + '<div class="tg-proxy-status-meta">点「立即整理并分发」跑一次，或把磁力推到上面的地址。</div>';
            const configError = String(data.config_error || '').trim();
            showStatus(
                configError ? 'tg-proxy-status--error' : '',
                `<div class="tg-proxy-status-title">最近接收：24 小时 ${count24h} 个</div>`
                + recentHtml
                + latestHtml
                + (configError ? `<div class="tg-proxy-status-meta">配置未就绪：${escapeHtml(configError)}</div>` : ''),
            );
        }

        async function refreshInboxTaskStatus() {
            inboxStatusFetchedAt = Date.now();
            try {
                inboxTaskStatusCache = (await window.MediaHubApi.getJson('/scraper/quick-import/status')) || {};
            } catch (e) {
                inboxTaskStatusCache = inboxTaskStatusCache || {};
            }
            // 弹窗里只显示当前正在编辑的那条接收夹；没有编辑对象（新建）时渲染占位说明。
            renderInboxTaskStatus(editingMonitorName ? inboxStatusForTask(editingMonitorName) : {});
            renderMonitorTasks();
        }

        function maybeRefreshInboxTaskStatus() {
            // 跟着页面既有的状态轮询（约 15s 一次）刷新卡片上的最近接收 / 最近整理；
            // 整理进行中时缩短到 5s，好让卡片及时出现「中断」按钮。
            const now = Date.now();
            const editingName = String(editingMonitorName || '').trim();
            const anyRunning = editingName
                ? !!inboxStatusForTask(editingName).running
                : !!inboxTaskStatusCache?.running;
            const interval = anyRunning
                ? INBOX_STATUS_RUNNING_REFRESH_INTERVAL_MS
                : INBOX_STATUS_REFRESH_INTERVAL_MS;
            if (inboxStatusFetchedAt && now - inboxStatusFetchedAt < interval) return;
            void refreshInboxTaskStatus();
        }

        function inboxStatusForTask(taskName = '') {
            // 每个网盘一个接收夹：卡片按名字取自己那份；取不到就给一份空快照，
            // 绝不把全局的最近运行 / 最近接收透传给这张卡片（否则所有卡片显示同一条）。
            const cache = inboxTaskStatusCache && typeof inboxTaskStatusCache === 'object' ? inboxTaskStatusCache : {};
            const name = String(taskName || '').trim();
            const list = Array.isArray(cache.inboxes) ? cache.inboxes : [];
            const match = name ? list.find((item) => String(item?.task_name || '').trim() === name) : null;
            if (match) return { ...cache, ...match };
            return {
                latest: {},
                latest_detail: {},
                recent_jobs: [],
                recent_job_count_24h: 0,
                running: false,
                cancelling: false,
                pending_rerun: false,
                active_run: {},
            };
        }

        function buildInboxActivityHtml(taskName = '') {
            // 接收夹任务卡片上常驻一行：最近有没有收到文件、最近一次整理结果。
            const status = inboxStatusForTask(taskName);
            const latest = status.latest && typeof status.latest === 'object' ? status.latest : {};
            const count = Math.max(0, Number(status.recent_job_count_24h || 0) || 0);
            const configError = String(status.config_error || '').trim();
            if (!latest.id && !count && !configError) {
                return '<div class="mt-1 text-xs text-slate-500">最近 24 小时没有接收记录，也还没有整理记录</div>';
            }
            const latestText = latest.id ? String(latest.summary || '--') : '还没有整理记录';
            const when = latest.id ? String(latest.finished_at || latest.started_at || '').trim() : '';
            const failed = String(latest.status || '') === 'failed';
            const tone = failed ? 'text-red-400' : (configError ? 'text-amber-300' : 'text-slate-400');
            const errorText = configError ? ` · 配置未就绪：${escapeHtml(configError)}` : '';
            const pendingText = status.pending_rerun ? ' · 已安排再跑一轮' : '';
            const activeRun = status.active_run && typeof status.active_run === 'object' ? status.active_run : {};
            const childTotal = Math.max(0, Number(activeRun.child_total || 0) || 0);
            const childDone = Math.max(0, Number(activeRun.child_done || 0) || 0);
            const activeText = String(activeRun.status || '') === 'waiting' && childTotal
                ? ` · 整理中：等待子任务 ${childDone}/${childTotal}`
                : (String(activeRun.status || '') === 'running' ? ' · 整理中' : '');
            return `<div class="mt-1 text-xs ${tone}">最近接收 24 小时 ${count} 个 · 最近整理：${escapeHtml(latestText)}`
                + `${when ? `（${escapeHtml(when)}）` : ''}${activeText}${pendingText}${errorText}</div>`;
        }

        async function runInboxTaskNow() {
            const name = currentMonitorFormTaskName();
            if (!name || name !== String(editingMonitorName || '').trim()) {
                showToast('请先保存接收夹任务，再点「立即整理并分发」', { tone: 'warn', duration: 2800, placement: 'top-center' });
                return;
            }
            renderInboxTaskStatus({ ...inboxStatusForTask(name), running: true });
            try {
                const data = await window.MediaHubApi.postJson('/monitor/start', { name });
                showToast(String((data && (data.result?.summary || data.status)) || '接收夹整理完成'), {
                    tone: 'success',
                    duration: 3200,
                    placement: 'top-center',
                });
            } catch (e) {
                showToast(`整理失败：${(e && e.message) || e}`, { tone: 'error', duration: 3600, placement: 'top-center' });
            } finally {
                await refreshInboxTaskStatus();
                await refreshMonitorState();
            }
        }

        async function toggleInboxTaskRun() {
            // 弹窗里的按钮是同一个开关：空闲时开始整理，整理中变成中断。
            const name = currentMonitorFormTaskName();
            const running = !!inboxStatusForTask(name).running;
            if (!running) {
                await runInboxTaskNow();
                return;
            }
            if (!name) return;
            renderInboxTaskStatus({ ...inboxStatusForTask(name), running: true, cancelling: true });
            await stopMonitorTask(name);
        }

        window.refreshInboxTaskStatus = refreshInboxTaskStatus;
        window.copyMonitorWebhookUrl = copyMonitorWebhookUrl;
        window.runInboxTaskNow = runInboxTaskNow;
        window.toggleInboxTaskRun = toggleInboxTaskRun;

        function setResourceTgHealthState(nextState = {}) {
            resourceTgHealthState = {
                ...resourceTgHealthState,
                ...nextState
            };
            renderResourceTgHealthStatus();
        }

        function formatResourceTgHealthInlineText() {
            if (!resourceTgHealthState.visible) return '';
            const title = String(resourceTgHealthState.title || '').trim();
            const meta = String(resourceTgHealthState.meta || '').trim();
            if (!title && !meta) return '';
            if (title === 'TG 待命') return '';
            return [title, meta].filter(Boolean).join(' · ');
        }

        function renderResourceBoardHint() {
            const hint = document.getElementById('resource-board-hint');
            if (!hint) return;
            const keyword = String(document.getElementById('resource-search-input')?.value || resourceState.search || '').trim();
            const directImport = isDirectImportInput(keyword);
            const channelSyncState = typeof normalizeResourceChannelSyncState === 'function'
                ? normalizeResourceChannelSyncState(resourceState.channel_sync)
                : (resourceState.channel_sync || {});
            const channelSyncActive = !resourceSyncBusy && (
                typeof isResourceChannelSyncActive === 'function'
                    ? isResourceChannelSyncActive(channelSyncState)
                    : (!!channelSyncState.submitted || !!channelSyncState.running)
            );
            const tone = ['loading', 'success', 'warning', 'error'].includes(resourceTgHealthState.tone)
                ? resourceTgHealthState.tone
                : 'loading';
            const tgText = formatResourceTgHealthInlineText();
            let text = String(resourceBoardHintText || '').trim();

            if (resourceSearchBusy) {
                const tgProgressText = String(resourceTgHealthState.meta || '').trim();
                if (typeof getResourceSearchRunningHintText === 'function') {
                    text = getResourceSearchRunningHintText({
                        keyword,
                        source: resourceSearchSource,
                        providerFilter: resourceProviderFilter,
                        latencyMs: resourceSearchSource === 'pansou' ? 0 : resourceTgLastLatencyMs,
                        latencyText: resourceSearchSource === 'pansou' ? '' : tgProgressText,
                        directImportMode: directImport,
                    });
                } else if (!text) {
                    if (directImport) {
                        text = `资源识别执行中 · 关键词「${truncateMiddleText(keyword || '...')}」 · 已开始`;
                    } else {
                        if (typeof buildResourceSearchStatusText === 'function') {
                            text = buildResourceSearchStatusText({
                                phase: 'running',
                                source: resourceSearchSource,
                                keyword,
                                providerFilter: resourceProviderFilter,
                                latencyMs: resourceSearchSource === 'pansou' ? 0 : resourceTgLastLatencyMs,
                                latencyText: resourceSearchSource === 'pansou' ? '' : tgProgressText,
                            });
                        } else {
                            const sourceLabel = resourceSearchSource === 'pansou' ? '盘搜中' : '频道搜索中';
                            const latencyText = resourceSearchSource === 'pansou'
                                ? '已开始'
                                : (tgProgressText || 'TG 延迟检测中');
                            text = `${sourceLabel} · 关键词「${truncateMiddleText(keyword || '...')}」 · ${latencyText}`;
                        }
                    }
                }
            } else if (resourceSyncBusy) {
                text = tgText || '频道同步提交中 · 正在检测 TG 代理延迟';
            } else if (channelSyncActive && !text) {
                text = tgText || (
                    channelSyncState.cancel_requested
                        ? '频道同步停止中 · 等待当前批次收尾'
                        : '频道同步后台运行中'
                );
            } else if (tgText && !text) {
                text = text ? `${text} ｜ ${tgText}` : tgText;
            }

            const hasText = !!text;
            hint.classList.toggle('hidden', !hasText);
            hint.classList.toggle('is-loading', hasText && (resourceSearchBusy || resourceSyncBusy || resourceSyncCancelBusy || channelSyncActive));
            hint.classList.remove(
                'resource-search-sub--loading',
                'resource-search-sub--success',
                'resource-search-sub--warning',
                'resource-search-sub--error'
            );
            if (hasText && (tgText || resourceSearchBusy || resourceSyncBusy || resourceSyncCancelBusy || channelSyncActive)) {
                hint.classList.add(`resource-search-sub--${tone}`);
            }
            hint.innerText = hasText ? text : '';
        }

        function renderResourceTgHealthStatus() {
            renderResourceBoardHint();
        }

        function getActionElapsedMs(startedAt) {
            if (!Number.isFinite(Number(startedAt || 0))) return 0;
            return Math.max(1, Math.round(performance.now() - Number(startedAt || 0)));
        }

        function setResourceTgHealthResult({
            tone,
            title,
            detail = '',
            durationMs = 0,
            latencyMs = 0,
            durationLabel = '总耗时',
            latencyLabel = 'TG 延迟',
            includeDuration = true,
            includeLatency = true,
            detailFirst = false,
        }) {
            const parts = [];
            if (includeLatency) parts.push(formatLatencyText(latencyMs, latencyLabel));
            if (detailFirst && detail) parts.push(detail);
            if (includeDuration) parts.push(formatDurationText(durationMs, durationLabel) || `${durationLabel} --`);
            if (!detailFirst && detail) parts.push(detail);
            setResourceTgHealthState({
                visible: true,
                tone,
                title,
                meta: parts.join(' · '),
                note: '',
            });
        }

        function showResourceTgHealthLoading(context) {
            if (context === 'sync') {
                setResourceTgHealthState({
                    visible: true,
                    tone: 'loading',
                    title: '频道同步提交中',
                    meta: '正在检测 TG 代理延迟',
                    note: '',
                });
                return;
            }
            setResourceTgHealthState({
                visible: true,
                tone: 'loading',
                title: 'TG 搜索中',
                meta: 'TG 延迟检测中',
                note: '',
            });
        }

        function applyResourceTgHealthFromSearchResult(data, durationMs = 0, latencyMs = 0) {
            const errors = Array.isArray(data?.search_meta?.errors) ? data.search_meta.errors : [];
            const searchedSources = Number(data?.search_meta?.searched_sources || 0);
            const filteredCount = Number(data?.stats?.filtered_item_count || 0);
            const successCount = Math.max(0, searchedSources - errors.length);

            if (!errors.length) {
                setResourceTgHealthResult({
                    tone: 'success',
                    title: 'TG 搜索完成',
                    detail: filteredCount > 0
                        ? `命中 ${filteredCount} 条`
                        : `扫描 ${searchedSources} 个频道`,
                    durationMs,
                    latencyMs,
                });
                return;
            }

            if (successCount > 0) {
                setResourceTgHealthResult({
                    tone: 'warning',
                    title: 'TG 搜索波动',
                    detail: `成功 ${successCount} / ${searchedSources}`,
                    durationMs,
                    latencyMs,
                });
                return;
            }

            setResourceTgHealthResult({
                tone: 'error',
                title: 'TG 搜索异常',
                detail: `${errors.length || searchedSources || 0} 个频道失败`,
                durationMs,
                latencyMs,
            });
        }

        function applyResourceTgHealthFromSyncResult(data, durationMs = 0, latencyMs = 0) {
            const errors = Array.isArray(data?.errors) ? data.errors : [];
            const synced = Number(data?.synced || 0);
            const skipped = Number(data?.skipped || 0);
            const inserted = Number(data?.items || 0);
            const pruned = Number(data?.cache_pruned || 0);
            const cancelled = !!data?.cancelled;

            if (data?.queued) {
                setResourceTgHealthResult({
                    tone: data.accepted === false ? 'warning' : 'loading',
                    title: data.accepted === false ? '频道同步已在执行' : '频道同步已提交',
                    detail: data.accepted === false ? '本次未重复提交' : '后台执行中',
                    durationMs,
                    latencyMs,
                    durationLabel: '提交耗时',
                    latencyLabel: 'TG 代理延迟',
                    includeLatency: data.accepted !== false,
                });
                return;
            }

            if (cancelled) {
                const detail = (synced > 0 || inserted > 0 || skipped > 0 || pruned > 0 || errors.length > 0)
                    ? `频道 ${synced} · 新增 ${inserted} · 缓存 ${skipped} · 清理 ${pruned}`
                    : '已按请求停止';
                setResourceTgHealthResult({
                    tone: 'warning',
                    title: '频道同步已停止',
                    detail,
                    durationMs,
                    includeLatency: false,
                    detailFirst: true,
                });
                return;
            }

            if (!errors.length) {
                setResourceTgHealthResult({
                    tone: 'success',
                    title: '频道同步完成',
                    detail: `频道 ${synced} · 新增 ${inserted} · 缓存 ${skipped} · 清理 ${pruned}`,
                    durationMs,
                    includeLatency: false,
                    detailFirst: true,
                });
                return;
            }

            if (synced > 0 || skipped > 0) {
                setResourceTgHealthResult({
                    tone: 'warning',
                    title: '频道同步完成但有异常',
                    detail: `成功 ${synced} · 异常 ${errors.length}`,
                    durationMs,
                    includeLatency: false,
                    detailFirst: true,
                });
                return;
            }

            setResourceTgHealthResult({
                tone: 'error',
                title: '频道同步失败',
                detail: `${errors.length} 个频道失败`,
                durationMs,
                includeLatency: false,
                detailFirst: true,
            });
        }

        function applyResourceTgHealthFailure(context, durationMs = 0, latencyMs = 0) {
            if (context === 'sync') {
                setResourceTgHealthResult({
                    tone: 'error',
                    title: '频道同步提交失败',
                    detail: 'TG 代理连接异常',
                    durationMs,
                    latencyMs,
                    durationLabel: '提交耗时',
                    latencyLabel: 'TG 代理延迟',
                });
                return;
            }
            setResourceTgHealthResult({
                tone: 'error',
                title: 'TG 异常',
                detail: '搜索未完成',
                durationMs,
                latencyMs,
            });
        }

        async function saveSettings() {
            const settingsModule = await loadSettingsTabModule();
            if (settingsModule?.saveSettings) {
                await settingsModule.saveSettings({
                    sensitiveSettingFields: getSensitiveSettingFields(),
                    getSensitiveConfigMeta: () => sensitiveConfigMeta,
                    applySensitiveConfigMeta,
                    applyCookieHealthState,
                    refreshResourceState,
                    refreshSign115Status,
                    getMonitorTasks: () => monitorState.tasks || [],
                    showToast,
                });
                return;
            }
            showToast('设置模块加载失败，请刷新页面后重试', { tone: 'error', duration: 3200, placement: 'top-center' });
        }

        async function clearMainLogs() {
            const taskModule = await loadTaskTabModule();
            if (taskModule?.clearMainLogs) {
                await taskModule.clearMainLogs({
                    setLastLogSignature: (nextValue) => {
                        lastLogSignature = String(nextValue || '');
                    },
                    refreshMainLogs,
                });
                return;
            }
            try {
                await window.MediaHubApi.postJson('/logs/clear');
                lastLogSignature = '';
                await refreshMainLogs();
            } catch (e) {}
        }

        async function clearMonitorLogs() {
            const monitorModule = await loadMonitorTabModule();
            if (monitorModule?.clearMonitorLogs) {
                await monitorModule.clearMonitorLogs({
                    setLastMonitorLogSignature: (nextValue) => {
                        lastMonitorLogSignature = String(nextValue || '');
                    },
                    refreshMonitorState,
                });
                return;
            }
            // 清空失败必须让调用方知道，否则界面会停留在一个看起来“已清空”的假象里。
            await window.MediaHubApi.postJson('/monitor/logs/clear');
            lastMonitorLogSignature = '';
            await refreshMonitorState();
        }

        function syncMonitorInboxOrganizeUI() {
            // 接收夹整理选项只在文件命名方式为「标准重命名」时才需要标题语言 / 季集识别。
            const standard = String(document.getElementById('monitor_inbox_asc_file_name_mode')?.value || 'standard') === 'standard';
            const standardWrap = document.getElementById('monitor-inbox-asc-standard-wrap');
            if (standardWrap) {
                standardWrap.classList.toggle('hidden', !standard);
                standardWrap.querySelectorAll('input, select').forEach((control) => {
                    control.disabled = !standard;
                });
            }
            const preserve = !!document.getElementById('monitor_inbox_asc_preserve_file_info')?.checked;
            document.querySelectorAll('[data-monitor-inbox-asc-tag]').forEach((input) => {
                input.disabled = !standard || !preserve;
            });
        }

        function collectMonitorInboxOrganizeOptions() {
            const preserveTags = {};
            document.querySelectorAll('[data-monitor-inbox-asc-tag]').forEach((input) => {
                preserveTags[String(input.dataset.monitorInboxAscTag || '').trim()] = !!input.checked;
            });
            return {
                file_name_mode: String(document.getElementById('monitor_inbox_asc_file_name_mode')?.value || 'standard'),
                title_language: String(document.getElementById('monitor_inbox_asc_title_language')?.value || 'zh'),
                season: Math.max(1, Number(document.getElementById('monitor_inbox_asc_season')?.value || 1) || 1),
                episode_mode: String(document.getElementById('monitor_inbox_asc_episode_mode')?.value || 'auto'),
                include_tmdb_id: !!document.getElementById('monitor_inbox_asc_include_tmdb_id')?.checked,
                use_season_subfolder: document.getElementById('monitor_inbox_asc_season_subfolder')?.checked !== false,
                rename_selected_folders: document.getElementById('monitor_inbox_asc_rename_folders')?.checked !== false,
                delete_ad_files: !!document.getElementById('monitor_inbox_asc_delete_ad_files')?.checked,
                preserve_file_info: !!document.getElementById('monitor_inbox_asc_preserve_file_info')?.checked,
                preserve_tags: preserveTags,
            };
        }

        function applyMonitorInboxOrganizeOptions(options = {}) {
            const opts = options && typeof options === 'object' ? options : {};
            const setCheck = (id, value) => {
                const el = document.getElementById(id);
                if (el) el.checked = !!value;
            };
            const setSelect = (id, value, allowed) => {
                const el = document.getElementById(id);
                if (el) el.value = allowed.includes(String(value || '')) ? String(value) : allowed[0];
            };
            setCheck('monitor_inbox_asc_rename_folders', opts.rename_selected_folders !== false);
            setCheck('monitor_inbox_asc_season_subfolder', opts.use_season_subfolder !== false);
            setCheck('monitor_inbox_asc_include_tmdb_id', opts.include_tmdb_id);
            setCheck('monitor_inbox_asc_delete_ad_files', opts.delete_ad_files !== false);
            setCheck('monitor_inbox_asc_preserve_file_info', opts.preserve_file_info);
            setSelect('monitor_inbox_asc_file_name_mode', opts.file_name_mode, ['standard', 'clean', 'keep']);
            setSelect('monitor_inbox_asc_title_language', opts.title_language, ['auto', 'zh', 'en']);
            setSelect('monitor_inbox_asc_episode_mode', opts.episode_mode, ['auto', 'seasonal', 'absolute']);
            const seasonEl = document.getElementById('monitor_inbox_asc_season');
            if (seasonEl) seasonEl.value = String(Math.max(1, Math.min(99, Number(opts.season || 1) || 1)));
            const tags = (opts.preserve_tags && typeof opts.preserve_tags === 'object') ? opts.preserve_tags : {};
            document.querySelectorAll('[data-monitor-inbox-asc-tag]').forEach((input) => {
                const key = String(input.dataset.monitorInboxAscTag || '').trim();
                if (Object.prototype.hasOwnProperty.call(tags, key)) input.checked = !!tags[key];
            });
            syncMonitorInboxOrganizeUI();
        }

        function resetMonitorInboxOrganizeOptions() {
            document.getElementById('monitor_inbox_asc_rename_folders').checked = true;
            document.getElementById('monitor_inbox_asc_season_subfolder').checked = true;
            document.getElementById('monitor_inbox_asc_include_tmdb_id').checked = false;
            document.getElementById('monitor_inbox_asc_delete_ad_files').checked = true;
            document.getElementById('monitor_inbox_asc_preserve_file_info').checked = false;
            document.getElementById('monitor_inbox_asc_file_name_mode').value = 'standard';
            document.getElementById('monitor_inbox_asc_title_language').value = 'zh';
            document.getElementById('monitor_inbox_asc_episode_mode').value = 'auto';
            document.getElementById('monitor_inbox_asc_season').value = '1';
            document.querySelectorAll('[data-monitor-inbox-asc-tag]').forEach((input) => {
                input.checked = true;
            });
            syncMonitorInboxOrganizeUI();
        }

        function currentMonitorFormData() {
            const rawScanPath = document.getElementById('monitor_scan_path').value.trim();
            const taskType = monitorFormType === 'inbox' ? 'inbox' : 'scan';
            const inboxProvider = taskType === 'inbox'
                ? (normalizeMountProviderInput(document.getElementById('monitor_inbox_provider')?.value || '') || '115')
                : '';
            // webhook 只对 115 的接收夹有意义，落库前再兜一次，避免旧配置或手工改配置把开关带进来。
            const webhookSupported = taskType !== 'inbox' || inboxProvider === '115';
            return {
                name: document.getElementById('monitor_name').value.trim(),
                task_type: taskType,
                provider: inboxProvider,
                enabled: document.getElementById('monitor_enabled')?.checked !== false,
                distribute_targets: taskType === 'inbox'
                    ? {
                        movie: String(document.getElementById('monitor_inbox_target_movie')?.value || '').trim(),
                        tv: String(document.getElementById('monitor_inbox_target_tv')?.value || '').trim(),
                    }
                    : {},
                webhook_enabled: webhookSupported && document.getElementById('monitor_webhook_enabled').checked,
                scan_path: rawScanPath ? normalizeRemotePathInput(rawScanPath) : '',
                target_path: document.getElementById('monitor_target_path').value.trim(),
                skip_by_dir_mtime: document.getElementById('monitor_skip_by_dir_mtime').checked,
                strm_write_mode: document.getElementById('monitor_strm_write_mode')?.value || 'incremental',
                sync_clean: document.getElementById('monitor_sync_clean').checked,
                quick_import_target: '',
                auto_scrape_options: taskType === 'inbox' ? collectMonitorInboxOrganizeOptions() : {},
                incremental: !document.getElementById('monitor_sync_clean').checked,
                retries: parseInt(document.getElementById('monitor_retries').value || '3', 10) || 3,
                list_delay_ms: document.getElementById('monitor_list_delay_ms').value === ''
                    ? 250
                    : (parseInt(document.getElementById('monitor_list_delay_ms').value, 10) || 0),
                min_file_size_mb: parseFloat(document.getElementById('monitor_min_file_size_mb').value || '0') || 0,
                delay_seconds: parseInt(document.getElementById('monitor_delay_seconds').value || '0', 10) || 0,
                cron_minutes: parseInt(document.getElementById('monitor_cron_minutes').value || '0', 10) || 0,
                inbox_idle_seconds: taskType === 'inbox'
                    ? Math.max(0, Math.min(3600, parseInt(document.getElementById('monitor_inbox_idle_seconds').value || '120', 10) || 120))
                    : 120,
                inbox_max_items_per_run: taskType === 'inbox'
                    ? Math.max(1, Math.min(500, parseInt(document.getElementById('monitor_inbox_max_items_per_run').value || '100', 10) || 100))
                    : 100,
                inbox_batch_pause_seconds: taskType === 'inbox'
                    ? Math.max(0, Math.min(300, parseInt(document.getElementById('monitor_inbox_batch_pause_seconds').value || '5', 10) || 5))
                    : 5
            };
        }

        function getMonitorMountPrefix(provider = '115') {
            const providerKey = normalizeMountProviderInput(provider) || '115';
            return normalizeRemotePathInput(getMountPrefixByProvider(providerKey) || `/${providerKey}`);
        }

        function updateMonitorScanPathHint(scanPath = '') {
            const hintEl = document.getElementById('monitor_scan_path_hint');
            if (!hintEl) return;
            const normalized = normalizeRemotePathInput(scanPath || '');
            const providerKey = monitorFormTaskType() === 'inbox'
                ? (normalizeMountProviderInput(document.getElementById('monitor_inbox_provider')?.value || '115') || '115')
                : '115';
            const providerLabel = getProviderLabel(providerKey);
            hintEl.textContent = normalized && normalized !== '/'
                ? `当前保存路径：${normalized}。保存的是 ${providerLabel} 路径字符串；即使认证暂时失效，路径也会保留，恢复后可继续使用。`
                : `保存的是 ${providerLabel} 路径字符串；即使认证暂时失效，路径也会保留，恢复后可继续使用。`;
        }

        function getMonitorScanPathRelative(scanPath = '', provider = '115') {
            const normalized = normalizeRemotePathInput(scanPath || '');
            const mountPrefix = getMonitorMountPrefix(provider);
            if (!normalized || normalized === '/' || normalized === mountPrefix) return '';
            if (normalized.startsWith(`${mountPrefix}/`)) {
                return normalizeRelativePathInput(normalized.slice(mountPrefix.length));
            }
            return '';
        }

        function buildMonitorScanPathFromTrail(trail = []) {
            const relativePath = buildResourceFolderDisplayPathFromTrail(trail);
            return normalizeRemotePathInput(joinRelativePathInput(getMonitorMountPrefix(monitorFolderProvider), relativePath));
        }

        // 设置页传进来的是相对路径（例如「媒体库/网盘电影」），回溯目录时需要先补上挂载前缀。
        // 已经是绝对路径（/115/xxx）的原样返回，两种写法都能用。
        function buildMonitorAbsolutePath(path = '', provider = '115') {
            const normalized = normalizeRemotePathInput(path || '');
            if (!normalized || normalized === '/') return '';
            const mountPrefix = getMonitorMountPrefix(provider);
            if (normalized === mountPrefix || normalized.startsWith(`${mountPrefix}/`)) return normalized;
            return normalizeRemotePathInput(joinRelativePathInput(mountPrefix, normalized));
        }

        function renderMonitorFolderBreadcrumbs() {
            const container = document.getElementById('monitor-folder-breadcrumbs');
            if (!container) return;
            container.innerHTML = monitorFolderTrail.map((item, index) => {
                const isLast = index === monitorFolderTrail.length - 1;
                return `
                    ${index > 0 ? '<span class="resource-folder-sep">›</span>' : ''}
                    <button
                        type="button"
                        data-monitor-folder-action="trail"
                        data-monitor-folder-index="${index}"
                        class="resource-folder-crumb ${isLast ? 'resource-folder-crumb-active' : ''}"
                        ${isLast ? 'disabled' : ''}
                    >${escapeHtml(item?.name || '根目录')}</button>
                `;
            }).join('');
        }

        function renderMonitorFolderList() {
            const container = document.getElementById('monitor-folder-list');
            const summaryEl = document.getElementById('monitor-folder-summary');
            const refreshBtn = document.getElementById('monitor-folder-refresh-btn');
            if (!container) return;
            const manager = window.MediaHubFileManager;
            const renderEmpty = (message) => manager?.renderEmpty
                ? manager.renderEmpty(message)
                : `<div class="resource-browser-empty">${escapeHtml(message)}</div>`;
            if (refreshBtn) {
                refreshBtn.disabled = monitorFolderLoading;
                refreshBtn.classList.toggle('btn-disabled', monitorFolderLoading);
                refreshBtn.textContent = monitorFolderLoading ? '刷新中...' : '刷新当前目录';
            }
            if (summaryEl) {
                const folderCount = Number(monitorFolderSummary.folder_count || 0);
                const fileCount = Number(monitorFolderSummary.file_count || 0);
                summaryEl.textContent = monitorFolderHasMore
                    ? `已加载 ${folderCount} 个文件夹，可点击“加载更多文件夹”继续浏览。`
                    : `当前目录下共有 ${folderCount} 个文件夹 / ${fileCount} 个文件，这里只展示文件夹，方便精确选择监控范围。`;
            }
            if (monitorFolderLoading && !monitorFolderEntries.length) {
                container.innerHTML = renderEmpty(`正在读取 ${getProviderLabel(monitorFolderProvider)} 目录...`);
                return;
            }
            if (!monitorFolderEntries.length) {
                container.innerHTML = renderEmpty('当前目录下没有子文件夹，可以直接选择这里作为监控路径。');
                return;
            }
            if (!manager?.renderTable) {
                let html = monitorFolderEntries.map((entry) => (
                    buildResourceEntryRow(entry, { showOpenButton: true, openActionPrefix: 'monitor-folder' })
                )).join('');
                if (monitorFolderHasMore) {
                    html += buildMonitorFolderLoadMoreRow();
                }
                container.innerHTML = html;
                return;
            }
            const entries = monitorFolderEntries.filter(entry => !!entry?.is_dir).map(entry => ({
                ...entry,
                id: String(entry?.id || entry?.cid || entry?.path || entry?.name || '').trim(),
                name: String(entry?.name || entry?.path || '--').trim() || '--',
                modified_at: entry?.modified_at || entry?.last_modified || entry?.updated_at || entry?.time || '',
                is_dir: true,
            }));
            const columns = [
                {
                    key: 'name',
                    label: '名称',
                    sortable: true,
                    cellClass: 'file-manager-cell--name',
                    render: (entry) => manager.renderNameCell(entry, {
                        nameHtml: `
                            <button
                                type="button"
                                data-monitor-folder-action="open"
                                data-monitor-folder-id="${escapeHtml(entry.id)}"
                                data-monitor-folder-name="${escapeHtml(entry.name)}"
                                class="resource-browser-link resource-browser-entry-name file-manager-entry-link"
                                title="${escapeHtml(entry.path || entry.name || '')}"
                            >${escapeHtml(entry.name || '--')}</button>
                        `,
                        mainClass: 'resource-browser-entry-main',
                    }),
                },
                {
                    key: 'modified_at',
                    label: '修改时间',
                    sortable: true,
                    cellClass: 'file-manager-cell--modified',
                    render: (entry) => escapeHtml(manager.formatModified(entry.modified_at)),
                },
            ];
            let html = manager.renderTable({
                entries,
                columns,
                sort: { key: 'name', direction: 'asc' },
                sortable: true,
                entryFilter: 'folders',
                foldersFirst: true,
                tableClass: 'file-manager-table-compact',
                emptyText: '当前目录下没有子文件夹，可以直接选择这里作为监控路径。',
                gridTemplate: 'minmax(220px, 1fr) 142px',
                minWidth: '560px',
            });
            if (monitorFolderHasMore) {
                html += buildMonitorFolderLoadMoreRow();
            }
            container.innerHTML = html;
        }

        async function loadMonitorFolders(cid = '0', { forceRefresh = false } = {}) {
            const requestToken = ++monitorFolderRequestToken;
            const targetCid = String(cid || '0').trim() || '0';
            monitorFolderLoading = true;
            monitorFolderNextOffset = 0;
            monitorFolderHasMore = false;
            monitorFolderLoadingMore = false;
            renderMonitorFolderBreadcrumbs();
            renderMonitorFolderList();
            try {
                const result = await fetchResourceFolderData(targetCid, {
                    provider: monitorFolderProvider,
                    foldersOnly: true,
                    forceRefresh,
                    offset: 0,
                    limit: RESOURCE_FOLDER_PAGE_LIMIT
                });
                if (requestToken !== monitorFolderRequestToken) return false;
                monitorFolderEntries = Array.isArray(result.entries) ? result.entries.filter(entry => !!entry?.is_dir) : [];
                monitorFolderSummary = result.summary || { folder_count: 0, file_count: 0 };
                monitorFolderNextOffset = Number(result.next_offset || 0) || 0;
                monitorFolderHasMore = !!result.has_more;
                return true;
            } catch (e) {
                if (requestToken !== monitorFolderRequestToken) return false;
                monitorFolderEntries = [];
                monitorFolderSummary = { folder_count: 0, file_count: 0 };
                monitorFolderNextOffset = 0;
                monitorFolderHasMore = false;
                showToast(`目录读取失败：${e?.message || '请稍后重试'}`, {
                    tone: 'error',
                    duration: 3200,
                    placement: 'top-center'
                });
                return false;
            } finally {
                if (requestToken !== monitorFolderRequestToken) return false;
                monitorFolderLoading = false;
                renderMonitorFolderBreadcrumbs();
                renderMonitorFolderList();
            }
        }

        function buildMonitorFolderLoadMoreRow() {
            return `<div class="resource-browser-load-more-row"><button type="button" data-monitor-folder-action="load-more" class="resource-browser-load-more-btn ${monitorFolderLoadingMore ? 'btn-disabled' : ''}" ${monitorFolderLoadingMore ? 'disabled' : ''}>${monitorFolderLoadingMore ? '加载中...' : '加载更多文件夹'}</button></div>`;
        }

        async function loadMoreMonitorFolders() {
            if (monitorFolderLoading || monitorFolderLoadingMore) return;
            const requestToken = monitorFolderRequestToken;
            const currentCid = monitorFolderTrail[monitorFolderTrail.length - 1]?.id || '0';
            monitorFolderLoadingMore = true;
            renderMonitorFolderList();
            try {
                const result = await fetchResourceFolderData(currentCid, {
                    provider: monitorFolderProvider,
                    foldersOnly: true,
                    offset: monitorFolderNextOffset || 0,
                    limit: RESOURCE_FOLDER_PAGE_LIMIT
                });
                if (requestToken !== monitorFolderRequestToken) return;
                const incoming = Array.isArray(result.entries) ? result.entries.filter(entry => !!entry?.is_dir) : [];
                monitorFolderEntries = monitorFolderEntries.concat(incoming);
                monitorFolderSummary = buildResourceFolderSummaryFromEntries(monitorFolderEntries);
                monitorFolderNextOffset = Number(result.next_offset || 0) || 0;
                monitorFolderHasMore = !!result.has_more;
            } catch (e) {
                if (requestToken !== monitorFolderRequestToken) return;
                showToast(`加载更多文件夹失败：${e?.message || '请稍后重试'}`, {
                    tone: 'warn',
                    duration: 3200,
                    placement: 'top-center'
                });
            } finally {
                if (requestToken !== monitorFolderRequestToken) return;
                monitorFolderLoadingMore = false;
                renderMonitorFolderList();
            }
        }

        async function resolveMonitorFolderTrailByPath(scanPath = '') {
            const relativePath = getMonitorScanPathRelative(scanPath, monitorFolderProvider);
            const resolvedTrail = [{ id: '0', name: '根目录' }];
            if (!relativePath) return resolvedTrail;

            let parentCid = '0';
            const parts = relativePath.split('/').filter(Boolean);
            for (const part of parts) {
                const result = await fetchResourceFolderData(parentCid, {
                    provider: monitorFolderProvider,
                    foldersOnly: true,
                });
                const entries = Array.isArray(result.entries) ? result.entries : [];
                const matched = entries.find((entry) => !!entry?.is_dir && String(entry?.name || '').trim() === part);
                if (!matched) break;
                const matchedId = String(matched.id || matched.cid || '').trim();
                if (!matchedId) break;
                resolvedTrail.push({ id: matchedId, name: String(matched.name || part).trim() || part });
                parentCid = matchedId;
            }
            return resolvedTrail;
        }

        function resolveMonitorFolderProvider(targetInputId = '') {
            // 扫描路径固定 115；接收夹路径 / 分发目标跟随接收夹任务所选的网盘。
            if (String(targetInputId || '').startsWith('monitor_inbox')) {
                return normalizeMountProviderInput(document.getElementById('monitor_inbox_provider')?.value || '115') || '115';
            }
            if (monitorFormTaskType() === 'inbox') {
                return normalizeMountProviderInput(document.getElementById('monitor_inbox_provider')?.value || '115') || '115';
            }
            return '115';
        }

        async function openMonitorFolderModal(targetInputId = 'monitor_scan_path', provider = '', options = {}) {
            // targetInputId 传空串 = 纯回调模式（设置页复用同一个选择器，不往任何输入框里写值）
            const pickerOptions = options && typeof options === 'object' ? options : {};
            monitorFolderPickerTargetId = String(targetInputId || '').trim();
            monitorFolderPickerCallback = typeof pickerOptions.onPick === 'function' ? pickerOptions.onPick : null;
            const callbackMode = !monitorFolderPickerTargetId && !!monitorFolderPickerCallback;
            const providerKey = callbackMode
                ? (normalizeMountProviderInput(pickerOptions.provider || provider) || '115')
                : (normalizeMountProviderInput(provider) || resolveMonitorFolderProvider(monitorFolderPickerTargetId));
            monitorFolderProvider = providerKey || '115';
            const providerLabel = getProviderLabel(monitorFolderProvider);
            if (!isProviderAuthConfigured(monitorFolderProvider)) {
                monitorFolderPickerCallback = null;
                showToast(`请先在参数配置中填写 ${providerLabel} 认证信息`, {
                    tone: 'warn',
                    duration: 2800,
                    placement: 'top-center'
                });
                return;
            }
            const titleEl = document.getElementById('monitor-folder-modal-title');
            if (titleEl) {
                titleEl.textContent = String(pickerOptions.title || '').trim() || `选择 ${providerLabel} 文件夹`;
            }
            const pathLabelEl = document.getElementById('monitor-folder-path-label');
            if (pathLabelEl) {
                if (callbackMode) {
                    pathLabelEl.textContent = String(pickerOptions.pathLabel || '').trim() || '当前目录';
                } else {
                    pathLabelEl.textContent = String(monitorFolderPickerTargetId).startsWith('monitor_inbox_target')
                        ? '当前分发目标'
                        : (monitorFormTaskType() === 'inbox' ? '当前接收夹路径' : '当前监控路径');
                }
            }
            const summaryEl = document.getElementById('monitor-folder-summary');
            if (summaryEl) {
                summaryEl.textContent = String(pickerOptions.summary || '').trim()
                    || `这里只展示 ${providerLabel} 当前目录下的子文件夹，选择后会直接保存成完整路径。`;
            }
            const createInput = document.getElementById('monitor-folder-create-name');
            if (createInput) createInput.value = '';
            setMonitorFolderCreateBusy(false);
            showLockedModal('monitor-folder-modal');
            renderMonitorFolderBreadcrumbs();
            renderMonitorFolderList();
            const seedPath = callbackMode
                ? buildMonitorAbsolutePath(pickerOptions.initialPath || '', monitorFolderProvider)
                : (document.getElementById(monitorFolderPickerTargetId)?.value || '');
            try {
                monitorFolderTrail = await resolveMonitorFolderTrailByPath(seedPath);
            } catch (e) {
                monitorFolderTrail = [{ id: '0', name: '根目录' }];
            }
            await loadMonitorFolders(monitorFolderTrail[monitorFolderTrail.length - 1]?.id || '0');
        }

        function closeMonitorFolderModal() {
            monitorFolderPickerCallback = null;
            monitorFolderPickerTargetId = 'monitor_scan_path';
            hideLockedModal('monitor-folder-modal');
        }

        async function goMonitorFolderBack() {
            if (monitorFolderTrail.length <= 1) return;
            monitorFolderTrail = monitorFolderTrail.slice(0, -1);
            await loadMonitorFolders(monitorFolderTrail[monitorFolderTrail.length - 1]?.id || '0');
        }

        async function openMonitorFolderTrail(index) {
            const targetIndex = Math.max(0, Math.min(Number(index || 0), monitorFolderTrail.length - 1));
            monitorFolderTrail = monitorFolderTrail.slice(0, targetIndex + 1);
            await loadMonitorFolders(monitorFolderTrail[monitorFolderTrail.length - 1]?.id || '0');
        }

        async function openMonitorFolderChild(folderId, folderName) {
            monitorFolderTrail = monitorFolderTrail.concat([{ id: String(folderId || '0'), name: String(folderName || '--') }]);
            await loadMonitorFolders(folderId);
        }

        async function refreshCurrentMonitorFolder() {
            if (monitorFolderLoading) return;
            const currentCid = monitorFolderTrail[monitorFolderTrail.length - 1]?.id || '0';
            const refreshed = await loadMonitorFolders(currentCid, { forceRefresh: true });
            if (refreshed) {
                showToast('已刷新当前目录', { tone: 'success', duration: 2200, placement: 'top-center' });
            }
        }

        function setMonitorFolderCreateBusy(loading) {
            monitorFolderCreateBusy = !!loading;
            const btn = document.getElementById('monitor-folder-create-btn');
            const nameInput = document.getElementById('monitor-folder-create-name');
            if (btn) {
                btn.disabled = monitorFolderCreateBusy;
                btn.classList.toggle('btn-disabled', monitorFolderCreateBusy);
                btn.textContent = monitorFolderCreateBusy ? '新建中...' : '新建文件夹';
            }
            if (nameInput) nameInput.disabled = monitorFolderCreateBusy;
        }

        async function createMonitorFolderInCurrent() {
            // 目录选择弹窗要能「新建 + 选择」：在这里建目录，避免让用户先回网盘客户端建好再回来找。
            if (monitorFolderLoading || monitorFolderCreateBusy) return;
            const nameInput = document.getElementById('monitor-folder-create-name');
            const folderName = String(nameInput?.value || '').trim();
            if (!folderName) {
                showToast('请输入新文件夹名称', { tone: 'warn', duration: 2200, placement: 'top-center' });
                return;
            }
            const current = monitorFolderTrail[monitorFolderTrail.length - 1] || { id: '0', name: '根目录' };
            const currentCid = String(current.id || '0').trim() || '0';
            try {
                setMonitorFolderCreateBusy(true);
                const result = await createResourceFolder(currentCid, folderName, { provider: monitorFolderProvider });
                const folder = result?.folder || {};
                const createdFolderId = String(folder.id || '').trim();
                const createdFolderName = String(folder.name || folderName).trim() || folderName;
                if (nameInput) nameInput.value = '';
                // 刚建出来的目录不在前端分支缓存里，清掉本网盘缓存再重读，否则列表看不到它。
                if (typeof invalidateResourceFolderBranchCache === 'function') {
                    invalidateResourceFolderBranchCache(monitorFolderProvider);
                }
                if (createdFolderId) {
                    monitorFolderTrail = monitorFolderTrail.concat([{ id: createdFolderId, name: createdFolderName }]);
                }
                await loadMonitorFolders(createdFolderId || currentCid, { forceRefresh: true });
                showToast(
                    createdFolderId
                        ? `已创建并进入文件夹：${createdFolderName}，点「选择当前目录」即可保存`
                        : `已创建文件夹：${createdFolderName}`,
                    { tone: 'success', duration: 3200, placement: 'top-center' }
                );
            } catch (e) {
                showToast(`新建文件夹失败：${e?.message || '请稍后重试'}`, { tone: 'error', duration: 3600, placement: 'top-center' });
            } finally {
                setMonitorFolderCreateBusy(false);
            }
        }

        function selectCurrentMonitorFolder() {
            const scanPath = buildMonitorScanPathFromTrail(monitorFolderTrail);
            const relativePath = buildResourceFolderDisplayPathFromTrail(monitorFolderTrail);
            if (monitorFolderPickerCallback) {
                const callback = monitorFolderPickerCallback;
                const provider = monitorFolderProvider;
                const trail = monitorFolderTrail.slice();
                closeMonitorFolderModal();
                try {
                    callback({ provider, path: scanPath, relative_path: relativePath, trail });
                } catch (e) {}
                return;
            }
            const targetInputId = monitorFolderPickerTargetId || 'monitor_scan_path';
            const inputEl = document.getElementById(targetInputId);
            if (inputEl) inputEl.value = scanPath;
            if (targetInputId === 'monitor_scan_path') updateMonitorScanPathHint(scanPath);
            monitorFolderPickerTargetId = 'monitor_scan_path';
            closeMonitorFolderModal();
        }

        function monitorFormTaskType() {
            // 类型跟着入口走：新建 / 编辑时由 openNewMonitorTask / openNewInboxTask / editMonitorTask 设好。
            return monitorFormType === 'inbox' ? 'inbox' : 'scan';
        }

        function showMonitorNameHelp() {
            // 「任务名」那句提示原来写死了 webhook：非 115 的接收夹根本没有 webhook，点开就是错的，
            // 这里跟着当前表单类型 / 网盘给对应说法。
            const isInbox = monitorFormTaskType() === 'inbox';
            const provider = isInbox
                ? (normalizeMountProviderInput(document.getElementById('monitor_inbox_provider')?.value || '') || '115')
                : '115';
            if (isInbox && provider !== '115') {
                showHelp('任务名用于区分任务，也是任务卡片上显示的名字。非 115 网盘的接收夹没有 Webhook，改名只影响显示，不涉及地址；建议用中文短名，且保持唯一。');
                return;
            }
            showHelp('任务名用于区分任务，也是 webhook 地址 /webhook/任务名 的一部分（Webhook 只对 115 网盘的接收夹开放）。建议用中文短名，且保持唯一。');
        }

        function syncMonitorNameHint() {
            // 任务名的示例文案跟着任务类型走：接收夹的「接收」和扫描任务的「自存影视」不是一回事，
            // 非 115 的接收夹又用不上 webhook，所以标签里那段 webhook 说明也要跟着摘掉。
            const input = document.getElementById('monitor_name');
            const labelText = document.getElementById('monitor-name-label-text');
            const isInbox = monitorFormTaskType() === 'inbox';
            const provider = isInbox
                ? (normalizeMountProviderInput(document.getElementById('monitor_inbox_provider')?.value || '') || '115')
                : '';
            if (input) {
                input.placeholder = isInbox
                    ? (provider === '115' ? '例如：接收' : `例如：${getProviderLabel(provider)}接收`)
                    : '例如：自存影视';
            }
            if (labelText) {
                labelText.textContent = isInbox && provider !== '115'
                    ? '任务名'
                    : '任务名 (用于 webhook 路径)';
            }
        }

        function inboxProvidersTaken() {
            // 每个网盘只能有一个接收夹：这里收集「已被别的接收夹占用」的网盘，用于禁选与提示。
            const taken = new Map();
            (monitorState.tasks || []).forEach((item) => {
                if (String(item?.task_type || 'scan') !== 'inbox') return;
                if (editingMonitorName && item.name === editingMonitorName) return;
                const key = normalizeMountProviderInput(item.provider || '115') || '115';
                if (!taken.has(key)) taken.set(key, String(item.name || '').trim());
            });
            return taken;
        }

        function renderMonitorInboxProviderHint() {
            const hint = document.getElementById('monitor-inbox-provider-hint');
            if (!hint) return;
            const taken = inboxProvidersTaken();
            const free = (window.providerMeta || [])
                .filter((p) => !!p?.supports_folder_browse)
                .map((p) => normalizeMountProviderInput(p.name || '') || String(p.name || ''))
                .filter((name) => name && !taken.has(name));
            if (!taken.size) {
                hint.textContent = '每个网盘只能有一个接收夹：内置的「接收」是 115 那份，其他网盘可以各加一个。';
                return;
            }
            const takenText = [...taken.entries()]
                .map(([key, name]) => `${getProviderLabel(key)}${name ? `（${name}）` : ''}`)
                .join('、');
            hint.textContent = free.length
                ? `每个网盘只能有一个接收夹：${takenText} 已经有了，请改选其它网盘；要调整已有那条，直接点它的编辑。`
                : `每个网盘只能有一个接收夹：${takenText} 都已经有了，不能再新增；要调整请直接编辑已有接收夹。`;
        }

        function populateMonitorInboxProviderSelect(task = {}) {
            const el = document.getElementById('monitor_inbox_provider');
            if (!el) return;
            const providers = (window.providerMeta || []).filter((p) => !!p?.supports_folder_browse);
            const usable = providers.length ? providers : [{ name: '115', label: '115' }];
            const taken = inboxProvidersTaken();
            el.innerHTML = usable.map((p) => {
                const name = String(p.name || '');
                const label = String(p.label || p.name || '');
                const takenBy = taken.get(normalizeMountProviderInput(name) || name);
                const text = takenBy ? `${label}（已有接收夹「${takenBy}」，每个网盘只能有一个）` : label;
                return `<option value="${escapeHtml(name)}"${takenBy ? ' disabled' : ''}>${escapeHtml(text)}</option>`;
            }).join('');
            const names = usable.map((p) => String(p.name || ''));
            let current = normalizeMountProviderInput(task?.provider || '') || '';
            if (!current || !names.includes(current) || taken.has(current)) {
                // 新增时优先落在还没被占用的网盘上，避免默认选中一个不能用的选项。
                current = names.find((name) => !taken.has(normalizeMountProviderInput(name) || name)) || current || '115';
            }
            if (!names.includes(current)) {
                el.insertAdjacentHTML('afterbegin', `<option value="${escapeHtml(current)}">${escapeHtml(getProviderLabel(current))}</option>`);
            }
            el.value = current;
            renderMonitorInboxProviderHint();
        }

        function populateMonitorInboxTargetFields(task = {}) {
            const targets = task && typeof task.distribute_targets === 'object' && task.distribute_targets
                ? task.distribute_targets
                : {};
            [['monitor_inbox_target_movie', 'movie'], ['monitor_inbox_target_tv', 'tv']].forEach(([elementId, key]) => {
                const el = document.getElementById(elementId);
                if (!el) return;
                el.value = String(targets[key] || '').trim();
            });
        }

        function syncMonitorInboxProviderUI() {
            if (monitorFormTaskType() !== 'inbox') return;
            const provider = normalizeMountProviderInput(document.getElementById('monitor_inbox_provider')?.value || '') || '115';
            const mountPrefix = getMonitorMountPrefix(provider);
            const pathInput = document.getElementById('monitor_scan_path');
            if (pathInput) {
                pathInput.placeholder = `${mountPrefix}/接收`;
                const currentPath = normalizeRemotePathInput(pathInput.value || '');
                if (currentPath && currentPath !== '/' && currentPath !== mountPrefix && !currentPath.startsWith(`${mountPrefix}/`)) {
                    pathInput.value = '';
                }
            }
            [['monitor_inbox_target_movie', 'movie'], ['monitor_inbox_target_tv', 'tv']].forEach(([elementId]) => {
                const el = document.getElementById(elementId);
                if (!el) return;
                const currentValue = normalizeRemotePathInput(String(el.value || '').trim());
                if (currentValue && currentValue !== '/' && currentValue !== mountPrefix && !currentValue.startsWith(`${mountPrefix}/`)) {
                    el.value = '';
                }
            });
            updateMonitorScanPathHint(pathInput?.value || '');
            syncMonitorNameHint();
            // 换网盘会决定这条任务能不能开 webhook，所以一起刷新开关状态。
            syncWebhookToggleState();
        }

        function openMonitorInboxTargetFolder(kind) {
            const key = String(kind || '').trim() === 'tv' ? 'tv' : 'movie';
            const targetInputId = key === 'tv' ? 'monitor_inbox_target_tv' : 'monitor_inbox_target_movie';
            const provider = normalizeMountProviderInput(document.getElementById('monitor_inbox_provider')?.value || '') || '115';
            void openMonitorFolderModal(targetInputId, provider);
        }

        function applyMonitorTaskTypeUI() {
            const isInbox = monitorFormTaskType() === 'inbox';
            document.getElementById('monitor-scan-fields')?.classList.toggle('hidden', isInbox);
            document.getElementById('monitor-inbox-fields')?.classList.toggle('hidden', !isInbox);
            document.getElementById('monitor-inbox-provider-row')?.classList.toggle('hidden', !isInbox);
            document.getElementById('monitor-scan-path-label')?.classList.toggle('hidden', isInbox);
            document.getElementById('monitor-inbox-path-label')?.classList.toggle('hidden', !isInbox);
            const pathInput = document.getElementById('monitor_scan_path');
            if (pathInput) {
                const inboxPrefix = getMonitorMountPrefix(
                    normalizeMountProviderInput(document.getElementById('monitor_inbox_provider')?.value || '') || '115'
                );
                pathInput.placeholder = isInbox ? `${inboxPrefix}/接收` : '/115/自存影视/115自存电视剧';
            }
            renderMonitorWebhookUrl();
            syncMonitorNameHint();
            syncWebhookToggleState();
            if (isInbox) {
                // 新建时表单里还没有任务名：只渲染占位说明，避免把已有接收夹的运行状态显示进来。
                if (editingMonitorName) void refreshInboxTaskStatus();
                else renderInboxTaskStatus({});
            }
        }

        function monitorWebhookProviderSupported() {
            // webhook 只支持 115：油猴脚本上报的保存路径按 115 根目录解析，别的网盘配了也落不到本盘。
            if (monitorFormTaskType() !== 'inbox') return true;
            const provider = normalizeMountProviderInput(document.getElementById('monitor_inbox_provider')?.value || '') || '115';
            return provider === '115';
        }

        function syncWebhookToggleState() {
            // webhook 只在设置了签名密钥后才能开启，避免全新安装就暴露一个免鉴权的写入口；
            // 另外只有 115 的接收夹能开（脚本里的保存路径按 115 根目录解析）。
            const checkbox = document.getElementById('monitor_webhook_enabled');
            const secretHint = document.getElementById('webhook-secret-hint');
            const providerHint = document.getElementById('webhook-provider-hint');
            const webhookBlock = document.getElementById('inbox-webhook-block');
            const providerOk = monitorWebhookProviderSupported();
            // 非 115 的接收夹不支持 webhook：开关禁用的同时，连「推送地址」整块（地址 + 复制 + 油猴脚本说明）一起收起。
            if (webhookBlock) webhookBlock.classList.toggle('hidden', !providerOk);
            if (!checkbox) return;
            const hasSecret = !!sensitiveConfigMeta.webhook_secret;
            checkbox.disabled = !hasSecret || !providerOk;
            if ((!hasSecret || !providerOk) && checkbox.checked) checkbox.checked = false;
            if (secretHint) secretHint.classList.toggle('hidden', hasSecret);
            if (providerHint) providerHint.classList.toggle('hidden', providerOk);
        }

        function resetMonitorForm() {
            editingMonitorName = null;
            monitorFormType = 'scan';
            document.getElementById('monitor-modal-title').innerText = '新增监控任务';
            document.getElementById('monitor_name').value = '';
            document.getElementById('monitor_enabled').checked = true;
            document.getElementById('monitor_webhook_enabled').checked = false;
            document.getElementById('monitor_scan_path').value = '';
            updateMonitorScanPathHint('');
            monitorFolderTrail = [{ id: '0', name: '根目录' }];
            monitorFolderEntries = [];
            monitorFolderSummary = { folder_count: 0, file_count: 0 };
            monitorFolderLoading = false;
            document.getElementById('monitor_target_path').value = '';
            document.getElementById('monitor_skip_by_dir_mtime').checked = false;
            document.getElementById('monitor_strm_write_mode').value = 'incremental';
            document.getElementById('monitor_sync_clean').checked = true;
            resetMonitorInboxOrganizeOptions();
            document.getElementById('monitor_retries').value = 3;
            document.getElementById('monitor_list_delay_ms').value = 250;
            document.getElementById('monitor_min_file_size_mb').value = 0;
            document.getElementById('monitor_delay_seconds').value = 0;
            document.getElementById('monitor_cron_minutes').value = 0;
            document.getElementById('monitor_inbox_idle_seconds').value = 120;
            document.getElementById('monitor_inbox_max_items_per_run').value = 100;
            document.getElementById('monitor_inbox_batch_pause_seconds').value = 5;
            populateMonitorInboxTargetFields({});
            populateMonitorInboxProviderSelect({});
            applyMonitorTaskTypeUI();
        }

        function openNewMonitorTask() {
            resetMonitorForm();
            showLockedModal('monitor-modal');
        }

        function openNewInboxTask() {
            // 接收夹按网盘各一个：从「接收夹整理」列表进来，弹窗直接就是接收夹类型，不用再选。
            resetMonitorForm();
            document.getElementById('monitor-modal-title').innerText = '新增接收夹任务';
            monitorFormType = 'inbox';
            applyMonitorTaskTypeUI();
            showLockedModal('monitor-modal');
        }

        function closeMonitorModal() {
            hideLockedModal('monitor-modal');
        }

        async function openMonitorManualRequired(taskName) {
            const modal = document.getElementById('monitor-manual-required-modal');
            const listEl = document.getElementById('monitor-manual-required-list');
            if (!modal || !listEl) return;
            modal.dataset.taskName = String(taskName || '').trim();
            listEl.innerHTML = '<div class="text-slate-500 text-sm">加载中...</div>';
            showLockedModal('monitor-manual-required-modal');
            try {
                const data = await window.MediaHubApi.getJson(`/monitor/manual-required?task_name=${encodeURIComponent(taskName || '')}`);
                const items = Array.isArray(data.items) ? data.items : [];
                if (!items.length) {
                    listEl.innerHTML = '<div class="text-slate-400 text-sm">当前没有等待系统补扫的目录（可能已被扫描清除）。</div>';
                } else {
                    const OPERATION_LABELS = { copy: '复制', move: '移动', rename: '重命名', delete: '删除', create: '新建' };
                    listEl.innerHTML = items.map((item, index) => {
                        const opLabel = OPERATION_LABELS[item.operation] || item.operation || '变更';
                        const oldPath = String(item.old_path || '').trim();
                        const newPath = String(item.remote_path || item.new_path || '').trim();
                        const retryBlocked = Boolean(item.retry_blocked);
                        const pathLine = oldPath && newPath && oldPath !== newPath
                            ? `${escapeHtml(oldPath)} → ${escapeHtml(newPath)}`
                            : escapeHtml(newPath || oldPath || '--');
                        const hint = retryBlocked
                            ? `自动补扫已失败一次，不再自动重试${item.failed_at ? `（${escapeHtml(String(item.failed_at))}）` : ''}：${escapeHtml(String(item.failed_summary || '目录读取失败'))}。请点下方「立即扫描该任务」重试，或先修复网盘目录。`
                            : '该目录的内容清单未确认；系统会自动按目录逐个排队补扫并补齐本地播放文件，无需手动操作。';
                        return `
                            <div class="py-2 px-1 border-b border-slate-800 last:border-0">
                                <div class="flex items-center gap-2 text-xs text-slate-400">
                                    <span class="rounded ${retryBlocked ? 'bg-red-500/15 text-red-300' : 'bg-amber-500/15 text-amber-300'} px-1.5 py-0.5 font-bold">#${escapeHtml(String(item.event_id || ''))}</span>
                                    <span>${escapeHtml(opLabel)}</span>
                                    ${item.created_at ? `<span>· ${escapeHtml(String(item.created_at))}</span>` : ''}
                                    ${retryBlocked ? '<span class="text-red-300 font-bold">补扫失败</span>' : ''}
                                </div>
                                <div class="font-semibold text-slate-200 mt-1 break-all">${index + 1}. ${pathLine}</div>
                                <div class="text-xs ${retryBlocked ? 'text-red-300' : 'text-slate-500'} mt-1">${hint}</div>
                            </div>
                        `;
                    }).join('');
                }
            } catch (error) {
                listEl.innerHTML = `<div class="text-red-400 text-sm">加载失败：${escapeHtml(error.message || '未知错误')}</div>`;
            }
        }

        function closeMonitorManualRequired() {
            hideLockedModal('monitor-manual-required-modal');
        }

        async function rescanMonitorManualRequired() {
            const taskName = String(document.getElementById('monitor-manual-required-modal')?.dataset.taskName || '').trim();
            closeMonitorManualRequired();
            if (taskName) await startMonitorTask(taskName);
        }

        window.openMonitorManualRequired = openMonitorManualRequired;
        window.closeMonitorManualRequired = closeMonitorManualRequired;
        window.rescanMonitorManualRequired = rescanMonitorManualRequired;

        async function persistMonitorTasks(tasks) {
            const data = await window.MediaHubApi.postJson('/monitor/save', { tasks });
            applyMonitorState({ ...monitorState, tasks: data.tasks || [] }, { forceRender: true });
        }

        async function saveMonitorTask() {
            const task = currentMonitorFormData();
            const isInbox = task.task_type === 'inbox';
            if (!task.name) return showToast('任务名不能为空', { tone: 'warn', duration: 2600, placement: 'top-center' });
            if (!task.scan_path) {
                return showToast(isInbox ? '接收夹路径不能为空' : '扫描路径不能为空', { tone: 'warn', duration: 2600, placement: 'top-center' });
            }
            if (!isInbox && !task.target_path) return showToast('目标路径不能为空', { tone: 'warn', duration: 2600, placement: 'top-center' });
            const mountPrefix = getMonitorMountPrefix(isInbox ? task.provider : '115');
            if (task.scan_path !== mountPrefix && !task.scan_path.startsWith(`${mountPrefix}/`)) {
                return showToast(`${isInbox ? '接收夹路径' : '扫描路径'}必须位于 ${mountPrefix} 下`, { tone: 'warn', duration: 3200, placement: 'top-center' });
            }
            if (isInbox) {
                if (!task.distribute_targets.movie && !task.distribute_targets.tv) {
                    return showToast('接收夹任务至少要指定一个电影 / 电视剧分发目标', { tone: 'warn', duration: 3200, placement: 'top-center' });
                }
                const offMount = ['movie', 'tv'].find((key) => {
                    const target = String(task.distribute_targets[key] || '').trim();
                    if (!target) return false;
                    return target !== mountPrefix && !target.startsWith(`${mountPrefix}/`);
                });
                if (offMount) {
                    return showToast(`分发目标必须和接收夹在同一个网盘（${mountPrefix} 下）`, { tone: 'warn', duration: 3400, placement: 'top-center' });
                }
                const providerKey = normalizeMountProviderInput(task.provider || '115') || '115';
                const otherInbox = (monitorState.tasks || []).find((item) => (
                    item.name !== editingMonitorName
                    && String(item.task_type || 'scan') === 'inbox'
                    && (normalizeMountProviderInput(item.provider || '115') || '115') === providerKey
                ));
                if (otherInbox) {
                    return showToast(`每个网盘只能有一个接收夹：「${getProviderLabel(providerKey)}」已经有接收夹「${otherInbox.name}」，请直接编辑它`, { tone: 'warn', duration: 3600, placement: 'top-center' });
                }
            }
            if (task.retries < 1 || task.retries > 5) return showToast('读取失败尝试次数只能在 1 到 5 之间', { tone: 'warn', duration: 2600, placement: 'top-center' });
            if (task.cron_minutes < 0) return showToast('定时执行分钟不能小于 0', { tone: 'warn', duration: 2600, placement: 'top-center' });

            const tasks = [...(monitorState.tasks || [])];
            const dup = tasks.find(item => item.name === task.name && item.name !== editingMonitorName);
            if (dup) return showToast('任务名重复，请修改后再保存', { tone: 'warn', duration: 2800, placement: 'top-center' });

            const idx = tasks.findIndex(item => item.name === editingMonitorName);
            if (idx >= 0) tasks[idx] = task;
            else tasks.push(task);

            try {
                await persistMonitorTasks(tasks);
                resetMonitorForm();
                closeMonitorModal();
                showToast('监控任务已保存', { tone: 'success', duration: 2400, placement: 'top-center' });
            } catch (e) {
                showToast(`保存失败：${e.message || '未知错误'}`, { tone: 'error', duration: 3200, placement: 'top-center' });
            }
        }

        function editMonitorTask(name) {
            const task = (monitorState.tasks || []).find(item => item.name === name);
            if (!task) return;
            editingMonitorName = task.name;
            // 已有任务的类型不可改：编辑时按任务原本的类型渲染弹窗。
            monitorFormType = String(task.task_type || 'scan') === 'inbox' ? 'inbox' : 'scan';
            document.getElementById('monitor-modal-title').innerText = `编辑监控任务：${task.name}`;
            document.getElementById('monitor_name').value = task.name || '';
            document.getElementById('monitor_enabled').checked = task.enabled !== false;
            document.getElementById('monitor_webhook_enabled').checked = !!task.webhook_enabled;
            document.getElementById('monitor_scan_path').value = task.scan_path || '';
            updateMonitorScanPathHint(task.scan_path || '');
            monitorFolderTrail = [{ id: '0', name: '根目录' }];
            monitorFolderEntries = [];
            monitorFolderSummary = { folder_count: 0, file_count: 0 };
            monitorFolderLoading = false;
            document.getElementById('monitor_target_path').value = task.target_path || '';
            document.getElementById('monitor_skip_by_dir_mtime').checked = !!task.skip_by_dir_mtime;
            document.getElementById('monitor_strm_write_mode').value = task.strm_write_mode === 'full' ? 'full' : 'incremental';
            document.getElementById('monitor_sync_clean').checked = Object.prototype.hasOwnProperty.call(task, 'sync_clean')
                ? !!task.sync_clean
                : !task.incremental;
            populateMonitorInboxTargetFields(task);
            populateMonitorInboxProviderSelect(task);
            applyMonitorInboxOrganizeOptions(task.auto_scrape_options);
            syncMonitorInboxProviderUI();
            document.getElementById('monitor_retries').value = task.retries ?? 3;
            document.getElementById('monitor_list_delay_ms').value = task.list_delay_ms ?? 250;
            document.getElementById('monitor_min_file_size_mb').value = task.min_file_size_mb ?? 0;
            document.getElementById('monitor_delay_seconds').value = task.delay_seconds ?? 0;
            document.getElementById('monitor_cron_minutes').value = task.cron_minutes ?? 0;
            document.getElementById('monitor_inbox_idle_seconds').value = task.inbox_idle_seconds ?? 120;
            document.getElementById('monitor_inbox_max_items_per_run').value = task.inbox_max_items_per_run ?? 100;
            document.getElementById('monitor_inbox_batch_pause_seconds').value = task.inbox_batch_pause_seconds ?? 5;
            applyMonitorTaskTypeUI();
            showLockedModal('monitor-modal');
            switchTab('monitor');
        }

        async function deleteMonitorTask(name) {
            if (!(await showAppConfirm(`确定删除监控任务“${name}”吗？`))) return;
            if (isMonitorActionLocked('delete', name)) return;
            setMonitorActionLock('delete', name, true);
            try {
                await window.MediaHubApi.postJson('/monitor/delete', { name });
                applyMonitorState({
                    ...monitorState,
                    tasks: (monitorState.tasks || []).filter(item => item.name !== name),
                    queued: (monitorState.queued || []).filter(item => item !== name),
                    next_runs: Object.fromEntries(Object.entries(monitorState.next_runs || {}).filter(([taskName]) => taskName !== name))
                }, { forceRender: true });
                if (editingMonitorName === name) resetMonitorForm();
            } catch (error) {
                showToast(`删除失败：${error?.message || '请稍后重试'}`, { tone: 'error', duration: 3200, placement: 'top-center' });
            } finally {
                setMonitorActionLock('delete', name, false);
            }
        }

        async function startMonitorTask(name) {
            if (isMonitorActionLocked('start', name)) return;
            setMonitorActionLock('start', name, true);
            try {
                const data = await window.MediaHubApi.postJson('/monitor/start', { name });
                const targetTask = (monitorState.tasks || []).find((item) => item.name === name);
                if (String(targetTask?.task_type || 'scan') === 'inbox') {
                    // 接收夹任务没有“运行中/中断”语义：跑一次就是把接收夹整理分发一次。
                    showToast(String((data && (data.result?.summary || data.status)) || '接收夹整理完成'), {
                        tone: 'success',
                        duration: 3200,
                        placement: 'top-center',
                    });
                    await refreshInboxTaskStatus();
                    return;
                }

                const queued = Array.isArray(monitorState.queued) ? [...monitorState.queued] : [];
                if (data.status === 'queued') {
                    if (!queued.includes(name)) queued.push(name);
                    applyMonitorState({ ...monitorState, queued }, { forceRender: true });
                } else {
                    applyMonitorState({
                        ...monitorState,
                        running: true,
                        current_task: name,
                        queued: queued.filter(item => item !== name),
                        summary: { step: '准备执行', detail: `${name} (manual)` }
                    }, { forceRender: true });
                }
                await refreshMonitorState();
            } catch (error) {
                showToast(`启动失败：${error?.message || '请稍后重试'}`, { tone: 'error', duration: 3200, placement: 'top-center' });
            } finally {
                setMonitorActionLock('start', name, false);
            }
        }

        async function stopMonitorTask(name) {
            if (isMonitorActionLocked('stop', name)) return;
            setMonitorActionLock('stop', name, true);
            try {
                const data = await window.MediaHubApi.postJson('/monitor/stop', { name }).catch(() => ({ ok: false }));
                if (!data.ok) {
                    showToast('当前没有这个任务在运行', { tone: 'warn', duration: 2600, placement: 'top-center' });
                    return;
                }
                const stopTargetTask = (monitorState.tasks || []).find((item) => item.name === name);
                if (String(stopTargetTask?.task_type || 'scan') === 'inbox') {
                    showToast('已请求中断接收夹整理：正在处理的条目结束后生效，已整理完的不会回滚', {
                        tone: 'warn',
                        duration: 3600,
                        placement: 'top-center',
                    });
                    await refreshInboxTaskStatus();
                    return;
                }
                const clearedCount = Math.max(0, Number(data.cleared || 0));
                let detailText = `${name} 已发送中断请求`;
                if (data.status === 'cleared') {
                    detailText = `${name} 未在运行，已清空排队 ${clearedCount} 项`;
                } else if (data.status === 'stopping_and_cleared' && clearedCount > 0) {
                    detailText = `${name} 已发送中断请求，并清空排队 ${clearedCount} 项`;
                }
                applyMonitorState({
                    ...monitorState,
                    summary: { step: '正在中断', detail: detailText }
                }, { forceRender: true });
                await refreshMonitorState();
            } finally {
                setMonitorActionLock('stop', name, false);
            }
        }

        function buildMonitorTaskIntro(task, { running = false, queued = false, nextRun = '' } = {}) {
            if (String(task?.task_type || 'scan') === 'inbox') {
                const enabled = task?.enabled !== false;
                const statusText = enabled ? (running ? '运行中' : '待命') : '未启用';
                const inboxPath = String(task?.scan_path || '').trim() || '--';
                const targets = task?.distribute_targets && typeof task.distribute_targets === 'object'
                    ? task.distribute_targets
                    : {};
                const movie = String(targets.movie || '').trim() || '未指定';
                const tv = String(targets.tv || '').trim() || '未指定';
                const inboxProvider = normalizeMountProviderInput(task?.provider || '') || '115';
                // 非 115 的接收夹没有 webhook（脚本上报的保存路径按 115 根目录解析），别只说“未启用”。
                const webhookText = inboxProvider !== '115'
                    ? '非 115 网盘不支持 Webhook'
                    : (task?.webhook_enabled ? '已启用 Webhook 触发' : '未启用 Webhook');
                const status = inboxStatusForTask(task?.name);
                const count24h = Math.max(0, Number(status.recent_job_count_24h || 0) || 0);
                const latest = status.latest && typeof status.latest === 'object' ? status.latest : {};
                const latestText = latest.id
                    ? `最近整理：${String(latest.summary || '--')}`
                    : '还没有整理记录';
                return `状态：${statusText}。接收夹路径 ${inboxPath}，识别后分发：电影 → ${movie}，电视剧 → ${tv}；${webhookText}；最近接收：24 小时 ${count24h} 个；${latestText}。`;
            }
            const statusText = running ? '运行中' : (queued ? '已排队' : '待命');
            const scanPath = String(task?.scan_path || '').trim() || '--';
            const targetPath = String(task?.target_path || '').trim() || '--';
            const writeModeText = task?.strm_write_mode === 'full' ? '全量重写 STRM' : '增量写入 STRM';
            const cleanupText = (Object.prototype.hasOwnProperty.call(task || {}, 'sync_clean') ? !!task.sync_clean : !task?.incremental)
                ? '生成并清理过期 STRM'
                : '仅生成/更新 STRM';
            const scheduleMinutes = Math.max(0, Number(task?.cron_minutes || 0) || 0);
            const scheduleText = scheduleMinutes > 0
                ? `每 ${scheduleMinutes} 分钟自动执行一次，下次定时 ${String(nextRun || '计算中')}`
                : '未开启定时，仅手动运行或通过 Webhook 触发';
            const webhookText = task?.webhook_enabled ? '已启用 Webhook 触发' : '未启用 Webhook';
            const enabledText = task?.enabled === false ? '本任务已停用，不会参与定时扫描；' : '';
            return `状态：${statusText}。${enabledText}该任务会扫描 ${scanPath}，输出到 /strm/${targetPath}，写入模式为 ${writeModeText}，清理策略为 ${cleanupText}；${scheduleText}；${webhookText}。`;
        }

        function toggleMonitorTaskIntro(taskName) {
            monitorTaskIntroExpanded = toggleTaskIntroExpanded(monitorTaskIntroExpanded, taskName);
            renderMonitorTasks();
        }

        function buildMonitorTaskActionIcon(icon) {
            const icons = {
                run: '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M8 5.75V18.25L17.5 12L8 5.75Z" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round"/></svg>',
                stop: '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M7.25 7.25H16.75V16.75H7.25V7.25Z" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round"/></svg>',
                queued: '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 19.25A7.25 7.25 0 1 0 12 4.75A7.25 7.25 0 0 0 12 19.25Z" stroke="currentColor" stroke-width="1.8"/><path d="M12 8.25V12.25L14.75 14.25" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
                edit: '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M5.25 18.75L9.1 17.9L18.45 8.55A2.05 2.05 0 0 0 15.55 5.65L6.2 15L5.25 18.75Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M14.35 6.85L17.15 9.65" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
                delete: '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M5 7.5H19" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><path d="M9.25 7.5V5.75H14.75V7.5" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M8 10V18.25H16V10" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M10.5 11.5V16.5M13.5 11.5V16.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>',
                collapse: '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M7 14L12 9L17 14" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>',
                expand: '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M7 10L12 15L17 10" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>',
            };
            return icons[icon] || icons.edit;
        }

        function buildMonitorTaskIconButton({
            action,
            taskName,
            label,
            icon,
            tone = 'neutral',
            disabled = false,
            extraAttrs = '',
        } = {}) {
            const normalizedAction = String(action || '').trim();
            const normalizedLabel = String(label || '').trim();
            if (!normalizedAction || !normalizedLabel) return '';
            const attrText = String(extraAttrs || '').trim();
            const disabledAttrs = disabled ? ' disabled aria-disabled="true"' : '';
            return `
                <button
                    type="button"
                    data-monitor-action="${escapeHtml(normalizedAction)}"
                    data-task-name="${encodeURIComponent(taskName)}"
                    class="monitor-task-icon-btn monitor-task-icon-btn-${escapeHtml(tone)} ${disabled ? 'btn-disabled' : ''}"
                    title="${escapeHtml(normalizedLabel)}"
                    aria-label="${escapeHtml(normalizedLabel)}"
                    ${attrText ? `${attrText} ` : ''}${disabledAttrs}
                >
                    ${buildMonitorTaskActionIcon(icon)}
                </button>
            `;
        }

        function renderMonitorTasks() {
            const container = document.getElementById('monitor-task-list');
            // 页面分区：上部只渲染接收夹（inbox），下部只渲染目录同步（scan）。
            const inboxContainer = document.getElementById('monitor-inbox-task-list');
            const tasks = monitorState.tasks || [];
            if (!tasks.length) {
                container.innerHTML = `<div class="rounded-2xl border border-dashed border-slate-700 p-8 text-center text-slate-400 text-sm">还没有文件夹监控任务，点击“新增任务”即可创建。</div>`;
                if (inboxContainer) inboxContainer.innerHTML = '';
                return;
            }

            const renderTaskCard = (task) => {
                const taskName = String(task?.name || '').trim();
                const taskKey = encodeURIComponent(taskName);
                const isInboxTask = String(task?.task_type || 'scan') === 'inbox';
                const changeCount = monitorState.change_counts?.[taskName] || {};
                const pendingChanges = Math.max(0, Number(changeCount.pending || 0) || 0);
                const failedChanges = Math.max(0, Number(changeCount.failed || 0) || 0);
                const manualRequiredChanges = Math.max(0, Number(changeCount.manual_required || 0) || 0);
                const manualRequiredFailed = Math.max(0, Number(changeCount.manual_required_failed || 0) || 0);
                const manualRequiredTaskArg = String(taskName || '').replace(/\\/g, '\\\\').replace(/'/g, "\\'");
                const manualRequiredLabel = manualRequiredChanges
                    ? `<button type="button" class="monitor-manual-required-link" onclick="openMonitorManualRequired('${escapeHtml(manualRequiredTaskArg)}')">待自动补扫 ${manualRequiredChanges}</button>`
                    : '';
                // 补扫只尝试一次：失败过的目录不会再自动重排，单独标红提示人工处理。
                const manualRequiredFailedLabel = manualRequiredFailed
                    ? `<button type="button" class="monitor-manual-required-link is-error" onclick="openMonitorManualRequired('${escapeHtml(manualRequiredTaskArg)}')" title="自动补扫失败过一次，需要人工处理：可点弹窗里的「立即扫描该任务」，或修复网盘目录后重试">补扫失败 ${manualRequiredFailed}</button>`
                    : '';
                const changeLabels = [
                    pendingChanges ? `待同步 ${pendingChanges}` : '',
                    manualRequiredLabel,
                    manualRequiredFailedLabel,
                    failedChanges ? `同步失败 ${failedChanges}` : '',
                ].filter(Boolean);
                const changeCountHtml = changeLabels.length
                    ? `<div class="mt-1 text-xs font-semibold ${failedChanges || manualRequiredFailed ? 'text-red-400' : 'text-amber-300'}">${changeLabels.join(' / ')}</div>`
                    : '';
                // 接收夹整理跑在工作线程里，运行状态来自 /scraper/quick-import/status，而不是监控扫描状态。
                const inboxStatus = isInboxTask ? inboxStatusForTask(taskName) : {};
                const running = isInboxTask
                    ? !!inboxStatus.running
                    : (monitorState.running && monitorState.current_task === taskName);
                const queued = (monitorState.queued || []).includes(taskName);
                const starting = isMonitorActionLocked('start', taskName);
                const stopping = isMonitorActionLocked('stop', taskName);
                const deleting = isMonitorActionLocked('delete', taskName);
                const otherTaskRunning = monitorState.running && !running;
                const toggleRunAction = running ? 'stop' : 'start';
                const toggleRunLabel = running
                    ? (stopping ? '中断中' : '中断')
                    : (queued ? '排队中' : (starting ? '启动中' : '运行'));
                const toggleRunDisabled = queued || otherTaskRunning || starting || stopping || deleting;
                const toggleRunTone = running ? 'stop' : (queued ? 'queued' : 'run');
                const toggleRunIcon = running ? 'stop' : (queued ? 'queued' : 'run');
                const deleteDisabled = running || starting || stopping || deleting;
                const nextRun = (monitorState.next_runs || {})[taskName];
                const introExpanded = isTaskIntroExpanded(monitorTaskIntroExpanded, taskName);
                const introText = buildMonitorTaskIntro(task, { running, queued, nextRun });
                const taskTypeBadge = isInboxTask
                    ? '<span class="quick-import-chip">接收夹</span>'
                    : '';
                const inboxActivityHtml = isInboxTask ? buildInboxActivityHtml(taskName) : '';
                const toggleRunButton = buildMonitorTaskIconButton({
                    action: 'toggle-run',
                    taskName,
                    label: isInboxTask
                        ? (
                            running
                                ? (stopping || inboxStatus.cancelling ? '中断中' : '中断')
                                : (starting ? '整理中' : '立即整理')
                        )
                        : toggleRunLabel,
                    icon: toggleRunIcon,
                    tone: toggleRunTone,
                    disabled: isInboxTask ? (starting || stopping || deleting) : toggleRunDisabled,
                    extraAttrs: `data-monitor-run-action="${escapeHtml(toggleRunAction)}"`,
                });
                const editButton = buildMonitorTaskIconButton({
                    action: 'edit',
                    taskName,
                    label: '编辑',
                    icon: 'edit',
                    tone: 'edit',
                });
                // 接收夹按网盘各一个：暂不给删除入口（不想用时把「启用本任务」关掉），服务端也会拒绝删除。
                const deleteButton = isInboxTask ? '' : buildMonitorTaskIconButton({
                    action: 'delete',
                    taskName,
                    label: deleting ? '删除中' : '删除',
                    icon: 'delete',
                    tone: 'delete',
                    disabled: deleteDisabled,
                });
                return `
                    <div class="rounded-2xl border border-slate-700 bg-slate-900/60 p-3 sm:p-4">
                        <div class="monitor-task-head-row flex flex-col lg:flex-row lg:justify-between gap-3">
                            <div class="min-w-0 flex-1 flex items-center justify-between gap-3">
                                <button
                                    type="button"
                                    data-monitor-toggle-intro="${taskKey}"
                                    aria-expanded="${introExpanded ? 'true' : 'false'}"
                                    class="min-w-0 flex-1 text-left rounded-lg border border-transparent hover:border-slate-700/75 focus:outline-none focus:ring-2 focus:ring-sky-500/45 px-1 py-0.5"
                                >
                                    <div class="flex flex-wrap items-center gap-2">
                                        <div class="text-lg font-black text-white break-all leading-tight">${escapeHtml(taskName)}</div>
                                        ${taskTypeBadge}
                                    </div>
                                    ${changeCountHtml}
                                    ${inboxActivityHtml}
                                </button>
                                <button
                                    type="button"
                                    data-monitor-toggle-intro="${taskKey}"
                                    aria-expanded="${introExpanded ? 'true' : 'false'}"
                                    class="monitor-intro-toggle-btn"
                                    title="${introExpanded ? '收起简介' : '展开简介'}"
                                    aria-label="${introExpanded ? '收起简介' : '展开简介'}"
                                >${buildMonitorTaskActionIcon(introExpanded ? 'collapse' : 'expand')}</button>
                            </div>
                            <div class="monitor-task-actions monitor-task-actionbar" aria-label="文件夹监控任务操作">
                                ${toggleRunButton}
                                ${editButton}
                                ${deleteButton}
                            </div>
                        </div>
                        ${introExpanded ? `<div class="mt-3 text-xs text-slate-300 leading-6 rounded-xl border border-slate-700/90 bg-slate-950/45 px-3 py-2">${escapeHtml(introText)}</div>` : ''}
                    </div>
                `;
            };
            const inboxTasks = tasks.filter((task) => String(task?.task_type || 'scan') === 'inbox');
            const scanTasks = tasks.filter((task) => String(task?.task_type || 'scan') !== 'inbox');
            const inboxHtml = inboxTasks.map(renderTaskCard).join('');
            const scanHtml = scanTasks.map(renderTaskCard).join('');
            container.innerHTML = scanHtml || `<div class="rounded-2xl border border-dashed border-slate-700 p-8 text-center text-slate-400 text-sm">还没有文件夹监控任务，点击“新增任务”即可创建。</div>`;
            if (inboxContainer) {
                inboxContainer.innerHTML = inboxHtml || `<div class="rounded-2xl border border-dashed border-slate-700 p-8 text-center text-slate-400 text-sm">还没有接收夹任务，点击“新增接收夹”即可给某个网盘加一个。</div>`;
            }
        }

        const monitorRunStatusLabels = window.MonitorRunView.statuses;
        function monitorRunTime(value) { return window.MonitorRunView.time(value); }
        function monitorRunSources(run) { return window.MonitorRunView.sourceText(run); }

        function renderMonitorRunFilters() {
            const select = document.getElementById('monitor-run-task-filter');
            if (!select) return;
            const previous = select.value;
            const taskLabels = new Map();
            (monitorState.tasks || []).forEach(task => {
                const name = String(task?.name || '').trim();
                if (!name) return;
                const typeLabel = String(task?.task_type || 'scan') === 'inbox' ? '接收夹整理' : '目录监控';
                taskLabels.set(name, `${name}（${typeLabel}）`);
            });
            if (previous && !taskLabels.has(previous)) taskLabels.set(previous, previous);
            select.innerHTML = `<option value="">全部配置任务</option>${[...taskLabels.entries()].map(([name, label]) => `<option value="${escapeHtml(name)}">${escapeHtml(label)}</option>`).join('')}`;
            select.value = previous;
        }

        function updateMonitorRunSummary() {
            const summary = document.getElementById('monitor-run-summary');
            const previous = document.getElementById('monitor-run-prev');
            const next = document.getElementById('monitor-run-next');
            const pageLabel = document.getElementById('monitor-run-page-label');
            const previousBottom = document.getElementById('monitor-run-prev-bottom');
            const nextBottom = document.getElementById('monitor-run-next-bottom');
            const pageLabelBottom = document.getElementById('monitor-run-page-label-bottom');
            const runs = Array.isArray(monitorState.runs) ? monitorState.runs : [];
            if (summary) summary.innerText = monitorRunLoadBusy ? '正在加载运行记录...' : `按开始时间排序 · 本页 ${runs.length} 条`;
            if (pageLabel) pageLabel.innerText = `第 ${monitorRunPage} 页`;
            if (previous) previous.disabled = monitorRunLoadBusy || monitorRunPage <= 1;
            if (next) next.disabled = monitorRunLoadBusy || !monitorRunPageHasMore;
            if (pageLabelBottom) pageLabelBottom.innerText = `第 ${monitorRunPage} 页`;
            if (previousBottom) previousBottom.disabled = monitorRunLoadBusy || monitorRunPage <= 1;
            if (nextBottom) nextBottom.disabled = monitorRunLoadBusy || !monitorRunPageHasMore;
        }

        function renderMonitorLogs() {
            const box = document.getElementById('monitor-run-list');
            if (!box) return;
            renderMonitorRunFilters();
            monitorRunPage = Number(monitorState.run_page || 1);
            monitorRunPageHasMore = !!monitorState.run_has_more;
            monitorRunPageCursors[monitorRunPage] = String(monitorState.run_next_cursor || '');
            const runs = Array.isArray(monitorState.runs) ? monitorState.runs : [];
            box.innerHTML = runs.length ? runs.map(window.MonitorRunView.listRow).join('')
                : `<div class="monitor-run-empty">${monitorState.run_filtered ? '没有符合筛选条件的记录，可调整筛选后查看。' : '暂无运行记录。扫描或接收夹整理开始后，将在这里显示过程和结果。'}</div>`;
            document.getElementById('monitor-run-pagination-bottom')?.classList.toggle('hidden', !runs.length);
            updateMonitorRunSummary();
            syncMonitorRunFilterReset();
            syncMonitorRunTaskClearButton();
            lastMonitorRunRenderKey = buildMonitorRunRenderKey(monitorState);
        }

        function monitorRunFilterQuery() {
            return {
                task_name: document.getElementById('monitor-run-task-filter')?.value || '',
                run_kind: document.getElementById('monitor-run-kind-filter')?.value || '',
                source_group: document.getElementById('monitor-run-source-filter')?.value || '',
                status_group: document.getElementById('monitor-run-status-filter')?.value || '',
            };
        }

        function syncMonitorRunFilterReset() {
            const button = document.getElementById('monitor-run-filter-reset');
            if (!button) return;
            button.classList.toggle('hidden', !Object.values(monitorRunFilterQuery()).some(Boolean));
        }

        // “清空”按当前所选任务生效：只有在任务筛选里选中了具体任务时才出现。
        function monitorRunSelectedTaskName() {
            return String(document.getElementById('monitor-run-task-filter')?.value || '').trim();
        }

        function syncMonitorRunTaskClearButton() {
            const button = document.getElementById('monitor-run-clear-task');
            if (!button) return;
            const taskName = monitorRunSelectedTaskName();
            button.classList.toggle('hidden', !taskName);
            button.setAttribute(
                'title',
                taskName ? `清空「${taskName}」的已结束运行记录` : '请先在上方选择一个监控任务',
            );
        }

        async function resetMonitorRunFilters() {
            ['monitor-run-task-filter', 'monitor-run-kind-filter', 'monitor-run-source-filter', 'monitor-run-status-filter']
                .forEach(id => {
                    const control = document.getElementById(id);
                    if (control) control.value = '';
                });
            // 立刻收起按钮并作废渲染键：即使随后的请求较慢或被状态推送打断，
            // 下一次渲染也会按“无筛选”重画，不会停留在旧筛选结果上。
            syncMonitorRunFilterReset();
            lastMonitorRunRenderKey = '';
            await refreshMonitorRuns();
        }

        async function fetchMonitorRunPage(page, cursor = '') {
            const revision = ++monitorRunRequestRevision;
            const filters = monitorRunFilterQuery();
            monitorRunLoadBusy = true;
            monitorState = { ...monitorState, run_filtered: Object.values(filters).some(Boolean), run_loading: true };
            updateMonitorRunSummary();
            try {
                // 与后端 build_monitor_status_payload 的 list_runs(limit=5) 保持一致，
                // 否则首屏会被状态推送重新填成 10 条。
                const query = new URLSearchParams({ limit: '5', cursor, ...filters });
                const data = await window.MediaHubApi.getJson(`/monitor/runs?${query.toString()}`);
                if (revision !== monitorRunRequestRevision) return;
                if (page === 1) monitorRunPageCursors = [''];
                monitorState = {
                    ...monitorState, runs: Array.isArray(data?.runs) ? data.runs : [], run_page: page,
                    run_has_more: !!data?.has_more, run_next_cursor: String(data?.next_cursor || ''),
                };
                renderMonitorLogs();
            } catch (e) {
                if (revision === monitorRunRequestRevision) {
                    document.getElementById('monitor-run-list').innerHTML = '<div class="monitor-run-empty" role="alert">运行记录加载失败，请点击刷新重试。</div>';
                    showToast('运行记录加载失败，请重试。', { tone: 'error' });
                }
            } finally {
                if (revision === monitorRunRequestRevision) {
                    monitorRunLoadBusy = false;
                    monitorState = { ...monitorState, run_loading: false };
                    updateMonitorRunSummary();
                }
            }
        }

        async function refreshMonitorRuns() { return fetchMonitorRunPage(1); }

        async function loadMonitorRunPage(direction) {
            const nextPage = monitorRunPage + (Number(direction) < 0 ? -1 : 1);
            if (monitorRunLoadBusy || nextPage < 1 || (Number(direction) > 0 && !monitorRunPageHasMore)) return;
            return fetchMonitorRunPage(nextPage, monitorRunPageCursors[nextPage - 1] || '');
        }

        function renderMonitorRunDetail(detail) {
            const run = detail?.run || {};
            const body = document.getElementById('monitor-run-modal-body');
            if (!body) return;
            document.getElementById('monitor-run-modal-eyebrow').innerText = monitorRunSources(run);
            document.getElementById('monitor-run-modal-title').innerText = `${run.task_name || '文件夹监控'} · ${run.subject || '全部目录'}`;
            document.getElementById('monitor-run-modal-meta').innerText = `${run.started_at ? '开始' : '入队'} ${monitorRunTime(run.started_at || run.queued_at)}${run.finished_at ? ` · 结束 ${monitorRunTime(run.finished_at)}` : ''}`;
            // 当前页签可能对这条运行不适用（例如切换运行后），统一回到概览。
            activeMonitorRunCategory = window.MonitorRunView.resolveTab(detail, activeMonitorRunCategory);
            const tabs = document.getElementById('monitor-run-tabs');
            if (tabs) tabs.innerHTML = window.MonitorRunView.tabsHtml(detail, activeMonitorRunCategory);
            body.innerHTML = window.MonitorRunView.detailHtml(detail, activeMonitorRunCategory);
        }

        // 四个页签互斥：切换只重渲染当前页签，不重新请求（事件快照一次取全）。
        function setMonitorRunTab(category) {
            activeMonitorRunCategory = String(category || '');
            if (!monitorRunDetailData) return;
            renderMonitorRunDetail(monitorRunDetailData);
        }

        window.setMonitorRunTab = setMonitorRunTab;

        async function openMonitorRun(runId) {
            const modal = document.getElementById('monitor-run-modal');
            if (!runId || !modal) return;
            if (!activeMonitorRunId) monitorRunReturnFocus = document.activeElement;
            activeMonitorRunId = String(runId);
            activeMonitorRunCategory = '';
            monitorRunDetailData = null;
            showLockedModal('monitor-run-modal');
            modal.querySelector('.monitor-run-close')?.focus();
            await loadMonitorRunDetail();
        }

        async function loadMonitorRunDetail({ append = false, quiet = false } = {}) {
            clearTimeout(monitorRunDetailTimer);
            const runId = activeMonitorRunId;
            if (!runId) return;
            const revision = ++monitorRunDetailRevision;
            const body = document.getElementById('monitor-run-modal-body');
            const scroll = body.scrollTop;
            if (!quiet && !append) {
                body.innerHTML = '<div class="monitor-run-empty" role="status">正在加载运行详情...</div>';
                body.scrollTop = 0;
            }
            body.setAttribute('aria-busy', 'true');
            try {
                const query = new URLSearchParams({
                    offset: String(append ? monitorRunDetailData?.next_offset || 0 : 0), limit: '50',
                });
                const data = await window.MediaHubApi.getJson(`/monitor/runs/${encodeURIComponent(runId)}?${query.toString()}`);
                if (revision !== monitorRunDetailRevision || runId !== activeMonitorRunId) return;
                const loadedMore = Number(monitorRunDetailData?.next_offset || 0) > 50;
                if (append && monitorRunDetailData) {
                    data.events = [...monitorRunDetailData.events, ...(data.events || [])];
                    monitorRunDetailData = data;
                } else if (quiet && loadedMore && monitorRunDetailData) {
                    // 静默刷新只更新摘要与第一页：保留已加载的分页，新增记录用提示告知。
                    const previousTotal = Number(monitorRunDetailData.total || 0);
                    monitorRunDetailData = {
                        ...monitorRunDetailData,
                        run: data.run,
                        counts: data.counts,
                        total: data.total,
                        stale: Number(data.total || 0) > previousTotal,
                    };
                } else {
                    monitorRunDetailData = data;
                }
                renderMonitorRunDetail(monitorRunDetailData);
                if (quiet || append) body.scrollTop = scroll;
                if (['queued', 'running', 'waiting'].includes(data.run?.status) && !data.has_more) {
                    // 静默刷新只更新概览数字与页签计数，不打断当前页签与已加载分页。
                    monitorRunDetailTimer = setTimeout(() => loadMonitorRunDetail({ quiet: true }), 5000);
                }
            } catch (e) {
                if (revision === monitorRunDetailRevision && runId === activeMonitorRunId) {
                    if (append || quiet) showToast('更新详情失败，可点击刷新重试。', { tone: 'error' });
                    else body.innerHTML = '<div class="monitor-run-empty" role="alert">无法加载运行详情。<button type="button" class="log-header-btn" onclick="refreshMonitorRunDetail()">重新加载</button></div>';
                }
            } finally {
                if (revision === monitorRunDetailRevision) body.setAttribute('aria-busy', 'false');
            }
        }

        async function loadMoreMonitorRunEvents() {
            if (!monitorRunDetailData?.has_more) return;
            await loadMonitorRunDetail({ append: true });
        }

        function refreshMonitorRunDetail() {
            if (!activeMonitorRunId) return;
            monitorRunDetailData = null;
            void loadMonitorRunDetail();
        }

        window.refreshMonitorRunDetail = refreshMonitorRunDetail;

        function reloadMonitorRunDetail() {
            if (!activeMonitorRunId) return;
            monitorRunDetailData = null;
            void loadMonitorRunDetail();
        }

        window.reloadMonitorRunDetail = reloadMonitorRunDetail;

        function closeMonitorRunModal() {
            ++monitorRunDetailRevision;
            clearTimeout(monitorRunDetailTimer);
            hideLockedModal('monitor-run-modal');
            activeMonitorRunId = '';
            monitorRunDetailData = null;
            monitorRunReturnFocus?.focus();
        }

        async function retryMonitorRun() {
            if (!activeMonitorRunId || monitorRunActionBusy) return;
            monitorRunActionBusy = true;
            try {
                const data = await window.MediaHubApi.postJson(`/monitor/runs/${encodeURIComponent(activeMonitorRunId)}/retry`, {});
                const previousRunId = activeMonitorRunId;
                showToast('已按原范围创建新的运行记录。', { tone: 'success', placement: 'top-center' });
                await refreshMonitorRuns();
                if (activeMonitorRunId === previousRunId) await openMonitorRun(data?.run_id || previousRunId);
            } catch (e) {
                showToast(`重试失败：${e?.message || '未知错误'}`, { tone: 'error', placement: 'top-center' });
            } finally { monitorRunActionBusy = false; }
        }

        async function cancelMonitorRun() {
            if (!activeMonitorRunId || monitorRunActionBusy) return;
            monitorRunActionBusy = true;
            try {
                await window.MediaHubApi.postJson(`/monitor/runs/${encodeURIComponent(activeMonitorRunId)}/cancel`, {});
                showToast('已取消尚未开始的运行。', { tone: 'success', placement: 'top-center' });
                await refreshMonitorRuns();
                refreshMonitorRunDetail();
            } catch (e) {
                showToast(`取消失败：${e?.message || '未知错误'}`, { tone: 'error', placement: 'top-center' });
            } finally { monitorRunActionBusy = false; }
        }
        const LEGACY_MONITOR_LOG_LIMIT = 10;
        let legacyMonitorLogClearBusy = false;
        let legacyMonitorLogOffset = 0;
        let legacyMonitorLogHasMore = false;
        let legacyMonitorLogLoading = false;

        function setLegacyMonitorLogStatus(message, tone = 'info') {
            const status = document.getElementById('monitor-legacy-log-status');
            if (!status) return;
            status.innerText = String(message || '');
            status.classList.toggle('is-error', String(tone) === 'error');
        }

        function updateLegacyMonitorLogMoreButton() {
            const wrap = document.getElementById('monitor-legacy-log-more');
            if (wrap) wrap.classList.toggle('hidden', !legacyMonitorLogHasMore);
        }

        async function loadLegacyMonitorLogs({ append = false } = {}) {
            const body = document.getElementById('monitor-legacy-log-body');
            if (!body || legacyMonitorLogLoading) return;
            legacyMonitorLogLoading = true;
            const offset = append ? legacyMonitorLogOffset : 0;
            if (!append) body.innerText = '正在加载...';
            else setLegacyMonitorLogStatus('正在加载更早的日志…');
            try {
                const data = await window.MediaHubApi.getJson(
                    `/monitor/logs/tasks?limit=${LEGACY_MONITOR_LOG_LIMIT}&offset=${offset}`,
                );
                const text = (data?.segments || [])
                    .flatMap(segment => segment?.entries || [])
                    .map(item => item?.text || '')
                    .join('\n');
                if (append) {
                    body.innerText = text ? `${text}\n${body.innerText}` : body.innerText;
                    setLegacyMonitorLogStatus(text ? '' : '没有更早的日志了。');
                } else {
                    body.innerText = text || '暂无历史文本日志';
                }
                legacyMonitorLogOffset = Number(data?.next_offset || 0) || 0;
                legacyMonitorLogHasMore = !!data?.has_more;
            } catch (e) {
                if (append) setLegacyMonitorLogStatus('加载更早的日志失败，请稍后重试。', 'error');
                else body.innerText = '无法加载历史文本日志。';
            } finally {
                legacyMonitorLogLoading = false;
                updateLegacyMonitorLogMoreButton();
            }
        }

        function loadMoreLegacyMonitorLogs() {
            if (legacyMonitorLogLoading || !legacyMonitorLogHasMore) return;
            void loadLegacyMonitorLogs({ append: true });
        }

        function openLegacyMonitorLogs() {
            const modal = document.getElementById('monitor-legacy-log-modal');
            if (!modal) return;
            setLegacyMonitorLogStatus('');
            legacyMonitorLogOffset = 0;
            legacyMonitorLogHasMore = false;
            updateLegacyMonitorLogMoreButton();
            modal.classList.remove('hidden');
            void loadLegacyMonitorLogs();
        }

        async function clearLegacyMonitorLogs() {
            if (legacyMonitorLogClearBusy) return;
            const confirmed = await showAppConfirm('将删除全部历史文本日志（含轮转备份）。运行记录不受影响，可在“记录管理”里单独清理。是否继续？', {
                title: '清空历史文本日志',
                confirmText: '清空日志',
                tone: 'warn',
            });
            if (!confirmed) return;
            const button = document.getElementById('monitor-legacy-log-clear');
            legacyMonitorLogClearBusy = true;
            if (button) button.disabled = true;
            setLegacyMonitorLogStatus('正在清空历史文本日志…');
            try {
                await clearMonitorLogs();
                await loadLegacyMonitorLogs();
                setLegacyMonitorLogStatus('已清空历史文本日志。运行记录未受影响。');
                showToast('已清空历史文本日志', { tone: 'success', placement: 'top-center' });
            } catch (error) {
                setLegacyMonitorLogStatus(`清空失败：${error?.message || '未知错误'}，请稍后重试。`, 'error');
            } finally {
                legacyMonitorLogClearBusy = false;
                if (button) button.disabled = false;
            }
        }
        function closeLegacyMonitorLogs() { document.getElementById('monitor-legacy-log-modal')?.classList.add('hidden'); }
        function openMonitorRunRetention() {
            const retention = monitorState.run_retention || { mode: 'longterm', days: 30 };
            document.getElementById(`monitor-run-retention-${retention.mode === 'days' ? 'days' : 'longterm'}`).checked = true;
            document.getElementById('monitor-run-retention-days-input').value = Number(retention.days || 30);
            setMonitorRunRetentionResult('');
            syncMonitorRunRetentionUI();
            document.getElementById('monitor-run-retention-modal')?.classList.remove('hidden');
        }
        function closeMonitorRunRetention() { document.getElementById('monitor-run-retention-modal')?.classList.add('hidden'); }
        function setMonitorRunRetentionResult(message, tone = 'info') { const result = document.getElementById('monitor-run-retention-result'); if (!result) return; result.innerText = message; result.classList.toggle('is-error', tone === 'error'); }
        function monitorRunRetentionSettings() {
            const mode = document.getElementById('monitor-run-retention-days')?.checked ? 'days' : 'longterm';
            const days = Math.max(1, Number(document.getElementById('monitor-run-retention-days-input')?.value || 30));
            return { mode, days };
        }
        function syncMonitorRunRetentionUI() {
            const { mode } = monitorRunRetentionSettings();
            const enabled = mode === 'days';
            document.getElementById('monitor-run-retention-days-wrap')?.classList.toggle('is-disabled', !enabled);
            document.getElementById('monitor-run-retention-days-input').disabled = !enabled;
            ['monitor-run-preview-expired', 'monitor-run-cleanup-expired'].forEach(id => {
                const button = document.getElementById(id);
                if (button) button.disabled = !enabled;
            });
        }
        async function saveMonitorRunRetention() {
            const { mode, days } = monitorRunRetentionSettings();
            try {
                const data = await window.MediaHubApi.postJson('/monitor/runs/retention', { mode, days });
                monitorState = { ...monitorState, run_retention: data.retention || { mode, days } };
                setMonitorRunRetentionResult(mode === 'days' ? `已保存：保留最近 ${days} 天的已结束记录。` : '已保存：长期保留，不自动按时间清理。');
            } catch (error) { setMonitorRunRetentionResult('保存保留策略失败，请稍后重试。', 'error'); }
        }
        async function requestMonitorRunCleanup(scope, { preview = false, taskName = '' } = {}) {
            const { mode, days } = monitorRunRetentionSettings();
            if (scope === 'expired' && mode !== 'days') {
                setMonitorRunRetentionResult('请先选择“保留最近 N 天”，再清理过期记录。', 'error');
                return null;
            }
            return window.MediaHubApi.postJson('/monitor/runs/cleanup', {
                scope,
                days: scope === 'expired' ? days : 0,
                preview,
                task_name: String(taskName || '').trim(),
            });
        }
        async function previewMonitorRunCleanup() {
            const { days } = monitorRunRetentionSettings();
            try {
                const data = await requestMonitorRunCleanup('expired', { preview: true });
                if (!data) return;
                const count = Number(data.count || 0);
                setMonitorRunRetentionResult(count ? `预计清理 ${count} 条早于 ${days} 天的已结束记录。` : `没有早于 ${days} 天的已结束记录，无需清理。`);
            } catch (error) { setMonitorRunRetentionResult('预览过期记录失败，请稍后重试。', 'error'); }
        }
        async function runMonitorRunCleanup() {
            const { days } = monitorRunRetentionSettings();
            try {
                const preview = await requestMonitorRunCleanup('expired', { preview: true });
                if (!preview) return;
                const count = Number(preview.count || 0);
                if (!count) { setMonitorRunRetentionResult(`没有早于 ${days} 天的已结束记录，无需清理。`); return; }
                if (!(await showAppConfirm(`将清理 ${count} 条早于 ${days} 天的已结束记录。运行中和等待后续同步的记录会保留。是否继续？`))) return;
                const data = await requestMonitorRunCleanup('expired');
                setMonitorRunRetentionResult(`已清理 ${Number(data.deleted || 0)} 条过期记录。`);
                await refreshMonitorRuns(true);
            } catch (error) { setMonitorRunRetentionResult('清理过期记录失败，请稍后重试。', 'error'); }
        }
        async function runMonitorRunCleanupAll() {
            try {
                const preview = await requestMonitorRunCleanup('all_finished', { preview: true });
                const count = Number(preview?.count || 0);
                if (!count) { setMonitorRunRetentionResult('没有可清除的已结束记录。'); return; }
                if (!(await showAppConfirm(`将清除 ${count} 条已结束记录。运行中、排队中、等待后续同步及其依赖记录会保留。是否继续？`))) return;
                const data = await requestMonitorRunCleanup('all_finished');
                setMonitorRunRetentionResult(`已清除 ${Number(data.deleted || 0)} 条已结束记录。`);
                await refreshMonitorRuns(true);
            } catch (error) { setMonitorRunRetentionResult('清除全部已结束记录失败，请稍后重试。', 'error'); }
        }

        async function clearMonitorRunTaskRecords() {
            const taskName = monitorRunSelectedTaskName();
            if (!taskName || monitorRunActionBusy) return;
            monitorRunActionBusy = true;
            const button = document.getElementById('monitor-run-clear-task');
            if (button) button.disabled = true;
            try {
                const preview = await requestMonitorRunCleanup('all_finished', { preview: true, taskName });
                const count = Number(preview?.count || 0);
                if (!count) {
                    showToast(`「${taskName}」没有可清除的已结束记录。`, { tone: 'info', placement: 'top-center' });
                    return;
                }
                const confirmed = await showAppConfirm(
                    `将清除「${taskName}」的 ${count} 条已结束运行记录。运行中、排队中、等待后续同步的记录会保留，网盘文件与本地播放文件不受影响。是否继续？`,
                    { title: '清空该任务记录', confirmText: '清空记录', tone: 'warn' },
                );
                if (!confirmed) return;
                const data = await requestMonitorRunCleanup('all_finished', { taskName });
                showToast(`已清除「${taskName}」的 ${Number(data?.deleted || 0)} 条运行记录。`, {
                    tone: 'success',
                    placement: 'top-center',
                });
                await refreshMonitorRuns();
            } catch (error) {
                showToast(`清空该任务记录失败：${error?.message || '未知错误'}`, { tone: 'error', placement: 'top-center' });
            } finally {
                monitorRunActionBusy = false;
                if (button) button.disabled = false;
            }
        }

        async function refreshMainLogs({ compact = false } = {}) {
            const taskModule = await loadTaskTabModule();
            if (taskModule?.refreshMainLogs) {
                await taskModule.refreshMainLogs({
                    applyMainState,
                    compact,
                });
                return;
            }
            try {
                const endpoint = compact ? '/logs?compact=1' : '/logs';
                applyMainState(await window.MediaHubApi.getJson(endpoint));
            } catch (e) {}
        }

        async function refreshMonitorState({ compact = false } = {}) {
            const monitorModule = await loadMonitorTabModule();
            if (monitorModule?.refreshMonitorState) {
                await monitorModule.refreshMonitorState({
                    applyMonitorState,
                    compact,
                });
                return;
            }
            try {
                const endpoint = compact ? '/monitor/status?compact=1' : '/monitor/status';
                applyMonitorState(await window.MediaHubApi.getJson(endpoint));
            } catch (e) {}
        }
