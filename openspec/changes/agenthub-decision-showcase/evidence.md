# 决策实录的来源与复核方法

[项目主页](https://youngbossx.github.io/AgentHub/#decisions)展示三组独立的历史实测。页面引用规划器明确写出的理由，用反馈、代码改动和验收记录说明实现选择。不同批次有各自的任务、约束和计时范围。

## Claude Code 如何根据反馈修复有效位计算

[题目 r07](../agenthub-coding-v5/catalog.md)来自 d3-format 的仓库级双故障评测。此处展示后续独立复测。原始配对结果保留在[评测报告](../../../docs/evaluation-report.md#失败与漏检)中。三轮各启动一次 Claude Code，每轮均用相同的 64 项固定检查和 7 个追加输入验证。

| 交付记录 | 提供给模型的信息 | 固定检查 | 追加检查 |
| --- | --- | ---: | ---: |
| [原题复测](../agenthub-eval-recovery/claude-budget-replay.json) | 原题和故障版本 | 64/64 | 4/7 |
| [第二轮](../agenthub-eval-recovery/claude-round2-replay.json) | 继承首轮补丁，提示失败类别 | 64/64 | 5/7 |
| [第三轮](../agenthub-eval-recovery/claude-round3-replay.json) | 继承第二轮补丁，说明剩余行为差异 | 64/64 | 7/7 |

[追加输入的参考行为](../agenthub-coding-v5/paired/r07-supplement.json)中，步长为 1，上界为 1 或 −1 时，预期均为 NaN。第二轮处理了零上界，第三轮取消特殊分支，统一按差值计算量级。这里概括的是[记录中的补丁变化](../../../docs/evaluation-report.md#claude-code-第三轮自动修复)。反馈未包含隐藏输入、完整期望输出或参考实现。

校验脚本比较前一轮的 `candidate` 和下一轮的 `previousCandidate` 完整值。页面仅展示 SHA-256 前 12 位。一次连续修复无法单独证明某种提示词更好，分母 71 是一题的检查项数。

## 谁决定先编码再审查

用户选定成员，限定只改一个按钮，并要求独立只读评审最终文件。[实际任务记录](../../../docs/evidence/group-result-summary/runtime.json)的 `tasks[1].planJson.rationale` 记录了规划器给出的理由，`dependsOnTaskIds` 关联编码任务。写入只改了 App.tsx 一行。只读评审绑定文件的 SHA-256 与写入后文件一致，原生协调器汇总状态为已完成，测试状态为 `not_run`。[本次验收说明](../../../docs/group-result-summary-review.md#真实运行与浏览器)也记录了验证范围。

## 哪些任务值得并行

[六题协议](../agenthub-workflow-evaluation/adaptive-protocol.md)关闭了模型规划，评测脚本接受 [AgentHub 调度规则](../../../apps/api/app/adaptive_scheduling.py)的建议。每题使用新会话，双助手分工预先固定为 Codex 修改组件、Claude Code 修改样式。界面中的解释来自[测试需求与文件约束](../../../apps/api/tests/test_adaptive_comparison.py)。

时间线取[原始数据](../agenthub-workflow-evaluation/adaptive-native.json)中 `mode=adaptive` 的六行，按调用顺序配对 `providers` 和 `intervalsMs`。横轴从调度开始到交付验收结束。并行重叠时间等于较早的结束时间减去较晚的开始时间，最小取零。第六题的两次调用重叠 5.219 秒。实际节省时间需要另查[同题对照](../agenthub-workflow-evaluation/adaptive-native-results.md)，这批任务中固定单助手总耗时最短。

## 本地复核

完成[项目依赖安装](../../../README.md#快速开始)后，在根目录运行以下命令。默认使用已安装的 Edge（Windows）或 Chrome，也可用 `AGENTHUB_VALIDATION_BROWSER_CHANNEL` 指定本机浏览器。

```bash
node scripts/check-agent-decisions.mjs
```

脚本从原始记录重算展示字段，与主页内的 `decision-data` 比较，再离线检查轮次、键盘切换、六条时间线、直接链接和窄屏布局。只查看可公开字段可追加 `--print`。校验不会调用模型、重新计费或重新执行历史补丁。
