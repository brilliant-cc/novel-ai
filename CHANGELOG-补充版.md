# Novel AI 创作写作台 · 补充版变更记录

日期：2026-12-24。基线为原 `novel.zip` 解出的源码文本（已排除 `.env`、`.git`、sessions、真实 vault 与缓存）；本版在副本上实施，未改基线，未动问卷自动化项目。目标是春招可演示、可讲清，范围克制，未重写框架。

## 改了什么，为什么

### 1. 章节草稿全链路修复
- 修复 `GET /api/projects/{id}/drafts` 路由：原来要求路径含 `/drafts/`，无尾斜杠的列表请求落到了项目详情路由，章节列表一直加载失败。现在列表与详情都按路径段解析。
- 新增 HTTP 测试覆盖草稿列表、创建、保存、读取、删除全流程（`tests/test_supplemented.py`）。
- 顺带修复 CLI 入口忽略命令行参数的问题：`python -m literary_ai.cli --root . --port 18765` 之前会静默忽略参数、固定用默认端口，现在正确读取 `sys.argv`。

### 2. 作者画像待审阅前端闭环
- 前端新增“待审阅候选画像”区块，接通 `GET /api/profile/pending` 与 accept/reject，复用现有 review-zone 样式；文件名、预览、日期、置信度全部经 `escapeHtml` 转义，文件名用 `encodeURIComponent` 拼 URL。
- 修复 `stage_profile_update` 双重 frontmatter：候选画像文件原来有两段 `---` 文件头，接受时解析错位；现在合并为一段，并补了单文件头 + 接受/拒绝的服务层测试。

### 3. `.env` 配置加载
- `config.py` 新增标准库 `.env` 解析（空行、注释、`export` 前缀、引号值；不做变量展开），启动时加载项目根目录 `.env`，已存在的环境变量不被覆盖。
- 提供 `.env.example`（只有占位符），README 配置说明与代码对齐。

### 4. 脱敏示例 Vault 与离线演示
- 新增 `examples/demo-vault/`：虚构作品《雾港来信》、3 章草稿、2 个角色、1 条关系、主线大纲、1 个场景、示例作者画像和 1 条待审阅候选画像，格式与 `memory.py` 实际解析一致，有测试验证可加载。
- README 给出无 Key 离线演示步骤：复制示例 Vault 为 `vault/` 后启动，普通聊天走 heuristic 降级。
- 测试夹具在干净仓库无真实 `vault/` 时回退到示例 Vault，clone 后可直接跑测试。

### 5. Agent 护栏
- planner 计划步骤硬上限 5 步（`LITERARY_AI_AGENT_MAX_PLAN_STEPS` 可调），超长计划截断。
- reflector 不返回 `final_reply` 时，用各步产出拼回复兜底，不再存空消息。
- tool calling 轮次触顶返回已完成工具调用的部分结果，不再返回空字符串；带 `tool_calls` 的消息不再依赖 `finish_reason`；工具异常被捕获并回喂模型，不再整轮崩掉。
- 新增 mock 测试：步数截断、空反思兜底、轮次触顶部分结果、工具异常降级。

### 6. 仓库包装清理
- `pyproject.toml` 作者改为陈文杰，版本升至 0.2.0；README 去掉 `your-username` 占位、不存在的 LICENSE/README_EN 引用，Python 徽章与 `requires-python >=3.11` 对齐。
- 内部 `plan.md` 改为简洁的 `docs/roadmap.md`；移除未被代码引用的旧 `memory/` seed 文件（示例数据由 demo-vault 承担）。
- 新增 `.gitignore` / `.dockerignore`：`.env`、`data/`、真实 `vault/`、sessions、日志与缓存不入库。
- `Dockerfile` 为补充版依据部署文档重建的最小版（原包有 Dockerfile 但未随源码文本解出）；未验证 Azure 实际部署。

## 测试结果

- 全量测试：`PYTHONPATH=src python -m unittest discover -s tests` → **55 个测试全部通过**（原 43 个 + 新增 12 个；其中前端静态测试修正了对动态创建登录节点的误报，并新增 pending UI 接线断言）。
- 无 Key 本地冒烟：复制示例 Vault 后以 heuristic 模式启动服务，`GET /`、`/api/projects`、`/api/projects/demo-harbor/drafts`、`/api/profile/pending` 均返回 200，章节列表与待审阅候选正确返回。未联网，未使用任何真实密钥。

## 仍未做的事

- Agent 总超时、取消、成本统计；工具结果与草稿上下文纳入上下文预算。
- 文学工具结果另存为 review 对象的数据闭环；SSE 流式输出。
- 公网部署前的安全项：路径校验统一、Cookie 过期与 CSRF、请求体大小限制。
- 真实模型下的 Agent 成功率/耗时实测（需要可用模型 Key 后用示例作品跑并记录）。
- 截图、演示 GIF 与架构图；Azure 实际部署验证。

## 简历可写表述

> Novel AI 创作写作台（个人项目）：基于 Python 标准库与原生 Web 前端构建单人本地 AI 写作工作台，接入 OpenAI-compatible 大模型并提供本地 heuristic 降级；以 Obsidian Markdown Vault 管理作品、角色、关系、章节、场景等结构化对象，实现章节编辑与自动保存、作者画像候选人工审阅后写入。设计 Plan–Execute–Reflect Agent 流程，注册 7 个工具完成对象/章节读取、伏笔检查、节奏分析与草稿生成，带计划步数上限、工具轮次触顶部分结果返回等护栏；实现上下文优先级裁剪、会话归档与原子落盘、口令鉴权。提供脱敏示例 Vault 支持无 Key 离线演示，编写 55 个单元/集成测试。

不要夸大：不是 FastAPI/React/Next.js 项目；没有 RAG/向量库；不是多用户生产平台；未验证 Azure 上线；Agent 稳定性没有真实模型成功率数据支撑。
