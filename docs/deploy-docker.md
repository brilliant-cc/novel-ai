# Docker 服务器部署说明

本文把 Literary AI 从本机工具部署成单用户服务器工作台。当前仍然不需要数据库：Obsidian Vault 是长期数据真源，`data/` 保存会话、候选和日志等运行数据。

## 1. 本机模拟服务器

请在独立的测试项目副本中操作，不要把正式 `vault/`、`data/` 或 `.env` 复制进来。先停止占用本机 8765 端口的服务。与双击示例模式不同，Compose 使用当前项目下的持久化目录，不会创建临时副本。

首次准备服务器配置：

```powershell
if (-not (Test-Path .env.server)) { Copy-Item .env.server.example .env.server }
# 编辑 .env.server，填写 LITERARY_AI_APP_PASSWORD、LITERARY_AI_AUTH_SECRET、模型 API 配置
# 要在 Docker 里试用《雾港来信》时运行；只会复制到不存在或空的 vault/ 中
.\scripts\prepare-server-demo.ps1
docker compose -f compose.server.yml config --quiet
docker compose -f compose.server.yml up -d --build
```

如果要挂载自己的 Vault，请把它复制到项目根目录 `vault/`；不要对已有非空 `vault/` 运行示例准备脚本。模板默认使用 HTTP，确保本机验收时登录 Cookie 能正常工作。服务器模式要求应用口令和固定认证密钥；没有这两个值或仍是模板占位符时会拒绝启动。

公网 HTTPS 请按第 3 节设置真实域名和 `https://` 地址。

检查服务：

```powershell
Invoke-RestMethod http://127.0.0.1:8765/healthz
Invoke-RestMethod http://127.0.0.1:8765/readyz
docker compose -f compose.server.yml logs -f literary-ai
```

### 本机验收清单

1. 两个探针均应返回 HTTP 200。打开 `http://127.0.0.1:8765`，用应用口令登录，选择《雾港来信》。探针不验证模型权限。
2. 在「快速创作」直接续写第三章，不创建场景。检查候选确认前原文不变，编辑并确认后只追加一次。手动保存一次正文。
3. 再生成一条候选但不确认，创建一条可选规划，并发起作品讨论。记录章节末句、候选、规划标题和会话，供重启后核对。远程模型可能计费，只验数据时可将 `.env.server` 中的 `LITERARY_AI_PROVIDER` 设为 `heuristic`。
4. 先重启应用，等 `/readyz` 恢复后重新打开工作台核对上述内容。再重建应用容器，重复核对。两次都要检查挂载目录，不能仅看浏览器保留的输入。

```powershell
# 第一次：重启已有容器
docker compose -f compose.server.yml restart literary-ai
# 第二次：完成第一次核对后，再重建容器验证挂载持久化
docker compose -f compose.server.yml up -d --force-recreate literary-ai
```

结束本机验收时执行 `docker compose -f compose.server.yml down`。配置变更要重建应用容器，不能只执行 `restart`。

`down` 只停止容器，不删除 `vault/`、`data/` 或 Caddy 命名卷。不要使用 `down -v`，除非你已经确认要删除 Caddy 数据卷。

## 2. 目录和持久化

Compose 默认使用项目目录下的绑定挂载：

```text
vault/  -> /mnt/literary-ai/vault
 data/  -> /mnt/literary-ai/data
```

不要运行多个应用副本同时写入同一个 Vault。服务器模式按单实例设计，Compose 中已声明 `replicas: 1`。

Linux/VPS 上请注意挂载目录的写权限。镜像中的应用用户固定为 UID/GID `10001`，首次部署可执行：

```bash
sudo chown -R 10001:10001 vault data
```

如果你使用的是已有目录，请先备份再调整权限。Docker Desktop（Windows/macOS）通常不需要这一步；遇到写入失败时仍应优先检查共享目录权限。

容器镜像只包含代码和提示词，不包含：

- `.env` 或 `.env.server`；
- 真实 Vault；
- `data/`；
- API Key。

## 3. 域名和 HTTPS

默认启动只运行应用容器，应用在本机 `127.0.0.1:8765` 提供 HTTP。需要公网域名时：

1. 将域名 DNS 指向服务器；
2. 编辑 `.env.server` 的 `LITERARY_AI_PUBLIC_HOST` 和 `LITERARY_AI_PUBLIC_BASE_URL`；
3. 确保服务器 80/443 端口可以访问；
4. 启动 Caddy profile：

```powershell
docker compose -f compose.server.yml --profile https up -d --build
```

Caddy 会将域名转发到 `literary-ai:8765`，并负责 HTTPS 证书。应用 Cookie 会因为 `LITERARY_AI_PUBLIC_BASE_URL=https://...` 自动使用 `Secure` 属性。

如果服务器已经有 Nginx、Traefik 或云负载均衡，可以不启动 Caddy，只把反向代理指向应用容器的 8765 端口，并保持：

```env
LITERARY_AI_PUBLIC_BASE_URL=https://your-domain.example
LITERARY_AI_TRUST_PROXY=true
LITERARY_AI_COOKIE_SECURE=true
```

## 4. 模型和 Agent

服务器模式不会强制切换到 heuristic。模型配置从 `.env.server` 或服务器环境变量读取：

```env
LITERARY_AI_PROVIDER=openai_compatible
LITERARY_AI_BASE_URL=https://api.example.com/v1
LITERARY_AI_API_KEY=your-api-key
LITERARY_AI_MODEL=your-model
# LITERARY_AI_WIRE_API=responses
# LITERARY_AI_REASONING_EFFORT=medium
# LITERARY_AI_RESPONSES_STREAM=auto
```

