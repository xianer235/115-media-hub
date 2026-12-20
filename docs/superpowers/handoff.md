# Agent Handoff

> 本文件只保留**最近**的交接条目（默认最近 14 天且 ≤32 KB），开头就能读完。
> 当前状态看 `docs/superpowers/state.md`（唯一需要每次完整阅读的状态文件）。
> 历史条目在 `docs/superpowers/handoff-archive.md`，通常无需阅读：
> `rg "关键词" docs/superpowers/handoff-archive.md` 按需检索即可。
> 归档中的“下一步”可能已经失效，不应视为当前任务；一切以代码和 `state.md` 为准。
>
> 维护方式：追加条目后执行 `.venv/bin/python scripts/rotate_handoff.py`
> （可加 `--dry-run` 预览），不要手工搬条目。

## 记录规则

- 仅在完成重要功能、重要修复，或需要其他 agent 接手时追加一条，不要记录调试过程。
- 每条必须是**一行**，格式为：
  `- YYYY-MM-DD | 分支或提交 | 版本 | 变更一句话 | 根因或影响 | 验证证据 | 下一步`
- 根因分析、改动清单、测试细节写进 commit message 或 `docs/superpowers/specs/` 文档，
  这里只留指针，避免同样的内容存两遍。
- “验证证据”写明跑过的命令与结论（如 `unittest 1142 项零失败`），不要粘贴完整输出。
- 涉及 CLI 可操作能力（刮削整理选项、监控任务配置、接口变更等）的改动，
  需同步补齐 `cli.py` 命令支持与 README CLI 文档，并在条目中注明。
- 条目超出保留窗口后由 `scripts/rotate_handoff.py` 移入归档，不要手工堆积。

## 交接记录

