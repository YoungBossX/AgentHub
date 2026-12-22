<div align="center">

<img src="docs/images/showcase/brand-icon.png" alt="" width="60" />

# AgentHub

**让 Codex 和 Claude Code 从同一份未提交的代码出发，分头修改，一起验收。**

[协作实录](https://youngbossx.github.io/AgentHub/#collaboration) · [快速开始](#快速开始) · [系统架构](#系统架构) · [评测报告](docs/evaluation-report.md)

</div>

AgentHub 是一款[本地编程工作台](https://youngbossx.github.io/AgentHub/#parallel)，支持 Web 和 Windows 桌面端。先和一个 Bot 写代码，遇到跨文件问题再邀请同伴。每个 Bot 在独立的 Git 工作树里完成分工，你核对差异和检查结果后再决定是否采纳。

## 怎样让第二个 Bot 加入？

在编辑器里搜索代码，关键词末尾多一个空格就可能漏掉匹配。旧请求晚到，还会覆盖新结果。Codex 已用 `trimStart()` 去掉了开头的空格。**不用先提交，就能邀请 Claude Code 加入。**

<a href="https://youngbossx.github.io/AgentHub/?patches=try#handoff">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/showcase/handoff-mobile.png" />
    <img src="assets/showcase/handoff.png" width="100%" alt="实测差异摘要。Codex 把 query.ts 的 trimStart() 改为 trim()，Claude Code 在 results.ts 比较请求序号。联合检查通过，确认后仅写入会话。" />
  </picture>
</a>

**[试试只保留一份补丁 →](https://youngbossx.github.io/AgentHub/?patches=try#handoff)** 勾选或取消两处修改，看搜索词和过期结果会怎样变化。浏览器只演算两个公开样例，不调用模型。

真实验收中，两个工作树都从含有 `trimStart()` 的版本开始。Codex 改用 `trim()`，Claude Code 增加请求序号判断。联合检查通过，验收客户端确认采纳后，会话更新了两个文件，Git 暂存区仍为空，导入源仓库没有变化。

[实测记录](openspec/changes/agenthub-in-session-collaboration/acceptance.md#真实-cli-验收) · [验收代码](apps/api/tests/test_in_session_live.py#L259-L282) · [组队指南](docs/local-usage.md#从讨论到代码)

### 遇到不同问题，怎样协作？

- **[委派分析](https://youngbossx.github.io/AgentHub/?team=delegate#collaboration)**　Codex 请 Claude Code 分析乱序返回，再汇总两个文件的分工。讨论耗时 27.97 秒，未创建编码任务。
- **[分工求助](https://youngbossx.github.io/AgentHub/?team=consult#collaboration)**　Codex 先问空格处理规则，收到 Claude Code 的答复后继续修改。合并结果通过 **8/8** 个目标样例和 **6/6** 个回归样例。
- **[同题择优](https://youngbossx.github.io/AgentHub/?team=compare#collaboration)**　两份独立补丁各通过 **4/4** 个目标样例和 **3/3** 个回归样例。平局时不推荐，只应用选中的一份。
- **[点名接力](https://youngbossx.github.io/AgentHub/?team=relay#collaboration)**　Codex 点名 Claude Code 判断旧结果是否应展示，再从“拒绝过期结果”的答复分出测试话题。两个话题分开记录，全程未派发编码任务。

以上均为 Codex 和 Claude Code 在隔离 TypeScript 项目中的真实调用。每个案例独立运行，题面指定了协作方式。网页按记录重现关键动作，打开页面不调用模型。

<details>
<summary>查看第五至第七阶段的验收记录与使用范围</summary>

- [第五阶段 · 独立协作](openspec/changes/agenthub-room-teams/acceptance.md#真实-cli-记录)中，另一次并行开发用时 32.45 秒，两个 CLI 的运行时间有重叠。委派讨论的多行文本断言修正后，使用原始发言离线复核。
- [第六阶段 · 连续编程](openspec/changes/agenthub-continuous-coding/acceptance.md#真实-cli-首轮)验证了引用代码、分工求助和候选检查。另一次跨 CLI 交接分段验证，局部返工使用离线模拟。
- [第七阶段 · 会话内协作](openspec/changes/agenthub-in-session-collaboration/acceptance.md#真实-cli-验收)验证了运行中补充、对话分叉、带未提交改动组队与点名接力。首轮 **3/4**，修复分叉结束状态并单独复测后累计 **4/4**。

受管项目从授权的已提交文本创建独立会话，最多 2,048 个候选文件、16 MiB。组队可带入**会话内** 1 至 16 个已跟踪文本文件的未暂存修改。[候选验收](docs/local-usage.md#验收受管项目的候选)会沿改动追踪依赖和调用方，列明实际检查范围。项目可用 `agenthub.tests.json` 定义行为和回归用例。需要运行仓库自己的测试时，可[启用隔离项目测试](docs/local-usage.md#隔离项目测试)，逐次确认后在禁网 Docker 容器中运行基线里的 `node:test` 或 `unittest`。

</details>

## 代码修好了，还需要第二个助手吗？

在 `d3-array` 的固定快照中注入两个缺陷。按字段计算 `[0, 2]` 的均值，零被跳过，结果变成了 2。查找 `[3, 3]` 的首个最大值，返回了第二个元素的索引 1。

| [同一份补丁的交付过程](https://youngbossx.github.io/AgentHub/?task=e02#trial) | 实际观察 | 独立验收 |
|---|---|---|
| [复现故障](https://youngbossx.github.io/AgentHub/?task=e02&step=0#trial) | 单独修好任一模块，仍有检查失败 | 55/64 |
| [Claude Code 修复](https://youngbossx.github.io/AgentHub/?task=e02&step=1#trial) | 在 `mean.js` 保留零值，在 `greatestIndex.js` 保留首个并列项 | **64/64** |
| [Codex 接手](https://youngbossx.github.io/AgentHub/?task=e02&step=2#trial) | 多用 40.91 秒，未产生新补丁 | 沿用首轮 |

**3 个开源仓库，12 道跨模块双故障题。** Codex 和 Claude Code 各首发 6 题，首轮 **12/12** 通过。固定接力多调用了 12 次，其中 7 次没有文件改动，5 次触发单次预算上限，均保留首轮补丁。按“验收失败才接力”离线回放，相比固定接力可少用 **51.04% Token**，与仅执行首轮的用量相同。

[查看逐题补丁与成本](https://youngbossx.github.io/AgentHub/#comparison) · [核对证据和离线复现](openspec/changes/agenthub-engineering-showcase/results.md)

<details>
<summary>查看工作台截图和另一组真实并行任务</summary>

[![AgentHub 工作台，中央展示两个助手的执行记录，右侧展示 Git Diff](assets/showcase/desk.png)](https://youngbossx.github.io/AgentHub/#parallel)

*真实并行任务回看 · Codex 添加清单进度条，Claude Code 改进键盘焦点样式。[查看分工、补丁和合并结果 →](https://youngbossx.github.io/AgentHub/#parallel)*

</details>

**真实历史缺陷** · AgentHub 早期的代码审查界面曾把两行源代码误判为 Git 文件头。[重放修复前后的解析器](openspec/changes/agenthub-engineering-showcase/results.md#历史缺陷复现)，查看丢失的代码和行号。该案例独立于模型对照实验。

## 决策实录

**64 项检查全过，为什么还要修？** 在 d3-format 的一道有效位计算题上，追加 7 个边界输入后发现 3 处偏差。Claude Code 在第二轮修复了零上界。第三轮收到更具体的行为反馈后，它去掉了临界值的特殊分支。三轮复测的通过数从 **68/71 → 69/71 → 71/71**。

<a href="https://youngbossx.github.io/AgentHub/#decisions">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/showcase/decisions-mobile.png" />
    <img src="assets/showcase/decisions.png" width="100%" alt="Claude Code 第三轮修复的反馈、补丁变化和独立验收结果，64 项原检查与 7 项边界检查均通过" />
  </picture>
</a>

| 三组独立实测 | 可以核对什么 |
| --- | --- |
| [模型如何根据反馈修改代码](https://youngbossx.github.io/AgentHub/#decisions) | 切换三轮复测，查看输入摘要、补丁指纹和独立验收结果。 |
| [规划器如何拆分任务](https://youngbossx.github.io/AgentHub/?decision=plan#decisions) | 用户指定编码和只读审查。查看 Claude CLI 记录的依赖理由、实际 Diff 和审查文件指纹。 |
| [工作台如何选择单人、串行或并行](https://youngbossx.github.io/AgentHub/?decision=route#decisions) | 逐题查看规则建议和真实 CLI 时间线。进度条与键盘焦点这题，两次调用重叠了 **5.219 秒**。 |

[实测来源与复核方法](openspec/changes/agenthub-decision-showcase/evidence.md)

## 编程案例 · 修复编辑器的跨文件搜索

输入 `fetch`，接着输入 `fetchUser(`。第二次搜索先返回两行匹配，第一次搜索却在稍后把结果覆盖成三行。用户明明在找函数调用，列表里又出现了普通的 `fetch`。

<a href="https://youngbossx.github.io/AgentHub/#search">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/showcase/code-search-mobile.png" />
    <img src="assets/showcase/code-search.png" width="100%" alt="同一组请求按相反顺序返回。修复前显示 fetch 的三行结果，修复后只留下 fetchUser( 的两行匹配。" />
  </picture>
</a>

[在浏览器里复现问题 →](https://youngbossx.github.io/AgentHub/#search)　也可以试试 `users[` 或 `user.id`。搜索只使用页面内置的四个示例文件。

### 两个助手怎样交付这次修复？

一个助手负责[控制请求顺序](examples/code-search/latest.ts)，只允许最新请求更新界面。另一个助手负责[逐行匹配代码](examples/code-search/match.ts)，把括号、方括号和点号按原文查找，返回文件名和行号。两份改动在独立工作树中并行开发。

| 点击查看协作回放 | 首轮交付 | AgentHub 如何恢复 |
| --- | --- | --- |
| [合并冲突](https://youngbossx.github.io/AgentHub/#replay) | 两个任务都已完成，但两条分支各自新增了不同版本的 `latest.ts`。 | 拦截合并，指定匹配分支返工，只交付 `match.ts`。 |
| [缺少补丁](https://youngbossx.github.io/AgentHub/?case=retry#replay) | 请求控制模块已就绪，匹配分支没有产生代码变更。 | 保留首轮有效补丁，只重试匹配分支。 |

两个场景中，受阻时会话都保持原样。恢复后，集成版本通过类型检查、构建和测试才合入会话。回放使用预设补丁和模拟 CLI 输出，实际运行调度、Git 合并和联合检查。

[核对源码和离线测试](examples/code-search/) · [查看真实 CLI 联调记录](#执行链路)

## 实测结果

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

只想看实测时，可以直接打开仓库根目录的 [index.html](index.html)，在线查看[多 Bot 分工](https://youngbossx.github.io/AgentHub/#handoff)，或[复现搜索乱序](https://youngbossx.github.io/AgentHub/#search)。无需启动工作台或配置模型。

启动完整 AgentHub 工作台请运行以下命令。

```bash
pnpm demo:setup
pnpm doctor:local
pnpm dev:local
```

打开启动器显示的地址，默认是 `http://127.0.0.1:3000`。**首次体验可以不用模型账号**，在全新工作区按以下步骤试一次真实文件修改。

1. 点击「新建任务工作区」，保留内置 Demo。打开左下角「工作区设置 → 运行设置」。
2. 在「前端 Agent」中选择档案「前端开发」和提供方「Scripted Mock」，勾选「启用」并保存。保持规划器关闭，点击「返回聊天」。
3. 用默认的「单 Bot」和「编程助手」，勾选「发送后自动执行」，发送 `把首页按钮文字改为立即体验`。
4. 在「成果」核对 `apps/demo/src/App.tsx` 的一行变更。打开「执行过程」，点击任务卡片上的「启动预览」，确认按钮从 `Continue` 变成「立即体验」。

首次运行要核对工作树里的文件。看到「正在准备执行」时无需重复发送。按钮的自动交互验收会启动本机浏览器，Windows 默认使用 Edge，其他系统默认使用 Playwright 的 Chromium。也可以在启动前把环境变量 `AGENTHUB_VALIDATION_BROWSER_CHANNEL` 设为 `chrome`，使用已安装的 Chrome。

脚本只支持指定示例，运行设置对工作区后续任务生效。使用真实助手前请配置并登录对应 CLI，执行时任务上下文会发送给模型供应商并消耗额度。[导入自己的 Git 项目并导出补丁](docs/local-usage.md#在独立会话里交付仓库补丁) · [已有数据库的迁移说明](docs/database-migrations.md)

[桌面客户端与托盘](docs/local-usage.md#windows-桌面开发版) · [依赖与端口](docs/local-usage.md) · [可选容器验证](docs/container-validation.md)

## 系统架构

![一次任务从计划到工作树、验收和事件回放的路径](assets/showcase/arch.svg)

| 核心能力 | 实现方式 |
|---|---|
| [受管项目组队](docs/local-usage.md#从讨论到代码) | 核对会话快照后，各 Bot 在独立工作树中并行分工或同题作答。只采纳确认过的增量。导入源仓库保持不变，可从会话导出补丁。 |
| [内置 Demo 并行合并](assets/showcase/branches.svg) | 独立任务各用一棵 Git 工作树。集成工作树完成合并和联合验证后，主工作树再快进。 |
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
