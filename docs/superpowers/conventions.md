# 项目稳定约定（架构不变量与已知坑）

> 这里只放**长期不变**的内容：架构约束、容易写反的产品口径、反复踩到的坑。
> 目的是一次写清楚，避免每个会话重新推导一遍。
> 与代码冲突时以代码为准；`version.json` 是版本号的唯一真源。
> 变动频率高的“现在是什么状态”写在 `docs/superpowers/state.md`。

## 架构不变量

- **单体应用**：FastAPI 单容器，内嵌 SQLite，自带前端，不拆微服务、不引 ORM/DAO 层。
- **共享状态中心**：`app/core.py` 是模块级共享状态中心（`task_status`、`monitor_status`、`subscription_status`、各队列等），路由统一 `from ..core import *`。改状态前先确认是不是这里定义的。
- **请求链路**：`main.py` → `app/main.py` → `app/core.py` → `app/routes/*` → `app/services/*` → `app/providers/*`。定位问题时按这条链走。
- **后台任务**：`app/background.py:73` 的 `submit_background(job_factory, ...)` 把长任务丢到独立线程的事件循环；不要在请求协程里直接跑长任务，也不要占用共享后台循环做慢请求。
- **协程里禁止同步 I/O**：`urllib` / `requests` / `sqlite` / `time.sleep` 这类同步调用只要出现在 `async def` 里，就会按住 uvicorn 主事件循环，**整站一起转圈**（连 `/login` 和静态文件都不响应），而且表象很像网络/DNS/代理问题，极难往代码上想。一律 `await asyncio.to_thread(...)`，长任务走 `submit_background`。2026-11-30 实例：`jys_inventory_watcher` 直接调同步 `refresh_jys_inventory()`（单页读超时 120s + 重试 3 次），容器启动 60 秒后必卡死数分钟；`emby_bridge.handle` 的非全库转发、401 重登同样同步。排查手段：`py-spy dump --pid 1` 看 `MainThread` 停在哪个 `SSLSocket.read`。
- **provider 注册**：provider 通过 `app/providers/registry.py:10` 的 `register()` 自注册，`app/core.py` 底部 import 触发。新增网盘要同时补注册、能力声明和前端 provider 列表。
- **命名约定**：`normalize_*` 负责校验/归一化入参，`build_*` 负责构造响应，保持这个分工。
- **网盘路径输入必须有选择器**：设置页 / 弹窗里凡是让用户填「115 或某网盘目录」的地方，都要给「选择目录」按钮，复用文件夹监控那套目录弹窗（`openMonitorFolderModal('', provider, { onPick })` 回调模式，回传 `relative_path` 不带挂载前缀），手填只作为兜底，不要要求用户自己记 `/115` 前缀和目录名。本地磁盘路径（容器内暂存目录）走存储位置那套候选目录探测，两者别混。
- **`/webhook/save` 是必须在 `/webhook/{task_name}` 之前注册的保留路由**（仅保存模式）：只接受磁力，`savepath` 必填，不绑定监控任务、不刷新、不生成 STRM（资源任务 `extra.save_only=1`、`auto_refresh=false`）；因此也不能再用 `/webhook/save` 触发恰好叫 `save` 的监控任务。
- **敏感配置绝不由 `/get_settings` 回填**：设置页的「显示 / 复制」走单独受鉴权接口 `GET /settings/secret/{key}`（`config_runtime.read_sensitive_setting` 白名单 + 库密码结构化 `library_id`）；`password`（哈希）与 `pansou_token`（运行时派生）不可回显，返回 403；新增敏感项时只需扩 `_get_sensitive_keys()`，不要在通用 payload 里放开明文。

## 产品口径（容易写反）

