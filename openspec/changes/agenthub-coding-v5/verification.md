# coding-v5 离线验收

2026-12-16，Windows 本地 V1 工作区。该次验收使用固定实现、故障注入和人工构造的候选，真实模型调用为 0。未进行模型排名或实际用户任务成功率估计。

## 题库与判分

从本地 Git 镜像重新生成全部 274 条文件记录，与固定快照摘要一致。三个项目各 4 题。按[协议](protocol.md)分别测得 d3-array、d3-format、d3-color 的初始失败项为 43、45、47，合计 135/768。各题均有失败项和原本正常的行为。

[对照归档](controls.json)中每题两个单独故障都有独立失败项。24 份只修一处的候选全部未通过。12 份引入其他主题回归的候选均通过目标主题的 16 项检查，却被同仓库的其他检查拒绝。参考输出来自固定上游版本，另用人工断言抽查并列排名、样本方差、小数分箱、单位状态、精度与色彩通道等结果。

## 三轮受控演练

逐题导出独立目录，每次以同一目录的累积改动运行浏览器。以下按 12 题统计，每轮 768 个检查结果复用了相同的 192 个探针位置。三轮候选为预设对照，没有调用模型。

| 交付状态 | 原故障剩余项 | 新增回归项 | 行为检查通过 | 整题通过 |
|---|---:|---:|---:|---:|
| 仅修复 B | 71 | 0 | 697/768 | 0/12 |
| 修复 A 和 B，引入其他回归 | 0 | 71 | 697/768 | 0/12 |
| 恢复参考行为 | 0 | 0 | 768/768 | 12/12 |

前两轮总分相同，剩余问题的类型完全不同。只有同时记录未解决项和新增回归项才能区分两者。36 份[逐轮记录](rehearsal.json)包含候选指纹、前一轮摘要、行为检查和反馈。原始累积补丁保留在仓库外。

另在新目录通过命令行导出 r06，使用与上游不同的负指数取整及空结果处理写法，实测 64/64 通过。[等价修复回执](equivalent.json)可结合自动化测试复核。此样例不计入上述 36 份交付。

## 回归和限制

- `bash scripts/compound-eval.sh audit` 和 `bash scripts/compound-eval.sh qualify` 均通过。后者在浏览器中再次运行 3 份上游参考及 48 份故障对照，与固定记录一致。
- `pnpm test:api tests/test_compound_eval.py tests/test_multilingual_eval.py tests/test_multilingual_pairs.py tests/test_history_eval.py tests/test_repo_eval.py tests/test_coding_eval.py tests/test_agent_eval_gate.py tests/test_adaptive_measurements.py tests/test_delivery_metrics.py -q --tb=short` 通过 72/72，其中 17 项为本版测试。v4 题库和配对归档均通过复核。
- 本地 OpenSpec 严格校验、API 编译、Shell 与 Node 语法检查通过。CI 工作流只新增离线审计，本次未提交、推送或触发远程 CI。
- 以上结果只能说明判分能识别这些已设计的故障与回归。未运行上游完整测试、实际模型对照或生产工作负载。


## 独立授权的真实配对批次

2026-12-16，Windows 本地 V1。前文的零调用仅指离线题库建设。后续按[配对协议](paired-protocol.md)完成一次真实批次。详见[逐题结果](paired/results.md)、[结构化汇总](paired/summary.json)及[事后边界检查](paired/diagnostics.md)。

- 派发前重新校准固定题库。第一次适配器演练中，r06 的第三轮只撤销额外文件的改动，任务以 `TASK_RUN_EMPTY_DIFF` 结束。该文件已经从相对于原始 Git 基线的累计差异中消失。保留事件，未修改产品判定规则。第二次演练改用受测文件内部的负步长回归，三轮分别通过 58、63、64 项。[合格演练](paired/fixture.json)的 4 份交付和 6 次模拟启动均排除在真实成绩外。
- [真实记录](paired/native.json)中两边各启动 12 次，未发生人工介入及自动重发。Codex 12/12，Claude Code 9/12，双方共同通过 9/12，合计首轮及最终均为 21/24。全部有效候选在首轮通过。未产生可计算真实修复率的样本。
- Claude Code 在 r05、r07 和 r10 返回 `CLAUDE_CODE_EXIT_ERROR`，均未判分。r07 的工作区留有一处修改，另两题无改动。三份任务均计入分母。对应 SQLite 用量记录的估算金额约为 1.047、1.527、1.574 美元，高于适配器默认的单次 1 美元预算。其余 9 次记录的估值均低于 0.55 美元。回执未核实账单，也没有明确的预算错误码，不能据此确认退出原因或推断底层模型能力差距。
- 每题两边的初始 Git 树、文件字节和题面摘要相同。逐次核对模型启动标记、任务状态、差异、SQLite、修改范围及用量。按原始累计补丁重建候选，独立浏览器[重放](paired/replay.json)的 21 份有效交付与 1,344 个检查结果全部一致。检查复用同一套 192 个探针位置。三个未判分任务没有计作 192 项行为失败。
- 所有有效交付都修改了两个故障文件，18 份仅修改这两个文件，16 份内容与参考树完全一致。固定检查中新增回归为 0/21。额外核查发现 r07 的三个输入仍与参考行为不同，r10 的部分灰阶颜色通道有变化。这些探针在批次启动后才设计，不能用于追溯改分或触发修复。
- 本轮本机执行 `pnpm test:api tests/test_compound_eval.py tests/test_compound_pairs.py tests/test_multilingual_eval.py tests/test_multilingual_pairs.py tests/test_history_eval.py tests/test_repo_eval.py tests/test_coding_eval.py tests/test_agent_eval_gate.py tests/test_adaptive_measurements.py tests/test_delivery_metrics.py -q --tb=short`，79/79 通过。另已复核 v4、v5 的配对归档和 v5 题库，原始数据库和补丁保留在仓库外。工作流改动仅在本地，未推送或触发远程 CI。
