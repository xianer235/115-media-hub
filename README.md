# 115 Media Hub

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/xianer235/115-media-hub)](https://github.com/xianer235/115-media-hub/releases/latest)
[![Docker Pulls](https://img.shields.io/docker/pulls/xianer235/115-media-hub)](https://hub.docker.com/r/xianer235/115-media-hub)
[![Stars](https://img.shields.io/github/stars/xianer235/115-media-hub)](https://github.com/xianer235/115-media-hub/stargazers)

`115 Media Hub` 是一个基于 FastAPI 的媒体自动化管理面板：把网盘转存、115 网盘 `.strm` 生成、影视订阅追更、文件管理与跨网盘复制收在同一个后台，让 Jellyfin / Emby / Plex 直接播放网盘里的片子。

它适合「电影存在 115、剧集靠订阅追更、媒体库交给 Jellyfin/Emby/Plex」这种自部署场景；不想要网盘客户端、也不想手动搬文件的人用它最省事。

> **本项目采用 MIT 许可证免费开源，所有功能都可以直接使用，没有付费版，也不需要购买任何授权。** 如果你在别处看到「专业版」「授权码」「激活」之类的说法，那不是本项目提供的。

## 功能总览

| 模块 | 作用 |
| --- | --- |
| 资源中心 | 同步 TG 公开频道、接入 PanSou 盘搜、手动粘贴资源，支持 magnet / ED2K / 直链与各网盘分享链接入库 |
| 影视订阅任务 | 电影 / 剧集按名称自动找资源入库，支持周期调度、评分阈值、质量偏好、TMDB 绑定与追更，可按季订阅 |
| 文件夹监控任务 | 扫描网盘目录生成 / 同步 `.strm`，支持手动、定时、Webhook 触发与局部刷新；只扫描，不整理 |
| 接收夹 | 分类前的中转文件夹：磁力、转存、手动保存先丢进来，自动识别影视类型后搬进对应分类目录 |
| 目录树任务 | 调官方「导出目录树」接口，按 sha1 增量更新 `.strm`，支持全量重写；适合大库一次性建库 |
| 文件管理 | 网盘浏览与复制 / 移动 / 重命名 / 删除，**跨网盘复制**、TMDB 识别绑定、批量重命名刮削 |
| Seerr 点播 | 把面板当成 Radarr / Sonarr，家人在 Seerr 点一下即自动建订阅任务；Emby 兼容桥可让 Seerr 复用极影视的库索引 |
| 命令行（CLI） | 宿主机命令行客户端，通过面板 API 完成搜索 / 订阅 / 转存 / 监控 / 刮削 / STRM |
| 企业微信通知 | 订阅成功、监控生成、跨盘复制等事件推送，机器人与应用两种通道，各事件独立开关 |
| 115 每日签到 | 手动或定时签到，页面顶部展示状态 |

**支持的网盘**：`115` / `夸克` / `天翼云盘` / `123云盘` / `阿里云盘`，通过 Cookie 或官方授权驱动；115 支持内置扫码登录、磁力离线与 `.strm` 生成，阿里云盘支持官方 OAuth 扫码，其余网盘以分享 / 链接入库为主。

**资源来源**：TG 公开频道、PanSou 盘搜、手动粘贴；**元数据**：TMDB（可自定义 API 与图片地址）。

## 部署

### 前置要求

- Docker 24+ 与 Docker Compose v2（`docker compose`，不是老的 `docker-compose`）
- 镜像只提供 `linux/amd64`；ARM 设备（树莓派、部分 NAS）请用下面「方式 B」本地构建
- `config` 目录至少留 1GB（数据库、Cookie、缓存）
- 一个 115 账号（其他网盘可选）；服务器能访问 TMDB / Telegram（都不通的话后面在「网络代理」里配）

### 方式 A：拉官方镜像（推荐）

把下面内容存成 `docker-compose.yml`：

```yaml
services:
  115-media-hub:
    image: xianer235/115-media-hub:latest
    container_name: 115-media-hub
    restart: unless-stopped
    ports:
      - "18080:18080"
    volumes:
      - ./strm:/app/strm
      - ./config:/app/config
      - ./logs:/app/logs
      # 跨盘复制暂存目录（可选）：不挂也能用，暂存会落在 config 卷里。
      # 推荐映射到机械硬盘或 NAS，避免大文件反复读写消耗固态硬盘寿命。
      - ./storage:/app/storage
    environment:
      - TZ=Asia/Shanghai
```

```bash
docker compose up -d
```

### 方式 B：用仓库自带 compose 本地构建

```bash
git clone https://github.com/xianer235/115-media-hub.git
cd 115-media-hub
cp .env.example .env      # 按需改端口、目录、时区
docker compose up -d --build
```

**两种方式别混用**：方式 A 的默认目录是 `./strm` `./config` `./logs`（另可加可选的 `./storage` 暂存区）；仓库 `compose.yml` 读 `.env`，默认落在 `./data/strm` `./data/config` `./data/logs`。从 A 切到 B（或反过来）前，先把旧目录里的数据搬过去，否则看起来像「配置全丢了」。

| | 方式 A 拉镜像 | 方式 B 本地构建 |
| --- | --- | --- |
| 镜像来源 | Docker Hub 官方镜像 | 本地构建（可用 ARM） |
| 默认数据目录 | `./config` `./strm` `./logs` | `./data/*`（`.env` 可改） |
| 升级命令 | `docker compose pull && docker compose up -d` | `git pull && docker compose up -d --build` |
| 适合 | 大多数用户 | ARM 设备、想改代码 |

### 首次访问

- 打开 `http://服务器IP:18080`
- 默认账号 `admin` / 密码 `admin123`
- **登录后第一件事**：到「参数配置 → 账号与存储 → 账号与安全」改掉默认密码，顺手生成一个签名密钥（Webhook 要用）

### 持久化目录

| 路径 | 说明 |
| --- | --- |
| `/app/config/settings.json` | 全部设置（含网盘 Cookie，敏感） |
| `/app/config/data.db` | SQLite：任务状态、命中记录、复制断点 |
| `/app/config/trees` | 目录树缓存与中间文件 |
| `/app/config/.session_secret` | 登录会话密钥（丢了只是所有人重新登录） |
| `/app/logs/*.log` | `task.log` / `monitor.log` / `subscription.log` |
| `/app/strm` | 生成的 `.strm` 播放文件，可随时重建 |
| `/app/storage` | 跨盘复制暂存区（可选，不挂就落在 config 卷里；推荐映射到机械硬盘，减少固态硬盘写入损耗） |

### 升级

```bash
# 方式 A
docker compose pull && docker compose up -d

# 方式 B
git pull && docker compose up -d --build
```

想回滚就把 `image:` 的 `:latest` 换成具体版本号（每个版本都推了 tag，例如 `xianer235/115-media-hub:0.16.21`）再 `docker compose up -d`。升级不会动 `config`，任务、订阅、Cookie 都保留。

### 备份与恢复

只需要备份 `config` 目录（设置、数据库、Cookie 全在里面）；`strm` 可以让任务重建。

```bash
docker compose stop
tar -czf 115hub-config-$(date +%F).tar.gz ./config      # 备份
# 恢复：把压缩包解回 ./config，再 docker compose start
docker compose start
```

### 改端口 / 看日志

- 改端口：方式 A 改 `ports` 左边（`"8080:18080"`）；方式 B 改 `.env` 的 `MH_PORT`，然后 `docker compose up -d`
- 容器日志：`docker compose logs -f --tail 200`
- 业务日志：宿主机 `logs/` 目录下的三个 `.log`

## 首次配置（5 分钟）

1. **授权网盘**：打开「参数配置」→「网盘与账号」→ 115 那栏点「扫码登录」，用微信小程序或电视端扫码（自动写入 Cookie，不会挤掉你手机上已登录的设备）；也可以粘贴 Cookie。其他网盘按需同法。
2. **配播放地址**：参数配置 →「播放与点播」→ 填 `STRM 对外访问地址`（例如 `http://192.168.1.20:18080`），确认「扫描后缀名」符合你的片源类型。
3. **建第一个任务**（二选一）：
   - 库大、更新少 → 「目录树任务」新增，选 115 文件夹后「生成并同步」
   - 已有固定目录、只想持续补新 → 「文件夹监控任务」新增，选扫描目录与 `strm` 输出目录
4. **验证**：到宿主机 `strm` 目录看有没有 `.strm` 文件；用文本编辑器打开一个，里面应该是一条指向本面板的播放地址（形如 `http://你的地址:18080/strm/proxy?path=...`）。
5. **接媒体服务器**：把 `strm` 目录挂给 Jellyfin / Emby / Plex，媒体库路径指向它，扫库即可播放（能不能直连 115、不占服务器带宽取决于播放端，见下面[播放说明](#播放说明)）。

可选能力：TMDB 识别（元数据与识别）、PanSou 盘搜、企业微信通知（通知推送）、115 签到、Seerr 点播（见 [Seerr 对接教程](docs/seerr-setup-guide.md)）、油猴脚本（见 [浏览器辅助脚本](docs/browser-script.md)）。

## 播放说明

`.strm` 里写的是本面板的播放代理地址（`/strm/proxy?path=...`），播放时由面板向 115 解析下载地址并返回 302 跳转。能否「直连 115、不经过服务器转发」取决于播放端：

- **Emby / Jellyfin / Plex 的网页播放器**：一般不会直连 115，而是由媒体服务器取流后再转发给浏览器，流量会经过媒体服务器（家庭 NAS）的上下行，受它的带宽限制，码率高或多人同时看时容易卡顿。原因有三点：
  - 网页播放器请求视频时走的是媒体服务器自己的流接口（如 `/Videos/{id}/stream`），由服务器去跟随 `.strm` 里的跳转，再转发给浏览器；
  - 浏览器会限制跨域资源：115 直链不返回跨域响应头，网页播放器直接请求会被拦下；另外 115 直链与请求时的 UA 绑定，链路上换了 UA 也会被拒；
  - 浏览器原生支持的封装和编码有限（MKV、DTS/TrueHD 音轨、部分字幕不能直接播），只能转码，而转码必然经过媒体服务器。
- **原生 / 第三方客户端**（Emby 官方 App、Infuse、VidHub、SenPlayer 等）：一般能跟随 302 直接连接 115 播放，不经过媒体服务器转发。但这不是绝对保证：客户端所在网络到不了 115、媒体服务器为该片子设置了转码或码率上限、或格式不被客户端支持时，仍会回退到服务器转发。
- **想避免占用家庭上行带宽**：优先用客户端播放；或者把媒体服务器 / 播放中转放到有公网带宽的机器上。

## 怎么选任务

| 需求 | 推荐方式 |
| --- | --- |
| 媒体库很大、更新不频繁 | `目录树任务` |
| 已有固定目录，想持续补新内容 | `文件夹监控任务` |
| 想按影片 / 剧集名称自动找资源 | `影视订阅任务` |
| 想把 115 转存、磁力离线、刷新串起来 | `资源中心 + Webhook + 文件夹监控任务` |
| 不想每次挑分类 | `接收夹` |
| 需要批量重命名刮削网盘文件 | `文件管理` |
| 想把一个网盘的文件搬到另一个网盘 | `文件管理`（复制 → 切到目标网盘 → 跨网盘粘贴）或 `任务 → 跨盘复制` |

> **接收夹**是「分类前的中转文件夹」，也是一个可选的**便捷入口**：磁力、转存、手动保存先统一丢进去，自动识别是电影还是剧集后搬进同盘分类目录。它**不是强制流程**——给电影、剧集各建一个监控任务、直接推到分类目录的老用法完全保留。115 的接收夹和普通监控任务共用同一个 Webhook 签名密钥，只是收到请求后的处理流程不同。

## 更多文档

README 只讲到「能跑起来、能播」。下面这些细节单独成篇：

- [跨盘复制](docs/cross-copy.md)：暂存目录、手动复制、订阅补源、限速与断点续传调参
- [Webhook 与接收夹](docs/webhook.md)：`/webhook/{任务名}` 协议、签名与防重放、接收夹整理规则
- [命令行工具](docs/cli.md)：`cli.py` 安装、25 个子命令、批量整理与目录树命令
- [环境变量](docs/configuration.md)：性能与网络相关的运行时变量（含「写进 `.env` 不生效」的坑）
- [浏览器辅助脚本](docs/browser-script.md)：油猴脚本功能、安装、iOS 用法、常见报错
- [Seerr 点播对接](docs/seerr-setup-guide.md)：把面板当 Radarr / Sonarr 用
- 开发者文档（架构、模块索引、测试约定）在 [`docs/superpowers/`](docs/superpowers/)

## 常见故障排查

| 现象 | 处理 |
| --- | --- |
| 启动报端口被占用 | 换端口：方式 A 改 `ports` 左边，方式 B 改 `.env` 的 `MH_PORT`，再 `docker compose up -d` |
| 容器起来了但页面打不开 | `docker compose ps` 看是否 `Up`；`docker compose logs --tail 200` 看报错；确认防火墙 / 安全组放通端口 |
| 换 compose 文件后「配置全丢了」 | 两种方式的默认数据目录不同（`./config` vs `./data/config`），把旧目录搬过去再启动 |
| 容器反复重启 | `docker compose logs -f` 看第一段异常；多半是目录权限或磁盘满 |
| 115 提示 Cookie 失效 / 风控 | 参数配置 →「网盘与账号」重新扫码；同时把「115 API 最小间隔」调大（默认 0.35 秒） |
| 扫码成功但任务仍报未登录 | 扫码后要点「保存全部配置」；确认服务器时间准确（偏差大会导致签名失败） |
| 登录提示 401 / 账号密码错 | 默认是 `admin` / `admin123`；改过密码就用新密码。忘了密码可停容器后改 `config/settings.json` 的账号密码字段 |
| ARM 设备拉不到镜像 | 官方镜像只有 `linux/amd64`，用仓库 `compose.yml` 本地构建（方式 B） |
| 连不上 TMDB / Telegram | 参数配置 →「网络代理」填 HTTP 代理；TG 同步线程数调低 |
| Seerr 连不上面板 | Docker Desktop 用 `host.docker.internal`；Linux / NAS 填宿主机局域网 IP。Root Folder 选 `/` |
| 生成了 STRM 但媒体库看不到 | 确认 `strm` 目录挂给了媒体服务器、媒体库路径指向它、扫描已完成 |
| 媒体库能看到片子但播放失败 | 检查「STRM 对外访问地址」是否填成媒体服务器能访问的地址；`.strm` 里应是面板的 `/strm/proxy?...` 播放地址，不是 115 直链 |
| 网页播放卡顿、NAS 上行跑满 | 网页播放器通常走媒体服务器转发，见[播放说明](#播放说明)；改用客户端播放通常可直连 115 |

## 近期更新

当前版本见 [`version.json`](version.json)，完整历史见 [`CHANGELOG.md`](CHANGELOG.md)。

- **0.16.25**：**阿里云盘登录改为内置网页版扫码**，扫码后自动启用，能浏览并保存别人的阿里分享；**阿里分享可以跨盘保存了**——资源中心选目标网盘（如 115）后走「转存阿里中转 → 跨盘复制 → 清理中转副本」，文件管理跨盘复制与**订阅阿里云盘补源**同步接入；修复资源中心打开阿里分享目录报错。

## 参与贡献

- 提代码前先看 [CONTRIBUTING.md](CONTRIBUTING.md)：本地启动、测试命令、代码约定与提交要求都在里面。
- 发现安全问题（尤其是凭据泄露、越权访问）请**不要**开公开 issue，按 [SECURITY.md](SECURITY.md) 的渠道私密上报。
- Bug 请用 issue 模板提交，填清版本号、部署方式和日志；功能建议请说明使用场景。
- 日志与截图里的 `115 Cookie`、`webhook_secret`、账号密码请自行打码后再贴。

## 许可证

本项目采用 [MIT 许可证](LICENSE)。你可以自由使用、修改、分发，也可以用于商业项目，只需在使用时保留原始版权声明与许可声明。

软件按「现状」提供，不附带任何明示或暗示的担保；因使用本项目产生的问题由使用者自行承担。

## 免责声明

本项目仅用于个人技术研究与个人媒体库自动化管理，不提供任何破解、绕过授权或商业化分发能力，也不鼓励将其用于任何侵权或违规场景。使用本项目即表示你已知悉并同意以下事项：

- 请仅在你有合法访问权限的数据、账号和资源范围内使用本项目，并遵守你所在地区法律法规及相关平台条款。
- `115 Cookie`、Webhook 密钥等凭据由使用者自行妥善保管；因凭据泄露导致的账号风险、数据泄露或资产损失需自行承担。
- 项目依赖第三方平台与网络环境（如 115、TG、TMDB 等），相关接口策略、可用性和返回结果可能随时变化，本项目不承诺持续可用或结果绝对准确。