- **接收夹（inbox）是中转入口，不是强制流程**。电影/电视剧各自仍有监控目录，“直接推送到分类监控目录”的旧用法继续有效，两种并存。详见 `docs/superpowers/specs/2026-09-23-folder-monitor-workflow-design.md` §3.4。
- **接收夹与网盘无关，但只做同盘分发**：接收夹可以挂在任意已配置网盘（任务上的 `provider`，默认 115），**每个网盘一个**——内置的「接收」任务保留为 115 那份，其他网盘在页面点「新增接收夹」各加一个；新增时先选网盘、再选文件夹，已经被别的接收夹占用的网盘在下拉里直接禁选并写明「已有且只能有一个」；同一个网盘重复添加会被拦下，配置归一化也按 provider 去重、只保留第一个。分发目标是**同盘**的电影 / 电视剧远程文件夹（`distribute_targets` 存远程路径，含挂载前缀如 `/115/自存影视`，不再是「监控任务名」；旧值「任务名」会在归一化时迁移成对应任务的 `scan_path`）。v1 只做同盘分发、不跨盘；只有 115 上、且目标落在某个目录同步任务扫描范围内时才刷新 STRM，其他网盘只搬运、不生成 STRM。
- **接收夹与文件夹监控是两套触发方式**，共用同一个全局 `webhook_secret`（没有按任务拆分的密钥），但接收后的处理链路不同：接收夹走“识别 → 整理 → 分发”，监控走“扫描 → 生成/同步 STRM”。**Webhook 只对 115 的接收夹开放**：脚本上报的 `savepath` 是按 115 根目录解析的相对路径，挂在其他网盘上的接收夹在弹窗里禁止开这个开关、连「推送地址」整块（地址 + 复制 + 油猴脚本说明）一起收起，保存与配置归一化都会把 `webhook_enabled` 清成 false，`/webhook/{任务名}` 也会直接 400 拒绝，改用「立即整理并分发」或定时执行。
- **监控是纯扫描，任何扫描都不整理**：包括「扫描监控」按钮（指定目录扫描）、变更同步、Webhook、定时、卡片「运行」的整任务扫描，都只生成 / 同步 STRM，不整理、不改名、不移动。用户手动把已整理好的文件夹放回库里时，再自动整理会套出多层同名目录——这是最早踩到的坑。旧配置里的「新增资源自动整理」开关与选项在归一化时直接丢弃，不再迁移。
- **自动整理入口收敛为两个，不要到处加**：（1）接收夹负责“分类归档”——识别电影 / 剧集后重命名并搬进同盘分类目录；（2）订阅负责“自理”——电视剧新集入库后原地改名。除此之外（用户手动的刮削页操作不算自动链路）没有其他自动整理入口。
- **订阅整理是原地改名、不建目录**：电视剧订阅只把本次新入库文件改成 `标题 - SxxEyy.ext`（`file_name_mode=standard`），不新建 `片名 (年份)/`、不移动；电影订阅 v1 一律不改名。“归档进片名文件夹”是接收夹的职责，订阅不承担。默认中文标题（有意覆盖引擎默认 `auto`）、standard 命名、不删广告文件。
- **订阅落点会建媒体文件夹，命名固定，但只对新任务生效**（2026-11-25，11-26 补布局开关）：新建任务 `media_folder_layout="folder"` → 电影 `/片名 (年份) [tmdbid-编号]`、剧集 `/剧名 (年份) [tmdbid-编号]/Season NN`；**老任务（字段缺省 = legacy）一律沿用旧结构** `片名 年份` 与 `<savepath>/Season NN`，扫描路径也不改——升级不得移动或重解释用户已经下好的文件。命名只允许 `core.build_subscription_movie_savepath` / `core.resolve_subscription_tv_media_savepath` 生成（导入、跨盘补源、Seerr 点播、推荐页默认保存都用它们），新旧分支也只在 `core.subscription_uses_media_folder_layout` 一处判定，别在调用方各写一遍。**所选目录本身已经是这部影视的文件夹时不再嵌套**（判定用 `subscription_savepath_is_media_folder`，认 `仙逆` / `仙逆 (2023)` / `仙逆 2023` / 带 `[tmdbid-…]` 四种写法）——旧版本会把 `Season NN` 直接建在库根，多部剧混进一个季目录，也会给已经是片目录的任务再套一层。改这段命名前先想清楚：同一部影视躺进两个目录，媒体库里就是两条重复条目。
- **「集数追平」不是完结**（2026-11-25 用户实测 14 集只到 13 集被标完结）：完结只认 TMDB 的 `status ∈ {Ended, Canceled}`；`progress_caught_up` 只能用来去重，日志和卡片不许写「已完结」。总集数取「TMDB 季集数 / 配置值 / 记录值」的**最大值**，资源包探测到的集数（往往只到当前更新集）不许把上限压低；TMDB 说完结但本盘还差集时，调度继续查询（`startup._subscription_finished_should_stop`），否则最后一集永远补不上。
- **订阅命中后冷却：只拦自动、不延长未命中频率、终点必须早于下一集**（2026-10-26 定）。三条不许改：① 冷却锚点统一用 `subscription_task_state.last_success_at`（每次命中都会刷新，天然实现「一批新集分批上传时冷却顺延」），**不要新造命中时间字段**；② 冷却只拦 `cron` 触发，手动运行 / Seerr 点播 / 补源触发必须能绕过（排查问题的逃生口）；③ 冷却终点**严格早于**下一集可能上线的时刻，禁止「冷却 = 一个完整更新周期」——那会相位锁定，发布只要晚几分钟就永远晚一整个周期；未命中时一律按 `schedule_interval_minutes` 跑，不做未命中退避（用户明确：及时发现新集优先于省请求）。另外**不能把 `tmdb_next_air_date` 的 00:00 直接当冷却终点**：命中那一轮刷新的 TMDB 里 `next_episode_to_air` 往往就是刚入库的这集，日期已经在今天/昨天，直接当终点会让冷却静默失效（这个坑在 2026-10-26 的方案审查里抓到过）。
- **影视库是可增删的列表，Emby 桥只取第一条**（2026-12-07 定）：设置页「影视库接入」维护 `media_libraries`（每项 `{id, name, type, upstream, username, password, enabled}`），库存判重按**任一库有就算已有**，季号取并集、同季集数取最大值，详情里列出命中的库名。Seerr 的 Emby 桥只能指一个地址，固定取**第一个启用且地址/账号/密码齐全的库**；不要改成「按类型挑」「按库名挑」或一库一桥。库密码**不下发前端**，提交时密码留空 = 沿用已保存的那份（按 `id` 匹配）；`emby_bridge_enabled` 仍是桥总开关，库卡片上的 enabled 只管推荐页判重。老单库配置（`emby_bridge_upstream` 等）只在**配置里没有 `media_libraries` 键**时自动迁移成第一条，用户主动删空列表不会被复活。**飞牛影视只有私有 API（5666 端口），没有 Emby 兼容层，不要按 Emby 协议支持它**。
- **NFO 是媒体信息文件不是广告**：不参与整理、始终保留原名，即使开启“删除广告文件”也不删除。
- **广告文件识别不只按扩展名**：整段名字只有推广/引流话术（真实案例是「更多无水印高品质资源请访问」重复拼接，网址也算残留，如 `www.Butailing.com`）的文件都算广告，扩展名不限——同一份话术会配 `.mkv/.mp4/.DOC`，本地 STRM 侧还会叠成 `.mkv.strm`，判断前先把已知后缀链剥干净。这类名字没有任何片名信息，识别阶段就不该拿它去搜 TMDB，整理时默认忽略，开启「删除广告文件」才删除。**STRM 生成侧（文件夹监控扫描 / 变更同步 / 目录树）也一律跳过这类名字，不生成 STRM**，上一轮已经生成的本地 STRM 会在过期清理里删掉。**识别不看体积**：名字里还留着正片信息（如 `更多资源请访问官方网站.The.Matrix.1999.1080p.mkv`）就不算广告，即使文件很小——体积小单独不能当广告判据（20MB 的短片/预告是正常存在的）。**体积只用来卡「能不能自动删」**（2026-11-26 定，`scraper._is_scraper_ad_file_deletable`）：纯推广话术命名的视频，体积 < 30MB（`SCRAPER_AD_VIDEO_MAX_BYTES`）才自动删；≥ 30MB 的只跳过不删，留着人工确认（可能是被站点改名的大体积正片）。广告图 / 说明网页 / txt 不受体积限制。2026-11-26 补了「更多高品质资源请访问」（站点去掉「无水印」后只剩「高品质资源」命中，残留的「更多」让整句判断漏掉）。
- **集数识别只认三类写法，裸数字要带分隔符**：明确标记（`SxxEyy` / `第N集` / `EPxx`）、纯数字序号文件（`154.mkv`、`01 - 标题.mkv`）、以及「片名 + 分隔符 + 裸数字」（破折号写法 `仙逆 - 154.mkv`、`Renegade Immortal – 仙逆 Xian NI – 154.mkv`，空格写法 `仙逆 154.mp4`）。第三种要求：破折号前是空白或中日韩文字（`X-Men-2` 不算）、数字落在结尾且最多后跟一段画质后缀、数字本身排除 1900–2099 年份与画质常用的裸分辨率（`360/480/540/576/720/1080/1440/2160/4320`），避免 `12 Monkeys`、`Blade Runner 2049`、`Show 1080`、`Show - 1080p` 这类误判；放宽或收紧这条规则时先看 `tests/test_scraper_batch_organize.py` 里的正反例。
- **整理锚点**：文件夹模式下文件目标锚定在“所选文件夹的父目录”（剧集目录层级），不要锚定当前浏览目录，否则内容会建到错误层级。**但选中的是季目录、且季目录的父目录名就是这部剧时，父目录（剧目录）本身就是媒体文件夹**：文件原地留在 `剧目录/Season NN/`，不再新建 `片名 (年份)`、也不重命名剧目录——订阅按 `savepath/Season NN` 落盘、用户手动归位都是这种输入，再套一层会变成 `仙逆/仙逆 (2023)/…` 且每整理一次继续加深。判据忽略年份写法与空格（`仙逆` / `仙逆 (2023)` / `仙逆(2023)` / 带 `[tmdbid-…]` 视为同一部），只认「整理锚点就是剧目录」这一种形状。
- **115 写操作按「受理 + 回验落地」处理**：`files/move` / `files/batch_rename` / `files/copy` / `rb/delete` 返回 `state=true` 只代表请求进了队列——同账号上一个任务没跑完就再发会拿到 `990019`（移动尚未执行完成）/ `990009` / `990005` / `590075` / `51012` 这类忙响应，必须退避重试，不能当「搬运失败」。受理后用 `move_proid` 看 `/files/move_progress`、再逐条回验父目录 / 名字（`get_info` 的父目录字段不对称：文件看 `cid`、目录看 `pid`），**只有确认落地才**删源目录、才把监控同步事件按成功收尾并排 STRM 扫描；没确认落地时事件转 `needs_reconcile` 兜底重试、条目留在接收夹等下一轮（`reason_code=dispatch_pending`）。查不出来（`get_info` 失败且源目录也确认不了）按「不阻塞」处理，别判死。详见 `docs/superpowers/specs/2026-10-08-115-move-task-acceptance.md`。
- **接收夹的触发、状态、统计都按接收夹（网盘）隔离**：同名相对路径（两个网盘都用 `/接收`）互不影响——落点判定必须带 `provider`（`match_quick_import_inbox`），`resource_jobs.inbox_task_name` 记录归属，最近接收统计、最近一次整理、运行/中断按钮、静默窗口都按接收夹任务名各取各的；新增涉及接收夹的聚合查询时不要再退回「全局 / 第一个接收夹」口径。
- **接收夹落盘有宽限期**：转存 / 离线任务返回成功时目录列表常常还没刷新，识别扫不到条目时会按 `INBOX_STAGING_*`（30 秒 / 每 10 秒 / 最多 3 次）确认一次接收夹是否真的为空；「确实空」与「有内容但识别不出条目」是两种结论，日志文案不要混用。
- **同一部影视的多个条目要合并，不要互相判冲突**：接收夹里同一 TMDB 条目（电影多版本、同剧多季包）会落到同一个媒体文件夹——文件夹撞名时后出现的条目不再单独改名、内容并进先出现的那个文件夹；文件同名时给后来的加 `(2)` 序号（与字幕同名去重用同一套写法）。判断“同一部影视”依据是 TMDB 绑定相同，或文件夹名带同一个 `[tmdbid-…]` 标记。
- **接收夹的冲突按条目隔离**：一个条目计划冲突（目标重复 / 无法识别 / 目标已有同名文件）只留它自己，同批其他条目照常整理分发——不要退回“整批一起留在接收夹”。整理后内容已并进别的媒体文件夹的条目只登记合并结果并清理空壳，不单独分发。
- **磁力 / 电驴离线入库的中转目录是「移动」不是「复制」**：命中文件从 `云下载/磁力中转/<订阅任务名>` **移动**到保存路径（`provider.move_entries`）；目标目录已有同名同大小文件时跳过并删除中转副本；未命中的文件留在中转目录，7 天后清理。**中转目录里已经躺着的文件，只在该订阅下次走磁力/电驴离线链路（贴 magnet / ed2k 触发）时才会被再次识别**——走分享链接的链路不会扫它。另外 115 报「下载完成」时目录列表可能还没出现文件，所以入库前有宽限期重扫（默认 30 秒 / 每 10 秒一次 / 最多 3 次）。
- **创建分享是「只读 + 不留记录」**：勾选条目 → 更多 → 分享，只生成链接，不改文件、不删源、不产生监控 / STRM 事件；本地不存分享记录，也不做「我的分享 / 取消分享」管理页（要撤分享去网盘网页端，接口里的删除只用于「建好了却没取到链接」的自动回滚）。有效期档位与提取码能力必须由 provider 能力位（`share_expire_days` / `share_custom_code` / `share_allow_no_code`）经 `share_options` 下发，**前端不许硬编码各家枚举**。2026-11-30 两家实测差异（改之前先看这段，别凭猜）：① 115 两步走——`share/send` 必须带 `ignore_warn=1` 才是真创建（不带只返回内容统计），再用 `share/updateshare` 设档位 / 提取码；**不允许取消访问码**（传空码返回「无法取消访问码」），长期档位返回 `share_ex_time=-1`。② 夸克创建只回 32 位 `share_id`，真正的 12 位 `pwd_id` 和 `share_url` 必须再查 `/1/clouddrive/share/mypage/detail`（**无签名参数**，必须带 `_share_type=0,1` 才会同时返回无码与带码两类链接）；`expired_type` 是档位枚举 `1=长期 / 2=1天 / 3=7天 / 4=30天`，长期时 `expired_at` 是 2100 的占位值，要按 0 上报否则前端会把假日期当到期时间显示；`url_type=2` 才是带码私密链接、`1` 是无码公开链接。③ 115 刚建完立刻删分享容易撞风控：可能返回 `state=false`（没删），也可能返回 `state=true` 却没真删掉（实测各遇到一次）。撤回必须「校验 state → 查 `/share/slist` 确认 → 不行再删一次」，只靠返回码会让测试分享在盘里留几个小时。④ **分享标题两家都改不了**（115 `updateshare` 传 `share_title`/`title` 直接 `990002 参数错误`；夸克创建时的 `title` 被忽略，列表里永远是第一个文件/文件夹名），所以「影视信息」只能放在弹窗展示和复制文案里，不要试图通过改名或改标题实现。⑤ **夸克分享文件夹是异步任务**：创建只回 `{"task_id":..,"task_sync":false}`，`share_id` 要轮询 `/1/clouddrive/task?task_id=…&retry_index=n`，单个小文件才会同步回 `task_resp.data.share_id`——只判同步返回会让文件夹分享 100% 失败，且报错文案会被 `message:"ok"` 盖成「失败：ok」（自己拼错误信息，别调 `_extract_quark_error`）。
- **分享里的集数识别是「实扫目录」而不是只看名字**：`inspect_scraper_share_media` 按实际文件数集（≤2 层 / ≤40 目录 / ≤3000 文件，超限标 `truncated` 而不是死循环），类型判定以扫描结果为准（有季目录或 ≥2 个集号就当电视剧，「光阴之外 (2025)」这种名字看不出类型）。集号解析顺序固定为 `SxxEyy` → `第N集` → `EPxx` → 中文数字集 → 通用数字集号解析；`_extract_numeric_episode_from_filename` 单独用会漏掉「片名 第1集」这种写法。
- **资源中心跨盘保存（2026-12-15 首期夸克分享 → 115；2026-12-21 扩到阿里云盘分享作源）**：资源任务必须先落 `submitted` 并写 `extra.cross_copy_job_ids`，**之后**再 `submit_cross_copy_job`；否则第一个跨盘任务提前收口会看不到等待中的资源任务；跨盘任务 `origin=resource_share`、`origin_ref=resource:<job_id>`，全部到终态后才由 `_sync_resource_share_origin_job` 回写资源任务（全成功 completed + 删空中转文件夹 + 接收夹登记 quick import；有失败或 folder partial → failed 引导重试；手动取消的 `failed` 文案不覆盖）。前端 `isLinkTypeCookieConfigured` 按**源盘**校验，目标盘 Cookie 用 `isProviderCookieConfigured(getCurrentResourceProvider())` 单独校验；`getResourceProviderForLinkType` 语义是**目标盘**（保存目录/监控/预览），`getResourceSourceProviderForLinkType` 才是源盘（分享读取/提取码/来源提示）。新增跨盘源前先改后端校验（当前允许 `quark`、`aliyun` 源，目标需 `enabled && supports_upload && name != 源盘`；`_stage_share_to_quark` 已是 provider 通用实现，阿里同步转存无 `wait_share_save` 时走短窗口轮询目录）。**通用分享浏览分支**（非 115/夸克，如阿里）只能按 base 签名调 `provider.list_share_entries(cookie, share_payload, cid, offset, limit)`，**不能带** `include_diagnostics=True`（115/夸克专用读取器参数，阿里会直接 TypeError，分享目录读不出来）；`getProviderMeta` 的 `enabled` 还必须为 true 才能通过资源任务/跨盘任务校验——阿里扫码/授权成功时自动置 `provider_enabled.aliyun=true`，旧配置有 refresh_token 的靠 `aliyun_provider_enabled_migrated` 一次迁移打开（之后用户手动关闭不覆盖）。**订阅跨盘补源的已接通源名单**唯一真源是 `core.SUBSCRIPTION_CROSS_COPY_SOURCE_PROVIDERS`（当前 `("quark", "aliyun")`，顺序即优先级）：`subscription_cross_copy.split_cross_copy_sources` 与前端 `SUBSCRIPTION_CROSS_COPY_SUPPORTED_SOURCES` 必须与它一致；注册按源逐个 `source_provider` 传入、各用各的凭据与中转目录，前一个源成功注册即停，避免同批缺集从多个源各下一遍。
- **阿里云盘登录主推网页版扫码（refresh_token）**（2026-12-21 定）：设置页扫码走阿里网页登录页的 passport newlogin 内部接口（`app/providers/aliyun_qr.py`），换取网页会话 refresh_token 保存为 `aliyun_token_is_access=False`（支持分享转存、走 api.alipan.com 且自动刷新）；官方 OAuth 扫码拿到的 30 天 access_token 只能在开放平台读写自己的文件、**没有转存他人分享端点**，只保留备用接口。手动粘贴凭证按形态切模式（JWT `eyJ...xx.yy` = access_token 模式 + 30 天，其余 = 网页 refresh_token），凭证一变必须调 `reset_auth_cache()` 清掉旧 access_token / drive_id，否则最多两小时沿用旧凭证。二维码用 `app/qr_svg.py` 纯 Python 生成内联 SVG，不引第三方二维码依赖；扫码接口非官方，失败时回退手动粘贴 refresh_token。阿里登录成功会同时把 `provider_enabled.aliyun` 打开并清缓存，设置页 `finishAliyunQrLogin` 同步勾选开关与 `providerMeta.enabled`——否则紧接着去资源中心导入会撞「阿里云盘 未启用」。
- **通知只有两条，不要给接收夹加第三条**：企业微信推送只服务「文件夹监控扫描完成（生成 / 同步 STRM）」与「订阅整理完成（新集入库）」；**接收夹整理一律不推通知**——成功、失败、以及「条目留在接收夹（识别不出 / 重名冲突 / 搬运失败）」都只在监控日志和接收夹卡片那一行（最近接收 / 最近整理）里看。这是 2026-10-08 用户确认的口径，原计划的「Task 7 接收夹通知」已取消，不要再提「接收夹要不要推通知」。

