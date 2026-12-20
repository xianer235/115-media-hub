# 功能模块索引

> 这份文件只回答四个问题：**这个模块是干什么的、从哪进、会做什么、明确不做什么**。
> 它是索引，不是全集：架构不变量与产品口径细则看 `conventions.md`，当前状态看 `state.md`，
> 历史过程看 `handoff.md`，实现细节看 `specs/`。同一件事不要在这里和别处各写一遍。
>
> `相关代码` 里的文件路径是**必填项**：`tests/test_modules_doc.py` 会校验每个路由 / 服务 /
> provider 文件与页面模板都出现在本文档里，新增、改名或删除后忘了更新会直接测试失败。

## 怎么用

- 想知道"某功能在哪、能不能做某事"：先在本文档定位模块 → 看 `入口` 与 `不会做` → 细节再去 README 章节或 `specs/`。
- 改代码前先看 `不会做`：边界最容易被顺手改没（例：刮削页「扫描监控」按钮曾经顺手跑了自动整理，把用户已整理好的文件夹又套了一层）。
- 改完代码后按文末「维护规则」更新对应文档，别只改代码。

## 一、功能模块

### 资源中心（resource）
- **用途**：把外部资源变成网盘里的文件：同步 TG 频道、PanSou 盘搜、手动粘贴资源文本。
- **入口**：页面「资源中心」；`POST /resource/...`；CLI `resource ...`。
- **会做**：频道同步与分类、资源文本预览/导入、解析 magnet / ED2K / 直链与 115·夸克·天翼·123·阿里分享、提交导入任务（转存 / 离线 / 跨盘）、浏览网盘目录；任务可取消、清理、删除。**分享转存类任务「提交受理」不等于完成**：夸克 `/share/sharepage/save` 只返回 task_id，任务会先调 `wait_share_save` 等异步任务结束，再按落盘宽限期（`RESOURCE_SHARE_LANDING_TIMEOUT_SECONDS`，默认 120 秒）轮询目标目录确认文件真的出现，确认到才写 `completed`；超时未确认写 `submitted` 并注明「文件可能稍后出现」，把「已提交」和「已落地」分开，避免用户看到完成却在目录里找不到。**两条容易漏的路径也堵上了**：网盘不回 `task_id` 时不能当「同步完成」（改为按目录核对）；`submitted` 里的「未确认落地」不会被 `recover_submitted_resource_jobs_without_monitor` 改成 `completed`（靠 `extra_json.share_landing.confirmed=false` 区分），否则这个新状态只活 20 秒。**跨网盘保存（2026-12-15 首期夸克 → 115；2026-12-21 支持阿里云盘分享作源）**：导入弹窗的「保存到网盘」按 `enabled && supports_upload && name != 源盘` 生成目标选项（源盘支持夸克、阿里云盘）；选了目标盘后 `POST /resource/jobs/create` 带 `target_provider`，后端校验目标存在/支持上传/已启用/已配置 Cookie，并按目标盘匹配监控任务与接收夹、按 `extra.cross_copy_target_provider` 区分同盘/跨盘查重。执行时 `run_resource_job` 先把勾选条目通过 `_stage_share_to_quark(selected_entries=...)` 转存到任务专属中转目录 `云下载/跨盘中转/资源转存-<job_id>`（阿里走同步转存接口、无 `wait_share_save` 时短窗口轮询目录），再为每个条目创建 `origin=resource_share`、`origin_ref=resource:<job_id>` 的跨盘复制任务；**资源任务先落 `submitted` 并写 `extra.cross_copy_job_ids` 之后才 `submit_cross_copy_job`**（否则第一个跨盘任务先收口会看不到等待中的资源任务）。单文件按 `cross_copy_delete_source_after` 删中转副本（含 `skipped`），整包文件夹 `result_status=completed` 时删中转文件夹（partial 保留以便重试）；全部跨盘任务终态后由 `_sync_resource_share_origin_job` 回写资源任务：全成功 → `completed`（删空中转文件夹、接收夹调 `notify_quick_import`、无监控写明不生成 STRM），有失败或 folder partial → `failed` 并引导去跨盘复制页重试。取消资源任务联动取消关联跨盘任务；重试透传 `cross_copy_target_provider/label`；手动取消的 `failed` 文案不被回写覆盖。阿里源复制到 115 时按元信息 `content_hash`（SHA1）走零下载流量秒传探测。
- **不会做**：不生成 STRM、不重命名整理；入库后是否刷新播放文件取决于是否命中监控任务（webhook / 导入完成触发）；超时未确认落地的任务不会自动重试转存（要重来就手动重跑），也不会替用户去猜「分享里到底有哪个文件」。
- **相关代码**：`app/routes/resource.py`、`app/services/resource.py`、`app/providers/pansou.py`；页面 `templates/partials/pages/resource.html`
- **细节**：`docs/superpowers/specs/2026-08-09-resource-sync-refresh-design.md`、`2026-08-27-cross-cloud-copy-design.md`

### 资源推荐（recommendation）
- **用途**：按 TMDB 排行榜 / 类型等条件发现影视，维护「想看」清单，再决定交给资源中心还是订阅。
- **入口**：页面「资源推荐」；`/recommendation/state`、`/recommendation/watchlist/*`、`/recommendation/inventory`、`/recommendation/inventory/{refresh,status}`；探索筛选走 `/tmdb/discover`、`/tmdb/keywords`、`/tmdb/genres`。
- **页头只有一份媒体类型**：顶部标签页是「今日热榜 / 本周热榜 / 热门 / 探索发现 / 想看清单」，**电影/剧集不再拆成两个标签页**；类型开关只有内容头右侧那一个（`#rec-media-type`，state 是 `recommendationMediaType: all|movie|tv`），同时驱动热榜、热门、搜索三个列表；**热门没有「全部」**（TMDB 只有 `/movie/popular`、`/tv/popular`，选了全部就落到电影，那一个按钮在热门页隐藏）；搜索条里原来那个「全部/电影/剧集」下拉已删除——它和顶部标签页表达同一件事，同一个画面上出现两次，而且它只管搜索、不管热门，语义还会跟着标签页变。
- **会做**：拉取 trending / popular / discover 列表、增删改想看清单状态；**探索筛选**（工具条 + 折叠面板，同一套布局适配桌面/手机）：类型、排序、年份区间（具体年份 / 近 N 年 / 起止三入口共用 `yearFrom`/`yearTo`，快捷年代 chip；**默认就是当前年份** `EXPLORE_CURRENT_YEAR`，年份下拉最新只到今年、不列未来年份，默认值不占筛选计数）、原始语言、评分区间、投票数区间（两者都是**双端滑动的区间条**：评分 0–10 步进 0.5；投票数按离散档位 0/100/200/500/1000/2000/5000/1万/2万，线性刻度会把 500 和 2000 挤成一坨；两端拉到尽头即「不限」，两个 state 字段仍分别对应上下界；一条区间只算一条筛选）、片长区间、分类多选（任一 / 全部命中）、排除分类、TMDB 关键词（最多 5 个，后端 `/search/keyword` 联想）、剧集状态与剧集类型（tv 专属），以及**「隐藏影视库里已有的条目」**（前端按当前页库存过滤，页脚只影响当前页）；**桌面端筛选分区按两列瀑布流排布**（≥900px，`.rec-explore-fields` 多列，≥1500px 三列）；**竖屏/单列（≤899.98px）分区压平成细线分隔的小节**（无边框无底色无圆角，只保留面板一层 0.85rem 圆角），面板标题、小节标题、字段标签、输入框、底部按钮共用 0.9rem 左右缩进，年份快捷 chip 为四列等宽网格；**窄屏（≤639.98px）探索页快捷条排两行**——电影/剧集与「筛选」占第一行，排序下拉独占第二行整行（原来挤一行时被 `.rec-search-select` 的 4.6rem 宽度上限压到 74px，「最热门」都显示不全）；**剧集详情列出每季名称**（后端详情 `season_names` 取 TMDB `seasons[].name`，「第 N 季 / Season N」这类占位名丢弃，前端无名字时回退「第 N 季」）；**卡片标「已有」**（影视库库存判重，多库「任一库有就算已有」，只精确匹配 TMDB ID，角标 + 详情弹窗各一处；详情里的库名来自命中库）；**详情弹窗标到「季」**（`jys_inventory_season` 记每季集数：某季库里全有显示 `✓ N 集`、部分有显示 `库中 3/6 集`、没有就不打勾，顶部写「影视库：已有 3/13 季（命中库名）」；季号认不出时退化成「已有（没识别到季号）」）；**点「订阅」自动带出保存目录**（与 Seerr 点播共用 `servarr_movie_savepath` / `servarr_tv_savepath`，留空回退 `servarr_default_savepath`，再空才手选）。
- **不会做**：不下载、不转存、不生成 STRM，也不会自动替你建订阅（要手动发起）；不写回极影视、不识别无 ID 条目（BoxSet / Folder 与刮削未出 ID 的单体一律跳过，宁可漏标不误标）；**库存只到「季 + 该季集数」，不记单集**（集的追更归订阅任务），也不为了拿集数去逐剧/逐季请求极影视。
- **相关代码**：`app/routes/recommendation.py`、`app/services/jys_inventory.py`；页面 `templates/partials/pages/recommendation.html`、`static/js/modules/recommendation/core.js`

