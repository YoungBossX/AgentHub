# AgentHub 编程任务评测报告

[项目首页](../README.md) · [评测集与执行命令](agent-eval.md) · [项目主页](https://youngbossx.github.io/AgentHub/)

整理于 2026-12-17。数据来自 V1 已归档的真实 CLI 交付和独立判分记录。每个数字均按对应批次解释。

**同一道题分别交给 Codex 和 Claude Code，能得到几份通过验收的补丁？** 在 30 道多语言历史缺陷题上，两者首轮合计通过 **59/60** 份。在 12 道双故障题上通过 **21/24** 份。两批缺失的 4 份都发生了 CLI 异常退出。后续补测还发现通过固定检查的补丁存在边界差异。工程上需要同时监测运行是否完成、补丁是否符合契约、检查是否覆盖关键行为。

## 五版题集分别测什么

题目指独立需求。交付指某个 CLI 或一组协作者对该需求提交的一份结果。调用次数含协作分工及实际触发的修复。首轮和最终成绩共用同一批交付作为分母，未能判分的交付保留在分母内。

| 题集与明细 | 设计 | 题数 | 首轮通过 | 最终通过 | CLI 调用 |
|---|---|---:|---:|---:|---:|
| [coding-v1](../openspec/changes/agenthub-coding-eval/results.md) | TypeScript 单文件业务逻辑 | 12 | 24/24 | 24/24 | 24 |
| [coding-v2 独立](../openspec/changes/agenthub-coding-v2/results.md) | 跨模块修改与接口兼容 | 4 | 8/8 | 8/8 | 8 |
| [coding-v2 协作](../openspec/changes/agenthub-coding-v2/results.md) | 两个 CLI 分别负责前端和后端，按联合结果判分 | 2 | 2/2 | 2/2 | 4 |
| [coding-v3](../openspec/changes/agenthub-coding-v3/results.md) | 在 JavaScript 历史版本中定位缺陷，按失败类别修复 | 4 | 7/8 | 8/8 | 9 |
| [coding-v4](../openspec/changes/agenthub-coding-v4/paired/results.md) | 6 个开源仓库的历史缺陷，Python、TypeScript、JavaScript 各 10 题 | 30 | 59/60 | 59/60 | 60 |
| [coding-v5](../openspec/changes/agenthub-coding-v5/paired/results.md) | 在 d3-array、d3-format、d3-color 的源码中每题注入两处故障 | 12 | 21/24 | 21/24 | 24 |

v3 的 `precision` 题中，Claude Code 首轮通过 10/12 项，收到状态残留反馈后通过 12/12 项。这里有一次实际修复。v4 和 v5 仅在拿到完整的行为失败结果后才能追加修复，执行异常没有触发修复。两批均没有可计算修复成功率的样本。

## 题目如何构建和判分

1. **固定起点。** [v4 题目清单](../openspec/changes/agenthub-coding-v4/catalog.md)选用不同的上游修复提交。[父版本校准](../openspec/changes/agenthub-coding-v4/verification.md)要求每题既能复现故障，又有原本正常的行为，修复版本通过全部六项。v5 使用[受控注入协议](../openspec/changes/agenthub-coding-v5/protocol.md)，可以分别检查漏修和新引入的问题。
2. **同题独立执行。** 两个 CLI 分别获得相同起点的隔离副本和故障描述。控制端保留隐藏输入和参考版本。历史公开代码可能已出现在模型训练数据中，不能据此断言题目对模型完全陌生。
3. **用行为判分。** v4 每份候选检查 6 项，v5 检查 16 项目标行为和 48 项相邻行为。全部通过才计成功。是否改到指定文件、是否多改文件、内容是否与参考一致另行记录。
4. **验证判分器。** [v5 离线对照](../openspec/changes/agenthub-coding-v5/verification.md)拒绝了 24 份只修一处的候选，也拒绝了 12 份目标检查通过但引入其他回归的候选。这些人为构造的对照均排除在真实 CLI 统计之外。

### 相同总分，为什么修复建议不同

以下为 v5 的预设三轮对照。每轮 12 题共 768 个检查结果，跨题复用了 192 个探针位置。

| 累积改动 | 通过项 | 原故障仍在 | 新增回归 | 整题通过 |
|---|---:|---:|---:|---:|
| 只修复第二处 | 697/768 | 71 | 0 | 0/12 |
| 修完两处，破坏相邻功能 | 697/768 | 0 | 71 | 0/12 |
| 恢复参考行为 | 768/768 | 0 | 0 | 12/12 |

前两轮的总分相同。第一轮需要继续定位遗漏的缺陷，第二轮应检查补丁的影响范围。只保留通过率会丢失这个区别。

## 真实配对结果

| 批次 | CLI | 首轮通过 | 路径完全匹配 | 首轮耗时中位数 | P95 | 每份成功分摊 Token |
|---|---|---:|---:|---:|---:|---:|
| [v4](../openspec/changes/agenthub-coding-v4/paired/results.md) | Codex | 30/30 | 30/30 | 34.7 秒 | 45.5 秒 | 110,815 |
| v4 | Claude Code | 29/30 | 28/30 | 28.7 秒 | 80.8 秒 | 104,097 |
| [v5](../openspec/changes/agenthub-coding-v5/paired/results.md) | Codex | 12/12 | 10/12 | 42.3 秒 | 54.7 秒 | 129,706 |
| v5 | Claude Code | 9/12 | 8/12 | 48.4 秒 | 200.8 秒 | 135,118 |

- **按题配对。** v4 有 29/30 题双方均通过，v5 有 9/12 题双方均通过。其余题只有 Codex 通过。每题每个 CLI 只有一次首轮机会。
- **按实际交付。** v4 共 59 份进入判分，354 项检查通过。v5 共 21 份进入判分，1,344 项检查通过。它们都改到了两个故障文件，其中 18 份只修改这两个文件，16 份与参考树内容完全一致。重复使用的检查不能当作独立编程题。
- **按资源计量。** 耗时含本地调度和工具执行，排除独立判分。每组 v5 仅 12 个值，最近秩 P95 等于最大值。Token 为该组所有调用的记录总量除以通过份数，包含缓存读取。不同供应商口径有差异，无法直接换算为账单。

## 失败与漏检

| 发生了什么 | 对工程的启示 |
|---|---|
| Claude Code 在 v4 的 p04 以及 v5 的 r05、r07、r10 返回 `CLAUDE_CODE_EXIT_ERROR`。缺少有效交付，具体根因未证实。 | 单列运行失败，保留在首轮分母里。没有判分结果时，不能断定算法写错。 |
| v4 的 t05 通过 6/6 项。Claude Code 修改通用实现，上游修复落在兼容层。 | 行为通过后仍需检查修改范围，尤其是兼容接口和其他调用方。 |
| v5 的 r07 中，Codex 补丁在新增 7 个输入中有 3 个与参考不一致。例如步长与上界均为 1 时，参考返回 NaN，候选返回 1。这 3 项在起点已有偏差。 | 将零上界、负上界和步长边界列入后续回归候选。 |
| v5 的 r10 中，Codex 补丁在 256 个整数灰阶里有 75 个通道表示发生变化。全部十六进制颜色仍一致。 | 明确浮点容差和色相未定义时的比较规则，区分通道差异与可见偏色。 |

[补测记录](../openspec/changes/agenthub-coding-v5/paired/diagnostics.md)中的新增输入在批次启动后才设计，未追溯改分。上述结果只适用于这些题目、源码范围和 CLI 配置。底层模型版本未固定，未跑上游全量测试。不同版本难度和语言分布不同，不能用两批通过率的差值推算产品质量变化，也不足以给模型做通用排名。

## 与工作台验收的关系

[Agent Eval](agent-eval.md) 的 310 条离线回归与 30 条保留题管理日常行为变化。[2026 年 10 月中文工作流实测](chinese-usage-latency-validation-20261020.md)则将五类场景各重复十次，严格完整验收通过 40/50，独立业务契约通过 46/50。两种口径各有门槛，均与上表的补丁交付分开统计。[主页联调案例](https://youngbossx.github.io/AgentHub/#evidence)来自 12 月的 coding-v2 慢响应题。首屏另选自[调度对照](../openspec/changes/agenthub-workflow-evaluation/adaptive-native-results.md)中的第六个双文件任务，两个批次分别计分。

## 复核归档

在配置好[开发环境](../README.md#快速开始)的仓库根目录，用 Bash 执行以下只读审计。它们核对既有题库和记录，不消耗模型额度。各版本的准备、隔离和执行前提见[操作说明](agent-eval.md)。

```bash
bash scripts/coding-eval.sh audit
bash scripts/repo-eval.sh audit
bash scripts/history-eval.sh audit
bash scripts/multilingual-eval.sh audit
bash scripts/compound-eval.sh audit
```

v4、v5 的真实配对归档有独立审计入口。激活项目虚拟环境后，从仓库根目录执行以下命令。

```bash
cd apps/api
python -m benchmarks.verify_multilingual audit
python -m benchmarks.verify_compound audit
```

评测代码与归档对应 [V1 提交 73a8202](https://github.com/YoungBossX/AgentHub/commit/73a8202525042c6a73f857238fef4328d2588ce9) 和[该提交的 CI 运行](https://github.com/YoungBossX/AgentHub/actions/runs/49826934904)。CI 用于工程回归。上表的真实调用来自本地评测批次。
