# 第二个助手改变了什么？

2026-12-18 · AgentHub V1 · Windows 本机隔离 Demo · Codex 和 Claude Code 各 12 次真实调用

**12 题的首轮补丁都通过了固定检查。** 逐题安排另一位助手继续处理，额外派发 12 次，累计增加 1,001.203 秒和 1,301,593 个 Token。7 次没有改文件，5 次触发 Claude Code 的单次预算上限。没有产生第二版可验收补丁，最终通过的仍是首轮的 12 份。按运行状态统计，首轮写入成功 12/12，第二棒写入成功 0/12。

## 同题对照

| 策略 | 补丁通过 | 调用次数 | 派发合计 | 独立验收及记录 | 已报告 Token |
|---|---:|---:|---:|---:|---:|
| 首轮单 Agent | 12/12 | 12 | 491.985 秒 | 89.657 秒 | 1,248,767 |
| 固定跨模型接力 | 12/12 | 24 | 1493.188 秒 | 90.909 秒 | 2,550,360 |
| 失败才接力（回放） | 12/12 | 12 | 491.985 秒 | 89.657 秒 | 1,248,767 |

按需接力在本批记录上会跳过全部第二棒。与固定接力比较，按次累加的派发耗时减少 **67.05%**，已报告 Token 减少 **51.04%**。这是离线回放，和只运行首轮的成本相同。没有首轮行为失败的样本，无法估计救回率，也没有证据说明独立审查对其他复杂任务无用。两个 CLI 的实际模型版本未统一核实，不能据此排名。

## 一个可复核的例子

