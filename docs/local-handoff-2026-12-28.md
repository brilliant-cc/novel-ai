# Novel 本地修改交接记录（2026-12-28）

> **历史记录**：下文按迭代保留当时的界面、测试数量和限制。当前版本请先看 [2026-12-30 交接](local-handoff-2026-12-30.md)。现在可直接开写，场景计划可选；模型连接详情只在启动日志中核对。用户已反馈流式适配后的短句测试成功。

## 本次目标

修复通过 `--root` 指定项目目录时，存储相关相对路径错误地按进程当前工作目录解析的问题，并记录验证结果。

## 修改内容

- `src/literary_ai/config.py`
  - 新增配置路径解析逻辑。
  - `LITERARY_AI_VAULT_DIR`、`LITERARY_AI_DATA_DIR`、`LITERARY_AI_SESSION_FILE` 为相对路径时，统一相对于 `AppConfig.root_dir`（即 `--root` 目录）解析。
  - 绝对路径仍解析为对应绝对路径；默认 Vault、data 和 session 路径保持在应用根目录下。
- `tests/test_supplemented.py`
  - 新增相对路径回归测试，验证 Vault、data、sessions 和 logs 路径。
- `README.md`、`.env.example`
  - 补充相对路径基准说明。

## 验证结果

- 完整测试命令：`PYTHONPATH=src python -m unittest discover -s tests -v`
- 结果：**56 项通过，0 项失败**。
- `git diff --check`：通过。
- 现有自动化测试包含使用临时目录和 heuristic provider 的 HTTP 集成测试；本次没有单独手动启动应用并在浏览器逐页检查。
- 上下文预算相关单元测试包含在完整测试套件中并通过；本次未额外进行真实模型长输入裁剪验证。

## 真实模型验证

- 未执行真实模型请求。
- 未读取、配置或输出真实 API Key；模型名、Agent 工具调用次数及模型耗时均未验证。

## Bug 与修复

- 问题：配置中的相对 Vault/data/session 路径使用 `Path(...).resolve()`，导致其基于启动进程的当前目录，而非传给 `--root` 的应用目录。
- 复现方式：从项目目录以外的位置启动，并通过环境变量设置相对存储路径；旧实现会将路径指向当前目录下的位置。
- 修复：所有存储路径统一经根目录感知的解析函数处理。
- 回归：新增测试验证各路径均落在指定的临时应用根目录下。

## 截图与未验证项

- 截图：本次未生成。
- 未验证：真实模型端到端 Agent 成功率和真实工具调用链；手动浏览器页面检查；独立的长输入裁剪观测；跨设备/Tailscale 部署行为。


## 后续界面优化：右侧模块导航

- 右侧原本纵向堆叠的功能卡片已改为侧边栏标签切换：写作协作、作品讨论、作者画像、作品上下文、Obsidian 对象、归档预览。
- 当前模块保存在浏览器 `localStorage`；支持鼠标点击、方向键及 Home/End 键切换。窄屏会切换为横向可滚动导航。
- 未改动登录口令校验、认证后端、Vault 数据或模型配置；另修复登录遮罩在隐藏状态下仍覆盖页面的问题。
- 界面回归验证：`PYTHONPATH=src python -m unittest discover -s tests -v`（Windows PowerShell 对应设置 `$env:PYTHONPATH = 'src'`）结果为 **60 项通过**；`node --check src/literary_ai/web/app.js` 与 `git diff --check` 通过。未进行手动浏览器视觉验收。


## 登录遮罩回归修复

- 原因：`#login-gate` 的 ID 选择器优先级高于通用 `.hidden`，所以即使没有配置口令、登录层为空，遮罩仍可能维持 `display: flex` 并盖住页面。
- 修复：增加 `#login-gate.hidden { display: none; }`，并在认证状态为已登录/未配置口令时显式隐藏登录层。口令已配置但尚未登录时仍正常显示登录表单。
- 当前项目根目录 `.env` 中检测到非空 `LITERARY_AI_APP_PASSWORD`（未输出其值）；检查时 `127.0.0.1:8765` 没有服务监听，需启动当前项目后再验证口令提示。


## Agent heuristic 错误提示修复

- 测试时若启用 Agent 但 Provider 是本地 heuristic，后端会返回“不支持 Agent”的错误对象；此前 HTTP 仍回 200，前端误以为有 `session` 字段而报 `Cannot read properties of undefined (reading 'session_id')`。
- 现在后端对不支持的 Agent 请求返回 400，前端也校验 Agent 响应结构，因此会显示清晰的模型要求提示，不再抛 JavaScript 属性错误。
- 本地 heuristic 可验证普通写作和讨论的端到端流程；Agent 需要配置并启用远程兼容模型后再测。


