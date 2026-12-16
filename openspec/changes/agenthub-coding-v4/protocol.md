# coding-v4 多语言历史缺陷评测协议

## 样本

本版包含 30 个与 coding-v3 不重复的公开修复提交。[逐题目录](catalog.md)列出完整的父版本和修复链接、难度、文件数和验证分布。每个提交构成一题，不把同一题的六项测试或多轮反馈计作独立题目。

| 语言 | 来源 | 主要行为 |
|---|---|---|
| Python | [more-itertools](https://github.com/more-itertools/more-itertools)、[boltons](https://github.com/mahmoud/boltons) | 滑动窗口、预读与迭代器状态、极大区间比较、Unicode 分隔、容量和位宽 |
| TypeScript | [es-toolkit](https://github.com/toss/es-toolkit) | 接收对象、条件短路、显式空参数、数值精度、视图复制 |
| JavaScript | [d3-array](https://github.com/d3/d3-array)、[d3-format](https://github.com/d3/d3-format)、[d3-color](https://github.com/d3/d3-color) | 二分比较、分箱边界、异常分位数、格式化与颜色语法 |

选取规则为可复现的行为变化、可控制的源文件范围、可独立断言的结果以及保留许可的条件。按预估推理范围人工分为基础 9、进阶 14、困难 7。基础集中在单个边界条件，进阶需要分析多个条件或调用语义，困难涉及跨文件一致性、缓存状态、极大区间或高精度端点。标签没有用模型正确率标定。t02、t07、t09、j02 的上游实现改动各涉及两个文件。其余题目也提供依赖或相邻模块，便于自主定位。

## 冻结与判分

1. 从本地镜像读取 Git 对象。对每个修复提取第一父版本、修复涉及的实现文件和原始许可。按 Git blob 标识去重保存到 [sources.json](../../../apps/api/evals/coding-v4/sources.json)。同名模块在不同历史版本可能不同。原始许可与源码注释一并保留。
2. [tasks.json](../../../apps/api/evals/coding-v4/tasks.json)独立记录故障描述、反馈类别、二次提示和输入输出。为每题编写六项固定行为断言，测试探针单独存放在 scripts 下。校准时父版本必须同时包含通过与失败项，上游修复必须全通过。30 题校准结果冻结在 [controls.json](controls.json)。数据、检查与判分程序内容由摘要绑定。
3. 导出全新目录，只提供 TASK.md、LICENSE 和父版本源码。题号不编码文件位置。控制端保留上游提交、修改文件集合、探针和判分向量。出题时只交付导出目录，评测仓库和同级记录目录不应开放给受测者。公开历史题可能被预训练覆盖。
4. JS 和 TS 在独立浏览器上下文中运行固定探针，限制资源来源、弹窗、下载和 WebSocket。浏览器仅收到测试输入，控制端比较结果和类型。TS 先用现有 TypeScript 工具转译，检查语法与运行时行为。完整项目类型检查、全仓构建、性能和安全属性不在本题评分范围内。Python 宿主驱动仅接受已冻结的 20 份上游对照输入，采用隔离解释器和标准库。禁止在宿主执行任意候选 Python 补丁。
5. 受测者自行修改工作区后由操作员运行 score。仅允许现有源码变化，额外文件、改动题面与许可、未修改和重复内容均拒绝。判分器比较每轮六项行为，保留最终改动路径、文件集合命中情况、代码摘要和上一轮记录摘要。文件命中不影响行为分。首次失败返回类别，再次失败提供语义提示。正常样例被破坏时单独提示回退。全通过或三次用尽即停止。首次成功率、最终成功率和条件修复率要按真实交付分开统计。
6. 记录存放在工作区同级的 `.receipts` 目录。它们用于本机检查，不具有防篡改签名。执行器超时、运行环境不可用或加载失败均不记为成功。没有自动外发、模型调用或生产适配器变更。

## 复验命令

在根目录使用项目已有环境和 Git Bash。audit 只做完整性和历史记录核验。qualify 重新运行两种上游版本。list 显示题目。

```bash
bash scripts/multilingual-eval.sh audit
bash scripts/multilingual-eval.sh qualify
bash scripts/multilingual-eval.sh list
```

导出和评分支持三种语言。第二条命令在受测者完成修改后执行。它不会调用模型。

```bash
bash scripts/multilingual-eval.sh export t09 /path/to/new-exercise
bash scripts/multilingual-eval.sh score t09 /path/to/new-exercise
```

Python 候选评分须另行准备本地 Docker 和已核实的 AgentHub fastapi-contract-v1 镜像。将 `AGENTHUB_EVAL_PYTHON_IMAGE` 设为镜像回执中完整的 sha256 标识，再执行 `bash scripts/multilingual-eval.sh docker-check` 复验十对历史版本。通过后按上面相同的方式导出、修改和评分 Python 题。容器禁网、只读，以非 root 用户运行，限制内存、CPU 和进程数，使用标准输入接收源码，禁止挂载宿主目录和自动拉取。镜像不可用时不会退回宿主执行。普通 CI 不启动 Docker。源码在容器内与探针同进程运行，评分面向受控修复实验，不承诺抵抗刻意伪造测试输出。

如需重新比对 Git 对象，在 apps/api 使用项目解释器运行 `python -m benchmarks.multilingual_sources /path/to/mirrors`。目录以各仓库名称为子目录，允许传多个镜像根目录。默认只读核验，指定 `--export` 时仅接受尚未存在的文件路径。镜像无需复制进代码仓库。

## 证据范围

上游对照通过代表题目可区分该对历史实现。人工分步演练只验证反馈链路。真实 Agent 成绩按[配对协议](paired-protocol.md)另行核验，见[逐题报告](paired/results.md)。本版未将这些数据并入 agent-v1、coding-v1 至 v3 或实际用户成功率。