- 2026-12-21 | main 本次提交 | 未改版本号（仍 0.16.24） | 阿里云盘分享接入跨盘保存与订阅补源：资源中心支持阿里分享直接保存到阿里或跨盘保存到其它网盘（后台放行 `quark`/`aliyun` 源，转存与清理走 provider 通用 `_stage_share_to_quark`，中转目录与回写沿用 `resource_share` 流程）；订阅补源白名单扩为 `("quark", "aliyun")`，按任务勾选顺序逐源搜索，前一个源成功注册即停；前端资源导入目标选项与订阅源名单/提示同步改为夸克+阿里；文件管理跨盘复制既有能力矩阵已含 aliyun 源 | 根因：跨盘保存与订阅补源过去硬编码仅 `quark`，阿里分享接口与 `get_file_hash` 能力虽已实现但入口不放行，前端也只列夸克；阿里源到 115 复用 `content_hash` SHA1 秒传优先（零下载探测，未命中再下载） | `scripts/check.sh --changed` 触发全量 2681 条零失败（133.2s，compileall/node --check/handoff 预算/git diff --check 全通过；新增阿里注册/路由/跨盘服务/前端文案用例） | 用户重建后真机验证：阿里分享保存到 115 勾选跨盘（看中转副本清理与秒传命中）、订阅任务勾阿里作源跑一轮、文件管理阿里→115 秒传
- 2026-12-21 | main 本次提交 | 未改版本号 | 阿里云盘登录改为内置「网页版扫码登录」：设置页生成并内嵌二维码（`app/qr_svg.py` 纯 Python SVG，零依赖）、轮询 passport newlogin 换网页版 refresh_token 并保存为 `aliyun_token_is_access=False`（走 api.alipan.com，支持分享转存）；顺手修手动粘贴 refresh_token 不切模式的坑（保存时按凭证形态切换并 `reset_auth_cache()` 清旧 access_token/drive_id），官方 OAuth 降级为后端备用接口 | 根因：开放平台 OAuth access_token 没有「转存他人分享」端点，且之前扫码后 `aliyun_token_is_access=True` 残留会让粘贴的 refresh_token 仍被当 access_token 发出 | `run_tests.py` 相关 7 模块 97 条 + `scripts/check.sh --changed` 12 模块 208 条零失败（新增 `tests/test_qr_svg.py` / `tests/test_aliyun_qr.py` 与凭证形态/缓存用例）；实网请求 passport 生成二维码与轮询 waiting 成功 | 用户本机重建后在设置页用阿里云盘 App 扫码确认一次，验证保存成功、健康检查通过、阿里分享可浏览/转存；失败则改手动粘贴 refresh_token
- 2026-12-21 | main 工作区（未提交） | 未改版本号 | 设置页「系统与存储」改名「账号与存储」并重排：子分组改为「账号与安全」「跨盘复制与暂存」，精简重复说明、反引号改代码样式、油猴脚本安装新标签打开、暂存目录保存按钮标注「立即生效」、清理策略区分本地暂存与夸克云端，模板内联样式并入 index.css；README / .env.example / compose.yml 补 `/app/storage` 映射与「推荐机械盘、减少固态写入损耗」注释 | 评审结论：原分区名不副实、并发与夸克清理混在“本地存储位置”、两套保存按钮易误判、说明重复过长、CSS 两份重复定义 | `bash scripts/check.sh --changed` 30 模块 471 条零失败（含新增结构断言）；文档路径同步 | 用户本机部署后目视核对日夜主题与暂存目录表单展开
- 2026-12-21 | main 工作区（未提交） | 未改版本号 | 订阅运行记录改版 + 修复入库后整理定位失败：详情弹窗宽度改为 `min(94vw, 86rem)`（修掉被后置 `.app-dialog-shell` 30rem 覆盖的问题），事件流按原始日志拆成分节/字段/时间线并支持「仅看问题」筛选，概要改卡片式；`_pick_best_tv_share_files_by_episode_bucket` 保留 `size`，`locate_subscription_imported_files` 对旧条目缺 size 按文件名兜底 | 根因：TV 分享选集只保留 id/name/fid，丢 `size` 导致按「文件名+大小」在目标目录永远认不出新文件、整理日志报「未在目标目录找到本次新入库的文件」；旧弹窗宽度被 `.app-dialog-shell` 覆盖成 30rem | `scripts/check.sh --changed` 48 模块 1285 条零失败；headless Chrome 深浅主题预览核对 | 用户部署后重跑一次订阅验证整理生效；此前已漏整理的存量文件需手动整理/改名
- 2026-12-21 | main 工作区（未提交） | 未改版本号 | 修复订阅入库触发监控漏 STRM：`run_monitor_task` 把 `subscription` 并入定向刷新分支（按 payload.savepath 定位目标目录、设 `refresh_source_label` 绕过首层 mtime 跳过），补齐范围行 / 日志头标签 / 触发器优先级 | 根因：6aa2236（2026-09-24）把订阅三处 `queue_monitor_job` 的 trigger 从 `resource` 改成 `subscription` 仅供运行记录展示，但监控侧只认 `webhook`/`resource`/`manual`，订阅退回全任务扫描；任务勾「按文件夹修改时间校验」时老剧首层目录时间不变整棵跳过 → 结论「没有需要更新的内容」 | `run_tests.py` 监控/订阅 8 个模块 478 条零失败，新增 `test_monitor_dir_scan` 2 条回归 | 用户部署后手动跑一次漏掉的监控任务补 STRM
- 2026-12-15 | main 未提交 | 未改版本号（仍 0.16.23） | 三处新功能：① 设置页敏感项新增「显示/复制」（`GET /settings/secret/{key}` 白名单，管理密码/派生 token 不可查看）、密钥框统一密码态与未保存提示，跨盘并发可在设置页调（`cross_copy_max_concurrent` 默认 3 / `cross_copy_download_parallel` 默认 4，1~8，保存即生效）；② 油猴脚本 2.8.0「仅保存」模式（`POST /webhook/save` 先于 `/webhook/{task_name}` 注册，不绑监控、不生成 STRM）；③ 资源中心夸克分享可选跨盘保存到 115（勾选清单转存夸克中转 → `origin=resource_share` 跨盘任务 → 全部收口回写资源任务并清理中转副本） | 跨盘资源任务必须先落 `submitted` 写 `extra.cross_copy_job_ids` 再 `submit_cross_copy_job`，防第一个任务提前收口；`_sync_resource_share_origin_job` 只回写 submitted 或「跨盘复制到…」失败，手动取消不覆盖；`/webhook/save` 路由顺序、目标盘 cookie 与源盘 cookie 分开校验见 `conventions.md` | `scripts/check.sh --changed` 2633 条零失败（新增 `tests/test_settings_secret_concurrency.py` 17 条 + `tests/test_resource_cross_copy_save.py` 36 条 + 仅保存相关测试）；compileall、改动 JS 语法、`git diff --check` 全通过；前端未起浏览器 | 需真机按 `state.md` 待办 A-20 验证：设置页显示复制与并发保存、油猴勾选仅保存提交一次、资源中心选 115 跨盘保存一个小文件并看跨盘页与中转清理
- 2026-12-15 | main | 0.16.24 | 发版三处新功能：设置页密钥可查看/复制 + 未保存提示 + 跨盘并发可调（`cross_copy_max_concurrent` 3 / `cross_copy_download_parallel` 4，1~8）；油猴脚本 2.8.0「仅保存」模式（`/webhook/save`，不建监控、不生成 STRM）；资源中心夸克分享跨盘保存到 115（先转存夸克中转 → `origin=resource_share` 跨盘任务 → 全部收口回写资源任务并清理中转副本） | 细节与坑见 CHANGELOG 0.16.24 与下一条交接；跨盘任务先落 `submitted` 再入队、手动取消不覆盖、目标盘与源盘 Cookie 分开校验 | `scripts/check.sh --all` 2633 条零失败（全量，133.1s，handoff 8942/32768、`git diff --check` 干净） | 推送后 CI 按 `version.json` 变更构建 0.16.24 镜像；真机按 `state.md` 待办 20 验证三处前端交互
- 2026-12-07 | main（未提交） | 0.16.23（未发版） | 影视库改多库列表：设置页可增删极影视/Emby/Jellyfin，库存表加 `library_id`，推荐页跨库合并，桥固定取第一个启用库；飞牛影视确认无 Emby 兼容层（私有 API 5666），不做 | 老单库配置只在缺 `media_libraries` 键时迁移成第一条（删空不复活）；库密码不下发前端、保存留空按 id 沿用；老表在 `ensure_db` 重建迁移 | `scripts/check.sh --changed` 2568 条零失败（新增 `test_media_libraries_config` 12 条 + `MultiLibraryRefreshTest` 3 条 + 多库查询 3 条） | 强刷设置页点一遍库卡片；老配置升级后确认自动出现「极影视」并手动刷新一次；飞牛要接需单独做私有 API provider（需真机抓包）
- 2026-12-07 | main 未提交 | 未改版本号 | 设置页「Seerr 与极影视」改名「Seerr 与影视库」、子块「极影视接入」改成「影视库接入」（可填极影视 / Emby / Jellyfin 的 Emby 地址），同时修三处协议偏差让 Jellyfin 12 真能用 | 根因：① `_build_emby_authorization` 拼成 `MediaBrowser, Client="x"`（多了逗号），极影视宽容、Jellyfin 12 严格解析直接 400；② Jellyfin 12 只认标准 `Authorization`，`X-Emby-*` 一律 401；③ Jellyfin 默认不返回 `ProviderIds` 与 `Season.ChildCount`，库存查询必须显式带 `Fields` | 真机 Jellyfin 12.4 容器（localhost:18096，假条目《黑客帝国》《绝命毒师》）：`refresh_jys_inventory` 索引到 tmdb 603 / 1396 + 季 1 共 2 集；`handle` 的 `/Users/{uid}/Views`、全库扫描、`/Items?ids=` 判重均 200；`run_tests.py` 全量 2549 条零失败 | 用极影视真机（8021）回归一次认证头改动；多库列表、飞牛 / Plex 留到下一期
- 2026-12-07 | main | 0.16.23 | 影视库接入支持多库（`media_libraries`）并接 Emby / Jellyfin，设置页「Seerr 与极影视」改名「Seerr 与影视库」 | 认证头 `MediaBrowser` 后拼成逗号是**既有 bug**（极影视宽容、Jellyfin 12 直接 400）；补双发 `Authorization`、显式 `Fields=ProviderIds/ChildCount`；库存表主键加 `library_id` 自动迁移；飞牛影视无 Emby 兼容层（5666 私有 API），不要按 Emby 接 | `check.sh --all` 2568 条零失败；真机 Jellyfin 12.4 容器实测库存索引与桥判重全通；极影视真机（8021）待回归 | 用户重建容器后确认库卡片增删与「测试连通性」；看极影视登录、推荐页角标是否照常