`.env.server.example` 中的模型地址、密钥和模型名默认留空，避免示例占位文本被误认为真实凭据。`.env.server` 与本地 `.env` 相互独立；请把已验证可用的 Provider、Base URL、API Key 和模型名称单独填入服务器配置。若缺少地址、Key 或模型名，应用会回退到 heuristic；启动日志会显示实际 provider，Agent 只有远程模型可用时才会启用。部署后首先查看：

```powershell
docker compose -f compose.server.yml logs literary-ai
```

确认日志里的实际 provider、`wire_api`、模型名和 `model_source=environment`。GPT 默认请求 `/v1/responses`，可按需设置推理强度。旧 `mimo`、`deepseek` 预设默认使用 Chat；其他仅支持 Chat 的服务应设 `LITERARY_AI_WIRE_API=chat`。也可填写完整的 `/responses` 或 `/chat/completions` 地址自动选择协议；显式指定时必须与路径一致。详见 [模型配置](../README.md#配置模型)。

`liangrekui` 预设或主机 `api.liangrekui.com` 的 Responses 请求默认使用流式。其他要求 `stream: true` 的 Responses 线路可以在 `.env.server` 设置 `LITERARY_AI_RESPONSES_STREAM=true`，重建容器后检查启动日志 `stream=true`。事件流由后端接收，浏览器仍通过普通 HTTP 获取完成的候选，不需要修改 Caddy 配置。

登录后在快速创作页核对模型名，协议和流式设置请查看容器启动日志。点「测试模型（可能计费）」只发送固定短句，不发送作品。短句成功不代表工具调用或结构化输出一定可用。

## 5. 备份和迁移

停止写入后，在本地项目根目录运行：

```powershell
.\scripts\backup-workspace.ps1
```

脚本会生成：

```text
backups/literary-ai-workspace-YYYYMMDD-HHMMSS.zip
backups/literary-ai-workspace-YYYYMMDD-HHMMSS.json
```

脚本只打包源目录下存在的 `vault/` 和 `data/`，不读取项目配置来定位自定义目录。检查清单的 `included` 是否齐全；如果路径经过自定义，另行备份实际目录和会话文件。根目录的 `.env` 和 `.env.server` 需另行安全保存。压缩包内含正文和会话，不要提交 Git、放入构建上下文或公开分享。可通过 `-Destination` 指定项目外的私有目录。

**先做恢复演练**：将下方路径替换为本次清单路径，先比对 SHA256，再解压到全新目录。请勿直接解压到正在使用的 Vault。

```powershell
$manifest = Get-Content -Raw -Encoding UTF8 '.\backups\literary-ai-workspace-YYYYMMDD-HHMMSS.json' | ConvertFrom-Json
$zip = $manifest.archive  # 备份已移动时，改为实际 ZIP 路径
if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $manifest.sha256) { throw '备份校验失败' }
$restore = Join-Path $env:TEMP ('novel-restore-' + [guid]::NewGuid())
Expand-Archive -LiteralPath $zip -DestinationPath $restore
Get-ChildItem -LiteralPath $restore
```

检查恢复副本中的作品、章节、规划、会话和候选；若使用 Obsidian 隐藏配置或额外附件，也应单独核对。确认完整后才切换挂载目录，保留原目录以便回退。

迁移到服务器时：

1. 停止本地服务并创建备份；
2. 将 `vault/` 上传到服务器项目的 `vault/`；
3. 将需要保留的 `data/` 上传到服务器项目的 `data/`；
4. 复制 `.env.server.example` 为 `.env.server` 并填写服务器配置；
5. 启动 Compose；
6. 登录并确认作品、草稿、规划、角色和关系仍可读取；
7. 新建一条测试草稿，确认写入服务器挂载目录；
8. 保留本地备份，不自动删除本地数据。

服务器已有同名文件时，不要直接覆盖。先停止服务、另建备份，再人工合并。

## 6. Tailscale（可选）

Tailscale 不再是项目的主要部署依赖。服务器已经可以通过域名和 HTTPS 直接访问。如果希望不开放公网端口，也可以只通过 Tailscale 或其他 VPN 访问服务器；此时仍建议保留应用口令和固定认证密钥。

## 7. 常见问题

### 容器无法启动

检查：

```powershell
docker compose -f compose.server.yml logs literary-ai
```

服务器模式最常见原因是没有设置 `LITERARY_AI_APP_PASSWORD` 或 `LITERARY_AI_AUTH_SECRET`。

### 重启后登录失效

检查 `LITERARY_AI_AUTH_SECRET` 是否每次都变化。服务器必须使用固定值，不能依赖启动时自动生成的临时密钥。

### 重启后作品消失

检查 Compose 是否仍然挂载：

```text
./vault:/mnt/literary-ai/vault
./data:/mnt/literary-ai/data
```

不要把作品只写在容器内部文件系统。

### Agent 不可用

在启动日志中核对 provider 和模型名称，在 `.env.server` 中核对 API Key（日志不会显示 Key）。heuristic 模式可以验证本地流程，但不能执行 Agent。远程 Agent 还需要模型支持工具调用和结构化回复。

遇到模型 403 不会自动更换协议重试。请核对所选接口与模型授权。修改 `.env.server` 后运行 `docker compose -f compose.server.yml up -d --force-recreate literary-ai` 使容器重新加载配置。模型请求失败时请看快速创作表单中的具体提示；模型服务的 HTTP 401 与工作台登录口令无关。