### 影视订阅（subscription）
- **用途**：按片名/剧名周期找资源并入库，持续追更。
- **入口**：页面「影视订阅」；`/subscription/...`；CLI `subscribe ...`。
- **会做**：按名称搜索资源、按质量/集数筛选、转存或磁力离线入库、记录剧集台账、可选通知，并在入库后精准触发监控刷新（STRM）；**电视剧订阅自理新集**：入库后按任务自己的「入库后整理」选项（默认开启、standard 命名、中文标题）对本次新入库文件**原地改名**（只改文件名、不建目录、不移动，要求 `tmdb_id>0`）——剧集改成「片名 (年份) - S01E02」，**电影同样整理**成「片名 (年份)」，两者走同一套刮削命名计划，开关关掉或没绑 TMDB 就保留原名；「扫描链接」弹窗支持一次粘贴多条（每行一条，115 可混排分享/磁力/电驴），每条链接各自排一次任务按顺序执行；磁力/电驴走 115 离线时，115 报「下载完成」后还会在**宽限期（30 秒 / 每 10 秒一次 / 最多 3 次）**重扫中转目录，避免 115 目录列表滞后于一瞬间把「文件刚到」判成「没有文件」。**落点分新旧两套**：新建任务（`media_folder_layout="folder"`，含 Seerr 点播）按 `片名 (年份) [tmdbid-编号]` 建媒体文件夹、剧集再套 `Season NN`；老任务（字段缺省）保持升级前的 `片名 年份` 与 `<savepath>/Season NN` 不动，编辑保存也不会自动升级。
- **落点与完结口径**（2026-11-25）：媒体文件夹统一由 `build_subscription_movie_savepath` / `resolve_subscription_tv_media_savepath` 生成，命名 `片名 (年份) [tmdbid-编号]`（没绑 TMDB 就没有方括号部分），剧集再拼 `Season NN`；所选目录已经是这部影视的文件夹（`仙逆` / `仙逆 (2023)` / `仙逆 2023` / 带 `[tmdbid-…]`）时不再嵌套。**「追平集数」不等于完结**：`resolve_subscription_tv_total_episodes` 单季取「TMDB 季集数」与配置/记录值的较大者（资源包写的「更新到 13 集」不许把上限压到 13）；执行链路只把 `progress_caught_up` 用于去重，日志/详情写「已到 E13 / 共 E14 集，等下一集」；完结只认 TMDB `status ∈ {Ended, Canceled}`，卡片按 TMDB 显示「连载中 / 已完结」，已完结但还差集时写「已完结 · 差 N 集」并继续自动查询。
- **不会做**：不直接写 STRM 文件（生成交给文件夹监控 / 目录树），不整理你已有的库结构；**电视剧的原地改名只针对本次新入库文件，不承担「归档进片名文件夹」职责（那是接收夹的活），电影订阅 v1 一律不改名**；**跨盘补源源网盘当前支持夸克、阿里云盘**（`cross_copy_sources` 白名单 `SUBSCRIPTION_CROSS_COPY_SOURCE_PROVIDERS`），115 作源未接。
- **跨盘补源触发口径**（2026-10-22 接通并修正判定时机；2026-10-23 删 prefer 档）：补源统一走 `_subscription_cross_copy_dispatch`，主链路里调用两次——**无候选时**在「等待资源」早退之前（本盘一条候选都没有必然缺，判定不依赖 `last_episode`）；**有候选时**在**目标目录扫描校准 `last_episode` 之后**（校准前是进度旧值，会恒判「本盘不缺」而永不补源，首轮真机就是这么一次都没触发的）。补源候选单独用夸克搜（`find_subscription_cross_copy_candidates`），不混进本盘候选。**模式只有 off / fallback 两态**（开 = fallback = 本盘缺才补：电影无候选算缺；电视剧候选集数取 `episode`/`range_end` 较大值，全都 ≤ `last_episode` 算缺）：同盘有资源时转存是服务端秒传，跨盘要下载再上传，命中也复制纯属浪费，还会因注册判缺用导入前状态与同盘导入重复下载同一批集。历史 `prefer` 值在 `normalize_subscription_cross_copy_mode` 里按 fallback 接管，存量任务不静默失效。**手动扫描链接（`/subscription/start_with_link`，用户贴了链接）本轮一律不补源**：派发前的门是 `_subscription_cross_copy_allowed(task, manual_link_enabled)`，两处调用点都必须过它。理由是链接本身可能是磁力/电驴离线或异网盘分享，自己就会把文件落到本盘，而手动候选常认不出集数（磁力整包）→ 必然被判「本盘缺」→ 跨盘任务与离线保存并行，同一集存两份（现象：离线已保存好，跨盘还在跑）。要自动补源就用「运行」（不填链接）。
- **磁力离线兜底（最后手段，2026-11-02）**：优先级固定为 **本盘分享转存 → 跨盘补源 → 磁力/电驴离线**。开关是**全局单开关** `subscription_magnet_offline_fallback`（设置页「PanSou 盘搜」区块，**默认关**）；关着时盘搜连 `magnet` 都不搜（`include_magnet_for_115=False`），开着才让盘搜把 `magnet`/`ed2k` 一起带回来。搜回来的磁力候选**单独抽成 `offline_candidates`**，不进 `_filter_subscription_supported_items` 的分享链接白名单、也不进评分循环（否则会被当「非本盘分享」丢掉）；抽离时按标题信号（`evaluate_subscription_candidate_title_match`）粗筛，命中失效链接缓存（`subscription_invalid_link_cache`，死种防重试）的直接跳过。触发条件四条全满足才动离线队列：开关开 + 目标盘是 115（只有 115 `supports_offline`）+ 补源这轮**没注册任何复制任务**（`_subscription_cross_copy_dispatch` 现在返回 bool）+ 本盘缺集。**缺集判定按片种分开，不要一律套 `_subscription_cross_copy_needed`**：电影有候选就不兜底（很可能就是已在库那部）；剧集走到兜底时往往是候选全部转存失败，那批候选的集数**恰恰比 `last_episode` 大**，套用补源口径会算出「不缺」而让最后手段永不生效——剧集只判「已有集是否已覆盖到目标总集」。**挑集必须用真扫到的已有集**（`_resolve_subscription_magnet_existing_episodes`），因为「盘搜无候选」等于「本盘是空的」；扫描失败才退回 `range(1, last_episode+1)`，扫描成功但目录不存在才当真空集整季入库。准入判定在 `_run_subscription_magnet_offline_import`，实际入库复用现有的 `_run_subscription_manual_offline_import`；**一次只提交第一条候选**，订阅调度本身全局串行 → 离线并发天然为 1。**挑哪条候选不能照盘搜原顺序**（它是发布时间倒序，跟缺哪一集无关）：`_rank_subscription_magnet_candidates` 按「能补的缺集数降序 → 同等覆盖取集数少的包 → 发布时间降序」重排，解析不出集数的排最后；标题是「全集 / 全 N 集」时按最大集号折算覆盖（这类标题只解析出集号 N，但包里 1~N 都有）。下种后入库只搬缺的集（`_select_subscription_offline_entries` 按已有集过滤），所以「整包」只存在于中转目录，不会整季进媒体库。失败时按 `_is_subscription_invalid_link_error` 落 `subscription_invalid_link_cache`（只有 115 判定无效才记，超时/网络类不记），否则死种会被每轮定时巡检重复提交。
- **补源转存只转缺的集**（2026-10-22；2026-11-18 去掉「本盘已有进度」这个前提）：剧集任务一律由 `_stage_share_to_quark` 按集转存——传了 `prescanned_files`（评估阶段已算好的缺集清单）就直接照单转存，没传才自己调 `_scan_share_media_files` 递归列分享，按集数挑出缺的（`_select_missing_episode_files` + `_dedupe_episode_files` 同集留最大）；分享里没有缺集时一次转存都不发（连中转目录都不建）。**本盘一集都没有时也按集转存**，不再整包复制：铺平到 `Season NN` 下就不会多一层分享文件夹名，还能顺手扔掉同集 4K/1080p 双份。扫不出文件（子目录 403 / 超过 `SHARE_SCAN_MAX_DIRS`）才退回整包转存，并在 `skipped` 里写明。**不要改回「整包转存后在中转里筛」**：下载虽然一样只下缺的，但夸克配额会被整包占住（不付费账号一个季包就满）。**退回整包前有体积闸门**（`staging_fallback_max_bytes`，环境变量 `CROSS_COPY_STAGING_FALLBACK_MAX_GB` 默认 10GB、0 = 不限制）：超过就跳过本轮并在 `skipped` 写明，宁可不补也不占配额。**判缺的输入必须区分「没扫成」和「真的没有」**：`_scan_subscription_existing_episodes_quietly` 失败返回 `None`（调用方退回 `last_episode` 口径），只有目录确实不存在才返回空集合——返回 `set()` 会被下游理解成「本盘一集都没有」，一次 Cookie 失效就会整季重下。
- **补源候选先评估后择优**（2026-11-18，修「3 份 E01~E10」重复补源）：转存**之前**先对最多 `MAX_REGISTERED_PER_RUN`（3）个候选逐个只读扫描（`_evaluate_share_candidate`，不转存、不占配额），算出各自能补哪些缺集；`_choose_share_plan` 按「能补的缺集数降序、同分保持原评分序」做贪心集合覆盖，已被前面分享覆盖的集不再转存。三个「全集」分享只搬 1 个；「A 有 E01~E05、B 有 E06~E10」这种互补分享才两个都用，且各补一半；全部扫不出集数时只整包兜底 1 个（不再 3 个一起整包）。**电影/其它没有「集」的概念，按候选顺序只搬第一个，注册成功即止、失败才换下一个**。踩过的坑：候选只按标题/评分排序，和「这个分享里到底有没有缺的集」完全无关；以前是每个候选都先转存再筛，而按集筛又要求「本盘已有进度」，所以新剧首轮（含目录被清空）时三个分享各整包转存一份，夸克躺 3 份、目标盘也复制 3 遍。
- **中转目录复用时查重不绑分享链接**（2026-11-18）：`already_staged=True` 说明条目是从中转目录复用的、这一轮没真转存，此时中转里只可能有这一份文件，`find_active_cross_copy_job` / `find_processed_cross_copy_job` 必须传 `any_share=True`。否则同一资源的不同分享链接各自查不到，会各建一个复制任务指向同一份文件，目标盘照样重复。
- **补源命中要在日志里显绿**：`跨盘补源已入队` / `本次从该分享注册了 N 个任务` / `本轮注册 N 个复制任务` 三条必须用 `success` 级别（前端 `log-${level}` → `.log-success` 绿色）。以前是 `info`，和「搜索中 / 等待中」同色，用户要逐行读才知道到底补没补上。

