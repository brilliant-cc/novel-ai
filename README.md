# Literary Reader AI

<div align="center">

**单用户私有 Obsidian 小说创作工作台**

[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-blue.svg)](https://www.python.org/downloads/)

[快速开始](#快速开始) · [功能特性](#功能特性) · [配置模型](#配置模型) · [Docker 部署](docs/deploy-docker.md) · [当前交接](docs/local-handoff-2026-12-30.md)

</div>

---

## 项目简介

Literary Reader AI 是一个专为中文小说创作者设计的 AI 写作工作台，支持本机运行，也可部署到 Docker 服务器。它将 Web 工作台、Obsidian Vault 和大模型能力整合在一起，提供从灵感激发到定稿的全流程支持。

**选作品或填书名 → 输入想法 → 审阅候选 → 确认写入。** 不必先创建大纲、章节计划或场景。想先试用，双击 Windows 项目根目录的 `打开示例模式.cmd`，在《雾港来信》中续写一段即可。

| 目的 | 入口 | 数据位置 |
| --- | --- | --- |
| 体验示例 | [打开示例模式.cmd](#体验示例作品) | 每次新建临时副本，不改正式作品；沿用现有模型，远程调用可能计费 |
| 本地正式写作 | [PowerShell 启动](#启动服务) | 默认使用项目下的 `vault/` 和 `data/` |
| 部署单用户服务 | [Docker Compose](docs/deploy-docker.md) | 绑定挂载 `vault/` 和 `data/`，使用独立的 `.env.server` |
| 自动检查 | `.\scripts\verify.ps1` | 临时测试数据，不打开交互网站 |

## 功能特性

### 作者画像聊天

通过聊天逐步理解你的审美偏好、叙事偏好、改写偏好。会话归档后生成画像候选，进入待审阅队列。人工确认后才写入主画像，不会自动覆盖。

### 作品讨论

独立于画像聊天，不会更新画像。支持围绕设定、开局、大纲、角色、关系、章节、场景做连续多轮讨论。会话内保留历史上下文，不会每轮都像新聊天。

归档时写入讨论笔记 + 对象草稿页（如果绑定作品）。默认只新增草稿页，不会直接覆盖已有对象正文。

### 写作协作

支持讨论、分析片段、改写片段、生成场景、头脑风暴。绑定作品后可显式选择上下文来源（项目摘要、大纲、角色、关系、章节、场景、指定对象、当前草稿）。

系统按配置的上下文预算裁剪输入。若服务商的实际限制更低，请减少上下文选择。

### 文学工具

- **伏笔检查**：扫描章节，识别已铺设/已回收/悬而未决的伏笔，给出回收建议
- **节奏分析**：切分场景、生成情绪曲线、标出节奏瓶颈

### Agent 模式

在「快速创作 → 我想」中选择「Agent · 复杂多步任务」。需要支持工具调用和结构化回复的远程模型；本地 `heuristic` 只能体验普通流程。Agent 将复合意图拆成多步（Plan → Execute → Reflect）。每步可调用工具（读对象、读章节、伏笔检查、节奏分析、生成草稿）。

执行完成后反思检查质量，不满意自动重试。适合多步复合任务，简单聊天用普通模式。

### Obsidian 对象体系

作品、角色、关系、章节、场景、笔记、分析都以 Markdown 对象存在。所有 vault 输出带 YAML frontmatter，兼容 Dataview / Properties。支持对象间联动回写，草稿、讨论结果、对象网络都会沉淀进 Obsidian Vault。

### 快速创作

示例、本地和服务器模式共用一套创作流程：**选作品或填书名 → 输入想法并生成 → 审阅后确认写入**。

- **新书**：只填书名即可进入“快速创作”。输入第一段的想法，修改候选后点“确认写入第一章”。生成或拒绝候选都不会创建空章节。
- **续写**：默认恢复该作品上次打开的章节；没有有效记录时选择最近编辑的一章。可以在“写入位置”改选其他章节。审阅区会标明本次目标，点“确认追加”后自动打开对应正文。
- **手写**：进入“正文”直接编辑，点“保存”写入 `vault/drafts/<project_id>/chapter-N.md`。刷新能恢复已保存的章节，不会恢复尚未保存的输入。
- **按需规划**：简介、风格、卷章结构和场景都可以以后再补。“更多功能”里保留总览、结构规划和归档。选用已绑定章节的场景时，会自动使用该章节。

### 规划层与旧 Vault 兼容

每个作品可以使用以下新增目录：

```text
vault/projects/<project_id>/plans/
├── volumes/   # 卷
├── arcs/      # 篇章
├── chapters/  # 章节计划
└── scenes/    # 场景计划
```

旧的 `outline/`、`characters/`、`relations/`、`scenes/` 和 `drafts/` 不会被自动移动、删除或覆盖。结构规划页会把旧对象显示为只读兼容项；只有用户确认“迁移预览”后，才会新增 `plans/` Markdown 文件。

### AI 候选审阅

场景生成、改写、分析和头脑风暴结果先写入 `data/candidates/<project_id>/`，不会直接覆盖正文。候选可以编辑、拒绝或确认：

- 默认确认方式是追加到目标章节；
- 替换正文必须提供明确的选区和版本号；
- 草稿在 Obsidian 或其他窗口被修改后，旧页面保存会收到 `draft_changed`，不会覆盖新内容；
- 同一候选重复确认不会重复追加。

### 夜间模式

右上角 ☽ / ☀ 按钮切换日间/夜间模式。偏好保存在 localStorage，刷新后保持。深色主题：深蓝紫背景 + 暖色强调色 + 低对比度文字。

### 安全

- Cookie + HMAC 签名认证
- 密码常量时间比较，防时序攻击
- 登录限速（5 次/分钟）
- 会话落盘原子写入（RLock + tmp + os.replace）

## 快速开始

### 启动服务

需要 Python 3.11+，无第三方运行时依赖。Windows 可以直接在项目目录运行：

```powershell
Set-Location D:\novel-ai
$env:PYTHONPATH = 'src'
python -m literary_ai.cli --root .
```

也可先用 `python -m pip install -e . --no-build-isolation` 安装项目包，之后无需设置 `PYTHONPATH`。

默认访问 `http://127.0.0.1:8765`，以启动窗口显示的地址和 `Vault directory` 为准。按 `Ctrl+C` 停止。正式写作前确认目录正确；已有作品请先备份，勿让本地和 Docker 服务同时写同一份 Vault。

登录口令是 `LITERARY_AI_APP_PASSWORD`，不是模型 API Key。本地模板默认不启用口令；需要登录保护时设置口令和固定的 `LITERARY_AI_AUTH_SECRET`，再重启。已登录的浏览器可点右上角「退出」重新验证口令。

### 配置模型

**本地和双击示例模式优先读取项目根目录的 `.env`。** 如果已经有 `.env`，请直接编辑，不要用模板覆盖。首次配置可在 PowerShell 执行：

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

**GPT 接入示例**：在同一份 `.env` 编辑以下配置，每个变量只写一次。离线使用则保留 `LITERARY_AI_PROVIDER=heuristic`，无需配置模型 Key。

```env
LITERARY_AI_PROVIDER=openai_compatible
LITERARY_AI_BASE_URL=https://api.example.com/v1
LITERARY_AI_MODEL=your-model
LITERARY_AI_API_KEY=your-api-key
# 以下可省略；只在服务商要求时指定
# LITERARY_AI_WIRE_API=responses
# LITERARY_AI_REASONING_EFFORT=medium
# LITERARY_AI_RESPONSES_STREAM=auto
```

对照 CC Switch 的 Codex/GPT 预设，`base_url` 对应 `LITERARY_AI_BASE_URL`，`model` 对应 `LITERARY_AI_MODEL`，`wire_api` 对应 `LITERARY_AI_WIRE_API`，`model_reasoning_effort` 对应 `LITERARY_AI_REASONING_EFFORT`。使用服务商确认支持的模型 ID，不要把 `env_key` 的变量名当作 Key。本项目只用自己配置的 API Key 做 Bearer 认证，不读取 CC Switch、Codex 的登录状态、`auth.json` 或 `config.toml`。

- **一般情况下不必填协议**：GPT 和通用服务默认使用 Responses。域名或 `/v1` 都请求 `/v1/responses`，自定义前缀则在其后加 `/responses`。
- **Responses 流式接入**：选择 `liangrekui` 或使用主机 `api.liangrekui.com` 时会自动发送 `stream: true`，不需要改 `.env`。后台接收完整结果后再交给页面审阅，不会边生成边改草稿。其他仅支持流式的 Responses 服务可设置 `LITERARY_AI_RESPONSES_STREAM=true`。
- **兼容旧配置**：地址写到 `/chat/completions` 或 `/responses` 会自动识别并保留完整路径。未指定协议或完整路径时，旧 `mimo`、`deepseek` 预设仍用 Chat。其他只支持 Chat 的服务，尤其是升级前只填了域名或 `/v1` 的通用配置，请设 `LITERARY_AI_WIRE_API=chat`。协议与完整路径冲突时拒绝启动，不尝试另一个接口。
- **配置来源**：本地和示例只要 `.env` 定义了上述任一模型项，就整组使用文件配置，缺项不从 Windows 补齐；服务器优先整组使用部署环境变量（Compose 由 `.env.server` 注入）。缺少地址、Key 或模型名时回退到 heuristic。口令、认证密钥、存储路径仍是环境变量优先。
- **生效方式**：重启服务，在启动日志 `Provider:` 行核对 `model=`、`wire_api=`、`stream=` 和 `model_source=`。这些只代表配置已加载，不代表远端已授权。

Windows 旧模型变量可选清理：按 `Win + R`，运行 `sysdm.cpl` → 高级 → 环境变量，只删除确认不再使用的模型变量，不要删除口令或认证密钥。重新打开终端后再启动。

#### 可选：在配置文件中切换 DeepSeek 和 GPT

参考 `.env.example` 的分组配置。将 `LITERARY_AI_DEFAULT_MODEL` 设为下表其中一项，再重启服务（示例模式也要重新打开）。这是启动时选模型，不是网页下拉切换。

| 选择值 | 必填配置 |
| --- | --- |
| `deepseek_flash` | `DEEPSEEK_BASE_URL`、`DEEPSEEK_API_KEY`、`DEEPSEEK_FLASH_MODEL` |
| `deepseek_pro` | `DEEPSEEK_BASE_URL`、`DEEPSEEK_API_KEY`、`DEEPSEEK_PRO_MODEL` |
| `gpt` | `GPT_BASE_URL`、`GPT_API_KEY`、`GPT_MODEL` |
| `heuristic` | 无，明确使用本地模式 |

分组模式只读取选中组的模型参数，不借用其他组或旧环境变量的密钥。未填齐所选组会提示缺少的变量名。DeepSeek 组使用 `https://api.deepseek.com` 时请求 `/responses`，默认开启 Responses 流式接收；如需 Chat，填写完整的 `/chat/completions` 地址。未设置选择值则保留原来的单模型规则。

#### 快速创作提示模型错误时

快速创作输入框下方只显示模型名，离线时显示「本地模式」。右上角保留主题切换和退出入口。服务商、协议、流式设置和配置来源请看启动日志的 `Provider:` 行。页面仍显示旧标签时按 `Ctrl+F5`；修改 `.env` 后则需重启服务，单纯刷新不会重新加载配置。

远程模式下可先点模型名旁的 **测试模型（可能计费）**。它只向当前配置的模型发送一次固定短句，不发送输入框内容、作品、草稿或作者画像，不生成候选或会话。测试不会自动运行，费用取决于模型服务商。

- **短句测试返回 HTTP 400**：先看提示是否指出渠道、模型、协议、流式要求或参数名。测试不发送正文，不必删稿。若未识别出原因，请按时间核对服务商后台的错误记录。能读取模型列表不等于生成接口可用。
- **短句测试也返回 HTTP 403**：此次拒绝与作品内容无关。按页面提示核对可用模型、密钥和接口权限；若没有具体原因，请在服务商后台按时间查对应请求记录。不要粘贴密钥或完整错误响应。
- **403 提到了客户端标识（User-Agent）**：本项目以 `Literary-Reader-AI` 自身身份请求模型接口，不使用其他客户端的登录身份。请向服务商确认该令牌或套餐是否允许第三方应用直接调用，先不要反复换模型或重复提交作品。
- **短句能返回文本，写作仍失败**：基础请求可用，但这不代表长上下文、结构化输出或工具调用都可用。请结合失败任务的提示检查写作要求和所选上下文。
- **不会自动切换协议或模型**。只有结构化任务遇到 HTTP 400/422 且明确不支持 `text.format` 或 `response_format` 时，才会去掉该可选参数，向同一接口再试一次，仍要求返回 JSON 对象。
- **模型 HTTP 401 / 403**：核对模型 Key、服务地址和模型权限，不是网站登录口令。**404 / 405**：核对接口路径和模型名称。**429**：检查频率限制与额度。**超时**：可先减少勾选的上下文再试。
- 快速创作允许直接返回正文，作品讨论和 Agent 的规划、复核仍需结构化输出。失败时提示留在表单中，输入保留，不会自动切换成离线模型，也不会直接写入正文。排查时只需提供提示内容，不要分享 `.env` 或密钥。

### 体验示例作品

Windows 双击 `打开示例模式.cmd`，或在项目根目录运行 `.\scripts\start-demo.ps1`。脚本把 `examples/demo-vault` 复制到 `%TEMP%` 下的独立目录，在本机空闲端口打开网站。使用脚本显示的地址，不要固定访问 8765。关闭示例服务时在新控制台按 `Ctrl+C`。

1. 打开《雾港来信》，在「快速创作」选「写开头 / 续写正文」，核对「写入位置」。
2. 输入「雨停后，写两人在码头的重逢」，点「生成候选」。修改候选，再点「确认追加」，在「正文」检查原文是否仍在。
3. 想试对话时，在「我想」里选「和 AI 讨论作品」，发送消息后点「预览归档」。实际归档从「更多功能 → 资料与归档 → 会话归档」执行。

示例隔离的是文件，**不是模型或口令**。没有远程模型时可用 `heuristic` 体验普通流程；已有远程配置时，发送内容可能计费。每次启动都会得到新副本，请勿把示例当作正式存档。

### Tailscale 可选访问

Tailscale 不再是项目的主要部署方式。项目可以直接部署到 Docker 服务器，通过域名和 HTTPS 访问；如果不希望开放公网端口，也可以继续使用 Tailscale 或其他 VPN 访问服务器：

```bash
tailscale serve --bg 8765
tailscale serve status
```

即使使用内网访问，服务器模式仍必须配置 `LITERARY_AI_APP_PASSWORD` 和固定的 `LITERARY_AI_AUTH_SECRET`。

### Docker 服务器模式

项目提供通用 Docker 部署，适合 VPS、云主机或其他容器平台。服务器模式仍是单用户私有工作台，不是多用户 SaaS；Obsidian Vault 继续作为长期数据真源。

```powershell
if (-not (Test-Path .env.server)) { Copy-Item .env.server.example .env.server }
# 编辑 .env.server，填写应用口令、固定认证密钥和远程模型配置
# 可选：只在空白测试目录中准备《雾港来信》，正式部署跳过此行
# .\scripts\prepare-server-demo.ps1
docker compose -f compose.server.yml up -d --build
```

本机访问 `http://127.0.0.1:8765`。模板默认使用 HTTP；需要域名和 HTTPS 时，填写 `LITERARY_AI_PUBLIC_HOST`，并把 `LITERARY_AI_PUBLIC_BASE_URL` 改成真实的 `https://` 地址后运行：

```powershell
docker compose -f compose.server.yml --profile https up -d --build
```

详细的 Docker、Caddy、持久化、备份和迁移说明见 [docs/deploy-docker.md](docs/deploy-docker.md)。

## 架构设计

### 目录结构

```
literary-reader-ai/
├─ vault/                    # 长期真源（画像、会话归档、作品对象、讨论笔记）
├─ data/                     # 活跃会话、候选、日志；与 Vault 一起备份
├─ src/literary_ai/
│  ├─ web/                   # Web 前端
│  ├─ agent/                 # Agent 工具注册表与循环
│  ├─ config.py              # 项目配置和环境变量
│  ├─ workspace.py           # 工作台聚合
│  ├─ planning.py            # 规划和迁移
│  ├─ candidates.py          # 生成、审阅和写入
│  ├─ remote.py              # 远程协议与流式响应
│  ├─ storage.py             # 路径校验、版本和原子写入
│  ├─ models.py              # 全部数据类
│  ├─ provider.py            # LLM 调用层 + 上下文预算 + 工具调用
│  ├─ memory.py              # vault 读写
│  ├─ service.py             # 会话生命周期 + agent 模式
│  ├─ vault.py               # 会话归档写入
│  ├─ workflows.py           # 顶层编排
│  ├─ server.py              # HTTP 路由
│  ├─ auth.py                # Cookie + HMAC 认证
│  ├─ session_store.py       # 原子写入会话落盘
│  └─ context_budget.py      # 按优先级裁剪上下文
└─ prompts/                  # 提示词文件
```

### Vault 结构

```text
vault/
├─ profile/
│  ├─ author_profile.md
│  ├─ profile_updates.md
│  ├─ memory_reviews.md
│  └─ pending/              # 待审阅画像候选
├─ sessions/
├─ evidence/
├─ outputs/
├─ inbox/
├─ drafts/
│  └─ <project_id>/
│     └─ chapter-N.md
└─ projects/
   └─ <project_id>/
      ├─ project.md
      ├─ plans/              # volumes/、arcs/、chapters/、scenes/
      ├─ characters/
      ├─ relations/
      ├─ chapters/
      ├─ scenes/
      ├─ outline/
      ├─ notes/
      ├─ reviews/
      └─ outputs/
```

### 模块职责

| 模块                  | 职责                          |
| ------------------- | --------------------------- |
| `config.py`         | 本地、示例、服务器配置解析与启动校验 |
| `workspace.py`      | 汇总作品、章节、规划、候选和会话 |
| `planning.py`       | 规划树、旧对象兼容、迁移预览和确认 |
| `candidates.py`     | 生成候选、编辑、拒绝和确认写入 |
| `storage.py`        | 路径校验、版本计算与原子写入 |
| `models.py`         | 全部数据类                       |
| `provider.py`       | LLM 调用层 + 上下文预算 + 工具调用      |
| `memory.py`         | vault 读写（画像、证据、作品、对象、草稿）    |
| `service.py`        | 会话生命周期 + agent 模式           |
| `vault.py`          | 会话归档写入（带 YAML frontmatter）  |
| `workflows.py`      | 顶层编排                        |
| `remote.py`         | Responses 与 Chat Completions 协议转换、请求与错误处理 |
| `server.py`         | HTTP 路由                     |
| `auth.py`           | Cookie + HMAC 认证            |
| `session_store.py`  | 原子写入会话落盘                    |
| `context_budget.py` | 按优先级裁剪上下文                   |
| `agent/tools.py`    | 工具注册表（7 个工具）                |
| `agent/loop.py`     | Plan → Execute → Reflect 循环 |

## 配置说明

### 模型接入

| 变量                     | 默认值 | 说明                         |
| ---------------------- | --- | -------------------------- |
| `LITERARY_AI_PROVIDER` | `openai_compatible` | 服务商预设；本地模板显式选用 `heuristic` |
| `LITERARY_AI_WIRE_API` | 自动 | `responses` / `chat`，也接受 `openai_responses` / `openai_chat` |
| `LITERARY_AI_RESPONSES_STREAM` | `auto` | `true` / `false` 强制启用或关闭 Responses 流式接入，不影响 Chat Completions |
| `LITERARY_AI_REASONING_EFFORT` | 不发送 | 可选推理强度，以所选服务和模型支持的档位为准 |
| `LITERARY_AI_BASE_URL` | —   | OpenAI-compatible Base URL |
| `LITERARY_AI_API_KEY`  | —   | API Key                    |
| `LITERARY_AI_MODEL`    | —   | 模型名                        |

### 安全

| 变量                         | 说明                        |
| -------------------------- | ------------------------- |
| `LITERARY_AI_APP_PASSWORD` | 应用口令；服务器模式必须配置，建议本地也启用       |
| `LITERARY_AI_AUTH_SECRET`  | Cookie 签名密钥；服务器模式必须使用稳定的随机值 |

### 运行目录

| 变量                      | 默认值         | 说明                |
| ----------------------- | ----------- | ----------------- |
| `LITERARY_AI_VAULT_DIR` | `./vault`   | Obsidian Vault 路径 |
| `LITERARY_AI_DATA_DIR`  | `./data`    | 运行时目录             |
| `LITERARY_AI_SESSION_FILE` | `<data_dir>/sessions.json` | 会话文件 |
| `LITERARY_AI_HOST`      | `127.0.0.1` | 监听地址              |
| `LITERARY_AI_PORT`      | `8765`      | 监听端口              |

`LITERARY_AI_VAULT_DIR`、`LITERARY_AI_DATA_DIR` 和 `LITERARY_AI_SESSION_FILE` 支持相对路径；相对路径以应用根目录（`--root` 指定的目录，未指定时为当前工作目录）为基准解析。绝对路径保持不变。

### 上下文预算

| 变量                        | 默认值      | 说明             |
| ------------------------- | -------- | -------------- |
| `LITERARY_AI_MAX_CTX`     | `120000` | 最大上下文 token 数  |
| `LITERARY_AI_CTX_RESERVE` | `8000`   | 预留给回复的 token 数 |

### Agent 参数

| 变量                              | 默认值 | 说明          |
| ------------------------------- | --- | ----------- |
| `LITERARY_AI_AGENT_MAX_STEPS`   | `6` | 单步最大工具调用轮次  |
| `LITERARY_AI_AGENT_MAX_PLAN_STEPS` | `5` | planner 计划步骤数上限 |
| `LITERARY_AI_AGENT_MAX_RETRIES` | `2` | 反思失败后最大重试次数 |

## 测试

Windows 在项目根目录运行（需 Python 3.11+ 和 Node.js）：

```powershell
.\scripts\verify.ps1
```

脚本执行单元和 HTTP 集成测试、JavaScript 语法检查、Python 编译检查及 `git diff --check`。模型相关测试使用本地规则或模拟响应，不需要付费 Key。安装 Docker 且存在 `.env.server` 时还会校验 Compose 配置，不会构建镜像或验证容器重启。

单独运行测试套件（其中也有调用 Node.js 的前端静态测试）：

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

## 维护与交接

- [当前交接（2026-12-30）](docs/local-handoff-2026-12-30.md)：验收结果、故障排查和接手顺序。
- [Docker 部署与备份](docs/deploy-docker.md)：单实例部署、HTTPS、持久化及恢复。备份前先停止写入。
- [路线图](docs/roadmap.md) · [前期交接记录](docs/local-handoff-2026-12-28.md) · [早期变更记录](CHANGELOG-补充版.md)。
