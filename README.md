<div align="center">

<img src="docs/images/showcase/brand-icon.png" alt="" width="60" />

# AgentHub

**让 Codex 和 Claude Code 分头写代码，在一个工作台里合并、预览和验收。**

[体验交互演示](https://youngbossx.github.io/AgentHub/) · [快速开始](#快速开始) · [协作案例](#执行链路) · [系统架构](#系统架构) · [评测报告](docs/evaluation-report.md)

</div>

<img src="assets/showcase/desk.png" alt="AgentHub 工作台，中央展示两个助手的执行记录，右侧展示 Git Diff。" width="100%" />

*一次真实并行任务中，Codex 为清单添加进度条，Claude Code 为键盘操作添加焦点样式。[切换查看分工、补丁和合并结果 →](https://youngbossx.github.io/AgentHub/#parallel)*

AgentHub 是运行在本机的单用户编程工作台，支持 Web 和 Windows 桌面端。小改动可以直接交给一个助手。跨模块需求由主控拆分，助手按依赖协作，你可以在同一个会话里查看代码差异、预览效果，核对每次修改对应的测试结果。

| 实测亮点 | 场景与结果 |
| --- | --- |
| [**38/38 项首轮通过**](https://youngbossx.github.io/AgentHub/#evidence) | 一道联系人保存联调题，Claude Code 和 Codex 分别实现后端与前端，联合验收覆盖接口、桌面和窄屏交互。 |
| [**节省 16.88% 时间**](https://youngbossx.github.io/AgentHub/#engineering) | 六个双文件需求，按任务选择协作方式，相比固定双助手串行，合计 Token 用量也减少了 **16.96%**。 |
| [**60/60 组累计通过**](https://youngbossx.github.io/AgentHub/#evaluation) | **多语言历史缺陷** · 6 个开源仓库、30 道题。Codex 和 Claude Code 分别作答，含复测，每组通过原有 6 项检查。 |
| [**24/24 组累计通过**](https://youngbossx.github.io/AgentHub/#evaluation) | **仓库级双故障** · 3 个 D3 项目、12 道题。两个 CLI 分别作答，含复测，每组通过原有 64 项检查。 |
| [**135/135 项最终通过**](https://youngbossx.github.io/AgentHub/#repair) | **三轮自动修复** · Claude Code 在两道数字格式化题上逐轮改进，第三轮通过全部 128 项原检查和 7 项追加边界检查。 |

## 执行链路

### 两个助手如何一起交付联系人保存功能？

用户点击保存后，页面需要立即显示新联系人，即使后台的列表请求迟一步返回。AgentHub 让两个助手围绕同一个接口约定协作。

1. **Claude Code 实现后端接口。** 校验姓名和邮箱，创建联系人后返回可读回的记录及唯一 ID。
2. **Codex 实现前端同步。** 用返回的 ID 合并新记录，忽略过期响应，单独处理保存与刷新状态。
3. **工作台联合验收。** 一次检查覆盖接口约定与两种屏幕尺寸下的交互，首轮通过 **38/38 项**。

[查看实际代码差异](https://youngbossx.github.io/AgentHub/#evidence) · [核对逐题记录](openspec/changes/agenthub-coding-v2/results.md)

## 快速开始

需要 Git、Python 3.11+、pnpm 10.33.4 和 Node.js（推荐 22.12+ 的 22.x 或 24+）。使用 Git 检出目录创建工作树。

```bash
git clone --branch V1 https://github.com/YoungBossX/AgentHub.git
cd AgentHub
pnpm install --frozen-lockfile
```

**Windows PowerShell**

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r apps\api\requirements.txt
```

**macOS / Linux**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r apps/api/requirements.txt
```

**准备并启动**

```bash
pnpm demo:setup
pnpm doctor:local
pnpm dev:local
```

打开启动器显示的地址，默认是 `http://127.0.0.1:3000`。新建会话，选择内置 Demo，给编程助手发送「把首页按钮文字改为立即体验」。核对文件范围，启动计划，在成果面板查看 Diff 和预览。

启动本身不调用模型。真实任务需要安装并登录对应 CLI，会向供应商发送任务上下文并消耗额度。脚本兜底仅支持指定示例，单独标注。已有数据库请先看[迁移说明](docs/database-migrations.md)。

[桌面客户端与托盘](docs/local-usage.md#windows-桌面开发版) · [依赖与端口](docs/local-usage.md) · [可选容器验证](docs/container-validation.md)

## 系统架构

![一次任务从计划到工作树、验收和事件回放的路径](assets/showcase/arch.svg)

| 核心能力 | 实现方式 |
|---|---|
| [隔离并行与合并](assets/showcase/branches.svg) | 内置 Demo 的独立任务可使用各自的 Git 工作树。集成工作树完成合并和联合验证后，主工作树再快进。外部项目采用串行写入。 |
| [跨 CLI 咨询](assets/showcase/seq.svg) | 助手可以向另一位助手提问。等待时释放写锁，收到答复后核对来源，在新轮次里继续执行。 |
| [执行记录与恢复](docs/architecture.md) | SQLite 保存每次执行和事件，SSE 按游标补读。重新打开会话后，可以沿时间线追踪任务、补丁与验证结果。 |

Next.js · TypeScript · FastAPI · SQLModel · SQLite · Git Worktree · SSE · Electron

## 按任务选择协作方式

小改动用单助手，前后端有依赖时依次执行，互相独立的改动可以并行。工作台给出调度建议，由你确认。

在隔离 Demo 的六个双文件需求上，三种策略各完成六份模型交付。单助手总用时最短。按任务选择策略时，有两题由单助手完成、两题串行、两题并行，相比固定双助手串行，少调用 **2 次 CLI**，节省 **37.378 秒**和 **99,387 Token**。

[交互对比耗时、Token 和调用次数](https://youngbossx.github.io/AgentHub/#engineering) · [实验条件与逐题数据](openspec/changes/agenthub-workflow-evaluation/adaptive-native-results.md)

## 评测与回归

**累计通过如何统计？** 每道题与每个 CLI 的组合只计一次。首轮或后续复测中，只要有一份模型交付通过该题全部原检查，就计为通过。人工补丁不计入，追加的兼容性检查单独报告。

[多语言题首轮记录](openspec/changes/agenthub-coding-v4/paired/results.md) · [双故障题首轮记录](openspec/changes/agenthub-coding-v5/paired/results.md) · [复测与兼容性检查](docs/evaluation-report.md#独立复测)

### 两道修复题，第三轮通过全部 135 项检查

Claude Code 在上轮补丁上继续修改。每轮用同一组独立检查验证本轮改动和原有行为，表中数字按检查项统计。

| 任务 | 原题 | 加入问题类别 | 加入具体行为差异 |
|---|---:|---:|---:|
| 数字分组与货币补零 | 55/64 | 61/64 | **64/64** |
| 有效位计算，含 7 个边界输入 | 68/71 | 69/71 | **71/71** |
| 通过的检查项 | 123/135 | 130/135 | **135/135** |

这组实验独立于首轮配对评测。五版编程题覆盖跨模块联调、开源历史缺陷和仓库级双故障。日常还使用 **310 条离线回归**和 **30 条保留题**，分别检查工作台行为与泛化表现。

[三轮修复记录](docs/evaluation-report.md#claude-code-第三轮自动修复) · [五版编程评测](docs/evaluation-report.md) · [Agent Eval 复现指南](docs/agent-eval.md)

## 参与项目

[项目进展](docs/project-state.md) · [变更记录](docs/change-log.md) · [设计与验证](openspec/changes) · [贡献指南](CONTRIBUTING.md) · [提交建议](https://github.com/YoungBossX/AgentHub/issues)
