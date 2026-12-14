        async function triggerResourceJobRefresh(jobId) {
            await window.ResourceJobActions?.triggerRefresh({ refreshResourceState }, jobId);
        }

        async function triggerResourceJobCancel(jobId) {
            await window.ResourceJobActions?.triggerCancel({ refreshResourceState, showToast }, jobId);
        }

        async function triggerResourceJobRetry(jobId) {
            await window.ResourceJobActions?.triggerRetry({ refreshResourceState, showToast }, jobId);
        }

        async function triggerResourceJobDelete(jobId) {
            await window.ResourceJobActions?.triggerDelete({ refreshResourceState, showToast }, jobId);
        }

        async function showVersionBanner(latest) {
            const aboutModule = await loadAboutTabModule();
            if (!aboutModule?.showVersionBanner) return;
            aboutModule.showVersionBanner({
                versionInfo,
                latest,
                fallbackProjectUrl: VERSION_FALLBACK_PROJECT_URL,
                fallbackChangelogUrl: VERSION_FALLBACK_CHANGELOG_URL,
            });
        }

        function hideVersionBanner() {
            const aboutModule = tabRuntimeState.tabModuleCache.about;
            if (aboutModule?.hideVersionBanner) {
                aboutModule.hideVersionBanner();
                return;
            }
            document.getElementById('version-banner')?.classList.add('hidden');
        }

        function dismissVersionBanner() {
            const aboutModule = tabRuntimeState.tabModuleCache.about;
            if (aboutModule?.dismissVersionBanner) {
                aboutModule.dismissVersionBanner({
                    setDismissed: (value) => {
                        versionBannerDismissed = !!value;
                    },
                });
                return;
            }
            versionBannerDismissed = true;
            hideVersionBanner();
        }

        function formatFavoriteDirSettingsLines(items = []) {
            return (Array.isArray(items) ? items : [])
                .map((item) => {
                    const path = normalizeRelativePathInput(item?.path || item?.savepath || '');
                    if (!path) return '';
                    const name = String(item?.name || '').trim();
                    return name ? `${name}=${path}` : path;
                })
                .filter(Boolean)
                .join('\n');
        }

        function applyResourceFavoriteDirSettings(favoriteDirs = {}) {
            const dirs = favoriteDirs && typeof favoriteDirs === 'object' ? favoriteDirs : {};
            const input115 = document.getElementById('resource_favorite_dirs_115');
            const inputQuark = document.getElementById('resource_favorite_dirs_quark');
            if (input115) input115.value = formatFavoriteDirSettingsLines(dirs['115'] || []);
            if (inputQuark) inputQuark.value = formatFavoriteDirSettingsLines(dirs.quark || []);
        }

        async function refreshVersionInfo(force = false) {
            const aboutModule = await loadAboutTabModule();
            if (aboutModule?.refreshVersionInfo) {
                await aboutModule.refreshVersionInfo({
                    force,
                    getVersionInfo: () => versionInfo,
                    setVersionInfo: (nextVersionInfo) => {
                        versionInfo = nextVersionInfo || versionInfo;
                    },
                    isDismissed: () => versionBannerDismissed,
                    setDismissed: (value) => {
                        versionBannerDismissed = !!value;
                    },
                    renderPanel: renderVersionInfoPanel,
                    showBanner: ({ latest: nextLatest }) => showVersionBanner(nextLatest),
                    hideBanner: hideVersionBanner,
                    fallbackProjectUrl: VERSION_FALLBACK_PROJECT_URL,
                    fallbackChangelogUrl: VERSION_FALLBACK_CHANGELOG_URL,
                });
            }
        }

        async function manualVersionCheck() {
            const aboutModule = await loadAboutTabModule();
            if (aboutModule?.manualVersionCheck) {
                await aboutModule.manualVersionCheck({
                    refreshVersionInfo,
                    getVersionInfo: () => versionInfo,
                });
            }
        }

        async function init() {
            try {
                const cfg = await window.MediaHubApi.getJson('/get_settings');
                // Load provider capabilities for dynamic UI
                try {
                    const providerList = await window.MediaHubApi.getJson('/api/providers');
                    window.providerMeta = providerList || [];
                    if (typeof setProviderMeta === 'function') {
                        setProviderMeta(window.providerMeta);
                    }
                } catch (e) {
                    console.warn('Failed to load provider list, using defaults', e);
                    window.providerMeta = [];
                }
                if (typeof renderProviderFilterButtons === 'function') {
                    renderProviderFilterButtons();
                }
                if (typeof populateSubscriptionProviderSelect === 'function') {
                    populateSubscriptionProviderSelect();
                }
                // 复用带 asset_version 的 tab 模块加载器，避免浏览器命中旧 settings.js 缓存后覆盖新 UI。
                try {
                    const settingsMod = await loadSettingsTabModule();
                    await settingsMod?.loadAiMatchUsage?.();
                } catch (_) { /* settings module may load via other path */ }
                try {
                    await window.refreshInboxTaskStatus?.();
                } catch (_) { /* 接收夹任务状态读取失败不影响页面 */ }
                const sensitiveMeta = normalizeSensitiveConfigMeta(cfg.sensitive_configured || {});
                if (typeof renderProviderAuthBlocks === 'function') {
                    renderProviderAuthBlocks(cfg, sensitiveMeta);
                }
                if (typeof renderMagnetProviderSetting === 'function') {
                    renderMagnetProviderSetting(cfg);
                }
                if (typeof renderResourceFavoriteDirSettings === 'function') {
                    renderResourceFavoriteDirSettings(cfg.resource_favorite_dirs || {});
                }
                if (typeof renderCookieHealthBar === 'function') {
                    renderCookieHealthBar(cfg.cookie_health || {});
                }
                if (typeof setAppMountPoints === 'function') {
                    setAppMountPoints(cfg.mount_points || []);
                }

                Object.keys(cfg).forEach(k => {
                    const el = document.getElementById(k);
                    if (el && k !== 'trees' && k !== 'sensitive_configured') {
                        if (el.type === 'checkbox') el.checked = cfg[k];
                        else if (Array.isArray(cfg[k])) el.value = cfg[k].join('\n');
                        else el.value = cfg[k];
                    }
                });
                applyResourceFavoriteDirSettings(cfg.resource_favorite_dirs || {});
                if (typeof renderMediaLibraries === 'function') {
                    renderMediaLibraries(cfg.media_libraries || []);
                }
                applySensitiveConfigMeta(sensitiveMeta);
                if (typeof applySecretFieldDecorators === 'function') {
                    applySecretFieldDecorators();
                }
                const tgThreadsInput = document.getElementById('tg_channel_threads');
                if (tgThreadsInput) {
                    const rawTgThreads = parseInt(cfg.tg_channel_threads || '', 10);
                    tgThreadsInput.value = String(Math.min(20, Math.max(1, Number.isFinite(rawTgThreads) ? rawTgThreads : 6)));
                }
                const tgSyncLimitInput = document.getElementById('tg_channel_sync_limit');
                if (tgSyncLimitInput) {
                    const rawTgSyncLimit = parseInt(cfg.tg_channel_sync_limit || '', 10);
                    tgSyncLimitInput.value = String(Math.min(30, Math.max(1, Number.isFinite(rawTgSyncLimit) ? rawTgSyncLimit : 10)));
                }

                applyMonitorState({ ...monitorState, tasks: cfg.monitor_tasks || [] }, { forceRender: true });
                applySubscriptionState({ ...subscriptionState, tasks: cfg.subscription_tasks || [] }, { forceRender: true });
                const dynamicFavDirs = { '115': [], quark: [] };
                const dynamicCookieConfigured = {};
                const meta = window.providerMeta || [];
                meta.forEach(p => {
                    dynamicFavDirs[p.name] = [];
                    const configKeys = Array.isArray(p.config_keys) && p.config_keys.length ? p.config_keys : ['cookie_' + p.name];
                    const cookieKey = configKeys[0] || ('cookie_' + p.name);
                    if (p.auth_type === 'password') {
                        dynamicCookieConfigured['cookie_configured_' + p.name] = configKeys.every((key) => !!sensitiveMeta[key]);
                    } else if (p.auth_type === 'password_cookie') {
                        const usernameKey = configKeys[1] || '';
                        const passwordKey = configKeys[2] || '';
                        dynamicCookieConfigured['cookie_configured_' + p.name] = !!sensitiveMeta[cookieKey] || (!!sensitiveMeta[usernameKey] && !!sensitiveMeta[passwordKey]);
                    } else {
                        dynamicCookieConfigured['cookie_configured_' + p.name] = !!sensitiveMeta[cookieKey];
                    }
                });
                const resourceStateUpdates = {
                    ...resourceState,
                    sources: cfg.resource_sources || [],
                    quick_links: cfg.resource_quick_links || [],
                    favorite_dirs: cfg.resource_favorite_dirs || dynamicFavDirs,
                    monitor_tasks: cfg.monitor_tasks || [],
                    cookie_configured: !!sensitiveMeta.cookie_115,
                    quark_cookie_configured: !!sensitiveMeta.cookie_quark,
                    cookie_health: cfg.cookie_health && typeof cfg.cookie_health === 'object'
                        ? cfg.cookie_health
                        : (resourceState.cookie_health || null),
                    default_magnet_provider: cfg.default_magnet_provider || resourceState.default_magnet_provider || '115'
                };
                Object.assign(resourceStateUpdates, dynamicCookieConfigured);
                applyResourceState(resourceStateUpdates);
                applySign115State({
                    ...sign115State,
                    enabled: !!cfg.sign115_enabled,
                    cron_time: String(cfg.sign115_cron_time || '09:00')
                });
                syncNotifyChannelUI();
                renderTgProxyTestStatus();
                renderNotifyTestStatus();
                resetMonitorForm();
                resetSubscriptionForm();
                resetResourceSourceForm();
                syncResourceSourceSelect();
                renderMonitorWebhookUrl();
                void renderVersionInfoPanel();
                await refreshSign115Status(true);
            } catch (e) {}
        }

        document.getElementById('monitor_name')?.addEventListener('input', renderMonitorWebhookUrl);
        ['subscription_title'].forEach(id => {
            document.getElementById(id)?.addEventListener('keydown', async (e) => {
                if (e.key !== 'Enter' || e.isComposing) return;
                e.preventDefault();
                await saveSubscriptionTask();
            });
        });
        document.getElementById('subscription_tmdb_search_keyword')?.addEventListener('keydown', async (e) => {
            if (e.key !== 'Enter' || e.isComposing) return;
            e.preventDefault();
            await searchSubscriptionTmdbBinding();
        });
        document.getElementById('subscription_media_type')?.addEventListener('change', () => {
            syncSubscriptionTypeUI();
        });
        document.getElementById('subscription_season')?.addEventListener('change', () => {
            suggestSubscriptionTotalEpisodesFromTmdb({ force: true });
            renderSubscriptionTmdbBinding();
            renderSubscriptionSeasonOptions();
        });
        document.getElementById('subscription_anime_mode')?.addEventListener('change', () => {
            syncSubscriptionTypeUI({ forceSuggestTotal: true });
        });
        ['resource_source_name', 'resource_source_channel'].forEach(id => {
            document.getElementById(id)?.addEventListener('keydown', async (e) => {
                if (e.key !== 'Enter' || e.isComposing) return;
                e.preventDefault();
                await saveResourceSource();
            });
        });
        document.getElementById('resource-channel-manage-name')?.addEventListener('keydown', async (e) => {
            if (e.key !== 'Enter' || e.isComposing) return;
            e.preventDefault();
            await saveResourceChannelManage();
        });
        document.getElementById('resource_source_import_json')?.addEventListener('keydown', async (e) => {
            if (e.key !== 'Enter' || e.isComposing || (!e.metaKey && !e.ctrlKey)) return;
            e.preventDefault();
            await importResourceSources();
        });
        document.getElementById('resource-search-input')?.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') searchResources();
        });
        document.getElementById('resource-search-input')?.addEventListener('input', async (e) => {
            syncResourceSearchInputActions();
            if (String(e.target?.value || '').trim()) return;
            if (String(resourceState.search || '').trim()) {
                resetResourceSearchResults();
                await refreshResourceState({ keywordOverride: '' });
                return;
            }
            renderResourceBoard();
        });
        document.getElementById('resource-quick-link-strip')?.addEventListener('click', async (e) => {
            const btn = e.target.closest('[data-resource-quick-link-action]');
            if (!btn) return;
            const action = String(btn.dataset.resourceQuickLinkAction || '').trim();
            const linkId = String(btn.dataset.resourceQuickLinkId || '').trim();
            if (action === 'manage') {
                openResourceQuickLinkModal(false);
                return;
            }
            if (action === 'search' && linkId) {
                await useResourceQuickLinkForSearch(linkId, { closeModal: false });
                return;
            }
            if (action === 'open' && linkId) {
                openResourceQuickLinkExternal(linkId);
            }
        });
        document.getElementById('resource-quick-link-list')?.addEventListener('click', async (e) => {
            const btn = e.target.closest('[data-resource-quick-link-action]');
            if (!btn) return;
            const action = String(btn.dataset.resourceQuickLinkAction || '').trim();
            const linkId = String(btn.dataset.resourceQuickLinkId || '').trim();
            if (!action || !linkId) return;
            if (action === 'search') {
                await useResourceQuickLinkForSearch(linkId, { closeModal: true });
                return;
            }
            if (action === 'open') {
                openResourceQuickLinkExternal(linkId);
                return;
            }
            if (action === 'copy') {
                await copyResourceQuickLink(linkId);
                return;
            }
            if (action === 'edit') {
                editResourceQuickLink(linkId);
                return;
            }
            if (action === 'delete') {
                await deleteResourceQuickLink(linkId);
            }
        });
        ['resource-quick-link-name', 'resource-quick-link-url'].forEach(id => {
            document.getElementById(id)?.addEventListener('keydown', async (e) => {
                if (e.key !== 'Enter' || e.isComposing) return;
                e.preventDefault();
                await saveResourceQuickLink();
            });
        });
        document.getElementById('resource-job-modal-toggle')?.addEventListener('click', () => {
            toggleResourceJobModal();
        });
        document.getElementById('resource-source-list')?.addEventListener('click', async (e) => {
            const btn = e.target.closest('[data-resource-source-action]');
            if (!btn) return;
            const action = btn.dataset.resourceSourceAction || '';
            const index = parseInt(btn.dataset.resourceSourceIndex || '-1', 10);
            if (index < 0) return;
            if (action === 'move-up') void moveResourceSource(index, -1);
            if (action === 'move-down') void moveResourceSource(index, 1);
            if (action === 'edit') editResourceSource(index);
            if (action === 'delete') void deleteResourceSource(index);
        });
        document.getElementById('resource-source-list')?.addEventListener('change', async (e) => {
            const toggle = e.target.closest('[data-resource-source-toggle]');
            if (!toggle) return;
            const index = parseInt(toggle.dataset.resourceSourceIndex || '-1', 10);
            if (index < 0) return;
            void toggleResourceSourceEnabled(index, !!toggle.checked).then(ok => {
                if (!ok) toggle.checked = !toggle.checked;
            });
        });
        document.getElementById('resource-source-manager-list')?.addEventListener('change', async (e) => {
            const select = e.target.closest('[data-resource-source-usage-select]');
            if (!select) return;
            const index = parseInt(select.dataset.sourceIndex || '-1', 10);
            if (index < 0) return;
            const previousUsage = normalizeResourceSourceUsage((resourceState.sources || [])[index] || {});
            const ok = await setResourceSourceUsage(index, select.value || 'sync_search');
            if (!ok) select.value = previousUsage;
        });
        document.getElementById('resource-source-manager-type-filters')?.addEventListener('click', (e) => {
            const btn = e.target.closest('[data-resource-source-manager-filter="type"]');
            if (!btn) return;
            const nextFilter = normalizeResourceSourceFilterValue(btn.dataset.filterValue || 'all');
            if (resourceSourceFilter === nextFilter) return;
            resourceSourceFilter = nextFilter;
            renderResourceSourceManagerModal();
        });
        document.getElementById('resource-source-manager-status-filters')?.addEventListener('click', (e) => {
            const btn = e.target.closest('[data-resource-source-manager-filter="status"]');
            if (!btn) return;
            const nextFilter = normalizeResourceSourceFilterValue(btn.dataset.filterValue || 'all');
            if (resourceSourceEnabledFilter === nextFilter) return;
            resourceSourceEnabledFilter = nextFilter;
            renderResourceSourceManagerModal();
        });
        document.getElementById('resource-source-manager-activity-filters')?.addEventListener('click', (e) => {
            const btn = e.target.closest('[data-resource-source-manager-filter="activity"]');
            if (!btn) return;
            const nextFilter = normalizeResourceSourceFilterValue(btn.dataset.filterValue || 'all');
            if (resourceSourceActivityFilter === nextFilter) return;
            resourceSourceActivityFilter = nextFilter;
            renderResourceSourceManagerModal();
        });
        document.getElementById('resource-source-manager-search')?.addEventListener('input', (e) => {
            resourceSourceKeyword = String(e.target?.value || '');
            renderResourceSourceManagerModal();
        });
        document.getElementById('resource-source-manager-sort')?.addEventListener('change', (e) => {
            resourceSourceSortMode = String(e.target?.value || 'manual') || 'manual';
            renderResourceSourceManagerModal();
        });
        document.getElementById('resource-source-manager-list')?.addEventListener('change', (e) => {
            const checkbox = e.target.closest('[data-resource-source-bulk-toggle]');
            if (!checkbox) return;
            setResourceSourceBulkSelected(checkbox.dataset.resourceSourceBulkToggle || '', !!checkbox.checked);
            renderResourceSourceManagerModal();
        });
        document.getElementById('resource-source-manager-list')?.addEventListener('click', async (e) => {
            const btn = e.target.closest('[data-resource-source-manager-action]');
            if (!btn) return;
            const action = String(btn.dataset.resourceSourceManagerAction || '').trim();
            const index = parseInt(btn.dataset.sourceIndex || '-1', 10);
            if (index < 0) return;
            if (action === 'sort-up') {
                moveResourceSourceSortDraftIndex(index, -1);
                return;
            }
            if (action === 'sort-down') {
                moveResourceSourceSortDraftIndex(index, 1);
                return;
            }
            if (action === 'edit') {
                closeResourceSourceManagerModal();
                openResourceSourceModal(index);
                return;
            }
            if (action === 'move-up') {
                void moveResourceSource(index, -1);
                return;
            }
            if (action === 'move-down') {
                void moveResourceSource(index, 1);
                return;
            }
            if (action === 'delete') {
                const source = (resourceState.sources || [])[index];
                const name = source?.name || getResourceSourceChannelId(source) || '该频道';
                const ok = await showAppConfirm(`将删除“${name}”，此操作不可恢复，确定继续吗？`);
                if (!ok) return;
                void deleteResourceSource(index, { confirm: false }).then(deleted => {
                    if (deleted) showToast(`已删除频道：${name}`, { tone: 'success', duration: 2400, placement: 'top-center' });
                });
            }
        });
        document.getElementById('resource-source-manager-list')?.addEventListener('pointerdown', (e) => {
            const handle = e.target.closest('[data-resource-source-sort-handle]');
            if (!handle || !resourceSourceSortSessionActive) return;
            const row = handle.closest('[data-resource-source-sort-index]');
            const sourceIndex = parseInt(row?.dataset.resourceSourceSortIndex || '-1', 10);
            if (sourceIndex < 0) return;
            e.preventDefault();
            beginResourceSourceSortPointerDrag(sourceIndex, e.pointerId ?? null, e.clientX, e.clientY);
            try {
                handle.setPointerCapture?.(e.pointerId);
            } catch (err) {}
        });
        window.addEventListener('pointermove', (e) => {
            if (!resourceSourceSortPointerActive) return;
            if (resourceSourceSortPointerId !== null && e.pointerId !== resourceSourceSortPointerId) return;
            e.preventDefault();
            updateResourceSourceSortPointerDrag(e.clientX, e.clientY);
        }, { passive: false });
        window.addEventListener('pointerup', (e) => {
            if (!resourceSourceSortPointerActive) return;
            if (resourceSourceSortPointerId !== null && e.pointerId !== resourceSourceSortPointerId) return;
            e.preventDefault();
            endResourceSourceSortPointerDrag();
        }, { passive: false });
        window.addEventListener('pointercancel', (e) => {
            if (!resourceSourceSortPointerActive) return;
            if (resourceSourceSortPointerId !== null && e.pointerId !== resourceSourceSortPointerId) return;
            endResourceSourceSortPointerDrag();
        });
        window.addEventListener('resize', () => {
            if (resourceSourceManagerOpen) renderResourceSourceManagerModal();
        });
        document.getElementById('resource-onboarding-steps')?.addEventListener('click', (e) => {
            const btn = e.target.closest('[data-onboarding-tab]');
            if (!btn) return;
            const tab = String(btn.dataset.onboardingTab || '').trim();
            if (!tab) return;
            switchTab(tab);
        });

        document.getElementById('resource-board')?.addEventListener('click', async (e) => {
            const manageBtn = e.target.closest('[data-resource-section-manage]');
            if (manageBtn) {
                openResourceChannelManageModal(manageBtn.dataset.resourceSectionManage || '');
                return;
            }
            const toggleBtn = e.target.closest('[data-resource-section-toggle]');
            if (toggleBtn) {
                toggleResourceSection(toggleBtn.dataset.resourceSectionToggle || '');
                return;
            }
            const loadMoreBtn = e.target.closest('[data-resource-load-more]');
            if (loadMoreBtn) {
                await loadMoreResourceChannelItems(loadMoreBtn.dataset.resourceLoadMore || '', String(resourceState.search || '').trim());
                return;
            }
            const btn = e.target.closest('[data-resource-action]');
            if (!btn) return;
            const action = btn.dataset.resourceAction || '';
            const resourceId = parseInt(btn.dataset.resourceId || '0', 10);
            if (!resourceId) return;
            if (action === 'preview') openResourceDetailModal(resourceId);
            if (action === 'import') openResourceImportModal(resourceId);
            if (action === 'copy') await copyResourceRecord(resourceId);
            if (action === 'subscribe') openSubscriptionFromResource(resourceId);
        });
        document.getElementById('resource-job-list')?.addEventListener('click', async (e) => {
            const scraperBtn = e.target.closest('[data-scraper-job-action]');
            if (scraperBtn) {
                const action = scraperBtn.dataset.scraperJobAction || '';
                if (action === 'page-prev' || action === 'page-next' || action === 'page-number') {
                    const pagination = scraperJobState?.pagination || {};
                    const currentPage = Number(pagination.page || 1) || 1;
                    const targetPage = action === 'page-number'
                        ? Number(scraperBtn.dataset.scraperJobPage || currentPage)
                        : currentPage + (action === 'page-next' ? 1 : -1);
                    await fetchScraperJobsState({ page: targetPage });
                    return;
                }
                const jobId = parseInt(scraperBtn.dataset.scraperJobId || '0', 10);
                if (!jobId) return;
                if (action === 'toggle') toggleScraperJobExpanded(jobId);
                if (action === 'rollback') await rollbackScraperJobFromTaskCenter(jobId);
                return;
            }
            const btn = e.target.closest('[data-resource-job-action]');
            if (!btn) return;
            const action = btn.dataset.resourceJobAction || '';
            if (action === 'page-prev' || action === 'page-next' || action === 'page-number') {
                const pagination = resourceState?.job_pagination || {};
                const currentPage = Number(pagination.page || 1) || 1;
                const targetPage = action === 'page-number'
                    ? Number(btn.dataset.resourceJobPage || currentPage)
                    : currentPage + (action === 'page-next' ? 1 : -1);
                await loadResourceJobsPage(targetPage);
                return;
            }
            if (action === 'retry-load') {
                await fetchResourceJobsPage({ status: resourceJobFilter, page: resourceState?.job_pagination?.page || 1 });
                return;
            }
            const jobId = parseInt(btn.dataset.resourceJobId || '0', 10);
            if (!jobId) return;
            if (action === 'refresh') await triggerResourceJobRefresh(jobId);
            if (action === 'cancel') await triggerResourceJobCancel(jobId);
            if (action === 'retry') await triggerResourceJobRetry(jobId);
            if (action === 'delete') await triggerResourceJobDelete(jobId);
        });
        document.getElementById('resource-job-type-tabs')?.addEventListener('click', (e) => {
            const btn = e.target.closest('[data-task-center-tab]');
            if (!btn) return;
            const rawTab = String(btn.dataset.taskCenterTab || 'resource').trim();
            const nextTab = ['scraper', 'cross_copy'].includes(rawTab) ? rawTab : 'resource';
            if (taskCenterTab === nextTab) return;
            taskCenterTab = nextTab;
            closeResourceJobClearMenu();
            if (taskCenterTab === 'cross_copy') {
                void window.fetchCrossCopyJobs?.({});
            } else if (taskCenterTab === 'scraper') {
                void fetchScraperJobsState();
            } else {
                void fetchResourceJobsPage({ status: resourceJobFilter, reset: true });
            }
            renderResourceJobs();
            syncResourceJobModalTrigger();
        });
        document.getElementById('resource-job-filter-tabs')?.addEventListener('click', (e) => {
            const btn = e.target.closest('[data-resource-job-filter]');
            if (!btn) return;
            const nextFilter = String(btn.dataset.resourceJobFilter || 'all').trim() || 'all';
            if (taskCenterTab === 'cross_copy') {
                window.setCrossCopyFilter?.(nextFilter);
                return;
            }
            if (taskCenterTab === 'scraper') {
                const normalized = normalizeScraperJobFilter(nextFilter);
                if (scraperJobFilter === normalized) return;
                scraperJobFilter = normalized;
                void fetchScraperJobsState({ page: 1 });
                return;
            }
            const pageFilter = String(resourceState?.job_pagination?.status || 'all').trim() || 'all';
            if (resourceJobFilter === nextFilter && pageFilter === nextFilter) return;
            resourceJobFilter = nextFilter;
            void fetchResourceJobsPage({ status: nextFilter, reset: true });
        });
        document.getElementById('subscription-task-list')?.addEventListener('click', async (e) => {
            const introBtn = e.target.closest('[data-subscription-toggle-intro]');
            if (introBtn) {
                const name = decodeURIComponent(introBtn.dataset.subscriptionToggleIntro || '');
                if (!name) return;
                toggleSubscriptionTaskIntro(name);
                return;
            }
            const btn = e.target.closest('[data-subscription-action]');
            if (!btn) return;
            const action = btn.dataset.subscriptionAction || '';
            const name = decodeURIComponent(btn.dataset.taskName || '');
            if (!name) return;
            if (action === 'toggle-run') {
                if (btn.dataset.subscriptionRunAction === 'stop') await stopSubscriptionTask(name);
                else await startSubscriptionTask(name);
                return;
            }
            if (action === 'search') {
                await quickSearchSubscriptionTask(name);
                return;
            }
            if (action === 'scan-link') {
                await startSubscriptionTaskWithLink(name);
                return;
            }
            if (action === 'edit') editSubscriptionTask(name);
            if (action === 'delete') await deleteSubscriptionTask(name);
            if (action === 'rebuild') await rebuildSubscriptionTask(name);
            if (action === 'episodes') await openSubscriptionEpisodeModal(name);
        });
        document.getElementById('subscription-log-box')?.addEventListener('scroll', () => {
            if (typeof handleSubscriptionLogScroll === 'function') handleSubscriptionLogScroll();
        });
        const handleMonitorTaskListClick = async (e) => {
            const introBtn = e.target.closest('[data-monitor-toggle-intro]');
            if (introBtn) {
                const name = decodeURIComponent(introBtn.dataset.monitorToggleIntro || '');
                if (!name) return;
                toggleMonitorTaskIntro(name);
                return;
            }
            const btn = e.target.closest('[data-monitor-action]');
            if (!btn) return;
            const action = btn.dataset.monitorAction || '';
            const name = decodeURIComponent(btn.dataset.taskName || '');
            if (!name) return;
            if (action === 'toggle-run') {
                if (btn.dataset.monitorRunAction === 'stop') await stopMonitorTask(name);
                else await startMonitorTask(name);
                return;
            }
            if (action === 'start') await startMonitorTask(name);
            if (action === 'stop') await stopMonitorTask(name);
            if (action === 'edit') editMonitorTask(name);
            if (action === 'delete') await deleteMonitorTask(name);
        };
        // 接收夹卡片渲染在独立容器里（页面上半区），点击委托要两个列表都挂上，
        // 否则接收夹卡片的「编辑 / 立即整理 / 展开」会点不动。
        document.getElementById('monitor-task-list')?.addEventListener('click', handleMonitorTaskListClick);
        document.getElementById('monitor-inbox-task-list')?.addEventListener('click', handleMonitorTaskListClick);
        document.getElementById('monitor-modal')?.addEventListener('click', (e) => {
            if (e.target.id === 'monitor-modal') closeMonitorModal();
        });
        document.getElementById('monitor-run-modal')?.addEventListener('click', (e) => {
            if (e.target.id === 'monitor-run-modal') closeMonitorRunModal();
        });
        for (const id of ['monitor-run-list', 'monitor-run-modal-body']) {
            document.getElementById(id)?.addEventListener('click', (event) => {
                const row = event.target.closest('[data-run-id]');
                if (row) openMonitorRun(row.dataset.runId);
            });
        }
        document.getElementById('monitor-run-modal')?.addEventListener('keydown', (event) => {
            if (event.key !== 'Tab') return;
            const focusable = [...event.currentTarget.querySelectorAll('button:not([disabled]), [tabindex="0"], summary')]
                .filter(element => element.getClientRects().length && element.tabIndex >= 0);
            const first = focusable[0], last = focusable[focusable.length - 1];
            if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
            else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
        });
        document.getElementById('monitor-run-retention-modal')?.addEventListener('click', (e) => {
            if (e.target.id === 'monitor-run-retention-modal') closeMonitorRunRetention();
        });
        document.getElementById('monitor-legacy-log-modal')?.addEventListener('click', (e) => {
            if (e.target.id === 'monitor-legacy-log-modal') closeLegacyMonitorLogs();
        });
        document.getElementById('subscription-modal')?.addEventListener('click', (e) => {
            if (e.target.id === 'subscription-modal') closeSubscriptionModal();
        });
        document.getElementById('subscription-tmdb-modal')?.addEventListener('click', (e) => {
            if (e.target.id === 'subscription-tmdb-modal') closeSubscriptionTmdbSearchModal();
        });
        document.getElementById('subscription-episode-modal')?.addEventListener('click', (e) => {
            if (e.target.id === 'subscription-episode-modal') closeSubscriptionEpisodeModal();
        });
        document.getElementById('subscription-folder-modal')?.addEventListener('click', (e) => {
            if (e.target.id === 'subscription-folder-modal') closeSubscriptionFolderModal();
        });
        document.getElementById('subscription-share-folder-modal')?.addEventListener('click', (e) => {
            if (e.target.id === 'subscription-share-folder-modal') closeSubscriptionShareFolderModal();
        });
        document.getElementById('help-modal')?.addEventListener('click', (e) => {
            if (e.target.id === 'help-modal') closeHelpModal();
        });
        document.getElementById('resource-source-modal')?.addEventListener('click', (e) => {
            if (e.target.id === 'resource-source-modal') closeResourceSourceModal();
        });
        document.getElementById('resource-channel-manage-modal')?.addEventListener('click', (e) => {
            if (e.target.id === 'resource-channel-manage-modal') closeResourceChannelManageModal();
        });
        document.getElementById('resource-channel-manage-name')?.addEventListener('input', () => {
            if (resourceChannelManageModalOpen) resourceChannelManageDirty = true;
        });
        document.getElementById('resource-channel-manage-usage')?.addEventListener('change', () => {
            if (resourceChannelManageModalOpen) resourceChannelManageDirty = true;
        });
        document.getElementById('resource-source-import-modal')?.addEventListener('click', (e) => {
            if (e.target.id === 'resource-source-import-modal') closeResourceSourceImportModal();
        });
        document.getElementById('resource-source-manager-modal')?.addEventListener('click', (e) => {
            const panelBtn = e.target.closest('[data-resource-source-manager-panel]');
            if (panelBtn) {
                setResourceSourceManagerMobilePanel(panelBtn.dataset.resourceSourceManagerPanel || 'list');
                renderResourceSourceManagerModal();
                return;
            }
            if (e.target.id === 'resource-source-manager-modal') closeResourceSourceManagerModal();
        });
        document.getElementById('resource-import-modal')?.addEventListener('click', (e) => {
            if (e.target.id === 'resource-import-modal') closeResourceJobModal();
        });
        document.getElementById('strm-cleanup-modal')?.addEventListener('click', (e) => {
            if (e.target.id === 'strm-cleanup-modal') closeStrmCleanupTool();
        });
        document.getElementById('monitor-folder-modal')?.addEventListener('click', (e) => {
            if (e.target.id === 'monitor-folder-modal') closeMonitorFolderModal();
        });
        document.getElementById('resource-folder-modal')?.addEventListener('click', (e) => {
            if (e.target.id === 'resource-folder-modal') closeResourceFolderModal();
        });
        document.getElementById('resource-quick-link-modal')?.addEventListener('click', (e) => {
            if (e.target.id === 'resource-quick-link-modal') closeResourceQuickLinkModal();
        });
        document.getElementById('resource-folder-create-name')?.addEventListener('keydown', (e) => {
            if (e.key !== 'Enter') return;
            e.preventDefault();
            createResourceFolderInCurrent();
        });
        document.getElementById('monitor-folder-create-name')?.addEventListener('keydown', (e) => {
            if (e.key !== 'Enter') return;
            e.preventDefault();
            createMonitorFolderInCurrent();
        });
        document.getElementById('resource-favorite-dir-list')?.addEventListener('click', async (e) => {
            const btn = e.target.closest('[data-resource-favorite-dir-index]');
            if (!btn) return;
            await selectResourceFavoriteDir(btn.dataset.resourceFavoriteDirIndex || '0');
        });
        document.getElementById('subscription-folder-create-name')?.addEventListener('keydown', (e) => {
            if (e.key !== 'Enter') return;
            e.preventDefault();
            createSubscriptionFolderInCurrent();
        });
        document.getElementById('resource-folder-list')?.addEventListener('click', async (e) => {
            const btn = e.target.closest('[data-resource-folder-action]');
            if (!btn) return;
            const action = btn.dataset.resourceFolderAction || '';
            if (action === 'open') {
                await openResourceFolderChild(btn.dataset.resourceFolderId || '0', btn.dataset.resourceFolderName || '--');
                return;
            }
            if (action === 'load-files') {
                await loadResourceFolderFiles(resourceFolderTrail[resourceFolderTrail.length - 1]?.id || '0');
                return;
            }
            if (action === 'load-more-folders') {
                await loadMoreResourceFolders();
                return;
            }
            if (action === 'toggle-files') {
                resourceFolderShowAllFiles = !resourceFolderShowAllFiles;
                renderResourceFolderList();
            }
        });
        document.getElementById('monitor-folder-list')?.addEventListener('click', async (e) => {
            const btn = e.target.closest('[data-monitor-folder-action]');
            if (!btn) return;
            const action = btn.dataset.monitorFolderAction || '';
            if (action === 'open') {
                await openMonitorFolderChild(btn.dataset.monitorFolderId || '0', btn.dataset.monitorFolderName || '--');
                return;
            }
            if (action === 'load-more') {
                await loadMoreMonitorFolders();
            }
        });
        document.getElementById('subscription-folder-list')?.addEventListener('click', async (e) => {
            const btn = e.target.closest('[data-subscription-folder-action]');
            if (!btn) return;
            const action = btn.dataset.subscriptionFolderAction || '';
            if (action === 'open') {
                await openSubscriptionFolderChild(btn.dataset.subscriptionFolderId || '0', btn.dataset.subscriptionFolderName || '--');
                return;
            }
            if (action === 'load-more') {
                await loadMoreSubscriptionFolders();
            }
        });
        document.getElementById('subscription-share-folder-list')?.addEventListener('click', async (e) => {
            const btn = e.target.closest('[data-subscription-share-folder-action]');
            if (!btn) return;
            const action = btn.dataset.subscriptionShareFolderAction || '';
            if (action === 'open') {
                await openSubscriptionShareFolderChild(btn.dataset.subscriptionShareFolderId || '0', btn.dataset.subscriptionShareFolderName || '--');
                return;
            }
            if (action === 'load-more') {
                await loadMoreSubscriptionShareCurrentFolder();
            }
        });
        document.getElementById('subscription_tmdb_result_list')?.addEventListener('click', async (e) => {
            const btn = e.target.closest('[data-subscription-tmdb-action]');
            if (!btn) return;
            const action = btn.dataset.subscriptionTmdbAction || '';
            if (action === 'select') {
                await selectSubscriptionTmdbResult(btn.dataset.subscriptionTmdbIndex || '0');
            }
        });
        document.getElementById('resource-folder-breadcrumbs')?.addEventListener('click', async (e) => {
            const btn = e.target.closest('[data-resource-folder-action]');
            if (!btn) return;
            const action = btn.dataset.resourceFolderAction || '';
            if (action === 'trail') {
                await openResourceFolderTrail(btn.dataset.resourceFolderIndex || '0');
            }
        });
        document.getElementById('monitor-folder-breadcrumbs')?.addEventListener('click', async (e) => {
            const btn = e.target.closest('[data-monitor-folder-action]');
            if (!btn) return;
            const action = btn.dataset.monitorFolderAction || '';
            if (action === 'trail') {
                await openMonitorFolderTrail(btn.dataset.monitorFolderIndex || '0');
            }
        });
        document.getElementById('subscription-folder-breadcrumbs')?.addEventListener('click', async (e) => {
            const btn = e.target.closest('[data-subscription-folder-action]');
            if (!btn) return;
            const action = btn.dataset.subscriptionFolderAction || '';
            if (action === 'trail') {
                await openSubscriptionFolderTrail(btn.dataset.subscriptionFolderIndex || '0');
            }
        });
        document.getElementById('subscription-share-folder-breadcrumbs')?.addEventListener('click', async (e) => {
            const btn = e.target.closest('[data-subscription-share-folder-action]');
            if (!btn) return;
            const action = btn.dataset.subscriptionShareFolderAction || '';
            if (action === 'trail') {
                await openSubscriptionShareFolderTrail(btn.dataset.subscriptionShareFolderIndex || '0');
            }
        });
        document.getElementById('resource-job-modal')?.addEventListener('click', (e) => {
            if (e.target.id === 'resource-job-modal') toggleResourceJobModal(false);
        });
        document.addEventListener('click', (e) => {
            if (shellMoreMenuOpen) {
                const menu = document.getElementById('shell-more-menu');
                const toggle = document.getElementById('shell-more-toggle');
                const clickedInsideMenu = !!menu && menu.contains(e.target);
                const clickedToggle = !!toggle && toggle.contains(e.target);
                if (!clickedInsideMenu && !clickedToggle) closeShellMoreMenu();
            }
            if (!resourceJobClearMenuOpen) return;
            const menu = document.getElementById('resource-job-clear-menu');
            if (!menu) return;
            if (menu.contains(e.target)) return;
            closeResourceJobClearMenu();
        });
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && shellMoreMenuOpen) {
                closeShellMoreMenu();
                return;
            }
            if (e.key === 'Escape' && resourceJobClearMenuOpen) {
                closeResourceJobClearMenu();
                return;
            }
            const monitorRunModal = document.getElementById('monitor-run-modal');
            if (e.key === 'Escape' && monitorRunModal && !monitorRunModal.classList.contains('hidden')) {
                closeMonitorRunModal();
                return;
            }
            const monitorRunRetentionModal = document.getElementById('monitor-run-retention-modal');
            if (e.key === 'Escape' && monitorRunRetentionModal && !monitorRunRetentionModal.classList.contains('hidden')) {
                closeMonitorRunRetention();
                return;
            }
            const legacyMonitorLogModal = document.getElementById('monitor-legacy-log-modal');
            if (e.key === 'Escape' && legacyMonitorLogModal && !legacyMonitorLogModal.classList.contains('hidden')) {
                closeLegacyMonitorLogs();
                return;
            }
            const subscriptionEpisodeModal = document.getElementById('subscription-episode-modal');
            if (e.key === 'Escape' && subscriptionEpisodeModal && !subscriptionEpisodeModal.classList.contains('hidden')) {
                closeSubscriptionEpisodeModal();
                return;
            }
            const subscriptionTmdbModal = document.getElementById('subscription-tmdb-modal');
            if (e.key === 'Escape' && subscriptionTmdbModal && !subscriptionTmdbModal.classList.contains('hidden')) {
                closeSubscriptionTmdbSearchModal();
                return;
            }
            const subscriptionFolderModal = document.getElementById('subscription-folder-modal');
            if (e.key === 'Escape' && subscriptionFolderModal && !subscriptionFolderModal.classList.contains('hidden')) {
                closeSubscriptionFolderModal();
                return;
            }
            const monitorFolderModal = document.getElementById('monitor-folder-modal');
            if (e.key === 'Escape' && monitorFolderModal && !monitorFolderModal.classList.contains('hidden')) {
                closeMonitorFolderModal();
                return;
            }
            const subscriptionShareFolderModal = document.getElementById('subscription-share-folder-modal');
            if (e.key === 'Escape' && subscriptionShareFolderModal && !subscriptionShareFolderModal.classList.contains('hidden')) {
                closeSubscriptionShareFolderModal();
                return;
            }
            const subscriptionModal = document.getElementById('subscription-modal');
            if (e.key === 'Escape' && subscriptionModal && !subscriptionModal.classList.contains('hidden')) {
                closeSubscriptionModal();
                return;
            }
            const strmCleanupModal = document.getElementById('strm-cleanup-modal');
            if (e.key === 'Escape' && strmCleanupModal && !strmCleanupModal.classList.contains('hidden')) {
                closeStrmCleanupTool();
                return;
            }
            if (e.key === 'Escape' && resourceQuickLinkModalOpen) {
                closeResourceQuickLinkModal();
                return;
            }
            if (e.key === 'Escape' && resourceSourceManagerOpen) {
                closeResourceSourceManagerModal();
                return;
            }
            if (e.key === 'Escape' && resourceSourceImportModalOpen) {
                closeResourceSourceImportModal();
                return;
            }
            if (e.key === 'Escape' && resourceSourceModalOpen) {
                closeResourceSourceModal();
                return;
            }
            if (e.key === 'Escape' && resourceChannelManageModalOpen) {
                closeResourceChannelManageModal();
                return;
            }
            if (e.key === 'Escape' && resourceJobModalOpen) toggleResourceJobModal(false);
        });
        document.getElementById('resource-share-tree')?.addEventListener('click', async (e) => {
            const btn = e.target.closest('[data-resource-share-action]');
            if (!btn) return;
            const action = btn.dataset.resourceShareAction || '';
            if (action === 'enter') {
                await openResourceShareFolder(btn.dataset.resourceShareId || '');
                return;
            }
            if (action === 'load-more') {
                await loadMoreResourceShareCurrentFolder();
            }
        });
        document.getElementById('resource-share-root-title')?.addEventListener('click', async (e) => {
            const btn = e.target.closest('[data-resource-share-action]');
            if (!btn) return;
            const action = btn.dataset.resourceShareAction || '';
            if (action === 'trail') {
                await openResourceShareTrail(btn.dataset.resourceShareIndex || '0');
            }
        });
        document.getElementById('resource-share-tree')?.addEventListener('change', (e) => {
            const checkbox = e.target.closest('[data-resource-share-check]');
            if (!checkbox) return;
            const entryId = String(checkbox.dataset.resourceShareId || '').trim();
            const entry = resourceShareEntryIndex[entryId];
            if (!entry) return;
            applyResourceShareSelection(entry, checkbox.checked);
        });
        document.getElementById('resource-share-current-check-all')?.addEventListener('change', (e) => {
            setCurrentResourceShareEntriesChecked(!!e.target.checked);
        });
        document.getElementById('resource_share_receive_code')?.addEventListener('keydown', async (e) => {
            if (e.key !== 'Enter') return;
            e.preventDefault();
            await applyResourceShareReceiveCode();
        });
        document.getElementById('resource_share_receive_code')?.addEventListener('input', (e) => {
            const rawCode = String(e?.target?.value || '').trim();
            resourceShareReceiveCode = normalizeReceiveCodeInput(rawCode);
        });
        document.getElementById('subscription_share_link_url')?.addEventListener('input', () => {
            const cidInput = document.getElementById('subscription_share_subdir_cid');
            if (cidInput) cidInput.value = '';
        });
        document.getElementById('subscription_share_subdir')?.addEventListener('input', () => {
            const cidInput = document.getElementById('subscription_share_subdir_cid');
            if (cidInput) cidInput.value = '';
        });
        window.addEventListener('scroll', () => {
            syncResourceBackTopButton();
            window.syncScraperBackTopButton?.();
        }, { passive: true });
        window.addEventListener('resize', () => {
            syncResourceBackTopButton();
            window.syncScraperBackTopButton?.();
            requestViewportMetricsSync();
        });
        document.addEventListener('visibilitychange', () => {
            if (!document.hidden) {
                scheduleResourcePolling(500);
                return;
            }
            scheduleResourcePolling();
        });
        window.addEventListener('orientationchange', requestViewportMetricsSync);
        if (window.visualViewport) {
            window.visualViewport.addEventListener('resize', requestViewportMetricsSync);
            window.visualViewport.addEventListener('scroll', requestViewportMetricsSync);
        }
        const THEME_DAY_ICON = `
            <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <circle cx="12" cy="12" r="4" stroke="currentColor" stroke-width="1.8"/>
                <path d="M12 2.75V5.25M12 18.75V21.25M21.25 12H18.75M5.25 12H2.75M18.54 5.46L16.77 7.23M7.23 16.77L5.46 18.54M18.54 18.54L16.77 16.77M7.23 7.23L5.46 5.46" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>
            </svg>
        `;
        const THEME_NIGHT_ICON = `
            <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <path d="M14.5 3.5C11.19 4.2 8.7 7.14 8.7 10.65C8.7 14.68 11.97 17.95 16 17.95C17.31 17.95 18.53 17.6 19.58 16.99C18.23 19.58 15.52 21.35 12.4 21.35C7.94 21.35 4.33 17.74 4.33 13.28C4.33 8.83 7.93 5.22 12.38 5.22C13.1 5.22 13.81 5.31 14.5 5.5V3.5Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>
            </svg>
        `;
        function updateThemeToggleButton(isDay) {
            const btn = document.getElementById('theme-toggle');
            if (!btn) return;
            const icon = btn.querySelector('.theme-toggle-icon');
            if (!icon) return;
            const label = isDay ? '当前为日间模式，点击切换为夜间模式' : '当前为夜间模式，点击切换为日间模式';
            icon.innerHTML = isDay ? THEME_DAY_ICON : THEME_NIGHT_ICON;
            btn.setAttribute('aria-label', label);
            btn.setAttribute('title', label);
        }
        function applyThemeFromStorage() {
            try {
                const isDay = localStorage.getItem('theme-day') === 'day';
                document.documentElement.classList.toggle('theme-day', isDay);
                updateThemeToggleButton(isDay);
            } catch (e) {}
        }
        function toggleTheme() {
            try {
                const el = document.documentElement;
                const isDay = !el.classList.contains('theme-day');
                if (isDay) {
                    el.classList.add('theme-day');
                    localStorage.setItem('theme-day', 'day');
                } else {
                    el.classList.remove('theme-day');
                    localStorage.setItem('theme-day', 'night');
                }
                updateThemeToggleButton(isDay);
            } catch (e) {}
        }
        window.addEventListener('hashchange', () => {
            if (suppressHashTabSync) return;
            Promise.resolve().then(async () => {
                const targetTab = await readTabFromLocationHash();
                if (!targetTab || targetTab === currentTab) return;
                await switchTab(targetTab, { syncHash: false });
            });
        });

        // 长文本 textarea 的滚动跟随：程序写值（一键粘贴、setSelectionRange 到末尾）时浏览器不会把
        // 视口带到光标处，部分浏览器在点击 / 键盘移动光标时也一样，结果是光标在末尾、画面还停在开头。
        // 这里用镜像元素量出光标所在行的位置，再把滚动位置校正到光标附近（已可见就不动）。
        function measureTextareaCaret(el) {
            const style = window.getComputedStyle(el);
            const paddingLeft = parseFloat(style.paddingLeft) || 0;
            const paddingRight = parseFloat(style.paddingRight) || 0;
            const mirror = document.createElement('div');
            mirror.style.position = 'absolute';
            mirror.style.top = '0';
            mirror.style.left = '-9999px';
            mirror.style.visibility = 'hidden';
            mirror.style.pointerEvents = 'none';
            mirror.style.width = `${Math.max(1, el.clientWidth - paddingLeft - paddingRight)}px`;
            mirror.style.fontFamily = style.fontFamily;
            mirror.style.fontSize = style.fontSize;
            mirror.style.fontWeight = style.fontWeight;
            mirror.style.fontStyle = style.fontStyle;
            mirror.style.lineHeight = style.lineHeight;
            mirror.style.letterSpacing = style.letterSpacing;
            mirror.style.whiteSpace = 'pre-wrap';
            mirror.style.overflowWrap = 'break-word';
            mirror.style.wordBreak = style.wordBreak;
            const value = String(el.value || '');
            const caret = Number.isFinite(el.selectionEnd) ? el.selectionEnd : value.length;
            const marker = document.createElement('span');
            marker.textContent = 'x';
            mirror.appendChild(document.createTextNode(value.slice(0, caret)));
            mirror.appendChild(marker);
            document.body.appendChild(mirror);
            const top = marker.offsetTop;
            const height = marker.offsetHeight || parseFloat(style.lineHeight) || 16;
            document.body.removeChild(mirror);
            return { top, height, paddingTop: parseFloat(style.paddingTop) || 0, paddingBottom: parseFloat(style.paddingBottom) || 0 };
        }

        function ensureTextareaCaretVisible(el) {
            if (!el || el.tagName !== 'TEXTAREA') return;
            if (el.scrollHeight <= el.clientHeight + 1) return;
            const caret = measureTextareaCaret(el);
            const viewTop = el.scrollTop + caret.paddingTop;
            const viewBottom = el.scrollTop + el.clientHeight - caret.paddingBottom;
            if (caret.top < viewTop - 2 || caret.top + caret.height > viewBottom + 2) {
                el.scrollTop = Math.max(0, caret.top - el.clientHeight / 2);
            }
        }

        let textareaCaretRafId = 0;
        let textareaCaretTarget = null;
        function scheduleTextareaCaretVisible(el) {
            textareaCaretTarget = el;
            if (textareaCaretRafId) return;
            textareaCaretRafId = requestAnimationFrame(() => {
                textareaCaretRafId = 0;
                const target = textareaCaretTarget;
                textareaCaretTarget = null;
                ensureTextareaCaretVisible(target);
            });
        }
        window.ensureTextareaCaretVisible = ensureTextareaCaretVisible;
        ['keyup', 'click', 'select'].forEach((type) => {
            document.addEventListener(type, (event) => {
                const el = event.target;
                if (!el || el.tagName !== 'TEXTAREA') return;
                scheduleTextareaCaretVisible(el);
            }, true);
        });

        syncViewportMetrics();
        applyThemeFromStorage();
        loadResourceQuickLinksFromStorage();
        initMainTabRow();
        void loadTaskTabModule();
        void loadSettingsTabModule();
        void loadMonitorTabModule();
        void loadSubscriptionTabModule();
        void loadScraperTabModule();
        void loadResourceTabModule();
        const initPromise = init();
        syncResourceBackTopButton();
        syncMainTabRowState();
        refreshResourceState();
        if (typeof fetchScraperJobsState === 'function') {
            void fetchScraperJobsState({ silent: true });
        }
        Promise.resolve().then(async () => {
            const initialTab = await readTabFromLocationHash();
            if (initialTab && initialTab !== currentTab) {
                await switchTab(initialTab, { syncHash: false });
                return;
            }
            await syncLocationHashWithTab(currentTab, { replace: true });
        });
        initPromise.finally(() => {
            moduleVisitState.settings = true;
            connectStatusStream();
        });
        scheduleResourcePolling(RESOURCE_POLL_ACTIVE_INTERVAL);
        refreshVersionInfo();
        setInterval(() => refreshVersionInfo(false), VERSION_REFRESH_INTERVAL);
        setInterval(() => refreshSign115Status(false), SIGN115_REFRESH_INTERVAL);