## 测试环境红线（临时文件与清理）

> 用户不读代码，靠 AI 代开发。所以这一节是**硬规则**：AI 直接按规定执行，不要把「用哪种方案」这类判断抛回给用户。
> 自 2026-10 那次「3 天堆 2.2 万个临时目录 / 8.4GB」事故后立定，违反一次就会让用户的工作区重新变脏。

- **临时文件只许落系统临时区**：`$TMPDIR/115-media-hub-tests/run-XXXX`，每轮一个会话目录、跑完整体删掉。源码树里不许出现任何测试临时文件。只有系统临时区连写都不行时才退回 `.workbuddy/tmp/work`，并且必须打印提示。
- **不许调用 `tempfile.gettempdir()`**：它的实现是「建一个探针文件再删掉」，删除被安全策略拦住时会退到 cwd，在仓库根目录留下 8 字符 / 4 字节空文件。读 `TMPDIR` 环境变量。
- **不许全局改写 `tempfile.tempdir` 指向仓库内**。临时根只能由 `scripts/run_tests.py` 设成「本轮会话目录」。
- **清理失败只许在本轮会话目录内容忍**：包装 `shutil.rmtree` 时按路径判断，会话内的失败计数并在收尾报一句，会话外照原样抛错。**绝不许用全局 `ignore_errors=True` 或 `except Exception: pass` 包住清理**——那会把生产代码里真写错的清理一起掩盖，测试就再也发现不了。
- **包装 `shutil.rmtree` 必须 `*args/**kwargs` 透传**：容器是 Python 3.12，`TemporaryDirectory` 用 `onexc=` 调用，签名写死 `onerror` 会一次性刷出几百条 TypeError。
- **测试代码用标准写法**：`tempfile.TemporaryDirectory()` 或 `mkdtemp()` 不传 `dir`，根交给 `run_tests.py`；不要自己拼路径、不要往项目里写。
- **验收只看容器**：`scripts/check.sh --all --container` 全绿才算通过。本机只跑挑模块（`--changed`）；本机全量里「删文件类」的失败是环境问题，不算回归，**也不许为了让它变绿去放宽上面任何一条**。
- **发现残渣就跑清理**：项目里出现 `.workbuddy/tmp/work` 或根目录 8 字符空文件时，执行 `scripts/run_tests.py --clean-temp`（整体 rename 移出项目，秒级），不要逐个删。