- **补源候选排序口径**（与主链路不同，别混用）：`find_subscription_cross_copy_candidates` 返回前会丢掉 `score < min_score` 和 `low_score_fallback` 的候选，再按「标题命中任务名优先 → 分数降序」重排。主链路的电视剧候选是「集数优先」排序，而跨盘候选多来自 TG 日报贴，容易解析出 1170 这类假集数，按集数取 top N 会把低分日报贴和**别的剧**顶到队首（实测《凡人修仙传》混进《光阴之外》的候选并排到第 3）。注册侧 `_pick_share_candidates` 另会跳过被长文本污染成 `...xxxhttps` 的链接。
- **源网盘界面只列已接通的源**（名单来自 `core.SUBSCRIPTION_CROSS_COPY_SOURCE_PROVIDERS`，与 `subscription_task_runner` 的 `split_cross_copy_sources` 同源；当前夸克、阿里云盘），历史上勾过的 115 等未接通源不再静默——跑任务时写一条 warn 明确「暂未接通补源，本次已跳过」，没有可用源时也写一条，避免「开关是开的却什么都没发生」。按勾选顺序逐个源搜索，前一个源注册出补源任务就停，搜不到或注册为空才试下一个。
- **补源入库后按任务开关原地改名**（2026-10-22）：分享里复制过来的文件是分享原名（`S01E42.mp4`），跟订阅导入的 `剧名 (年份) - S01E42.mp4` 不一致，媒体库会有两种命名。所以单文件补源任务**复制成功后只在同一条 UPDATE 里打一个 `organize_state='pending'` 标记**（不额外写库），由 `subscription_cross_copy_organize` 的定时器成组（同目标目录 + 同任务）、等 90 秒防抖、CAS 抢占后调刮削的命名计划**原地改名**；开关沿用该订阅任务的「入库后整理」，关掉或 `tmdb_id<=0` 就标 `skipped` 不动手（电影单文件补源同样整理，改成「片名 (年份).ext」）。文件夹任务与手动复制任务一律不标记。改名**只改文件名、不移动、不建目录**，所以不会把 Season 里的文件搬去别处。
- **补源落地后触发监控扫描**（2026-10-25，补 0.15.x 漏接线）：此前所有「文件落到 115」的链路（订阅导入、订阅批次收口、资源/离线导入、接收夹分发）都会按落点匹配监控任务并入队扫描，**只有跨盘复制收口没接**——复制进监控目录不出 STRM、要等下一次手动/cron 扫描（2026-10-20 的「联动验证」用的就是手动扫描，把缺口盖住了）。现在单文件补源在整理定时器分组改名结束（`_organize_group` 的 finally，成功/跳过/失败/异常都触发）后调 `trigger_cross_copy_monitor_refresh`，整包文件夹在 `_finish_folder_job` 收口直接触发（文件夹不改名，无顺序问题）。仅 115 目标、仅订阅补源；手动复制与非 115 目标不触发。**顺序不能反**：先改名再扫描——监控按改名后的文件名生成 STRM，放复制收口会扫出旧名 STRM，而改名事件不会追溯修正（新文件还不在监控索引里）。落点没纳入任何监控任务时写订阅日志「命中目录未纳入文件夹监控，入库后不会自动生成 STRM」（与订阅导入同文案）。**两条不误报口径**（2026-10-25 代码审查追加）：监控任务被明确停用（`enabled=False`）时入队返回 `disabled`，日志写「已停用，未自动扫描」而不能说「已触发」（否则用户去监控页面找不到运行记录）；目标网盘未配置时整组放弃触发（`monitor_ready=False`）——没有认证信息扫描必然失败，还会在「未配置」警告后再叠一条归因错误的提示。
- **补源落地后回写订阅状态**（2026-10-23）：补源是旁路——订阅主流程注册完跨盘复制任务就结束了，复制在 `cross_copy_jobs` 里独立跑，跑完没有任何代码回写 `subscription_task_state`，界面「最近命中 / 上次命中时间 / 追更进度」会一直停在上一次同盘导入的旧值（**目录里识别到的集数是对的**，那走实时扫描，只有这份持久化状态没跟上）。复制收口只打一个 `progress_state='pending'` 标记（与 `organize_state` 同一条 UPDATE），由 `subscription_cross_copy_progress` 定时器按订阅任务成组、过 30 秒防抖后**一次写回**：`last_episode` 取「已有进度」与「本组文件名解析出的集数最大值」的 max（不后退）、`stats.existing_episode_max` 同步抬高（界面「最近命中 · 3天前 · 已到 E42」读它）、`matched_resource_title` 写「任务名（夸克补源）」、`last_success_at` 刷成本次落地时间、detail 说明补了几集。整包文件夹补源解析不出集数时**只写命中记录不动进度**；订阅任务此刻正在跑就放回 `pending` 等下一轮，避免踩掉运行中状态。
- **补源进行中的卡片标识**（2026-11-18）：任务卡上的「跨盘补源中 · N 个任务」由 `subscription_state.cross_copy_active_counts()` 实时聚合 `cross_copy_jobs` 里该任务名下 `pending`/`running` 的补源任务数得到（一次 GROUP BY 查全部任务，**不写进 `subscription_task_state`**——主链路每次写状态都整份覆盖 `stats`，旁路写进去会被下一轮冲掉，而且「有没有补源在跑」本来就是作业表的实时事实）。前端 `buildSubscriptionLastHitBadge` 把它叠在命中徽章**前面**，两个并存：既不能让「尚未命中」冒充「什么都没找到」，也不能顶掉已有的「最近命中」。
- **补源失败的卡片与日志**（2026-11-18）：失败不只是「没补上」，必须和「尚未命中」分得开。`cross_copy_jobs._fail_job` 对订阅补源也打 `progress_state='pending'`，让 `subscription_cross_copy_progress` 的定时器成组写**一条 warn 订阅日志**（`build_failure_detail`：`跨盘补源失败 2 集（E03、E05）：原因，下一轮订阅会自动重试`）；`_apply_group` 里**成功与失败必须先拆开**再走各自的收尾——`apply_progress_for_task` 是「这批补进来了什么」的语义，混进失败任务会把 `file_count` 和集数算多。卡片上的「补源失败 · N 集」由 `subscription_state.cross_copy_failure_counts()` 实时查作业表得出（同样不落 `stats`）：只算 `CROSS_COPY_FAILURE_WINDOW_HOURS`(24h) 内、且**失败之后没有成功过**的任务，否则一次失败会让卡片永远红着；有任务在跑时前端只显示「补源中」，两个状态不并存。
- **候选预筛先于只读扫描**（2026-11-18）：`register_cross_copy_from_candidates` 在评估之前用 `candidate_wait_reason` 排除两类候选——① 该分享已有 `pending`/`running` 补源任务（`find_active_cross_copy_job` 不传 `source_file_id`，**按分享整跳**）；② 刚失败还在冷却（`share_candidate_cooldown_minutes`）。原因：一次评估要递归列一遍分享目录，而补源任务可能跑几小时，不预筛的话每轮订阅（默认 30 分钟）都会把同样的目录重扫一遍，白烧夸克配额。**代价（有意接受）**：从「条目级跳过」收窄成「分享级跳过」，补源期间若本盘出现新缺集，要等这轮任务跑完才补。冷却**不按失败条数判「连续失败」**（一次失败就产生 N 条记录，一集一条，按条数算会让偶发失败立刻被当成连续 3 次）：只有 1 条失败等 `CROSS_COPY_RETRY_COOLDOWN_MINUTES`(60)，≥ `CROSS_COPY_REPEAT_FAILURE_THRESHOLD`(3) 条等 `CROSS_COPY_RETRY_COOLDOWN_MINUTES_REPEATED`(360)；成功/取消/跳过都算打断。冷却到期自动放行（分享可能恢复）。
- **补源不做「体积预算 / 剩余空间判断」（2026-11-18 评审结论，暂不做）**：现在只有「整包兜底」那条分支有 `staging_fallback_max_bytes`(10GB) 闸门，按集转存这条路没有体积上限，单分享最多 50 个条目（`MAX_FILES_PER_SHARE`）一次全转存——4K 全季首轮最多会有约 50 集同时压在夸克中转，而复制并发只有 2。**若要做，正确做法是按「每轮预存文件数」限流（默认 8 = 并发×4，超出下一轮再补），不是按 GB 阈值**：一集 1080p 与 4K 差 15 倍，同一 GB 阈值必然误伤一类；也不能靠查夸克剩余空间（无稳定公开容量接口，依赖未文档化端点会静默失效）。**别把 10GB 闸门套用到按集路径**：闸门的语义是「整包不可拆就不补」，按集是可拆的，套上去等于高清剧集永远补不了。用户 2026-11-18 决定暂不处理。
- **命中后冷却（2026-10-26）**：命中并落入新资源后，暂停**自动**查询直到下一集播出前，避免重复空搜；未命中时频率完全不变（发现新集优先，不做未命中退避）。冷却锚点是库里已有的 `last_success_at`（每次命中都会刷新，所以一批新集分批上传时冷却会自动顺延，直到某一轮空手才真正计时）。终点的取值顺序：`hit_cooldown_mode=manual` 用命中 + `hit_cooldown_hours`；`off` 不冷却；`auto` 用「TMDB 下一集播出日 + 上次命中的时分 − 60 分钟」与「相邻两集播出日之差 × 0.85」取更早者，并封顶 7 天。**别把 `tmdb_next_air_date` 的 00:00 直接当终点**——命中那一轮刷新的 TMDB 里，`next_episode_to_air` 往往就是刚入库的这一集，日期已经在今天或昨天，直接当终点会让冷却永不触发。只拦 `cron` 触发，手动运行 / Seerr 点播 / 补源触发都不受限。**已完结只认 TMDB 的 `status ∈ {Ended, Canceled}`**（集数追平不算，避免 TMDB 集数滞后导致提前停摆）：跳过自动调度、列表标「已完结」、简介写「自动查询已停止，可手动运行」；手动跑一次若 TMDB 变回 `Returning Series` 会自动恢复。
- **精准匹配（`strict_title_match`，默认关）与文件身份校验（2026-11-15 修 issue #18）**：开关默认**关**——严格模式对片名写法过于挑剔（频道前缀、画质标签、中文集号写法稍有出入就判不匹配），漏掉正常资源的概率高于误入库，所以不作为默认值。开启后的判定口径：① 身份文本先**排除弱描述行**（`SUBSCRIPTION_STRICT_WEAK_RAW_PREFIXES`：简介/描述/介绍/剧情简介/主演…），再看 TMDB / 季集 / `第X季` 标记——顺序反了会让「简介里提到第二季」的行变成片名证据，把无关资源放进来；② `filter_subscription_manifest_files_by_strict_identity` 除了 TMDB 冲突，还要**独立校验视频文件 basename 里的剧名**（`完美世界.S01E14.mkv` 不能因为分享标题是《小城良方》就放行），只在文件名带明确集号时判断，纯集号命名（`S01E14.mkv`）不受影响；**没有 `tmdb_id` 也照常校验**（老逻辑是直接整体放行）。另有独立的**视频后缀白名单**（`runtime_files.VIDEO_EXTENSIONS`）：tv/movie 任务只收视频后缀，海报 JPG、NFO、字幕包这类带 `S01E01` 的非视频文件不进候选；无后缀条目不套白名单。**已知边界**：认不出「文件名写成正确片名、正文是别的剧」的视频，只能靠抽检。
- **运行记录取代文本日志时间轴**（2026-11-30）：订阅页原来只有一个「订阅日志」黑框——一条全局文本流，按「订阅开始/结束」切块分页、每页硬编码 1 块，不能搜索、不能按任务/级别/时间筛选，读日志时还每次全量解析整个文件与 events.jsonl，日志越大越慢。现在页面主体换成**运行记录**：`subscription_runs`（一次执行一条）+ `subscription_run_events`（每行日志一条事件），接口 `GET /subscription/runs`（keyset 分页 + 筛选）、`/runs/{id}`（摘要 + 阶段时间线 + 事件）、`/runs/{id}/events`（增量）、`/runs/{id}/raw`（该次运行的原始输出）。**埋点只有一处**：`write_subscription_log` 是订阅日志唯一出口，在那里按 `subscription_log_context_var` 里的 `run_id` 建运行 / 落事件，「订阅结束」按标签文字（执行成功 / 已中断 / 执行失败）收尾并算耗时，失败原因从最后一条 error 事件回捞——所以执行链路一行没改。文本日志照常写盘，降级成页面底部的「查看原始文本日志」兜底入口；页面不再拉 `/subscription/logs`（`tabs/subscription.js` 只发节流刷新信号），那个全量解析接口只在兜底弹窗里按需调用。**保留策略可配置**（`subscription_run_retention`：长期保留 / 保留最近 N 天，默认 30 天），由订阅调度器每天按策略清理一次（`POST /subscription/runs/retention` 保存、`POST /subscription/runs/cleanup` 预览与手动清理）；**不在每次运行收尾时清理**，否则「长期保留」会在跑完一次任务后被悄悄删掉。停在 `running` 超过 3 小时的记录按「异常中断」收口，避免进程被杀后列表永远转圈。列表每页 5 条、上一页/下一页走游标栈（与文件夹监控一致，不用 OFFSET 以免新记录插入时错行），页面标签跟随页码；翻到第 2 页以后不会被自动刷新弹回第 1 页。「清空记录」只删记录表（`scope=finished`，运行中的保留），不动文本日志，也不动网盘文件。
- **相关代码**：`app/routes/subscription.py`、`app/services/subscription.py`、`app/services/subscription_cross_copy_organize.py`、`app/services/subscription_cross_copy_progress.py`、`app/services/subscription_runs.py`；页面 `templates/partials/pages/subscription.html`、`static/js/modules/subscription/runs.js`
- **细节**：README 的「方案三 / 方案四」；磁力 / 电驴手动离线入库的实现说明用 `rg "磁力/电驴离线入库" docs/superpowers/handoff-archive.md` 定位

