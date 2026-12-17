<div align="center">

<img src="docs/images/showcase/brand-icon.png" alt="" width="60" />

# AgentHub

**让 Codex 与 Claude Code 分工开发，在同一个工作台核对每次改动。**

[项目主页](https://youngbossx.github.io/AgentHub/) · [协作案例](#执行链路) · [快速开始](#快速开始) · [架构设计](#系统架构) · [评测报告](docs/evaluation-report.md)

</div>

<img src="assets/showcase/desk.png" alt="AgentHub 工作台。两个助手各自在独立工作树中修改进度条和焦点样式，右侧展示 Git Diff。" width="100%" />

*2026 年 12 月真实任务回看 · Codex 修改进度条，Claude Code 调整键盘焦点样式。[查看并行合并结果](https://youngbossx.github.io/AgentHub/#parallel)*

AgentHub 是面向本地单用户的编程工作台。平时直接交给一个助手。需要分工时，主控按依赖安排任务，保留每次尝试、实际 Git Diff 和对应的验证结果。工作台支持 Web 和 Windows 桌面端，真实执行使用本机已配置的 CLI。

## 执行链路

### 保存成功了，为什么又提示失败？

如果创建请求已返回 201，刷新列表却超时，再让用户提交一次就可能写入重复记录。首次加载的旧响应还可能覆盖刚保存的数据。

在 [coding-v2 前后端联调题](openspec/changes/agenthub-coding-v2/protocol.md)中，两个助手在隔离 Demo 中按依赖先后执行。

1. **Claude Code 处理后端。** 确保创建后能读回记录，拒绝重复邮箱和全空白姓名。
2. **Codex 处理前端。** 忽略迟到的旧响应。写入成功、列表刷新失败时保留成功状态，真正写入失败时允许重试。
3. **独立检查。** 首轮通过 **38/38 项**，覆盖接口、异常回执、桌面与窄屏交互。这是一道联合交付题。[逐题回执](openspec/changes/agenthub-coding-v2/results.md) · [查看两段实际补丁](https://youngbossx.github.io/AgentHub/#evidence)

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

| 工程问题 | 处理方式 |
|---|---|
| 两个助手能否同时写入？ | 默认串行。内置 Demo 可显式启用[独立工作树](assets/showcase/branches.svg)，在集成工作树合并和联合检查后再快进。外部项目保持串行。 |
| 需要请另一位助手决策怎么办？ | 提问后释放执行锁，校验回复来源，创建新轮次继续。[跨 CLI 咨询时序](assets/showcase/seq.svg) |
| 页面断线或任务失败怎么办？ | SQLite 保存每次 TaskRun 和事件，SSE 按游标补读。重试保留失败记录。[实现细节](docs/architecture.md) |

Next.js · TypeScript · FastAPI · SQLModel · SQLite · Git Worktree · SSE · Electron

## 多个助手什么时候值得用？

同一批 **6 个双文件需求**，每个策略每题运行一次。下表按实际模型交付汇总，含调度、执行、合并与验收。

| 策略 | CLI 调用 | 合计耗时 | 合计 Token |
|---|---:|---:|---:|
| 单 Bot | 6 | 124.889 秒 | 282,244 |
| 双 Bot 串行 | 12 | 221.392 秒 | 585,912 |
| 按任务选择单人、串行或并行 | 10 | 184.014 秒 | 486,525 |

相对固定双 Bot 串行，按任务选择策略少用 **16.88% 时间、16.96% Token**。这批小任务中，单 Bot 最快、用量最低。因此工作台默认从单 Bot 开始，有明确分工时再选择协作。

首次进入平台有 10/18 直接完成，另有 7 次路径检查失败、1 次排队中止。补跑未调用模型的单元后，18 份实际交付通过。统计不含启动故障排查时间。小样本和工具配置限制了结论的适用范围。[原始对照与敏感性分析](openspec/changes/agenthub-workflow-evaluation/adaptive-native-results.md)

### 评测与回归

日常使用 [310 条离线回归及 30 条保留题](docs/agent-eval.md)。五版编程评测逐步加入跨模块联调、历史缺陷定位、双故障与相邻行为检查。

- [多语言历史缺陷](openspec/changes/agenthub-coding-v4/paired/results.md)　30 题，两种 CLI 各做一次，首轮通过 59/60 份。
- [仓库级双故障](openspec/changes/agenthub-coding-v5/paired/results.md)　12 题，首轮通过 21/24 份。两批共 4 次异常退出，均保留在分母。[补测](openspec/changes/agenthub-coding-v5/paired/diagnostics.md)另发现 2 份通过固定检查的补丁仍存在边界差异。
- [独立复测](docs/evaluation-report.md#独立复测)　针对上述 6 份交付加入精度和灰阶检查。3 份通过，2 份预算耗尽，1 份存在通道差异。复测不改写首轮成绩。

## 项目进展与参与

- [已交付能力和验收范围](docs/project-state.md) · [变更记录](docs/change-log.md) · [设计与验证记录](openspec/changes)
- 后续方向包括增加复杂协作任务、扩大边界回归覆盖和跨平台实测。这些方向尚未承诺发布日期。
- [贡献指南](CONTRIBUTING.md) · [提交问题或改进建议](https://github.com/YoungBossX/AgentHub/issues)