## 运行与验证的坑

- **容器路径是硬编码的**：`app/db.py:11` 的 `DB_PATH = "/app/config/data.db"`、`app/core.py:387` 的 `CONFIG_PATH = "/app/config/settings.json"`、`TREE_DIR`、`STRM_ROOT` 都是 `/app/...`。本机直接起 uvicorn 会在 `/app` 上失败，容器行为的真实验证要用重建后的容器。
- **Python 一律用 `.venv/bin/python`**，不要用系统 `python3`；语法验证加 `PYTHONPYCACHEPREFIX=/tmp/115-media-hub-pycache`。
- **JS 语法校验必须按 ES Module 跑**：`node --check foo.js` 对带 `export` 的 `.js` 会**静默放过**语法错误（Node 22 实测返回 0）；`--experimental-default-type=module` 也不能用——Node 23+ 已移除该参数，CI 的 Node 24 直接 `bad option`（2026-11-16 因此挂过一次 CI）。**唯一正确做法**：统一走 `scripts/check_js_syntax.py`（把文件复制成 `.mjs` 再 `node --check`，后缀决定解析模式，Node 10~24 行为一致），`scripts/check.sh` 与 CI 都调它，`tests/test_js_module_syntax.py` 兜底全量。**判断标准**：改完前端跑的是这套脚本，不是裸 `node --check`。2026-11-16 设置页多一个 `}` 就是裸 `--check` 放过去的，页面导航能画出来但所有分区展不开
- **Docker 构建先设代理**：`export HTTP_PROXY/HTTPS_PROXY=http://127.0.0.1:7897`、`NO_PROXY=localhost,127.0.0.1,registry-1.docker.io`，再 `docker compose up -d --build`，否则可能用旧镜像得出错误结论。
- **前端样式要先重新生成 Tailwind**：新增的工具类若不在 `static/css/tailwind.generated.css` 里就不生效，改模板类名后执行 `npm run build:css`。反过来说，**别在模板里加没生成的任意值类**（如 `mt-[2vh]`），写了也不生效，宁可把尺寸写进 `index.css`。
- **`.hidden` 会被 `index.css` 的 `display:` 盖掉**：两份样式表权重都是 0,1,0，而 `index.css` 在 `tailwind.generated.css` 之后加载；只要 `index.css` 给同一个类写了 `display: flex/grid`，模板上的 `class="... hidden"` 就收不起来（实例：任务弹窗「清空」下拉 `.resource-job-clear-dropdown` 一直挂着、勾选栏「更多」菜单 `.scraper-selection-more-menu`）。给这类元素补一条 `.xxx.hidden { display: none; }`。
- **主题必须日夜双查**：页面用到 `html.theme-day` / `html:not(.theme-day)` 两套配色，只看夜间模式容易漏掉日间可见性问题。
- **115 相关代码偏脆弱**：下载链接解析依赖逆向出来的 RSA/加密 downurl 协议（`app/routes/strm.py`）；大目录读取可能触发 `IncompleteRead`，现有策略是断连/超时类错误重试并逐级缩小单页大小。改动这些地方要同时验证“正常路径”和“服务端掐断”路径。
- **外部授权只能在部署环境验证**：115 扫码登录、阿里云盘 OAuth、token 过期与刷新都无法在本地沙箱验证，回复时必须把“单测通过”和“实盘待验”分开表述。
- **CI 只在发版那一步跑，日常开发只用本机 `check.sh`**：`.github/workflows/ci.yml` 限定 `paths: version.json` —— 只有改版本号（= 要发版）的推送才触发，跑全量测试 + 编译 + 全量 JS 语法检查，构建 job 用 `needs: test` 挂在后面，**测试不绿不会出镜像**。平时提交代码不触发任何自动任务，别为了“等 CI”阻塞开发。要单独确认干净机器是否绿，用 `workflow_dispatch` 并把 `publish` 勾掉（只跑测试、不覆盖镜像 tag）。CI 机器上没有本机那条「禁止删除文件」的限制，直接 `python scripts/run_tests.py` 跑全量即可，不需要 `test_in_container.sh` 那套容器绕行。
- **`AGENTS.md` / `CLAUDE.md` 是本机开发用的，不入库**（`.gitignore` 明确挡着，同 `.workbuddy/`、`.claude/`、`.worktrees/`）。因此**任何测试或代码读它们之前必须先判存在**（`test_modules_doc.test_agents_md_points_to_modules_doc` 用 `skipTest`），否则干净 clone / CI 会 `FileNotFoundError`。判断方法：写断言涉及仓库根文件前先 `git ls-files --error-unmatch <文件>` 确认它已入库；本地全绿不代表干净机器全绿，用 `git write-tree` + `git archive <tree>` 导出「只含已跟踪文件」的副本验证。

## 文档维护方式

- 三层结构：`state.md`（当前状态，每次读）→ `handoff.md`（最近条目，每次读但很小）→ `handoff-archive.md`（历史，按需 `rg` 检索）。
- 追加交接条目后运行 `.venv/bin/python scripts/rotate_handoff.py`；`--dry-run` 预览、`--check` 用于判断是否需要轮转。不要手工搬条目。
- 每条交接只写一行：日期、分支或提交、版本、变更一句话、根因、验证证据、下一步；细节留给 commit message 和 `specs/`。
- 发布时同步 `version.json`、`CHANGELOG.md`、README 与 `state.md`；提交/推送只在用户明确要求时进行。
- `docs/superpowers/plans/` 与 `docs/superpowers/specs/` 是历史设计与计划，按需查阅；同一主题有新旧多份时，以日期更新且被后续 spec 引用的一份为准。