### Seerr 点播对接（servarr）
- **用途**：让 Seerr / Jellyseerr / Overseerr 把本面板当成 Radarr / Sonarr 服务器，家人的点播请求自动转成订阅任务（电影一部一任务、剧集按季拆多任务，provider 固定 115），立即触发一次全量搜索，之后与手动订阅完全同链路。剧集任务名带季号：该剧在 TMDB 有多个正季时为 `剧名 (年份) S03`，全剧只有 1 季才用 `剧名 (年份)`（判定按「这部剧有几季」，不按「本次请求建了几季」，因为 Seerr 是一季一次请求）。
- **入口**：Seerr 侧「设置 → Radarr / Sonarr」添加服务器（地址 = 面板地址，API Key = 设置页生成）；本侧入口是 `/api/v3/*` 端点。
- **会做**：18 个 Radarr/Sonarr v3 端点（system/status、qualityProfile、rootfolder、tag、languageprofile、movie 的 lookup/list/detail/add/update/delete、series 的 lookup/list/detail/add/update/delete、command 的 MoviesSearch/SeriesSearch、episode）；鉴权认 `X-Api-Key` / `Authorization: Bearer` / 网址参数 `?apikey=`；tvdbId 经 TMDB /find 转 tmdbId；Seerr 的「从 Radarr / Sonarr 中删除」会调 DELETE 并连带删该 tmdbId 的订阅任务（只按 tmdbId 精确匹配，不按名字模糊匹配）。
- **不会做**：不响应 Seerr 的「仅删除请求」——Seerr 删请求默认不调 Radarr/Sonarr，只有勾「从 Sonarr / Radarr 中删除」才会调本面板 DELETE，因此删请求不会删面板任务；不实现 queue / health / rescan 类端点（`POST /command` 只认检索命令，其余只回执不动作）；`GET /episode` 恒返回空列表（按季管订阅、不维护逐集清单）；不接 TVDB 直连；不管 Seerr 用户权限；不代理播放；不新建第二套任务存储。
- **落点**：电影任务 savepath = `servarr_movie_savepath`（空则回退 `servarr_default_savepath`），整理后是 `<电影目录>/片名 年份/`；剧集任务 savepath = `<servarr_tv_savepath>/剧名 (年份)`，整理后是 `<电视剧目录>/剧名 (年份)/Season NN/`。目录名必须过 `sanitize_115_folder_name`，不要在这里手拼字符串。
- **默认开跨盘补源**：点播建的订阅任务 `cross_copy_mode=fallback`、源取 `core.SUBSCRIPTION_CROSS_COPY_SOURCE_PROVIDERS`（当前夸克、阿里云盘），用户可在订阅页按任务关掉。
- **相关代码**：`app/routes/servarr.py`、`app/providers/tmdb.py`（find_tmdb_id_by_tvdb_id）；设置页「Seerr 与影视库 → Seerr 点播对接」的「点播接口 API Key / 电影保存目录 / 电视剧保存目录」
- **细节**：`docs/superpowers/plans/2026-10-24-servarr-seerr-api.md`

### Emby 兼容桥（emby-bridge）
- **用途**：让 Seerr（Jellyseerr）把影视库当成一台 Emby 服务器，**复用影视库已建好的媒体库索引判重**（库里已有什么片）。上游走同一套 Emby 协议：极影视（极空间媒体库服务）、Emby、Jellyfin 都能接；Seerr 本身能直连 Emby / Jellyfin / Plex，接它们主要是为了给推荐页与库存索引用，不必再让 Seerr 走桥。
- **入口**：Seerr 侧「设置 → 媒体服务器」添加 Emby 服务器（地址 = 面板地址，URL Base = `emby-bridge`，账号密码 = 影视库媒体库账号）；本侧入口是 `/emby-bridge/*` 端点，配置在设置页「Seerr 与影视库 → 影视库接入」。
- **多库口径**：桥只认**一个**上游（Seerr 一台服务器只能指一个地址），取 `media_libraries` 里第一个「启用且地址 / 账号 / 密码齐全」的库；其余库只参与面板自己的库存索引。`emby_bridge_enabled` 是桥的总开关，库卡片上的「参与库存索引」只管推荐页判重。
- **会做**：协议翻译（五个翻译点）——① 头改写：把 Seerr 的 `Authorization: MediaBrowser ...` 转成上游认的形式，**标准 `Authorization` 与 `X-Emby-Authorization` / `X-Emby-Token` 双发**（极影视只认后者，Jellyfin 12 只认前者）；② `/Auth/Keys` 本地实现（极影视没这接口，返回稳定伪 key 糊弄 Seerr）；③ 判重请求改写：`/Items?ids=` 改成 `/Users/{uid}/Items/{id}`（极影视忽略 ids 参数，不改判重必失败）；④ 媒体库列表补 `CollectionType`（极影视全 None，按库名补 movies/tvshows）；⑤ 来源白名单（默认只放内网）；⑥ **全库扫描代翻页**：Seerr 拉库内容只发一次 `/Items?Recursive=true&ParentId=...`（`StartIndex=0`，从不翻页、也不看 `TotalRecordCount`），而极影视单次返回有条数上限，直接透传会导致每个库只扫到前一批（真机表现：手动扫描几秒跑完、只有部分片子显示「可获得」）。桥对这类请求按 `Limit=1000` / `StartIndex` 循环拉全再合并返回；**游标按上游实际返回条数推进**（`cursor += len(items)`，上游把单页压到比 Limit 小时也不会跳过中间条目），带三重护栏（同页重复即停、已达 `TotalRecordCount`、页数上限 200 = 20 万条封顶），日志写「聚合库条目：上游 total / 实际取回 / 分页数」。token 用面板存的账号密码换取并缓存，401 单飞重登一次；转发用标准库 urllib，不新增依赖。⑦ **最近添加扫描顶替**：Seerr 的「最近添加扫描」固定请求 `/Users/{uid}/Items/Latest?Limit=12`，只判重最近 12 条、其余新片要等全量扫描才轮到（表现：手动存的电影有的绿有的不绿）。桥把 `Items/Latest` 改写成按 `DateCreated` 降序拉最近 `_LATEST_ITEMS_LIMIT`(500) 条，覆盖手动新存的片；缺 `ParentId` 时保持透传。
- **不会做**：不代理播放流；不做写操作（不建库、不删条目、不改影视库）；不替代你的媒体服务器（极影视 / Emby / Jellyfin 各管各的界面与播放）；**不管下载/补源**（Seerr 点片后仍走上面的 servarr 点播对接，桥只管判重）。
- **相关代码**：`app/routes/emby_bridge.py`、`app/services/emby_bridge.py`；设置页「Seerr 与影视库 → 影视库接入」的库列表（配置项 `media_libraries`，每项 `{id, name, type, upstream, username, password, enabled}`，类型支持 `jys` / `emby` / `jellyfin` / `fnos` 但协议层统一按 Emby 处理）+ 桥开关 `emby_bridge_enabled` / `emby_bridge_allow_public` / 刷新间隔 `jys_inventory_refresh_hours`。老配置的 `emby_bridge_upstream` / `_username` / `_password` 在**没有 `media_libraries` 键**时自动迁移成列表第一条（`normalize_media_libraries`，用户删空列表不会被复活），写盘后仍保留老字段只为回滚方便。库密码**不下发前端**（`build_public_settings_payload` 清空并给 `password_configured`），保存时密码留空按 `id` 沿用已保存的那份（`merge_settings_preserve_sensitive` 的 `_merge_media_library_secrets`）。其中登录 + 全库分页聚合（`_get_token` / `_aggregate_items`）同时被 `app/services/jys_inventory.py` 复用，给推荐页做库存判重；**访问自家 HTTPS 反代统一走 `http_utils.build_resilient_https_opener`**（`_urlopen`）：TLS 握手失败的地址会换下一个解析地址重试（域名同时有 A/AAAA 时 IPv6 死路很常见），并且 `SSLEOFError` / `RemoteDisconnected` 等连接类错误按瞬时错误重试 3 次；**自定义 handler 的 `https_open` 只传 `context`**（Python 3.12 起 `HTTPSHandler` 不再有 `_check_hostname`，3.9 那套写法会在镜像里 AttributeError）
- **上游兼容性（2026-12-07 实测 Jellyfin 12.4 与极影视）**：① 认证头必须写成 `MediaBrowser Client="x", Device="y"`——`MediaBrowser` 后面是**空格不是逗号**（老代码拼成 `MediaBrowser, Client=...`，极影视容忍，Jellyfin 12 直接 400 `Error processing request`，表现是「测试连通性永远失败」）；② Jellyfin 12 **只认**标准 `Authorization`（带 `Token="..."`），`X-Emby-*` 会 401 / 400，所以两个头都发，各自取自己认的；③ Jellyfin 默认不返回 `ProviderIds` 与 `Season.ChildCount`，库存两趟查询必须显式带 `Fields=ProviderIds` / `Fields=ChildCount`（极影视忽略这个参数）。`ProviderIds.Tmdb` 键名两边一致，判重不用转换。
- **细节**：`docs/superpowers/specs/2026-11-17-emby-bridge-for-seerr-design.md`（含实测协议偏差）