## 2026-12-28 创作工作台分阶段重构

### 已完成

- 页面从并列功能卡片改为六阶段创作工作台：总览、设定、规划、写作、AI、资料归档。
- 新增 `src/literary_ai/planning.py`：规划对象以 Markdown 写入 `projects/<id>/plans/`，支持卷、篇章、章节和场景。
- 新增 `src/literary_ai/candidates.py`：AI 结果先保存到 `data/candidates/`，确认后才追加到章节。
- 新增 `src/literary_ai/workspace.py`：总览、设定、草稿、AI 任务和工具的业务编排。
- 新增 `src/literary_ai/storage.py`：路径边界、原子写入、版本哈希和线程锁。
- Agent 的 `propose_object_draft` 改为只提议、不直接写 Vault。
- `.env.example` 已恢复，明确应用口令、认证签名密钥和模型 API Key 的区别。

### 数据安全规则

- 旧 Vault 不自动迁移；“规划迁移”必须先预览，再用同一个 `preview_id` 确认。
- 生成结果默认进入候选区，不覆盖原稿。
- 草稿保存带 SHA-256 版本号；如果 Obsidian 或其他窗口先改了文件，接口返回 `draft_changed`。
- 候选确认默认追加；同一候选重复确认不会重复追加。
- 测试和浏览器验收使用临时 Vault；真实 `.env` 与真实 Vault 不应提交。

### 验证结果

- `PYTHONPATH=src python -m unittest discover -s tests -q`：后续 HTTP 测试补齐后共 **67 项通过，0 项失败**。
- `node --check src/literary_ai/web/app.js`：通过。
- `python -m compileall -q src`：通过。
- `git diff --check`：通过。
- 已用临时示例 Vault 手动打开页面，验收六阶段导航、创建章节规划、创建场景计划和 heuristic 场景候选生成。
- 未执行真实远程模型请求；Agent 仍需配置远程 OpenAI-compatible 模型。

### 启动与测试

```powershell
$env:PYTHONPATH = "src"
python -m literary_ai.cli --root .
# 浏览器打开 http://127.0.0.1:8765

python -m unittest discover -s tests -v
node --check src/literary_ai/web/app.js
```

启动已经运行过的旧服务时必须先停止并重新启动，否则浏览器仍会加载旧的后端代码和旧静态资源。

### 最终迭代补充

- 规划编辑支持调整标题、摘要、父级、状态、顺序、草稿绑定和对象关联；支持同级拖动及上下移动，并可删除无子节点的规划。
- AI 协作上下文选择和指定对象会随任务发送；作品讨论保留连续会话，不再错误地产生章节候选。
- 资料与归档页接入会话查看/预览/归档、Vault Markdown 浏览、作者画像接受/拒绝和迁移预览/确认。
- 新增 HTTP 集成测试覆盖规划 CRUD 流程、迁移预览/应用、候选编辑并追加、作品讨论会话、heuristic Agent 错误形状以及口令访问控制。
- 最终自动化验证：67 项 unittest 通过；`node --check`、`compileall`、`git diff --check` 通过。真实 Vault 未作为测试写入目标。
- 本轮最终微调后未再次进行完整的手动浏览器逐页视觉验收；完整业务流程已由临时 Vault HTTP 集成测试覆盖。未进行远程模型测试。



## 2026-12-29 服务器化部署补充

### 已完成

- 保留本地模式和示例模式，新增 `LITERARY_AI_DEPLOYMENT_MODE=server` 服务器模式。
- 新增 `compose.server.yml`、`Dockerfile` 非 root 运行配置和可选 Caddy HTTPS profile。
- 新增 `.env.server.example`，服务器模式必须配置应用口令和固定认证密钥。
- 增加 `/healthz`、`/readyz` 健康检查。
- 增加写接口 CSRF 校验、请求体大小限制和 HTTPS Secure Cookie。
- 增加 SIGTERM 优雅关闭，退出前保存会话状态。
- Tailscale 调整为可选内网访问方式，不再作为主要部署依赖。
- 新增 `docs/deploy-docker.md`、`scripts/backup-workspace.ps1` 和 `scripts/prepare-server-demo.ps1`，分别用于 Docker 部署/备份，以及只在目标目录为空时安全准备示例 Vault。
- 本地 Docker 体验《雾港来信》前需要运行 `prepare-server-demo.ps1`；Compose 不会隐式把示例数据注入持久化 Vault。

