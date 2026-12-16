# Agent Eval 评测与回归

`agent-v1` 管理 340 条用例。开发与 CI 使用 310 条离线回归，另外 30 条保留题只在主动选择时评分。真实模型交付单独核验，不计入两个集合。[本轮验收记录](../openspec/changes/agenthub-agent-eval/verification.md)

## 开源历史缺陷评测

[coding-v3](../openspec/changes/agenthub-coding-v3/protocol.md)从 3 个上游仓库提取 4 个历史缺陷的源码切片。只给现象和可修改目录，记录首轮定位、行为通过、两次受限修复及每轮用量。每题 12 项检查，先验证父版本可以复现、上游修复全部通过。文件命中只作诊断。

运行 `bash scripts/history-eval.sh audit` 复核归档，运行 `bash scripts/history-eval.sh report` 重建[逐题报告](../openspec/changes/agenthub-coding-v3/results.md)。[验收记录](../openspec/changes/agenthub-coding-v3/verification.md)区分上游校准、离线分步演练和真实模型交付。CI 只离线复核，不启动模型。

## 仓库级编程评测

[coding-v2](../openspec/changes/agenthub-coding-v2/protocol.md)覆盖多模块缺陷定位、前后端协作和一次受限修复。4 道跨模块题各做两份独立交付，2 道联调题各做一份双人交付。总计 6 道题、10 个交付单元、首轮 12 次 CLI 调用，配对与协作单独统计。原有离线集、保留集和 coding-v1 分母保持不变。

使用 `bash scripts/repo-eval.sh audit` 复核[脱敏记录](../openspec/changes/agenthub-coding-v2/native.json)，使用 `bash scripts/repo-eval.sh report` 重建[逐题报告](../openspec/changes/agenthub-coding-v2/results.md)。CI 只核验该批次的既有证据，重新校准和真实运行方式见协议。

## 真实编程评测

单独的 [coding-v1 评测协议](../openspec/changes/agenthub-coding-eval/protocol.md)使用 12 道 TypeScript 业务修复题和 72 组运行时验收数据。两种 CLI 对同题各交付一次，按首次通过、额外干预、耗时及单位成功交付用量统计。[逐题成绩表](../openspec/changes/agenthub-coding-eval/results.md)与上面的 340 条用例分开计算。

`bash scripts/coding-eval.sh qualify` 执行离线判分校准和模拟派发。`bash scripts/coding-eval.sh audit` 核对本轮存档，`bash scripts/coding-eval.sh report` 生成 Markdown 表格。三条命令都不会启动真实模型。

## 运行与判读

在仓库根目录使用 Bash，Windows 可使用 Git Bash。沿用项目的 Python、前端依赖及已安装的验证浏览器。命令不安装依赖，不要求模型密钥。测试使用隔离数据库、临时 Git 工作区和本机浏览器。

```bash
bash scripts/agent-eval.sh run
bash scripts/agent-eval.sh evidence
```

- `run` 打印本轮独立目录。查看 `agent-eval.md` 的分组成绩和失败 ID，在 `agent-eval.json` 查每条用例的 pytest 节点、状态和用时，用同目录 `results.xml` 排查具体断言。完整目录可能含测试数据库，应只分享审查过的报告。
- 每个登记节点必须恰好收集一次，准备、执行和清理均通过才计为成功。失败、缺失、跳过、重复均不能缩小分母。进程退出码为零且报告 `passed=true` 才算通过。CI 在原 API 测试中观察这 310 项，保留其他测试，成功后将摘要写入 GitHub Actions。另一步复核已有真实回执。
- `evidence` 只读核对[四组四策略](../openspec/changes/agenthub-workflow-evaluation/paired-results.md)和[六组三策略](../openspec/changes/agenthub-workflow-evaluation/adaptive-native-results.md)的历史快照。分别涉及 16 和 18 个交付单元、36 和 28 次 CLI 调用。任务、策略与启动条件不同，分别报告，不合并成功率。后者还单列 7 次启动前检查失败和 1 次排队中止。

## 用例分层

| 分组 | 数量 | 判定依据 |
| --- | ---: | --- |
| 意图识别与路由 | 200 | [原有 90 条](../apps/api/evals/intent_cases.json)与[新增 80 条意图和 30 条调度](../apps/api/evals/agent-v1/routing.json)。对照人工预期字段，覆盖中英文、参数提取、禁止直接执行和协作模式选择 |
| 代码修改与验收 | 50 | 复用隔离测试，检查文件改动、补丁边界、Diff、构建与浏览器行为等 |
| 多 Bot 协作 | 30 | 计划、身份、队列、对话、隔离执行和汇合等 |
| 故障恢复 | 30 | 服务不可用、重试、取消、过期占用与移动端自动恢复等 |
| 保留集 | 30 | 15 条意图与 15 条调度，单独评分。与常规回归按 ID、节点、规范化文本查重 |