### 文件夹监控（folder monitor）
- **用途**：持续扫描网盘目录，为媒体文件生成 / 更新 `.strm`，并跟踪目录与文件的索引。
- **入口**：页面「文件夹监控」的监控卡片（运行、停止、定时、Webhook `POST /webhook/{任务名}`）；刮削页「扫描监控」按钮（`POST /monitor/scan`，局部指定目录）；CLI `monitor start|stop|list|logs`；油猴脚本「仅保存」模式走 `POST /webhook/save`（**必须注册在 `/webhook/{task_name}` 之前**）：只接受磁力、`savepath` 必填（115 相对路径）、鉴权与普通 Webhook 相同，不绑定监控任务、忽略延时、不刷新监控、不生成 STRM，资源任务 `extra.save_only=1` 且 `auto_refresh=false`。
- **会做**：按 savepath / sharetitle / 指定目录确定范围 → 扫描子树 → 写或清理 STRM → 更新文件索引与首层时间基线 → 变更同步（网盘变更事件、待补扫范围、运行记录）；命中「整段名字只有推广话术」的假视频（`.mkv` / `.mp4` / `.DOC` / …）时跳过、不生成 STRM，已有的本地 STRM 按过期清理删掉。
- **不会做**：**任何扫描（含「扫描监控」按钮、变更同步、Webhook、定时）都不再自动整理，只生成 / 同步 STRM**，不整理、不改名、不移动；任何扫描都不删非受管文件；接收夹任务不参与目录扫描。
- **相关代码**：`app/routes/monitor.py`、`app/services/monitor.py`、`app/services/monitor_changes.py`、`app/services/monitor_runs.py`、`app/services/strm_files.py`；页面 `templates/partials/pages/monitor_about.html`
- **细节**：`docs/superpowers/specs/2026-09-23-folder-monitor-workflow-design.md`、`2026-09-26-folder-receive-monitor-runtime-design.md`、`2026-09-23-folder-monitor-log-redesign.md`

### 接收夹（inbox，分类前的中转文件夹）
- **用途**：不想先挑分类时，先把磁力 / 转存 / 手动保存统一丢进来，由系统识别后再归类。
- **入口**：接收夹任务（`task_type=inbox`，**每个网盘一个**：内置的「接收」保留给 115，其他网盘在页面点「新增接收夹」各加一个；**类型由入口决定、弹窗里不再选**——「接收夹整理」列表的新增按钮进来就是接收夹，「文件夹监控任务列表」的新增按钮进来就是目录同步任务；新增时先选网盘，已被别的接收夹占用的网盘在列表里禁选；任务类型保存后不可改）的 Webhook（**只有 115 的接收夹能开**）、手动「立即整理并分发」、定时执行、离线下载完成回调、分享转存 / 离线任务完成后的自动触发（**按归属接收夹触发，不再全局扇出**）。
- **会做**：接收夹可挂在任意已配置网盘（任务上的 `provider`，默认 115）；**整理前先清接收夹根目录里的广告文件**（推广话术命名的假 mkv / 广告图 / 说明网页，删除进网盘回收站，避免每轮被当成待识别条目反复处理；`auto_scrape_options.delete_ad_files` 默认开，任务弹窗里显式关掉才保留；子目录里的广告仍由整理计划按 `delete_ad_files` 处理）；识别电影 / 剧集 → 按**接收夹任务自己的**整理选项整理 → 移动进**同盘**的电影 / 电视剧目标文件夹（目标是同盘远程路径，不再写死 115）；**仅当接收夹在 115 上、目标落在某个目录同步任务扫描范围内、并且搬运已回验落地时**，才为分发条目排独立的目录扫描任务刷新 STRM——115 的移动 / 改名接口只是「受理」，没确认落地就不排扫描、也不删接收夹源目录，条目留在接收夹等下一轮（详见 `conventions.md` 的「115 写操作按「受理 + 回验落地」处理」）；**同一部影视的多个条目/多个版本合并进同一个媒体文件夹**（文件夹撞名只保留一次改名、内容并进去；文件同名给后面的加 `(2)` 序号），某个条目自己的冲突只留它自己；**每个接收夹的状态、最近运行、最近接收统计、运行/中断、静默窗口互相独立**（同名相对路径如 `/接收` 在不同网盘不会串账）；识别扫不到条目时会按落盘宽限期重扫一次（默认 30 秒 / 每 10 秒 / 最多 3 次，与订阅链路一致）。
- **不会做**：不是强制流程（直接推送到分类监控目录的老用法继续有效）；自己不是扫描目录；**除 115 外的网盘只搬运、不生成 STRM（v1 不做跨盘分发 / 跨盘 STRM）**，也不能开 webhook（脚本上报的保存路径按 115 根目录解析）——弹窗里开关禁用、连「推送地址」整块一起收起，保存与配置归一化都会清掉 `webhook_enabled`，`/webhook/{任务名}` 也直接 400 拒绝；低置信度 / 重名冲突 / 搬运失败会留在接收夹并写明原因；目标目录里已存在同名文件、且不是同一批正在整理的源文件时仍按冲突留守（不主动改出副本）；**手工放进接收夹（网盘客户端 / 面板文件管理 / 其他工具）不会自动触发**，只能靠定时、手动「立即整理并分发」或 webhook；**接收夹任务当前一律不能删除**（不想用就把「启用本任务」关掉）；多季合集（`S01-S03`）**不自动拆分**，留在接收夹等人工处理；接收夹整理**不推送通知**（口径：通知只保留文件夹监控与订阅两条，结果只看监控日志与卡片状态）。
- **相关代码**：`app/services/quick_import.py`、`app/routes/scraper.py`（快捷导入入口）
- **细节**：`docs/superpowers/specs/2026-09-23-folder-monitor-workflow-design.md` §3.4、`2026-09-26-folder-receive-monitor-runtime-design.md`

### 目录树同步（tree）
- **用途**：媒体库很大、更新不频繁时，用官方「导出目录树」一次性生成 STRM，规避风控。
- **入口**：页面「目录树同步」；`/tree/...`；CLI `tree run|full|list|...`。
- **会做**：调用官方导出接口（树文件放网盘根目录、同名旧树自动替换）→ 对比 sha1 → 增量或全量生成 `.strm`。
- **不会做**：不做实时监控（新增内容靠文件夹监控）；不整理、不改名、不移动网盘文件。
- **相关代码**：`app/routes/tree.py`、`app/services/tree.py`；页面 `templates/partials/pages/task.html`

