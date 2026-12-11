# AGENTS.md - yt-dlp-web

基于 FastAPI、yt-dlp 和 Vue 3（Vite + TypeScript）的单用户定时下载管理器。当前主版本为 v4，Docker 部署，默认面向可信内网。

## 开发命令

本机 Python 必须使用 `uv`，前端使用 `npm`：

```bash
uv sync --locked
uv run pytest -q
uv run ruff check app tests
uv run pyright app
uv run pip-audit
(cd web && npm ci && npm run build)
uv run python -m app.main
```

启动前必须设置至少 32 个字符的 `APP_TOKEN`。不要退回 `pip install` 工作流。前端开发用 `cd web && npm run dev`，Vite 代理 `/api`、`/ws` 到 8080。

WSL 的 Ubuntu 使用 root 运行 Docker：

```bash
wsl.exe -u root -- bash -lc 'cd /mnt/c/dev/yt-dlp-web && docker compose build'
```

Windows 本地代理通常为 `127.0.0.1:7890`。从 WSL 或 Docker 构建访问 GitHub
较慢时，使用 WSL 默认网关地址作为代理：

```bash
PROXY_HOST=$(ip route | awk '/default/ {print $3; exit}')
docker compose build \
  --build-arg HTTP_PROXY="http://${PROXY_HOST}:7890" \
  --build-arg HTTPS_PROXY="http://${PROXY_HOST}:7890"
```

## 架构

```text
FastAPI (app/main.py)
  ├── TokenAuth
  ├── routes/api.py  -> /api/v1/*
  ├── routes/ws.py   -> /ws/logs?token=...
  ├── routes/browser.py -> /ws/browser?token=...（WebSocket ↔ Firefox 容器 VNC）
  ├── routes/web.py  -> web/dist 静态前端
  ├── DownloadManager (manager.py) -> 运行模式、循环等待、运行时状态、last_run.json
  ├── Runner (runner.py)           -> yt-dlp 子进程、输出解析、进程组终止
  └── LogBroadcaster (logs.py)     -> 有界队列、WebSocket writer、轮转日志
```

| 模块 | 职责 |
| --- | --- |
| `app/models.py` | v4 配置模型：`GeneralSettings`、`Subscription`、`Rule` |
| `app/sources.py` | 频道/播放列表输入解析与规范化 URL |
| `app/migration.py` | v2/v3 `channels` 迁移为订阅和规则 |
| `app/config_store.py` | 加载、校验、原子保存、线程安全的 `ConfigStore` |
| `app/paths.py` | 由环境变量决定的路径和二进制 |
| `app/ytdlp.py` | 纯函数：任务拆分、match filter、命令参数、输出行分类 |
| `app/discovery.py` | 来源解析、规则预览（只读元数据，不下载） |
| `app/browser_cookies.py` | 复制 Firefox Cookie 库并合并 WAL，交给 yt-dlp 读取 |
| `web/src/` | Vue 单页应用：`views/`、`components/`、`store.ts`、`api.ts` |

## API 约定

- `GET /api/health` 公开，其他 `/api/v1/*` 需要 `Authorization: Bearer`。
- 订阅 CRUD 使用 UUID。`PUT /subscriptions/{id}` 整体替换，规则 ID 由客户端保留。
- `PUT /api/v1/subscriptions/order` 必须提交完整且唯一的订阅 ID 排列。
- `POST /api/v1/subscriptions/bulk` 一次原子执行批量操作。
- 422 错误的 `detail[].loc` 以 `body` 开头，前端按字段路径（如 `rules.1.include`）显示。
- 设置使用 `PATCH /api/v1/settings`，未提交字段保持不变。

## 订阅与规则语义

- 配置数组顺序就是执行顺序。
- 同一来源可以有多个订阅；规则可以重叠，全部共用一个 archive。
- 每个订阅内先执行视频规则，再执行音频规则，所以重叠时视频优先。同类规则按配置顺序。
- 每条规则对其适用的每个分页单独运行一次 yt-dlp。
- 普通运行检查最新 `normal_limit` 条；`first_run` 使用 `first_run_limit`，只有所有任务成功（或分页不存在被跳过）才清除。
- 播放列表 `playlist_newest = "end"` 时用 `-I -N:` 取末尾 N 条。
- 标题正则经 `ytdlp.match_filter` 转义 `&` 和 `"`；修改时用 `yt_dlp.utils.match_str` 测试。
- 删除订阅不删除媒体文件和下载记录。
- 文件夹和子文件夹必须是单一安全路径段。

