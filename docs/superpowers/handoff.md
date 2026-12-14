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

- 2026-12-15 | main 未提交 | 未改版本号（仍 0.16.23） | 三处新功能：① 设置页敏感项新增「显示/复制」（`GET /settings/secret/{key}` 白名单，管理密码/派生 token 不可查看）、密钥框统一密码态与未保存提示，跨盘并发可在设置页调（`cross_copy_max_concurrent` 默认 3 / `cross_copy_download_parallel` 默认 4，1~8，保存即生效）；② 油猴脚本 2.8.0「仅保存」模式（`POST /webhook/save` 先于 `/webhook/{task_name}` 注册，不绑监控、不生成 STRM）；③ 资源中心夸克分享可选跨盘保存到 115（勾选清单转存夸克中转 → `origin=resource_share` 跨盘任务 → 全部收口回写资源任务并清理中转副本） | 跨盘资源任务必须先落 `submitted` 写 `extra.cross_copy_job_ids` 再 `submit_cross_copy_job`，防第一个任务提前收口；`_sync_resource_share_origin_job` 只回写 submitted 或「跨盘复制到…」失败，手动取消不覆盖；`/webhook/save` 路由顺序、目标盘 cookie 与源盘 cookie 分开校验见 `conventions.md` | `scripts/check.sh --changed` 2633 条零失败（新增 `tests/test_settings_secret_concurrency.py` 17 条 + `tests/test_resource_cross_copy_save.py` 36 条 + 仅保存相关测试）；compileall、改动 JS 语法、`git diff --check` 全通过；前端未起浏览器 | 需真机按 `state.md` 待办 A-20 验证：设置页显示复制与并发保存、油猴勾选仅保存提交一次、资源中心选 115 跨盘保存一个小文件并看跨盘页与中转清理
- 2026-12-15 | main | 0.16.24 | 发版三处新功能：设置页密钥可查看/复制 + 未保存提示 + 跨盘并发可调（`cross_copy_max_concurrent` 3 / `cross_copy_download_parallel` 4，1~8）；油猴脚本 2.8.0「仅保存」模式（`/webhook/save`，不建监控、不生成 STRM）；资源中心夸克分享跨盘保存到 115（先转存夸克中转 → `origin=resource_share` 跨盘任务 → 全部收口回写资源任务并清理中转副本） | 细节与坑见 CHANGELOG 0.16.24 与下一条交接；跨盘任务先落 `submitted` 再入队、手动取消不覆盖、目标盘与源盘 Cookie 分开校验 | `scripts/check.sh --all` 2633 条零失败（全量，133.1s，handoff 8942/32768、`git diff --check` 干净） | 推送后 CI 按 `version.json` 变更构建 0.16.24 镜像；真机按 `state.md` 待办 20 验证三处前端交互
- 2026-12-07 | main（未提交） | 0.16.23（未发版） | 影视库改多库列表：设置页可增删极影视/Emby/Jellyfin，库存表加 `library_id`，推荐页跨库合并，桥固定取第一个启用库；飞牛影视确认无 Emby 兼容层（私有 API 5666），不做 | 老单库配置只在缺 `media_libraries` 键时迁移成第一条（删空不复活）；库密码不下发前端、保存留空按 id 沿用；老表在 `ensure_db` 重建迁移 | `scripts/check.sh --changed` 2568 条零失败（新增 `test_media_libraries_config` 12 条 + `MultiLibraryRefreshTest` 3 条 + 多库查询 3 条） | 强刷设置页点一遍库卡片；老配置升级后确认自动出现「极影视」并手动刷新一次；飞牛要接需单独做私有 API provider（需真机抓包）
- 2026-12-07 | main 未提交 | 未改版本号 | 设置页「Seerr 与极影视」改名「Seerr 与影视库」、子块「极影视接入」改成「影视库接入」（可填极影视 / Emby / Jellyfin 的 Emby 地址），同时修三处协议偏差让 Jellyfin 12 真能用 | 根因：① `_build_emby_authorization` 拼成 `MediaBrowser, Client="x"`（多了逗号），极影视宽容、Jellyfin 12 严格解析直接 400；② Jellyfin 12 只认标准 `Authorization`，`X-Emby-*` 一律 401；③ Jellyfin 默认不返回 `ProviderIds` 与 `Season.ChildCount`，库存查询必须显式带 `Fields` | 真机 Jellyfin 12.4 容器（localhost:18096，假条目《黑客帝国》《绝命毒师》）：`refresh_jys_inventory` 索引到 tmdb 603 / 1396 + 季 1 共 2 集；`handle` 的 `/Users/{uid}/Views`、全库扫描、`/Items?ids=` 判重均 200；`run_tests.py` 全量 2549 条零失败 | 用极影视真机（8021）回归一次认证头改动；多库列表、飞牛 / Plex 留到下一期
- 2026-12-07 | main | 0.16.23 | 影视库接入支持多库（`media_libraries`）并接 Emby / Jellyfin，设置页「Seerr 与极影视」改名「Seerr 与影视库」 | 认证头 `MediaBrowser` 后拼成逗号是**既有 bug**（极影视宽容、Jellyfin 12 直接 400）；补双发 `Authorization`、显式 `Fields=ProviderIds/ChildCount`；库存表主键加 `library_id` 自动迁移；飞牛影视无 Emby 兼容层（5666 私有 API），不要按 Emby 接 | `check.sh --all` 2568 条零失败；真机 Jellyfin 12.4 容器实测库存索引与桥判重全通；极影视真机（8021）待回归 | 用户重建容器后确认库卡片增删与「测试连通性」；看极影视登录、推荐页角标是否照常
- 2026-12-02 | main 工作区（未提交） | 未改版本号 | 订阅运行记录改每页 5 条 + 上一页/下一页（顶栏与底部两处，游标栈），新增「记录管理」：保留策略长期保留 / 最近 N 天 + 预览/清理过期/清除全部已结束 | 清理从 `finish_run` 里移到订阅调度器每天一次，否则选「长期保留」跑完一次就被删；过期判断用 `started_at`（异常中断记录的 `finished_at` 是扫描时补的 now，按它判断永远清不掉） | `tests/test_subscription_runs.py` 22 条、新增 `tests/test_subscription_runs_frontend.py` 6 条；`scripts/check.sh --changed` 2534 条零失败
- 2026-12-02 | main 工作区（未提交） | 未改版本号 | 极影视库存索引的自动刷新间隔改成设置页可填（`jys_inventory_refresh_hours`，1–720 小时，默认 24），`jys_inventory_watcher` 从「睡满 24 小时」改成每分钟看一次时间、按当前配置判断是否该刷新 | 原来 `REFRESH_INTERVAL_SECONDS = 24h` 写死在服务里，用户无法调整；且睡满整段的写法导致改完间隔也要等下一次醒来才生效。手动刷新写 `_last_refresh_attempt`，防止刚手动拉完立刻又被定时器拉一遍 | `run_tests.py --changed` 2542 项零失败；新增 `test_jys_inventory.py` 7 条（默认值/越界夹取/非法文本/配置换算/status 带 refresh_hours）、`test_settings_layout_frontend.py` 1 条（模板有 1–720 数字框、保存时夹取） | 需要 `docker compose build` 后强刷设置页确认输入框回填与状态行「每 N 小时自动刷新」
- 2026-12-02 | `main`（0.16.22 发版提交） | 0.16.22 | 三个改动一起发版：① 订阅运行记录每页 5 条翻页（游标栈、顶栏+底部）+ 记录管理（长期保留 / 最近 N 天）；② 极影视库存索引刷新间隔设置页可填（`jys_inventory_refresh_hours`，1–720，默认 24）；③ 任务卡片头行 `monitor-task-head-row` 在 ≥1024px `align-items: center`，右侧按钮与标题块居中、详情不参与对齐 | 细节见 CHANGELOG 0.16.22；`lg:items-center` 在 `tailwind.generated.css` 里不存在，只能用自定义 CSS。README「近期更新」按用户要求收敛为仅最近一条（完整历史只在 CHANGELOG） | `scripts/check.sh --all` 2546 条零失败（135.0s，handoff 32650/32768、`git diff --check` 干净） | 用户自行 push；推送后 CI 只认 `version.json` 变更，构建 0.16.22 镜像；页面效果仍未起浏览器实操