### 文件管理（scraper）
- **用途**：网盘文件浏览 + 常用文件操作（复制 / 移动 / 重命名 / 删除 / 新建文件夹 / 创建分享）+ TMDB 识别绑定 + 批量重命名，让文件名符合播放器与刮削器预期。跨网盘复制也从这里发起（复制 → 切到目标网盘 → 跨网盘粘贴），支持一次选多个文件和整个文件夹。**跨网盘只支持复制，不提供移动**：移动要删源文件，跨盘删源出错无法回滚，所以跨盘时「移动」按钮置灰并提示改用复制（待移动清单可一键转成待复制）；同盘移动不受影响。接口层 `/scraper/{provider}/move` 也会校验 `source_provider`，不一致直接 400，防止脚本绕过前端。
- **入口**：页面「文件管理」（模块名仍是 `scraper`，路由不变）；`/scraper/...`；`/cross_copy/...`；CLI `scrape ...`（含批量偏好设置）。
- **勾选栏**（勾选条目后出现的操作条）：常驻七个按钮 `选区 · 重命名 · 复制 · 移动 · 删除 · 整理 · 更多`，桌面显示全称，**手机（≤760px）换成两个字短标签（选区/移动/整理）并用 flex 均分挤在**一行**——不许再退回 `auto-fit` 网格（网格每列最小 3.6rem，七列 400px+，必然折两排）；320~344px 再收一档字号内边距。只有预览态多出「生成预览 / 修改绑定 / 退出预览 / 执行重命名」时才允许折行兜底。容器上不能出现任何 overflow 裁剪，「更多」下拉要能溢出到列表上方。
- **会做**：浏览多网盘目录、单个或批量识别（规则识别，可选 AI 候选兜底）、生成命名预览 → 确认执行 → 生成刮削任务并可回滚；115 的批量改名 / 移动会先等「受理结果回验落地」再按成功收尾监控同步事件（未确认落地时事件转 `needs_reconcile` 兜底重试，不判死）；跨网盘粘贴时先查能力矩阵，再弹确认框写明「先下载到本地暂存再上传、大文件慢、秒传命中只下载」，文件夹会额外提示逐个文件复制；**查重**：勾选一至多个条目（文件夹扫这个文件夹、文件扫它所在目录，同一个目录只扫一次，最多 20 处），再点勾选栏「更多 → 查重」，扫这些目录（每处含 4 层子目录）找「同一集/同一部电影存了两份以上」，按 SHA1 是否相同分两档——`exact`（同一份文件换了名字，可一键清理）与 `episode`（同集不同版本，默认一个都不勾，需人工确认），另给「同一部剧存在两个不同命名目录」的提示。结果是**独占模式**（页面加 `is-duplicates-mode`，文件列表 / 勾选栏 / 面包屑收起，查重结果吃满面板高度，头部「退出查重」回列表），分组键带目标 cid，不同目标下相同相对路径的剧不会串成一组。只读扫描，删除复用文件管理删除通道（115 进回收站）。**分享**：勾选一至多个条目后「更多 → 分享」，把选中的文件 / 文件夹打包成**一个**链接。有效期档位与提取码规则全部由后端 `share_options` 下发，前端不硬编码：115 是 1/3/5/7/15 天 / 长期，且**不允许取消访问码**（只给「随机 / 自定义」）；夸克是 1/7/30 天 / 长期，支持「不要提取码」（无码即公开链接 `url_type=1`，带码即私密链接）。随机提取码由后端生成 4 位、不留本地记录，历史分享去网盘网页端看。**「带上影视信息」开关默认关闭**：打开后 `POST /scraper/{provider}/share/inspect` 会猜片名 / 年份 / 类型（有 `[tmdbid-xxx]` 标记就直接解析），并**实扫目录数集数**（最多 2 层 / 40 个目录 / 3000 个文件，能给出「缺 E05」），也可以手动搜 TMDB 绑定；这些信息只出现在弹窗和复制文案里，**不改网盘上的名字**（两家都不允许自定义分享标题）。
- **不会做**：不生成 STRM（改完由变更同步刷新播放文件）；页面操作必须先出预览再确认（自动整理链路除外，见文件夹监控 / 接收夹）；**不把已经落成 `剧名/Season NN/` 的内容再套一层媒体文件夹**（选中的是季目录、父目录名就是这部剧时就地整理，详见 `conventions.md` 的「整理锚点」）；跨网盘**移动**不支持文件夹，也不删源。**创建分享是只读操作**：不改文件、不删源、不产生 STRM / 监控事件，本地也不存分享记录；后台没有「我的分享 / 取消分享」管理入口（要撤分享去网盘网页端），接口里的删除分享只用于「建好了却没取到链接」的自动回滚。
- **相关代码**：`app/routes/scraper.py`、`app/services/scraper.py`、`app/services/duplicate_scan.py`、`app/services/ai_match.py`、`app/services/cross_cloud_copy.py`、`app/services/cross_cloud_copy_folder.py`、`app/services/cross_copy_jobs.py`；页面 `templates/partials/pages/scraper.html`、`static/js/modules/scraper/duplicates.js`、`static/js/modules/scraper/share.js`、弹窗 `templates/partials/modals/cross_copy.html`

### 参数配置（settings）
- **用途**：全局配置与运维入口：认证、签到、通知、代理、安全、AI、版本。
- **入口**：页面「参数配置」；`/get_settings`、`/save_settings`、`/settings/...`。
- **分区**：8 个（网盘与账号 / 通知推送 / 网络代理 / **STRM 设置** / **Seerr 与影视库** / 资源来源与订阅 / 元数据与识别 / 账号与存储）。**STRM 设置在 0.16.9 从原来的「播放与点播」拆出**，只放对外访问地址、限频/缓存与扫描后缀；Seerr 点播与影视库接入同属另一个分区。**影视库接入是库列表**（0.16.23 起）：卡片由 JS 渲染（`renderMediaLibraries` / `addMediaLibrary` / `removeMediaLibrary` / `testMediaLibrary`），新增库在保存前就能测试；一级界面只留字段名，长说明一律收进字段旁的 `i`（`showHelp` / `showHelpHtml`），不要再往页面上平铺大段文案。
- **会做**：网盘认证（115 扫码或手动 Cookie、阿里云盘网页版扫码登录 / 手动 refresh_token（官方 OAuth 接口保留备用）、其余 Cookie / 凭证）、Cookie 体检与凭证复制、115 每日签到开关与手动签到、企业微信通知（四个场景开关：订阅更新成功、文件夹监控生成成功、跨盘复制按任务来源分订阅补源/手动复制；渠道配置共用，场景开关互不影响）、TG 代理与 PanSou / AI 连通测试、后台安全（登录密码、全局 `webhook_secret`）、本地暂存目录管理（单个容器内目录 `cross_copy_temp_dir`，空 = 默认 `/app/config/cross_copy_tmp`；保存前探测存在/可写/剩余空间；旧版「位置列表」配置读取时一次性迁移）、**夸克中转残留清理（`cross_copy_staging_retention_days`，0 = 关，默认 7 天；清理动作由 `cross_copy_staging_cleanup` 后台定时器执行，设置页只负责保存天数）**、**敏感项按需查看/复制**（`GET /settings/secret/{key}`，受登录鉴权）：`/get_settings` 仍不下发敏感明文，`read_sensitive_setting` 只放行 `_get_sensitive_keys()` 白名单及结构化 `media_library_password`（带 `library_id`）；`password` / `pansou_token` 已哈希或内部派生不可回显（403）；设置页密钥输入框统一 `type=password` + 显示/复制按钮，管理密码只可重设，页面顶部 `#settings-unsaved-hint` 提示未保存修改、**跨盘复制并发可调**（`cross_copy_max_concurrent` 默认 3、`cross_copy_download_parallel` 默认 4，范围 1–8，保存即调用 `apply_cross_copy_runtime_config` 生效并补派发排队任务；老配置缺键时回退环境变量）。
- **不会做**：不改任务、不动网盘文件、不生成 STRM；换暂存目录只改配置，不碰磁盘上的实际文件。
- **路径输入走选择器**：Seerr 电影 / 电视剧点播保存目录、磁力中转目录（`magnet_staging_root`）、各网盘「常用目录」都有「选择目录」按钮，复用文件夹监控的目录选择弹窗（`openMonitorFolderModal` 回调模式），回传不带挂载前缀的相对路径；手填入口保留，但不再要求用户自己记路径。
- **相关代码**：`app/routes/settings.py`、`app/services/sign115.py`、`app/services/notify.py`、`app/services/local_storage.py`；页面 `templates/partials/pages/settings.html`

### 播放代理（STRM 网关）
- **用途**：播放器点开 `.strm` 时，把请求换成可播放的真实地址。
- **入口**：`/strm/proxy`、`/strm/relay`（由生成的 `.strm` 内容调用）；`/strm/orphan-metadata/*` 处理刮削残留目录。
- **会做**：按 pick_code 解析 115 下载地址（RSA 加密协议，带缓存与地址刷新）、中转或重定向，兼容 Range 请求。加密取链逻辑已下沉到 `app/providers/pan115_downurl.py`，本模块只保留薄封装，跨盘复制等 provider 侧调用复用同一套实现。
- **不会做**：不管目录结构、不判断媒体是否合法、不写 STRM 文件。
- **相关代码**：`app/routes/strm.py`

### 登录与页面外壳
- **用途**：登录鉴权、页面外壳与油猴脚本分发。
- **入口**：`/login`、`/logout`、`/`；`/userscript/magnet-helper.user.js`。
- **会做**：会话鉴权（未登录跳登录页）、渲染单页外壳并内联各页面模板、SSE 状态推送（`/events`、`/status-summary`）。
- **不会做**：不承载业务逻辑；业务接口都在各自路由模块。
- **相关代码**：`app/routes/pages.py`、`app/routes/events.py`

## 二、代码索引（文件 → 职责）

### 路由（HTTP 接口层）`app/routes/`

| 文件 | 职责 |
| --- | --- |
| `app/routes/pages.py` | 登录 / 登出、会话鉴权、主页面渲染、油猴脚本下载 |
| `app/routes/settings.py` | 配置读写、敏感项按需查看（`GET /settings/secret/{key}`，白名单 + 密码不可回显）、跨盘并发保存即生效（`apply_cross_copy_runtime_config`）、Cookie 体检、TG 代理 / PanSou / 通知 / AI 连通测试、115 扫码登录、阿里云盘网页版扫码登录（`/settings/providers/aliyun/qrcode/*`，保存网页会话 refresh_token）、阿里官方 OAuth 备用接口、签到、provider 列表与凭证复制 |
| `app/routes/resource.py` | 资源中心全部接口：频道同步与分类、文本预览导入、ED2K 解析、导入任务增删查（含跨盘保存目标校验 `target_provider`）、网盘浏览 |
| `app/routes/recommendation.py` | 资源推荐状态与想看清单 |
| `app/routes/scraper.py` | 网盘文件浏览 / 改名 / 移动 / 复制 / 删除 / 创建分享、分享前的影视信息嗅探、批量识别与命名计划、刮削任务创建与回滚、接收夹快捷导入触发 |
| `app/routes/monitor.py` | 监控 Webhook 接收与签名校验（含仅保存 `POST /webhook/save`，先于 `/webhook/{task_name}` 注册）、任务增删改、手动与指定目录扫描、运行记录（详情 / 重试 / 取消 / 清理）、日志、油猴任务列表 |
| `app/routes/subscription.py` | 订阅任务增删改、手动开始（含磁力 / 电驴链接注入，支持一次提交多条 `links`）、剧集台账、进度重建 |
| `app/routes/tree.py` | 目录树任务增删改、运行 / 全量重写、全量同步、任务与日志查询 |
| `app/routes/tmdb.py` | TMDB 搜索 / 详情 / 类型 / 排行榜 / discover 接口 |
| `app/routes/strm.py` | 播放代理（`/strm/proxy`、`/strm/relay`）与孤儿刮削元数据清理 |
| `app/routes/events.py` | SSE 状态推送 `/events` 与 `/status-summary` |
| `app/routes/cross_copy.py` | 跨盘复制：源×目标能力矩阵、任务增查、取消 / 暂停 / 继续 / 重试、清除记录（批量 + 单条） |
| `app/routes/servarr.py` | Radarr/Sonarr v3 兼容层（Seerr 点播对接）：静态系统信息、电影/剧集查询与点播增删，X-Api-Key 鉴权，转订阅任务 |