### 本地验证

```powershell
.\scripts\verify.ps1
if (-not (Test-Path .env.server)) { Copy-Item .env.server.example .env.server }
# 编辑 .env.server 后再运行 Docker
docker compose -f compose.server.yml up -d --build
```

本次环境未检测到 Docker CLI，因此只完成了 Compose YAML 静态解析、Python/JavaScript 检查和 71 项自动化测试；实际镜像构建与容器启动需要在安装 Docker 的机器上执行。

## 2026-12-30 快速创作：新书与续写共用一条流程

- 入口为“快速创作 / 正文 / 作品资料”；总览、结构规划和归档收在“更多功能”。只填书名即可开写，设定、卷、篇章、章节计划和场景均可省略。
- `POST /api/projects/{id}/generation/task` 最少只需 `{"prompt":"写一个雨夜重逢的开头"}`。正文生成优先使用指定章节或计划绑定，未指定时使用最近编辑章，同一时间取章号较大者。浏览器按作品记住当前章并优先恢复；原章不存在时回退到最近编辑章。
- `POST /api/candidates/{id}/apply` 可直接提交 `{}`，或在同一请求中提交 `content`（修改后的正文）。原 `PUT` 编辑接口仍然可用。生成后不会更换已绑定目标；草稿版本变化时先核对再确认，重复提交不会重复追加。
- 新书无草稿时只在确认正文候选时新增 `drafts/{id}/chapter-1.md`。不创建空白草稿，不改写 `project.md`，不要求额外的章节笔记或规划文件。若其他窗口已先创建章节，本次写入会暂停，需核对目标。
- 确认后自动打开正文；手动改稿仍需点击保存。切换工作区不会重置编辑中的内容。切换作品会清空上一本书的候选、对话及对象选择。
- 浏览器验收使用 Chromium、临时口令和独立 Vault：示例启动器（`打开示例模式.cmd -NoBrowser`）续写《雾港来信》；正式 CLI 从空库新建作品；另用窄屏访问 `server` 模式。验证候选确认前 Vault 不变、首章创建、追加、手动保存、刷新恢复、讨论，以及本地和服务器进程重启后的正文读取。采用 heuristic，没有连接付费模型或启动 Docker 容器。
- 重新体验前停止旧服务再启动。示例启动器每次新建临时 Vault，不能用重新启动示例来验证正式数据持久化。自动化检查运行 `scripts/verify.ps1`。
- 本轮 `scripts/verify.ps1` 通过 77 项测试及 JavaScript 语法、Python 编译、Git 空白检查。另用两个独立浏览器窗口同时创建首章和修改已有正文，两种冲突均先返回 409，核对并再次确认后原文保留、候选只追加一次。

## 2026-12-30 本地模型配置优先级

- 本地 CLI 和双击示例共用 `AppConfig.from_root()`。项目 `.env` 只要包含 `LITERARY_AI_PROVIDER`、`LITERARY_AI_BASE_URL`、`LITERARY_AI_API_KEY`、`LITERARY_AI_MODEL`、`LITERARY_AI_WIRE_API`、`LITERARY_AI_REASONING_EFFORT`、`LITERARY_AI_RESPONSES_STREAM` 之一，就把文件作为整套模型配置来源；不拼接其他来源的地址或密钥。未配置模型项时仍支持纯环境变量启动。
- Docker 的 `server` 模式优先整组使用部署环境变量。示例启动脚本显式使用 `local` 和临时存储，认证及路径仍按环境变量优先解析。配置解析不改写系统或进程环境。
- 停止旧服务并重新启动，在 `Provider:` 行检查 `model_source` 和模型名。配置选择正确与远程接口可用是两项独立检查，不要在日志或截图中分享 API Key。

## 2026-12-30 远程生成与错误提示

- `remote.py` 统一处理模型测试、候选、讨论和 Agent 的 Responses / Chat Completions 请求，保留自定义路径前缀与完整接口地址。
- 候选接收普通文本、分段文本和旧 `content` 包装。结构化任务仅在 HTTP 400/422 明确表示不支持 `text.format` 或 `response_format` 时移除该字段重试一次，返回值仍校验 JSON。鉴权、限流和超时不自动重试。
- 后端以 HTTP 502 和 `provider_*` 错误码返回本地定义的提示，不回传上游原始响应。快速创作的模型标签只显示模型名，错误提示仍持续可见。服务商、协议和配置来源见启动日志。上游 401 不触发工作台重新登录。
- Chromium 使用临时目录、测试口令与本机模拟模型服务，在示例、本地和 `server` 模式验证《雾港来信》第三章：模拟 401 后保留输入和登录，重试收到纯文本，编辑确认后才追加原稿，作品讨论能兼容不支持 `response_format` 的接口。未调用真实模型，未使用真实 Vault。