后三类常规回归由[契约清单](../apps/api/evals/agent-v1/contracts.json)绑定已有测试。每条代表一个可验证的行为，50 条代码检查不能解释为模型独立完成 50 个需求。用例来自项目场景，库内可见，字符去重不能排除语义相近。当前保留集只能观察路由类行为，不能代表真实用户流量或外部盲测。

## 比较版本

示例中的 20%、10% 是操作员选择的允许增幅。默认 CI 仅要求完整通过与历史回执有效，不预设时间和 Token 预算。

```bash
bash scripts/agent-eval.sh run /path/to/previous/agent-eval.json 20
bash scripts/agent-eval.sh evidence /path/to/new/adaptive-native.json 10 10
```

1. 离线比较要求版本、切分、数据摘要、ID 集合、系统、架构、Python、pytest、浏览器通道配置及所选测试文件摘要一致。报告记录 Git 版本和工作区是否有改动，复测前另存未提交差异。选同一机器、相似负载下的成功报告作基线。省略百分比时只列出耗时变化和从通过变为未通过的 ID。
2. 每条耗时为 pytest 三阶段耗时之和，按组和全量累加。相对变化为（本轮总耗时 − 基线总耗时）÷ 基线总耗时。它包含测试准备成本，不能当作线上响应时间。离线 Token 为未知值，禁止填零。
3. 真实比较按六组协议逐一核对策略、起始树、试验脚本摘要、交付检查、调用与用量回执。任一策略的总耗时或总 Token 增幅超过对应阈值即失败。模拟、缺失用量和未完整交付的候选不参与成本比较。模型版本、账户环境、缓存及网络状态仍需人工核实。Token 表示 CLI 报告的用量，不能折算为已支付金额。生成新快照需另行授权。

## 如何把问题转成回归

1. 在[问题登记表](../apps/api/evals/agent-v1/incidents.json)区分真实观察和故障注入，记录脱敏现象、原始证据位置、覆盖边界与稳定用例 ID。例如手机端任务停在 pending 对应 `fault-028` 至 `fault-030`，覆盖自动入队和解除等待后的单次启动。登记记录不增加用例数。
2. 对新问题先提取最小可复现输入，独立标注期望行为，在修复前确认测试会失败。修复后跑定向测试和完整回归，保留两次结果。不能复现原环境时明确说明只验证了哪个信号。
3. 数据变化须审阅输入、标签、节点及重复项。保留旧清单与基线，为新批次建立新版本目录，同步更新[加载器](../apps/api/benchmarks/agent_eval.py)版本、计数、契约测试和[清单摘要](../apps/api/evals/agent-v1/manifest.json)。摘要来自校验后的规范化 JSON，可在 API 目录调用 `load_catalog(pinned=False)` 核算，禁止为消除失败直接重写旧标签。
4. 仅在候选版本冻结后显式执行 `bash scripts/agent-eval.sh reserve`。先记录版本，再单列成绩和失败类别。一旦根据保留题做过调优，就在下一版将相关题移入回归，补充独立的新题。日常运行只校验保留题结构，不跑其业务断言。

## 简历可用表述

搭建 Agent Eval 评测与回归体系，整合 340 条版本化用例，将 310 条意图路由、代码验收、多 Bot 协作与故障恢复用例接入 CI，另设 30 条保留题。建立历史故障到回归用例的追踪机制，支持按真实 CLI 回执对比交付耗时与 Token 用量。

完成真实编程评测后，也可单独写这一条。

> 设计 12 道 TypeScript 业务逻辑修复题及 72 组隐藏验收数据，搭建双 CLI 配对评测流程，通过 Git 隔离、构建校验和沙箱浏览器行为测试验证实际交付。Codex 与 Claude Code 共 24 次受控单文件任务均首次通过，逐次记录耗时与 Token 用量。

如需突出仓库级交付，可以使用下列表述。

> 搭建仓库级 Agent 评测流程，通过 Git 工作区隔离、浏览器与 ASGI 联合验收、调用回执复核，完成 4 道跨模块题的双 CLI 配对和 2 道前后端协作任务。10 个受控交付单元均首次通过，累计执行 210 次行为检查，支持按角色反馈失败类别并限制追加修复次数。

面试时可展示一次失败拦截和一次真实策略对照。离线通过率描述工程回归结果，模型交付表现须引用对应实验的任务数、对照策略与启动失败记录。