### 服务（业务逻辑层）`app/services/`

| 文件 | 职责 |
| --- | --- |
| `app/services/monitor.py` | 文件夹监控扫描主流程：范围判定、STRM 生成 / 清理、索引与首层基线、触发来源分支 |
| `app/services/monitor_changes.py` | 网盘变更事件同步：精准更新 STRM、待补扫范围、事件状态流转 |
| `app/services/monitor_runs.py` | 监控运行记录的结构化生命周期（run / event / 父子链路 / 保留清理） |
| `app/services/strm_files.py` | 受管 STRM 文件读写删除、空目录清理、孤儿元数据目录判定 |
| `app/services/quick_import.py` | 接收夹：清广告 → 识别 → 整理 → 分发到同盘目标文件夹（仅 115 命中扫描范围才刷 STRM） |
| `app/services/duplicate_scan.py` | 媒体库查重：多目标目录 BFS 扫描（每目标最多 4 层，分组键带目标 cid 防串组）+ 季集解析分组 + SHA1 判「同一份文件」+ 建议保留项；删除前做「每组至少留一份 / 只删视频 / 不认伪造 id」三道校验，删除复用 `delete_scraper_entries` |
| `app/services/tree.py` | 目录树 TXT → STRM 生成与增量对比 |
| `app/services/scraper.py` | 刮削核心：识别、命名计划、批量作业执行与回滚 |
| `app/services/ai_match.py` | OpenAI 兼容大模型辅助识别（关键词生成 + 候选选择，带缓存 / 重试 / 用量统计） |
| `app/services/jys_inventory.py` | 影视库库存索引（多库）：复用 emby_bridge 登录+分页拉全库（页大小 300，公网 HTTPS 反代下大响应体易被掐断），抽取带 TMDB ID 的单体（过滤 BoxSet/Folder），**按库**全量重建 `jys_inventory` / `jys_inventory_season`（两表主键都带 `library_id`，老单库表在 `db.ensure_db` 里重建迁移，老行归 `library_id=''` 由首次刷新替换）；逐库独立刷新，**单库失败只保留该库旧数据、不影响其他库**；一个媒体库都没拉到就拒绝重建该库（否则先删后插会把索引清空）；配置里删掉的库，下次成功刷新时清掉它的库存行；后台按设置页配置的间隔刷新（`jys_inventory_refresh_hours`，1–720 小时，默认 24；调度器每分钟看一次时间，改完最多一分钟生效，手动刷新会重置计时）+ 手动刷新端点；供资源推荐页「已有」判重（**任一库有就算已有**，季号取并集、同季集数取最大值，返回命中的库名；只按 TMDB ID 精确匹配；**NFO 没有 tmdb 编号时影视库不会联网识别，条目上没有 ID 就等于认不出**，接入说明里已提醒）。TLS/超时错误翻成可照做排查的中文提示。**飞牛影视没有 Emby 兼容层（私有 API），不在这里支持** |
| `app/services/resource.py` | 资源导入任务执行（磁力离线、网盘转存 / 接收 / 保存）；跨盘保存先落 `submitted` + `extra.cross_copy_job_ids` 再入队跨盘任务，取消联动取消关联跨盘任务 |
| `app/services/subscription.py` | 订阅编排入口，聚合下列订阅子模块 |
| `app/services/subscription_runner.py` | 订阅队列调度与并发控制（支持一次追加多条手动候选、只触发一次调度） |
| `app/services/subscription_task_runner.py` | 单个订阅任务的一次完整执行；跨盘补源的「缺不缺 + 触发注册」也在这里（`_subscription_cross_copy_needed`） |
| `app/services/subscription_episode.py` | 剧集 / 集数识别与台账证据 |
| `app/services/subscription_share_selection.py` | 分享内容筛选（剧集 / 标题 / 质量） |
| `app/services/subscription_share_runtime.py` | 分享浏览与转存运行时 |
| `app/services/subscription_state.py` | 订阅状态与追更进度持久化 |
| `app/services/subscription_runs.py` | 订阅运行记录：一次执行一条 `subscription_runs` + 事件流 `subscription_run_events`。`write_subscription_log` 是订阅日志唯一出口，在那里按上下文 `run_id` 建运行 / 落事件 / 「订阅结束」收尾；列表走 keyset 分页 + 任务/状态/时间/关键词筛选，详情给阶段时间线与计数；列表每页 5 条（游标栈翻页）；保留策略存 `subscription_run_retention`，订阅调度器每天清理一次、长期保留时不清理，运行中超 3 小时按异常中断收口。**写入失败不打断订阅主流程**，文本日志照常落盘仅作兜底 |
| `app/services/subscription_offline_cleanup.py` | 离线导入未命中文件的保留与到期清理 |
| `app/services/notify.py` | 企业微信通知（机器人 Webhook / 自建应用两通道）：订阅成功 / 监控成功 / 跨盘复制（按任务来源分开关）三个推送场景，渠道就绪检查 `notify_channel_ready` 与场景开关解耦；**订阅补源成功并入订阅成功那一条**（`push_cross_copy_subscription_notification`，文案同「订阅更新成功」，多一行「来源：跨盘补源（夸克 → 115）」，集数去重与同盘导入共用 `notification_dedupe` 表）；`subscription_cross_copy_notify_merged(cfg)` 是两个开关都开才合并的判据；**应用模式支持自定义 API 反向代理地址**（`notify_wecom_app_api_base`，空=直连 qyapi.weixin.qq.com；用于企业可信 IP 场景，`_resolve_wecom_api_base` 校验非法值时直接报错不静默回落）；errcode 60020 报错里直接给出「加可信 IP / 填反代地址」的处理路径 |
| `app/services/sign115.py` | 115 每日签到 |
| `app/services/cross_cloud_copy.py` | 跨盘复制引擎（P0-B）：源直链下载（并行分段，`CROSS_COPY_DOWNLOAD_PARALLEL`，落盘后顺序算哈希）+ 同步 SHA1/MD5 + 内存/磁盘双通道 + 目标秒传/分片上传 + 取消/暂停/换链重试/幂等/孤儿清理；零流量路径（源端已知哈希 + 惰性 sink，秒传命中不下载）与断点续传管道（resume 状态就地更新 + on_resume_update 上报 + 失败/暂停保留临时文件） |
| `app/services/cross_cloud_copy_folder.py` | 整文件夹跨盘复制：BFS 递归建清单（上限 2000 文件 / 20 层，超限拒绝）、目标端逐级建目录、字节加权进度、单文件失败继续并汇总 partial |
| `app/services/media_hash_cache.py` | 文件哈希备忘录（media_hash_cache）：按 (provider, file_id) 沉淀已确认的 SHA1，查缓存校验 size、30 天过期，供跨盘复制复用零流量秒传；缓存故障不影响复制主流程 |
| `app/services/local_storage.py` | 本地暂存目录管理：容器内路径归一化、默认目录（config 卷下 `cross_copy_tmp`）、旧位置列表配置迁移、目录可用性探测、暂存目录解析、磁盘空间预检；挂载点枚举（解析 `/proc/mounts`，区分「真实挂载盘 / 容器可写层」）、候选目录列表、受控建目录（只允许在已挂载盘里建，防止把宿主机路径建成容器层目录） |
| `app/services/cross_copy_resume.py` | 跨盘复制断点续传状态管理：运行前校验（临时文件在/前缀完整/复探源哈希防旧内容上传）、全新骨架构造、可继承性判断、落库净化（深拷贝并剔除 on_part_done 等运行时字段，保证状态可 JSON 序列化）、作废与孤儿清理联动 |
| `app/services/cross_copy_staging_cleanup.py` | 夸克中转目录残留自动清理：定时（默认 1800 秒）扫 `${CROSS_COPY_STAGING_ROOT}` 下每个任务目录，按「条目修改时间早于 `cross_copy_staging_retention_days` 天」判定过期，只删过期条目、只删确认为空的目录，任务根目录与 `cid=="0"` 受保护；**运行中任务的条目一律不删**（先查 `cross_copy_jobs` 的活跃任务做保护集，查不到就整轮跳过）；删除是移进夸克回收站，配额不会立即释放；开关就是 `cross_copy_staging_retention_days`（设 0 = 关闭，默认 7 天） |
| `app/services/subscription_cross_copy_organize.py` | 订阅补源「入库后整理」定时器：捞 `organize_state='pending'` 且已过防抖窗口（90 秒）的任务 → 按（目标网盘 + 目标目录 + 订阅任务名）成组 → 沿用该订阅任务的「入库后整理」开关，调刮削命名计划**原地改名** → 把结果写回 `organize_*`。复制收口只打标记，真正的改名叫这里做（刮削任务最长几分钟，塞进复制收口会占死并发名额）；`locate_subscription_imported_files` 也从 runner 上移到这里 |
| `app/services/cross_copy_jobs.py` | 跨盘复制任务表（cross_copy_jobs）：创建 / 状态机 / 取消 / 暂停 / 继续 / 重试 / 启动恢复 / 进度上报 / 完成失败通知（按 origin 选订阅补源/手动开关）/ 记录清除与自动裁剪 / 断点续传生命周期（骨架落库、终态保底、成功清除）；**暂停是协作式：暂停信号经 `cancel_check` 闭包抛 `CrossCloudCopyPaused`，与取消共用同一检查点，暂停收口保留断点置 `paused`、继续时从断点续传；`paused` 不在 ACTIVE/TERMINAL 里，重启后保持暂停不自动续跑**；**复制成功（单文件与整包文件夹、订阅补源与手动复制统一口径）按落点触发监控扫描生成 STRM（`trigger_cross_copy_monitor_refresh`，非 115 / 无监控目录内部跳过）**；**订阅补源单文件任务复制成功时顺手把 `organize_state` 标成 `pending`（同一条 UPDATE），真正的改名交给 `subscription_cross_copy_organize` 的定时器**；**订阅补源任务（含整包文件夹）成功时同一条 UPDATE 打 `progress_state='pending'`，进度回写交给 `subscription_cross_copy_progress`**；**订阅补源成功不再逐文件发「跨盘复制完成」（`subscription_cross_copy_notify_merged` 为真时跳过），由进度回写成组发一条订阅通知；失败与手动复制照旧逐条发**；重试会清空这两个标记；**`origin=resource_share` 为资源中心跨盘保存**：单文件复制成功/跳过按 `cross_copy_delete_source_after` 删中转副本、整包文件夹 completed 才删中转文件夹，全部同 `origin_ref=resource:<job_id>` 任务到终态后由 `_sync_resource_share_origin_job` 回写资源任务（全成功 completed + 删空中转文件夹 / 接收夹登记 quick import，有失败或 folder partial → failed 引导重试；手动取消文案不覆盖），通知 `trigger_label` 归为「资源转存」 |
| `app/services/subscription_cross_copy_progress.py` | 订阅补源「回写进度」定时器：捞 `progress_state='pending'` 且已过防抖窗口（30 秒）的任务 → 按订阅任务名成组 → 从落地文件名解析集数（复用订阅侧识别器）→ 一次写回 `subscription_task_state` 的 `last_episode`（与已有进度取 max，不后退）/ `matched_resource_title` / `last_success_at` / detail / stats。补源是旁路，没有它界面「最近命中 / 追更进度」会停在同盘导入的旧值；订阅任务正在跑时放回 `pending` 等下一轮。**写回后再发一条「订阅更新成功」**（`push_cross_copy_subscription_notification`，两个开关都开才发），所以补 5 集只收到 1 条汇总而不是 5 条搬运消息。攒批两道闸（`collect_notify_batch`）：该任务还有 pending/running 补源任务就先不发（跨盘一集几分钟、全局并发 2，兄弟任务不会同时完成）；发时按 `stats.cross_copy_notified_at` + `cross_copy_notified_job_id` 复合游标把上次通知之后完成的全部任务聚合起来（只用 id 会漏掉「重试后 id 不变、完成时间变晚」的那种）；游标缺失时只回溯 24 小时，不补发历史。通知失败不影响已写回的进度 |
| `app/services/subscription_cross_copy.py` | 订阅跨盘补源：按源网盘（`source_provider`：夸克 / 阿里云盘）分享候选 → 转存各自中转目录 → 注册复制任务（save_first + 去重）；**落点直接复用订阅导入的目录函数**（`core.build_subscription_movie_savepath` / `build_subscription_tv_savepath`，见 `_cross_copy_target_savepath`），不在这里另拼字符串；`split_cross_copy_sources` 负责区分「已接通/未接通」的源网盘，供主链路写跳过日志；**转存前先扫分享，只转存缺的集**（`_scan_share_media_files` + `_dedupe_episode_files`，2026-10-22；无缺集时一次转存都不发、连中转目录都不建，扫不动才退回整包）；**转存后必须等异步任务落地再列目录**（夸克 `provider.wait_share_save`；阿里同步转存无此方法时走短窗口轮询，2026-10-22 真机排查）；**按集筛缺覆盖「整季文件夹」和「散文件」两条路**（`_expand_staged_folder_media_files` + `_select_missing_episode_files`，判缺优先用 `existing_episodes` 集集合——能识别中间缺集，不传才退回比 `last_episode`；同一轮内按集去重，认不出集数的文件不复制）；`cleanup_staging_empty_folders` 在每轮注册后清中转目录的空文件夹（DFS 倒序、只删确认为空的、任务根与 `cid=="0"` 受保护）；由 `run_subscription_task` 主链路调用，各源候选由 `subscription.find_subscription_cross_copy_candidates(task, source_provider=...)` 搜出；`_stage_share_to_quark` 已泛化为 provider 通用转存（保留旧名兼容补丁），`selected_entries=...` 供资源中心跨盘保存复用（传入勾选清单时直接按清单转存、不扫分享根，保留 `fid_token/parent_id`） |