## 2026-12-30 模型 400 / 403 诊断

- HTTP 400/422 按上游错误字段区分模型、分组渠道、流式要求、接口和已知参数。对外只显示预定义说明和白名单参数名，不保存响应原文。测试短句不会根据 400 自动换接口、模型或改成流式重试。

- 旧提示只有 HTTP 状态，不能还原已发生的拒绝原因。新请求对 403 响应最多读取 8 KiB，按已知错误标识显示本地中文提示，区分网页、授权、额度、访问条件、内容和接口限制。未知错误不猜原因，不输出上游正文，不自动重试。
- 两种协议使用应用自身的 `User-Agent`，流式请求用 `Accept: text/event-stream`，其余用 `Accept: application/json`。403 的错误字段提到客户端标识时返回 `provider_client`，不回显服务商正文或自动重试。模型目录和生成接口的权限可能不同，不能据其中一项断言另一项可用。
- 快速创作页的“测试模型（可能计费）”调用 `POST /api/model/test`。接口沿用工作台认证和 CSRF，固定向当前模型发送一次短句，不使用客户端传入的文本或作品信息，不保存模型回复，不写入会话、候选或草稿。heuristic 下没有按钮，接口直接返回 400。
- Chromium 在临时目录的示例、本地与 server 模式使用本机模拟模型复测了 403、测试成功、保留输入、第三章候选确认追加与讨论。未调用用户的真实模型。实际拒绝原因仍需用新版本测试或核对服务商记录。

## 2026-12-30 GPT / Responses 接入

- 参照 CC Switch 的 Codex 预设组织配置，不读取外部客户端文件。保留 `.env` 和 `.env.server` 两种入口。`LITERARY_AI_WIRE_API` 可选，`responses` / `chat` 分别兼容 `openai_responses` / `openai_chat`。`LITERARY_AI_REASONING_EFFORT` 不填就不发送，填入后分别映射到 `reasoning.effort` / `reasoning_effort`。
- 未指定协议先看完整接口路径，再看旧 `mimo`、`deepseek` 预设（Chat），其余默认 Responses。完整路径与指定协议冲突时停止启动。通用 Chat 服务升级前若只填 `/v1`，需显式指定 `chat`。不根据 403 自动换模型或接口。
- Responses 请求使用 `instructions`、`input` 和 `store: false`，支持普通 JSON 和 SSE 流式响应。只采用完成的输出文本；推理项和工具调用仅用于当前 Agent 工具轮次，通过 `call_id` 回传结果，不把原始响应写进会话或正文。`store: false` 是请求参数，不代替服务商的隐私约定。
- 本地 Chromium 用模拟服务在示例、本地和服务器模式验证了协议显示、固定短句、403 保留输入、候选审阅后追加第三章、讨论的 JSON 参数兼容和 Agent 工具往返。未调用真实模型；服务商授权、模型名和计费仍需另行确认。

## 2026-12-30 Responses 流式线路

- 获准发送的一次真实短句请求返回 HTTP 400，确认该服务商当前的 `/v1/responses` 线路要求 `stream: true`。后续只用本机模拟服务验证，不代表修复后已完成真实计费接口验收。
- `LITERARY_AI_RESPONSES_STREAM` 默认 `auto`：`liangrekui` 预设或 `api.liangrekui.com` 主机的 Responses 请求自动流式，其余预设维持原行为。可按需指定 `true` / `false`，不影响 Chat Completions。与其他模型配置同源；不需要更改既有模型 ID、Key 或协议。
- 后端读取 SSE，以 `response.completed` 为完成信号。优先使用最终快照，缺少输出列表时使用已完成的 `response.output_item.done`，不重复拼接增量。中断、错误、拒绝或只有 `[DONE]` 不生成部分候选，也不执行未完成的工具调用。
- 模拟服务与 Chromium 覆盖示例、本地、服务器三种模式的测试、写作、审阅追加、讨论和 Agent 工具往返。用户随后反馈短句测试成功。需要排查时先检查启动日志 `Provider:` 行的 `stream=true`，不必重复发起付费测试。