[e02 的首次交付](https://youngbossx.github.io/AgentHub/?task=e02#trial)中，Claude Code 在两个模块各改一行。先前，字段取到 0 就会被跳过，比较器返回相等时又覆盖了已找到的索引。下面是独立浏览器驱动记录的实际结果。

| 探针 | 故障版本 | 首轮补丁 | 参考版本 |
|---|---:|---:|---:|
| `mean` 对一次性迭代器中的 [0, 2] 按字段求均值 | 2 | 1 | 1 |
| `greatestIndex` 对 [3, 3] 使用自定义比较器 | 1 | 0 | 0 |

首轮从 55/64 提升到 64/64。接力前复核了包含题面的源码摘要 `e4e83bd2db30`。Codex 在全新工作区获得相同候选，未收到分数，耗时 40.906 秒，消耗 97,966 个 Token，没有新增改动。评分沿用首轮，未重复计入独立成功样本。

## 逐题核对

| 任务与实际补丁 | 仓库 | 起点 | 首轮助手 | 首轮 | 第二棒 | 派发秒数（首轮 / 接力） |
|---|---|---:|---|---:|---|---:|
| [e01 排序与波动](https://youngbossx.github.io/AgentHub/?task=e01#trial) | d3-array | 53/64 | Codex | 64/64 | 没有改动 | 43.453 / 46.937 |
| [e02 均值与最大值](https://youngbossx.github.io/AgentHub/?task=e02#trial) | d3-array | 55/64 | Claude Code | 64/64 | 没有改动 | 24.797 / 40.906 |
| [e03 极值与分桶](https://youngbossx.github.io/AgentHub/?task=e03#trial) | d3-array | 53/64 | Codex | 64/64 | 单次预算耗尽 | 41.297 / 146.204 |
| [e04 刻度与排名](https://youngbossx.github.io/AgentHub/?task=e04#trial) | d3-array | 52/64 | Claude Code | 64/64 | 没有改动 | 24.094 / 44.563 |
| [e05 分组与单位](https://youngbossx.github.io/AgentHub/?task=e05#trial) | d3-format | 52/64 | Codex | 64/64 | 单次预算耗尽 | 45.656 / 167.875 |
| [e06 读数与小数点](https://youngbossx.github.io/AgentHub/?task=e06#trial) | d3-format | 52/64 | Claude Code | 64/64 | 没有改动 | 60.188 / 37.609 |
| [e07 精度与本地化](https://youngbossx.github.io/AgentHub/?task=e07#trial) | d3-format | 52/64 | Codex | 64/64 | 单次预算耗尽 | 42.734 / 126.922 |
| [e08 模板与宽度](https://youngbossx.github.io/AgentHub/?task=e08#trial) | d3-format | 55/64 | Claude Code | 64/64 | 没有改动 | 42.563 / 33.156 |
| [e09 复制与灰阶](https://youngbossx.github.io/AgentHub/?task=e09#trial) | d3-color | 52/64 | Codex | 64/64 | 单次预算耗尽 | 38.547 / 125.047 |
| [e10 端点与角度](https://youngbossx.github.io/AgentHub/?task=e10#trial) | d3-color | 53/64 | Claude Code | 64/64 | 没有改动 | 72.343 / 25.594 |
| [e11 周期与明暗](https://youngbossx.github.io/AgentHub/?task=e11#trial) | d3-color | 52/64 | Codex | 64/64 | 单次预算耗尽 | 35.985 / 180.515 |
| [e12 调色与透明度](https://youngbossx.github.io/AgentHub/?task=e12#trial) | d3-color | 52/64 | Claude Code | 64/64 | 没有改动 | 20.328 / 25.875 |

**范围和边界检查**。e05 的首轮除了两个注入文件，还改动了 `src/locale.js`，题目允许修改既有源码。固定行为通过不代表改动范围最小。另用[历史补测探针](../../../apps/api/benchmarks/recovery_eval.py)核对 e07 的 7 个有效位边界、e10 的 256 个灰阶通道以及对应的 256 个十六进制输出，均与参考实现一致。补测单列，不追加到每题 64 项的分母中。

## 设计与边界

- **数据来源**。复用 [coding-v5 的三个 Git 快照](../../../apps/api/benchmarks/compound_sources.py)，共 274 个跟踪文件。d3-array 的身高样本已去除身份信息。每个仓库有 4 题，每题在两个不同实现文件中各注入一处故障。按仓库把原题第一处故障和下一题第二处故障循环配对。24 个位置各用一次，题面重新编写。故障来自人工注入，仓库和模型调用真实。结果独立于原 coding-v5 排名。
- **校准**。每个仓库用同一组 64 个行为探针，与固定正常版本比对。共 192 个不同探针，逐题复用。12 个起点和 24 个只修一处的版本都未通过。脚本另用三个离线样本验证了接力补齐和保持原样的路径。模拟结果不计入实测。
- **分工**。奇数题 Codex 首发，偶数题 Claude Code 首发，另一方接力。首轮拿到题面、带故障仓库和模块索引。仅在首轮交付可验收补丁时，才会把候选源码交给第二个 CLI。接手者在新的隔离 Git 工作区复核同一题，可修正遗漏，也可不改文件。没有提供参考解、隐藏检查、首轮评分或失败反馈。检查在独立浏览器上下文中运行，不运行候选仓库的脚本。
- **可归因的范围**。本次用 AgentHub 的任务规划、调度执行器和现有 CLI 适配器执行两次单助手任务。题目配对、交接和独立验收由评测脚本控制。两个阶段串行，共享首轮交付，样本相互依赖。没有测试产品自主拆分、并行合并或人工审查质量。每题仅一条链，模型与先后顺序可能影响结果。
- **判分**。首轮执行异常的题保留在 12 题分母中。接力产生可验收新补丁时按新版计分，即使新版引入回归也不择优。未产生有效补丁时保留首轮版本。写入任务在没有文件变更时会报告 `TASK_RUN_NO_CHANGES`，不能据此认定完成了审查。触发 `CLAUDE_CODE_BUDGET_EXCEEDED` 时按执行异常单列。脚本不重试。
- **成本**。派发耗时按次加总，包含调度器与 CLI，独立验收另计。最多并行运行两道题，相加的耗时不等于墙钟时间。按 CLI 报告口径统计 Token，Codex 的输入包含缓存，Claude Code 的缓存读写单列后合计。Token 不能直接换算为金额。Claude Code 沿用单次 1 美元的 CLI 预算参数，实际账单未核验。
- **策略回放**。仅当首轮交付通过范围检查且行为验收失败，才计入相同的第二棒。该策略使用原记录重新计数，没有另跑一轮模型。它无法识别隐藏验收本身没有覆盖的问题。

## 历史缺陷复现

AgentHub 的 Git 审查视图曾漏掉源文件中以两个减号或加号开头的代码。以下是一个最小复现。前一行是上下文，后两行分别要删除和新增。

```diff
@@ -19,2 +20,2 @@
 keep
---old code
+++new code
```

[旧解析器](https://github.com/YoungBossX/AgentHub/blob/5b76b1cf4629e437d0644843026220dbe81f0dc4/apps/web/src/components/diff-card.tsx)直接排除以三个减号或加号开头的行，左右两栏都只剩下 `keep`。[历史修复](https://github.com/YoungBossX/AgentHub/commit/bf1456069d3f32f602cbd3353122adbaa17556d0)改用区块坐标和剩余行数判断，恢复旧文件第 20 行的 `--old code` 和新文件第 21 行的 `++new code`。后一个文件从自己的坐标开始，第 9 行仍然正确。

[重放脚本](../../../scripts/replay-diff-history.mjs)固定两个提交和 Git 对象指纹，只抽取当时的 TypeScript 解析函数，在离线浏览器中用同一份双文件补丁验证。原提交作者的修复与本轮双模型实验无关。当前版本另有 [Diff 组件回归测试](../../../apps/web/src/components/diff-card.test.tsx)。

## 离线复核

使用已安装项目依赖和本机 Edge 或 Chrome 的检出目录。需要完整历史的仅最后一条命令。浏览器通道可通过 `AGENTHUB_VALIDATION_BROWSER_CHANNEL` 指定。以下命令使用 Windows PowerShell，不调用模型，不读业务数据库。

```powershell
$env:AGENTHUB_VALIDATION_BROWSER_CHANNEL = "msedge"
Push-Location apps/api
../../.venv/Scripts/python.exe -m benchmarks.verify_engineering --replay
../../.venv/Scripts/python.exe -m benchmarks.engineering_page
../../.venv/Scripts/python.exe -m pytest -q tests/test_engineering_showcase.py tests/test_compound_eval.py
Pop-Location
node scripts/check-engineering.mjs
node scripts/replay-diff-history.mjs
```

[逐题记录](paired.json)只保存核对所需的增量代码、内容摘要、状态、失败位置与用量。复核器从固定快照重建每一版源码，核验首轮交付与接力输入的摘要，再重新运行检查。历史耗时、用量和调用归属来自本机记录，离线重放无法重现服务商执行过程。