### 网盘与外部 provider `app/providers/`

| 文件 | 职责 |
| --- | --- |
| `app/providers/base.py` | `CloudProvider` 抽象基类：统一接口、限流、Cookie 存取、上传抽象（UploadSink/UploadResult/UploadError） |
| `app/providers/registry.py` | provider 注册表：按名称 / link_type 查找、启用状态管理 |
| `app/providers/common.py` | provider 共用小工具 |
| `app/providers/pan115.py` | 115 网盘实现（目录、转存、离线、下载地址解析配合、写操作受理重试与落地回验、创建分享：`share/send` + `share/updateshare` 两步、上传/秒传：initupload + OSS 分片） |
| `app/providers/pan115_cipher.py` | 115 上传协议加密封装：纯 Python AES-128-CBC + LZ4 解压 + 载荷编解码（零第三方依赖） |
| `app/providers/pan115_downurl.py` | 115 大文件取链：RSA + XXTEA 加密的 `app/chrome/downurl` 通道（普通取链遇 50028 时回退），从 `routes/strm.py` 下沉 |
| `app/providers/pan115_qr.py` | 115 扫码登录（客户端 / 设备选择；非官方接口，失败时可回退手动 Cookie） |
| `app/providers/quark.py` | 夸克网盘实现（目录、分享解析/转存、写操作、创建分享：`share` 建 + `share/mypage/detail` 回查链接、下载直链、上传/秒传：md5+sha1 双哈希 + OSS 分片） |
| `app/providers/tianyi.py` | 天翼云盘实现 |
| `app/providers/pan123.py` | 123 云盘实现 |
| `app/providers/aliyun.py` | 阿里云盘实现（**双模式**：开放平台 access_token 走 openapi.alipan.com `/adrive/v1.0/openFile/*`，网页会话 refresh_token 走 api.alipan.com；目录、分享解析/转存（仅网页模式）、写操作、上传/秒传：pre_hash + content_hash + proof_code + 10MB 分片；凭证变化后 `reset_auth_cache()` 清缓存） |
| `app/providers/aliyun_oauth.py` | 阿里云盘官方 OAuth 备用能力（PKCE 扫码，无 AppSecret；scope 含 file:all:read/write）+ `is_aliyun_access_token` 凭证形态判断（JWT=access_token，其余=网页 refresh_token） |
| `app/providers/aliyun_qr.py` | 阿里云盘**网页版扫码登录**（passport newlogin 内部接口 `generate.do` / `query.do`，解码 `bizExt` 取 refresh_token，支持分享转存；`passport.alipan.com` 失败回退 `passport.aliyundrive.com`；非官方接口，失败可回退手动粘贴）。二维码由 `app/qr_svg.py` 纯 Python 生成内联 SVG |
| `app/providers/pansou.py` | PanSou 盘搜聚合 |
| `app/providers/tmdb.py` | TMDB API 客户端 |
| `app/providers/discovery_base.py` | 发现型 provider 抽象基类（自定义渠道继承即可） |
| `app/providers/discovery_registry.py` | 发现型 provider 注册表与内置实现 |

### 页面模板 `templates/partials/pages/`

| 文件 | 对应界面 |
| --- | --- |
| `templates/partials/pages/resource.html` | 资源中心 |
| `templates/partials/pages/recommendation.html` | 资源推荐 |
| `templates/partials/pages/subscription.html` | 影视订阅 |
| `templates/partials/pages/scraper.html` | 文件管理（含「扫描监控」按钮） |
| `templates/partials/pages/monitor_about.html` | 文件夹监控 + 关于（含「支持这个项目」赞赏区块，二维码图片放 `static/img/sponsor-wechat.jpg`、可选的 `sponsor-alipay.jpg`；文件名必须全小写，模板会先试 `.jpg` 再退回 `.png`） |
| `templates/partials/pages/task.html` | 目录树同步 |
| `templates/partials/pages/settings.html` | 参数配置 |

页面外壳（导航、主题）在 `templates/index.html`，登录页在 `templates/login.html`。

## 三、维护规则

| 你改了什么 | 必须同步更新 |
| --- | --- |
| 新增 / 删除 / 改名 路由、服务、provider 文件或页面模板 | 本文档第二节对应表格，必要时补第一节模块条目（`tests/test_modules_doc.py` 会强制） |
| 模块的「会做 / 不会做」边界变了（新增触发入口、新增自动行为等） | 本文档该模块条目；若属于长期口径，同时写进 `conventions.md` |
| 完成重要功能或重要修复 | `docs/superpowers/handoff.md` 追加一行，并运行 `scripts/rotate_handoff.py` |
| 发布新版本 | `version.json`、`CHANGELOG.md`、`README.md`、`state.md` 一起对齐 |
| 当前状态 / 待办变化 | `state.md` |

校验命令：`scripts/check.sh tests.test_modules_doc`（等价的原始命令是 `.venv/bin/python -m unittest tests.test_modules_doc -v`；全量测试里也会跑到）。

工具约定（`AGENTS.md` 是本机文件、不入库，所以把常用约定同步在这里）：

- 检索 `handoff-archive.md` / `handoff.md` / `CHANGELOG.md` 这类「一行一条超长记录」的文件时加 `--max-columns`：
  `rg -n --max-columns 300 "关键词" docs/superpowers/handoff-archive.md`。
  不加参数时一次 `rg "订阅" docs/superpowers/handoff-archive.md` 会吐出约 30 KB，加了只剩约 1.5 KB。
- 本地验证统一走 `scripts/check.sh`（编译 + 改动 JS 的 `node --check` + 指定测试或 `--all` + `handoff.md` 体积预算 + `git diff --check`），用法见脚本头部注释。
  `handoff.md` 是「每个会话开头都要读」的文件，超过 32768 字节即判定失败，提示运行 `scripts/rotate_handoff.py`；预算可用环境变量 `HANDOFF_BUDGET_BYTES` 覆盖。
