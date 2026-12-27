# Literary Reader AI

<div align="center">

**单人本地 Obsidian 小说工程助手**

[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-blue.svg)](https://www.python.org/downloads/)

[功能特性](#-功能特性) · [快速开始](#-快速开始) · [架构设计](#-架构设计) · [配置说明](#-配置说明)

</div>

---

## 项目简介

Literary Reader AI 是一个专为中文小说创作者设计的本地化 AI 写作助手。它将 Web 工作台、Obsidian Vault 和大模型能力整合在一起，提供从灵感激发到定稿的全流程支持。

**核心理念：**

- Web 工作台作为主入口，提供流畅的交互体验
- Obsidian Vault 作为唯一长期真源，确保数据持久化
- 电脑本机运行所有服务，保护创作隐私
- 安卓通过 Tailscale 访问同一套页面，实现移动创作
- 大模型默认走 OpenAI-compatible，推荐 Mimo

## 功能特性

### 作者画像聊天

通过聊天逐步理解你的审美偏好、叙事偏好、改写偏好。会话归档后生成画像候选，进入待审阅队列。人工确认后才写入主画像，不会自动覆盖。

### 作品讨论

独立于画像聊天，不会更新画像。支持围绕设定、开局、大纲、角色、关系、章节、场景做连续多轮讨论。会话内保留历史上下文，不会每轮都像新聊天。

归档时写入讨论笔记 + 对象草稿页（如果绑定作品）。默认只新增草稿页，不会直接覆盖已有对象正文。

### 写作协作

支持讨论、分析片段、改写片段、生成场景、头脑风暴。绑定作品后可显式选择上下文来源（项目摘要、大纲、角色、关系、章节、场景、指定对象、当前草稿）。

上下文预算系统自动裁剪，不会撞 token 窗口。

### 文学工具

- **伏笔检查**：扫描章节，识别已铺设/已回收/悬而未决的伏笔，给出回收建议
- **节奏分析**：切分场景、生成情绪曲线、标出节奏瓶颈

### Agent 模式

在写作协作面板可切换。自动将复合意图拆成多步（Plan → Execute → Reflect）。每步可调用工具（读对象、读章节、伏笔检查、节奏分析、生成草稿）。

执行完成后反思检查质量，不满意自动重试。适合多步复合任务，简单聊天用普通模式。

### Obsidian 对象体系

作品、角色、关系、章节、场景、笔记、分析都以 Markdown 对象存在。所有 vault 输出带 YAML frontmatter，兼容 Dataview / Properties。支持对象间联动回写，草稿、讨论结果、对象网络都会沉淀进 Obsidian Vault。

### 码字区域

左侧边栏编辑器，自动保存到 `vault/drafts/`。支持选中文本发送到 AI 讨论，支持从 Obsidian vault 导入已有 .md 文件。

### 夜间模式

右上角 ☽ / ☀ 按钮切换日间/夜间模式。偏好保存在 localStorage，刷新后保持。深色主题：深蓝紫背景 + 暖色强调色 + 低对比度文字。

### 安全

- Cookie + HMAC 签名认证
- 密码常量时间比较，防时序攻击
- 登录限速（5 次/分钟）
- 会话落盘原子写入（RLock + tmp + os.replace）

## 快速开始

### 安装

```bash
# 进入项目目录后安装（无第三方运行时依赖）
python -m pip install -e . --no-build-isolation
# 或不安装，直接用 PYTHONPATH 运行，见下方离线演示
```

### 启动服务

```bash
python -m literary_ai.cli --root .
```

默认访问 `http://127.0.0.1:8765`。

### 配置模型

复制 `.env.example` 为 `.env` 后填写（启动时自动加载 `.env`，已存在的环境变量优先、不会被覆盖），或直接设置环境变量：

```bash
cp .env.example .env
# 编辑 .env，填入 LITERARY_AI_BASE_URL / LITERARY_AI_API_KEY / LITERARY_AI_MODEL
```

不配置模型时自动降级到本地 heuristic，可离线演示基础流程；Agent 模式需要远程模型。

### 无 Key 离线演示（示例 Vault）

仓库带脱敏示例 Vault（虚构作品《雾港来信》、3 章草稿、角色/关系/大纲/场景对象和一条待审阅候选画像）。先复制一份再启动，避免改动示例本身：

```bash
cp -r examples/demo-vault vault
PYTHONPATH=src python -m literary_ai.cli --root .
# 打开 http://127.0.0.1:8765
```

演示路径：左侧码字区选择《雾港来信》看章节列表与正文 → 作者画像区处理待审阅候选画像（接受/拒绝）→ 作品上下文与对象区浏览角色、关系、大纲 → 普通聊天走本地 heuristic 回复。

### Tailscale 远程访问

```bash
# 暴露本地端口
tailscale serve --bg 8765

# 查看地址
tailscale serve status
```

安卓浏览器打开 `https://<device>.<tailnet>.ts.net`，输入口令即可访问。

## 架构设计

### 目录结构

```
literary-reader-ai/
├─ vault/                    # 长期真源（画像、会话归档、作品对象、讨论笔记）
├─ data/                     # 运行时目录（活跃会话、日志），不应同步
├─ src/literary_ai/
│  ├─ web/                   # Web 前端
│  ├─ agent/                 # Agent 工具注册表与循环
│  ├─ config.py              # 环境变量驱动的配置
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
| `config.py`         | 环境变量驱动的配置                   |
| `models.py`         | 全部数据类                       |
| `provider.py`       | LLM 调用层 + 上下文预算 + 工具调用      |
| `memory.py`         | vault 读写（画像、证据、作品、对象、草稿）    |
| `service.py`        | 会话生命周期 + agent 模式           |
| `vault.py`          | 会话归档写入（带 YAML frontmatter）  |
| `workflows.py`      | 顶层编排                        |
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
| `LITERARY_AI_PROVIDER` | —   | provider 名称                |
| `LITERARY_AI_BASE_URL` | —   | OpenAI-compatible Base URL |
| `LITERARY_AI_API_KEY`  | —   | API Key                    |
| `LITERARY_AI_MODEL`    | —   | 模型名                        |

### 安全

| 变量                         | 说明                        |
| -------------------------- | ------------------------- |
| `LITERARY_AI_APP_PASSWORD` | 应用口令，跨设备访问时必须配置           |
| `LITERARY_AI_AUTH_SECRET`  | Cookie 签名密钥，缺失时自动生成（重启失效） |

### 运行目录

| 变量                      | 默认值         | 说明                |
| ----------------------- | ----------- | ----------------- |
| `LITERARY_AI_VAULT_DIR` | `./vault`   | Obsidian Vault 路径 |
| `LITERARY_AI_DATA_DIR`  | `./data`    | 运行时目录             |
| `LITERARY_AI_HOST`      | `127.0.0.1` | 监听地址              |
| `LITERARY_AI_PORT`      | `8765`      | 监听端口              |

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

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

## 路线图

见 [docs/roadmap.md](docs/roadmap.md)。补充版变更记录见 [CHANGELOG-补充版.md](CHANGELOG-补充版.md)。

## 说明

单人本地项目，未做多用户与公网生产部署；跨设备访问前请配置 `LITERARY_AI_APP_PASSWORD` 与 `LITERARY_AI_AUTH_SECRET`。
