# yt-dlp-web

单用户的 yt-dlp 定时下载管理器。后端是 FastAPI，前端是 Vue 3 + Vite，用 Docker 部署，默认面向可信内网。

主要功能：

- 订阅 YouTube 频道（视频、直播、Shorts 分页）或播放列表。
- 每个订阅可以配置多条下载规则。每条规则有自己的标题包含/排除正则、视频或音频格式、适用分页和子文件夹。
- 规则可以重叠。所有规则共用一个下载记录（archive），**视频规则先于音频规则执行**，所以同一个视频同时匹配两类规则时只下载视频。
- 规则预览：在保存之前读取最新标题，逐条显示会由哪条规则下载、是否已经下载过。
- 单次运行、循环运行、只跑首次下载、运行所选订阅；重启服务后继续循环倒计时。
- 实时日志（按常规/问题/全部筛选、搜索），以及每个订阅上一次运行的结果和失败原因。

## 开发

Python 使用 uv，前端使用 npm：

```bash
uv sync --locked
(cd web && npm ci && npm run build)

export APP_TOKEN="$(openssl rand -hex 32)"
CONFIG_ROOT=./config DOWNLOAD_ROOT=./downloads uv run python -m app.main
```

前端开发时可以另开一个终端运行 Vite，它会把 `/api` 和 `/ws` 代理到 `http://127.0.0.1:8080`：

```bash
cd web && npm run dev
```

检查命令：

```bash
uv run ruff check app tests
uv run pyright app
uv run pytest -q
uv run pip-audit
(cd web && npm run build)   # 包含 vue-tsc 类型检查
```

浏览器访问 `http://127.0.0.1:8080`，输入同一个 `APP_TOKEN`。Token 保存在浏览器 `localStorage`，只适合可信内网。

## Docker

```bash
cp .env.example .env
# 把 .env 里的 APP_TOKEN 换成 openssl rand -hex 32 的输出
docker compose up -d
```

Compose 默认拉取 `ghcr.io/sliots/yt-dlp-web:nightly`。镜像标签：

- `X.Y.Z`、`X.Y`、`X`、`latest`：推送 `vX.Y.Z` tag 时发布。
- `nightly`：每次发版时更新；yt-dlp 有新的官方 nightly 时，CI 自动更新 Dockerfile、通过全部检查后合入 main 并重新发布。

想固定版本时把 Compose 里的镜像改成 `:4` 或具体版本号。

默认端口映射是 `0.0.0.0:8080:8080`，可通过 `HOST_BIND_IP`、`HOST_PORT` 调整。容器使用 UID `10001`、只读根文件系统、`init`、`cap_drop: ALL` 和 `no-new-privileges`。

Windows/WSL 部署：

```bash
cd /mnt/c/dev/yt-dlp-web
export APP_TOKEN="$(openssl rand -hex 32)"
export FIREFOX_PROFILE_PATH="/mnt/c/Users/YOUR_USER/AppData/Roaming/Mozilla/Firefox/Profiles/YOUR_PROFILE.default-release"
docker compose -f docker-compose.wsl.yml up -d
```

WSL 配置沿用原有的数据目录 `/mnt/c/data/yt-dlp-gui`，升级后不需要搬迁数据。目录必须允许 UID `10001` 写入：

```bash
sudo mkdir -p /mnt/c/data/yt-dlp-gui/{config,downloads}
sudo chown -R 10001:10001 /mnt/c/data/yt-dlp-gui
```

### 内置浏览器（登录 YouTube 账号）

`docker-compose.firefox.yml` 增加一个 Firefox 容器，画面显示在管理面板的「浏览器」页：

```bash
docker compose -f docker-compose.yml -f docker-compose.firefox.yml up -d
```

- Firefox 不发布任何端口，只在私有的 `browser` 网络上开放 VNC。yt-dlp-web 通过需要 `APP_TOKEN` 的 WebSocket（`/ws/browser`）把画面转给面板里的 noVNC。
- 在「浏览器」页登录 YouTube，然后在同一页点「改用此浏览器」，或在设置里选择浏览器配置 `firefox`、目录 `/firefox/profile`。
- Firefox 运行时，新 Cookie 可能还在 `cookies.sqlite-wal` 里。yt-dlp-web 每轮下载、解析和预览前会把数据库连同 WAL 复制到临时目录并合并，再交给 yt-dlp，原配置只读挂载、不会被修改。
- 中文或密码可以用「粘贴文本」送到远程剪贴板，再在浏览器里按 Ctrl+V。

PO Token provider 的部署和排查见 [docs/po-token.md](docs/po-token.md)。