## 安全与路径

- `APP_TOKEN` 只从环境变量读取，不写入配置或镜像。
- 浏览器把 Token 存在 `localStorage`，默认只适合可信内网。
- 跨不可信网络必须使用 TLS 反向代理或 VPN。
- 下载根目录、配置目录、Cookie 和 archive 路径由环境变量固定，网页不能修改。
- 配置、Cookie 和运行摘要写入必须保持原子替换及 `0600` 权限。
- 不要允许用户输入进入 shell 命令；yt-dlp 始终通过参数数组启动，URL 前使用 `--`。

## 前端

- CSP 为 `script-src 'self'`、`style-src 'self'`：禁止内联脚本、内联事件处理器和 `v-html`。
- 所有颜色使用 `web/src/styles/app.css` 中的语义变量，必须同时检查浅色和深色主题。
- 交互必须支持键盘；抽屉和确认框使用 `dialog`，通知使用 `aria-live`。
- 移动端测试宽度至少覆盖 390px。
- Playwright 截图放在 `output/playwright/`，不要提交。

## 内置浏览器

- `docker-compose.firefox.yml` 中的 Firefox 不得发布端口，只加入私有 `browser` 网络；访问一律经过 `/ws/browser` 的 Token 校验。
- 不要给 yt-dlp-web 挂载 Docker socket 来控制 Firefox 容器。
- 前端 noVNC 禁用 H.264 编码（部分浏览器解码出绿屏）。
- `WEB_LISTENING_PORT=-1` 会让 jlesage 镜像的 nginx 启动失败，使用 `WEB_LOCALHOST_ONLY=1`。

## Docker 与发布

- 镜像分三阶段：Node 构建前端、Python 依赖与二进制、运行时。
- 运行镜像使用 UID `10001`、只读根文件系统、`init`、`cap_drop: ALL` 和 `no-new-privileges`。
- Python 依赖由 `pyproject.toml + uv.lock` 固定，前端依赖由 `web/package-lock.json` 固定，`web/.npmrc` 固定官方 npm 源，lockfile 里不能出现私有镜像地址。
- Deno、yt-dlp nightly 和 bgutil 插件版本在 `Dockerfile` 中固定；Deno 和 bgutil 更新时一起验证。
- 版本号在 `VERSION`、`pyproject.toml`、`web/package.json`、`web/package-lock.json` 四处必须一致，由 `.github/scripts/check_versions.py` 检查。Git tag 必须为 `v<version>`。

GitHub Actions：

| Workflow | 触发 | 作用 |
| --- | --- | --- |
| `checks.yml` | 被其他 workflow 调用 | 版本一致性、Ruff、Pyright、pytest、pip-audit、前端构建与 npm audit、镜像构建与容器冒烟测试 |
| `test.yml` | push main、PR | 调用 checks，同一分支新运行取消旧运行 |
| `release.yml` | tag `v*`、手动 | 校验 tag → checks → 推送镜像。tag 生成 `X.Y.Z`、`X.Y`、`X`、`latest`、`nightly`；手动运行只推 `nightly` |
| `update-ytdlp.yml` | 每天 03:17 UTC、手动 | 有新的官方 yt-dlp nightly 时改 Dockerfile，跑 checks，通过后合入 main 并触发 release 发布 `nightly` |
| `dependabot-automerge.yml` | Test 完成 | Dependabot PR 在最新提交通过 Test 后自动 squash 合并，并触发 release 发布 `nightly`（GitHub Actions 版本更新除外） |

Dependabot 每周检查 Actions、uv、npm 和 Dockerfile 基础镜像；Python 基础镜像只接受补丁版本。发布新版本：同步修改四处版本号，推送 main，等 Test 通过后推送 `v<version>` tag。
