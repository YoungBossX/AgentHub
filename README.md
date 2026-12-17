<div align="center">

<img src="docs/images/showcase/brand-icon.png" alt="AgentHub 标识" width="80" height="80" />

# AgentHub

**让 Codex 和 Claude Code 在同一个工作台分工、改代码、互相审查。**

[项目主页](https://youngbossx.github.io/AgentHub/) · [协作实例](https://youngbossx.github.io/AgentHub/#evidence) · [快速开始](#快速开始) · [系统架构](#系统架构) · [评测报告](docs/evaluation-report.md)

</div>

## 项目简介

同时开着几个编程终端时，你可能在一个窗口改接口，另一个窗口写页面，还要把最新补丁复制给第三个助手审查。**评审看到的是哪一版？两个助手改了同一个文件怎么办？**

AgentHub 是一个面向本地开发者的多 Agent 编程工作台。它把分散在终端里的计划、执行记录、Git Diff 和验收结果放回同一个会话。你可以从一条需求追到一次运行，再从这次运行找到实际修改的文件。

- **一处小改动**　默认用单 Bot，直接告诉编程助手想改什么。需要时再指定前端、后端或代码检查。
- **一项跨模块需求**　切换到主控协作，按依赖安排实现和审查。可以让 Codex 写代码、Claude Code 审查，也可以让两个同角色助手各负责一个目标。
- **一次交付判断**　同时检查最新补丁、固定测试、评审意见和页面行为。代码有变化时，核对结果对应的版本再决定是否接受。

<img src="docs/images/showcase/workbench-dark.png" alt="AgentHub 协作工作台实拍，中央任务图展示接口、表单与两项审查的依赖关系" width="100%" />

*2026 年 10 月协作实拍。图中四个任务共同实现一个联系人示例应用。当前新会话默认显示一位编程助手。*

### 协作中最容易出错的三个地方

| 工程问题 | AgentHub 怎么处理 | 进一步了解 |
|---|---|---|
| 改动相互覆盖 | 会话独占 Git 工作树。内置 Demo 可为并行任务分配独立工作树，联合检查后才更新会话版本。 | [调度和隔离](docs/architecture.md#并行时谁能修改主工作树) |
| 刷新页面后丢失进度 | 每次尝试单独记录，事件写入 SQLite，页面按 SSE 游标补读。重试保留上一次失败原因。 | [事件回放](apps/api/app/routes/session_events.py) |
| 助手说已完成，实际功能仍有问题 | 用独立行为检查验证用户可见结果，同时追踪原缺陷和新增回归。 | [从补丁到验收](https://youngbossx.github.io/AgentHub/#evidence) |

### 用真实编程任务检验交付

把同一道题分别交给 Codex 和 Claude Code。两个 CLI 从相同源码独立开始，控制端保留隐藏检查和参考答案。所有分母都包含未能完成的交付。

| 评测批次 | 每道题检查什么 | 首轮通过 | 两个 CLI 均通过 |
|---|---|---:|---:|
| [v4 · 六个开源仓库的历史缺陷](openspec/changes/agenthub-coding-v4/paired/results.md) | Python、TypeScript、JavaScript 各 10 题，每题 6 项行为检查 | **59/60** | 29/30 题 |
| [v5 · 仓库级双故障](openspec/changes/agenthub-coding-v5/paired/results.md) | 12 题各注入两处故障，每题 16 项目标检查和 48 项相邻检查 | **21/24** | 9/12 题 |

四份未通过的交付均因 CLI 异常退出。两批结果只反映对应题目和配置，未运行上游完整测试。

**检查通过以后，我们继续找遗漏。** v5 有一份精度计算补丁通过了 64 项检查。增加 7 个边界输入后，发现 3 个结果仍偏离参考实现。[补测记录](openspec/changes/agenthub-coding-v5/paired/diagnostics.md)保留了具体输入和输出。后续评测可以据此增加边界用例，同时保留原始成绩。

[看五版评测设计与失败分析](docs/evaluation-report.md) · [复核评测归档](docs/agent-eval.md) · [浏览项目进展](docs/project-state.md)

## 交付文档

| 想了解什么 | 从这里开始 |
|---|---|
| 如何安装、切换助手、恢复数据 | [本地使用](docs/local-usage.md) · [数据迁移](docs/database-migrations.md) · [可选容器验证](docs/container-validation.md) |
| 一条需求怎样变成可验证的改动 | [在线案例](https://youngbossx.github.io/AgentHub/#evidence) · [执行链路](#执行链路) |
| 如何调度、隔离写入和恢复事件 | [架构图](docs/images/architecture.svg) · [架构与源码导读](docs/architecture.md) |
| 如何判断任务做对了 | [评测报告](docs/evaluation-report.md) · [Agent Eval 复现指南](docs/agent-eval.md) · [工作流验收](docs/workflow-evaluation.md) |
| 还有哪些使用限制 | [项目状态](docs/project-state.md) · [项目交付表](docs/local-project-delivery.md) · [扩展配置](docs/operator-guide.md) |
| 如何跟踪工程变更 | [项目约定](AGENTS.md) · [OpenSpec](openspec/changes) · [变更日志](docs/change-log.md) · [历史索引](docs/history/README.md) |

## 核心能力

| 开发中的问题 | 工作台的处理方式 |
|---|---|
| 一处小改动也要拆分任务吗？ | 单 Bot 根据需求和会话目标推断范围，也可以手动选择前端、后端或代码检查。自建助手支持别名、职责和运行时配置。 |
| 同角色的助手如何协作？ | 可用不同别名指定同一角色的多个 Bot。主控协调依赖，执行者可以请求澄清或交接，实际权限由目标和工具策略决定。 |
| 并行修改会互相覆盖吗？ | 会话各有独立工作树。默认写入串行，内置 Demo 的隔离并行路径在不同执行工作树上改动，汇合检查后才更新会话版本。 |
| 运行中断后如何追踪？ | 任务保留每次尝试，事件持久化到 SQLite。页面断线后按游标补读，重试保留原失败记录。 |
| 如何核对交付？ | 对照实际 Diff、固定检查、模型评审和 Vite React 预览。检查结果与源码版本绑定，旧结果与当前运行分开展示。 |
| 助手获得哪些上下文？ | 可引用消息、代码片段、附件和记忆快照。Skills 提供指令，兼容的 Codex 任务可通过受控 MCP 读取指定文档。 |

## 系统架构

![请求先经过规划、调度和适配器，再在工作树内执行。运行事件写入 SQLite，通过 SSE 回到工作台。](docs/images/architecture.svg)

### 四层设计

| 层次 | 关键职责 |
|---|---|
| 交互 | Next.js 工作台和 Windows 桌面端共享会话、任务与成果视图。 |
| 编排 | FastAPI 接收消息，生成任务图。调度器检查依赖、队列和写锁。 |
| 执行 | ProviderGateway 匹配运行时。Codex 与 Claude Code 通过本机 CLI 工作，ScriptedMock 是显式脚本兜底。 |
| 记录与验收 | SQLite 保存运行、事件及产物。SSE 负责进度更新，独立检查负责判断行为。 |

## 执行链路

以“新增联系人，拒绝大小写不同的重复邮箱”为例。

1. **明确任务。** 在主控协作中提出需求。历史样例拆成后端接口、前端表单和两项检查任务。
2. **核对写入。** 打开本次运行的 Diff，确认接口保存了记录，且比较完整邮箱地址时忽略大小写。
3. **分别验收。** 查看检查和评审对应的源码版本。打开预览，先验证正常提交，再使用同一地址的大小写变体。
4. **定位问题。** 如果任务完成但交互不符，保留失败输入，针对具体问题发起修复。部署卡片仅记录对应交付路径的状态。

<img src="docs/images/showcase/workbench-diff.png" alt="联系人接口代码差异：补齐新增记录保存逻辑，并对完整邮箱地址进行忽略大小写的判重" width="100%" loading="lazy" />

*真实 Diff 将任务与文件增删对应起来。图中示例补齐记录保存逻辑，并修正邮箱判重。*

<details>
<summary>示例应用：用联系人管理验证前后端协作</summary>

联系人管理是 Agent 生成的示例业务，用来验证后端接口、前端表单与 QA 审查的协作链路。AgentHub 本身负责调度和验收。

<img src="docs/images/showcase/workbench-process.png" alt="示例任务计划：后端接口、前端表单及两项 QA 审查，四个任务对应明确角色和执行状态" width="100%" loading="lazy" />

<img src="docs/images/showcase/result-preview-desktop.png" alt="生成的联系人功能：接口成功创建的演示联系人已出现在列表中" width="100%" loading="lazy" />

*新增联系人后更新列表，刷新页面仍可从当前服务读取记录。*

<img src="docs/images/showcase/result-preview-mobile.png" alt="重复邮箱被拒绝后出现中文错误提示，输入内容和已有联系人列表均保留" width="358" loading="lazy" />

*重复邮箱被拒绝时保留输入与已有列表，方便修改后继续提交。*

</details>

---

## 技术栈

| 模块              | 技术                                                    |
| ----------------- | ------------------------------------------------------- |
| **Web Workspace** | Next.js App Router、React、TypeScript、Tailwind CSS、本地 UI 组件 |
| **API**           | FastAPI、Pydantic、SQLModel                             |
| **Persistence**   | SQLite、SQLModel、Alembic 版本迁移                        |
| **Realtime**      | Server-Sent Events (SSE)                                |
| **Agent Runtime** | Codex CLI、Claude Code CLI、Adapter Abstraction         |
| **Isolation**     | Git Worktree、Target Scope、Target Lock                 |
| **Fixed Validation** | 原生固定检查，可选 Docker 预制镜像仅承载指定检查和测试 |
| **Demo Frontend** | Vite + React                                            |
| **Specification** | OpenSpec                                                |

---

## 项目结构

```text
AgentHub/
├── apps/
│   ├── api/        # FastAPI Agent Runtime
│   ├── desktop/    # Windows Electron 客户端
│   ├── web/        # Next.js Workspace
│   ├── demo/       # Vite React 示例目标
│   └── demo-api/   # FastAPI 示例后端目标
├── docs/           # Architecture / project docs
├── openspec/       # Spec / change records
└── scripts/        # Development scripts
```

---

## 核心模块

| 文件                     | 职责                                                 |
| ------------------------ | ---------------------------------------------------- |
| `planning.py`            | Mention 解析、Planner / LLM Planner、Task Graph 生成 |
| `planning_intents.py / intent_decisions.py` | 规则边界与统一意图识别结果，配套固定评测集 |
| `run_engine.py`          | TaskRun 主执行链路与运行生命周期                     |
| `provider_gateway.py`    | Provider 解析、健康、容量与运行时映射                |
| `scheduler.py`           | 任务依赖与可运行状态判断                             |
| `session_queue.py`       | Session 内任务队列与读写调度                         |
| `target_locks.py`        | Target 写锁管理                                      |
| `codex_adapter.py`       | Codex CLI 执行适配                                   |
| `claude_code_adapter.py` | Claude Code CLI 执行适配                             |
| `diffs.py`               | Git / 文件变更采集                                   |
| `previews.py`            | 本地 Preview 生命周期管理                            |
| `skills.py / mcp_gateway.py` | 版本冻结技能包及受控只读项目文档工具                |
| `memory_snapshots.py / memory_retrieval.py` | 作用域记忆、冻结快照及有界上下文检索       |
| `db_migrations.py`       | SQLite 状态检查、一致备份与 Alembic 离线升级            |

以上文件位于 [`apps/api/app`](apps/api/app)。完整前后端模块地图见[架构说明](docs/architecture.md)。

---

## 快速开始

### 环境要求

- Node.js `^20.19.0 || ^22.12.0 || >=24.0.0`
- pnpm 10.33.4（以 `package.json` 的 `packageManager` 为准）
- Python 3.11+（当前代码使用 `datetime.UTC`）
- Git，请使用包含提交历史的 Git 检出目录，创建会话工作树需要 Git 元数据。

当前锁文件中的 Vite 8 要求 Node `^20.19.0 || >=22.12.0`。Node 22.11 等更早的
22.x 版本可能在 Vitest 启动阶段表现为 `ERR_REQUIRE_ESM`。

### 1. 获取 V1 并安装 JavaScript 依赖

首次使用请先克隆仓库。已有检出目录可直接在仓库根目录安装依赖。

```bash
git clone --branch V1 https://github.com/YoungBossX/AgentHub.git
cd AgentHub
pnpm install --frozen-lockfile
```

仓库仅放行 `esbuild`、`sharp`、`unrs-resolver` 三个工具链依赖的构建脚本。不要使用
全量 `pnpm approve-builds --all` 绕过 `pnpm-workspace.yaml` 中的最小 allowlist。

### 2. 创建 Python 环境

macOS / Linux

```bash
python3 -m venv .venv
.venv/bin/pip install -r apps/api/requirements.txt
```

Windows

```powershell
python -m venv .venv
.venv\Scripts\pip install -r apps\api\requirements.txt
```

### 3. 安装 Demo 应用依赖

```bash
pnpm demo:setup
```

### 4. 检查并启动

```bash
pnpm doctor:local
pnpm dev:local
```

打开 `http://127.0.0.1:3000`。统一入口无需 Bash，自动初始化空 SQLite 或检查已有库版本，
启动产品 API 和 Web，等待实际就绪后给出地址。按 Ctrl+C 清理本次启动的服务。
启动不会安装依赖、重置数据库或执行模型。首次需要在界面新建会话。
已有无版本库须先停机并按[数据库迁移说明](docs/database-migrations.md)创建一致备份、离线升级。启动不再自动补列。

端口被其他服务占用时可显式指定，前后端地址及 CORS 会一起同步

```bash
pnpm dev:local --api-port 8001 --web-port 3001
```

需要内置演示后端时加 `--demo-api`，它使用目标契约固定的 5174 端口

```bash
pnpm dev:local --demo-api
```

Session 网页预览仍由 API 在实际运行的工作树中启动，不能用仓库根目录 Demo
页面代替 Agent 结果。详细配置、备份与恢复见 [本地使用说明](docs/local-usage.md)。

修改产品 API 源码时需要自动 reload，可继续分别使用 `pnpm dev:api` 和
`pnpm dev:web`。旧后端包装命令需要 Bash，统一入口的 API 不启用 reload。

#### Windows 桌面开发版

配置好上面的本地开发环境后，在 Windows x64 和 Node 22.12+（22.x）或 Node 24+ 环境运行

```powershell
pnpm install --frozen-lockfile
pnpm setup:desktop
pnpm dev:desktop
```

桌面窗口使用现有工作台。通过 **AgentHub → 在浏览器打开工作台**，可以在浏览器查看同一个会话。托盘可用时，点 × 隐藏窗口，后台服务继续运行。右键托盘选择「退出 AgentHub」停止本次服务。托盘初始化失败时关闭窗口会直接退出。首次安装 Electron 二进制由 `pnpm setup:desktop` 完成。端口选项和运行边界见 [桌面开发版说明](docs/local-usage.md#windows-桌面开发版)。

### 5. 发送任务

新会话默认使用**单 Bot**。选择内置演示目标，给编程助手发送「把首页按钮文案改为立即体验」。可保留自动判断，也可以指定本次范围。核对任务目标和允许修改的文件，计划等待启动时点击启动。

需要多人分工时，先切换到**主控协作**，再发送示例需求。

```text
@orchestrator 为演示应用构建一个登录页
```

真实执行需要本机 CLI 已安装、已登录，会向对应服务发送任务上下文并消耗额度。脚本兜底仅覆盖支持的示例，运行记录会标明来源。可以先看[在线协作案例](https://youngbossx.github.io/AgentHub/#evidence)。

### Python 环境与旧包装脚本

统一入口和旧后端包装命令会识别显式
`AGENTHUB_PYTHON_BIN`、当前工作树 `.venv`、主检出目录共享 `.venv` 以及激活的
Conda 环境。统一入口会拒绝无效的显式 Python 路径。旧检查/测试/数据库命令
仍通过 Bash 运行。pytest 使用每次运行独立的外部临时目录。

---

## 常用命令

```bash
pnpm doctor:local  # 只读检查依赖和端口，不调用模型
pnpm dev:local     # 一起启动产品 API 和 Web，退出清理自有服务
pnpm test:local    # 启动器定向测试，亦包含在 pnpm test
pnpm dev:web       # 启动 Web Workspace
pnpm dev:api       # 启动 FastAPI
pnpm demo:dev      # 启动 Demo App
pnpm db:init       # 初始化空库或为 current 库补缺失种子
pnpm db:status     # 只读检查数据库版本
pnpm db:migrate --backup-dir <新建的外部绝对目录> # 停机、一致备份与离线升级
pnpm check         # 代码检查
pnpm test          # 运行测试
```

---

<div align="center">


### AgentHub

[查看项目主页](https://youngbossx.github.io/AgentHub/) · [反馈问题或建议](https://github.com/YoungBossX/AgentHub/issues)

</div>
