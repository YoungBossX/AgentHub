# coding-v4 双 CLI 配对测评

在首轮真实调用前固定以下口径。沿用[题库协议](protocol.md)与 30 组冻结检查，不修改题面和答案。

- 每题两份独立的 Demo、SQLite 会话与 Git 仓库，分别使用 Codex 和 Claude Code。程序交替安排两种 CLI 的提交顺序，最多并发四份交付，每个进程只负责一份交付。每份会话的启动记录与轮次单独编号。
- 通过 AgentHub 自定义单 Bot、规划器、任务队列和既有适配器派发。附上同一题目下所有模块的相对路径和行数，便于只读文件工具分段阅读。输入不含参考解、隐藏断言、Git 上游历史或故障文件标记。沿用各 CLI 当前本机配置。本次比较适配器与工具组合，不能直接归因于某个模型版本。
- 每个 CLI 首轮 30 次。只在成功交付、有真实 Diff、修改范围合规且完整运行 6 项行为检查后，未全部通过的题才能得到下一轮机会。反馈沿用原规则，最多两次追加，每个 CLI 最多 90 次。任何基础设施异常都不自动重发模型请求。支持从未派发的题继续。已启动的题禁止重复首轮。
- 按每个 CLI 分配的 30 题和合计的 60 份交付计算首次通过和最终通过。未形成有效结果的交付保留在分母。修复分母只包括进入跟进的交付，另列各语言、难度及配对差异。判分看行为检查，路径重合单列。用量缺失不按零计。并发条件下派发耗时仅描述本批。
- 控制端保存逐轮候选源码、原始日志、Git 和数据库，归档只保留结构化记录和摘要。评测过程不修改产品配置、安装依赖或推送。

## 运行入口与核验方法

仅限操作员在项目根目录执行。使用项目虚拟环境，进入 apps/api。设置已经核对的 CODEX_CLI_PATH、CLAUDE_CODE_CLI_PATH 和 AGENTHUB_EVAL_PYTHON_IMAGE，保持同一套构建环境。以下路径分别表示仓库外新建的独立目录。首次进行新批次评测前须获得针对本次额度和外发对象的授权。

离线演练先在仓库根目录执行 `bash scripts/multilingual-eval.sh qualify` 和 `bash scripts/multilingual-eval.sh docker-check`，然后在 apps/api 执行。

```bash
python -m benchmarks.multilingual_batch fixture /external/fixture
```

每个真实批次都要求独立、未消费的演练回执。以下命令会发起真实请求，禁止在 CI 中使用。

```bash
python -m benchmarks.multilingual_batch native /external/batch --proof /external/fixture --approved-30-plus-60-per-cli
```

中断时保留原始文件。仅当已有目录均有完整结果时，continue 才能跳过已完成的题并处理尚未分配的题。它不会重开已有工作区。日志和 SQLite 由本机保管。

以下命令不调用真实模型。audit 可复核已归档记录。传入原目录时再核验工作区、逐轮补丁、启动记录、反馈消息和 SQLite。replay 从每轮累积补丁还原各次有效候选并独立判分。Python 仍使用对应镜像，每份候选单独启动禁网容器。

```bash
python -m benchmarks.verify_multilingual audit
python -m benchmarks.verify_multilingual report
python -m benchmarks.verify_multilingual audit --root /external/batch --proof /external/fixture
python -m benchmarks.verify_multilingual replay --root /external/batch --proof /external/fixture
```

## 解读边界

首轮文件命中只要求至少一个合规修改路径与上游重合。首轮路径全匹配要求二者集合完全一致。失败退出产生的磁盘改动不计作有效交付。回执中按 CLI 记录的 Token 已包含其定义的缓存项，缓存读取量仅作说明，不重复相加。回执没有经核实的实际计费金额。本批没有强制固定底层模型版本。