## 订阅和规则

- 来源支持 `@handle`、频道 URL、`UC...` 频道 ID、播放列表 URL（包括 `watch?v=...&list=...`）和播放列表 ID。
- 同一个来源可以出现在多个订阅里，页面会提示但不会阻止。
- 订阅列表的顺序就是执行顺序，可以拖动或聚焦拖动柄后按 ↑ ↓ 调整。
- 每次运行，频道的每个分页只检查最新 N 条（设置里的“每次检查最新”）。播放列表同样只检查 N 条，可以选择最新内容在列表开头还是末尾。
- 打开“首次下载”的订阅会检查最多“首次下载最多检查”条历史内容；所有任务都成功后自动关闭。频道没有某个分页（例如没有直播）不算失败。
- 一个订阅会拆成多个 yt-dlp 任务：先跑所有视频规则，再跑音频规则；每条规则对它适用的每个分页各跑一次。
- 会员限定视频默认跳过：频道分页里带会员标记的视频不会被请求；没有标记的列表里报 "Join this channel" 的视频会记到 `members_only.json`，之后按 ID 跳过。订阅里打开「下载会员限定内容」后不再跳过（需要登录的账号已加入会员；补下以前的视频时同时打开「首次下载」）。
- 删除订阅只删除配置，不删除媒体文件和下载记录。

## 配置与路径

配置保存在 `CONFIG_ROOT/config.toml`（`schema_version = 4`），写入使用临时文件、fsync、原子替换和 `0600` 权限。

旧版（v2/v3）的 `channels` 会在启动时自动迁移：同一频道、同一文件夹的多条记录合并为一个订阅，每条旧记录变成一条规则（下载格式、标题过滤、分页都保留），设置相同的记录合并成一条规则。迁移前的文件备份为 `config.toml.pre-v4-<时间>.bak`，`archive.txt` 原样沿用。

以下路径由部署环境决定，网页不能修改：

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `APP_TOKEN` | 无 | 必填，至少 32 个字符 |
| `CONFIG_ROOT` | `config`（镜像内 `/app/config`） | 配置、日志、下载记录目录 |
| `DOWNLOAD_ROOT` | `/downloads` | 下载根目录 |
| `DOWNLOAD_ARCHIVE` | `archive.txt` | 下载记录文件名（相对 `CONFIG_ROOT`） |
| `COOKIES_FILE` | `CONFIG_ROOT/cookies.txt` | Cookie 文件 |
| `YTDLP_BIN` | `yt-dlp` | yt-dlp 可执行文件 |
| `YTDLP_PLUGIN_DIR` | `/opt/yt-dlp-plugins` | yt-dlp 插件目录（PO Token provider） |
| `FFMPEG_WRAPPER_DIR` | 空 | 传给 `--ffmpeg-location` 的目录 |
| `WEB_DIST` | `web/dist` | 前端构建产物 |
| `BIND_HOST` / `PORT` | `0.0.0.0` / `8080` | 监听地址 |
| `ENABLE_SELF_UPDATE` | `false` | 是否允许网页更新 yt-dlp |
| `BROWSER_VNC_ADDR` | 空 | 内置浏览器的 VNC 地址，例如 `firefox:5900`；为空时不显示「浏览器」页 |
| `BROWSER_PROFILE_DIR` | 空 | 内置浏览器的 Firefox 配置目录，供「改用此浏览器」使用 |

## API

- `GET /api/health` 公开，其余 `/api/v1/*` 需要 `Authorization: Bearer <APP_TOKEN>`。
- WebSocket 日志：`/ws/logs?token=<APP_TOKEN>`；内置浏览器画面：`/ws/browser?token=<APP_TOKEN>`（最多 2 个同时观看）。反向代理不应记录原始 WebSocket URL。
- 订阅：`GET/POST /api/v1/subscriptions`、`PUT/DELETE /api/v1/subscriptions/{id}`、`PUT /api/v1/subscriptions/order`、`POST /api/v1/subscriptions/bulk`。
- 工具：`POST /api/v1/sources/resolve`（联网解析来源）、`POST /api/v1/preview`（按草稿规则预览标题匹配）。
- 运行：`GET /api/v1/status`、`POST /api/v1/runs`（`once`/`loop`/`first`/`selected`）、`POST /api/v1/runs/stop`。
- 设置：`GET/PATCH /api/v1/settings`，Cookie：`POST /api/v1/cookies`、`POST /api/v1/cookies/text`。

不要把 Token 模式直接暴露到公网，跨不可信网络请使用 TLS 反向代理或 VPN。
