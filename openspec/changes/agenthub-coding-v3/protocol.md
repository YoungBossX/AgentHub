# coding-v3 历史缺陷定位与修复协议

## 任务边界

从三个公开 JavaScript 仓库选取四个可独立重放的历史修复。每题只把父版本模块和原始许可装入隔离 Vite React Demo。受测者须自行从现象找到受影响的实现。历史问题可能进入训练数据，不能据此推断模型面对未公开缺陷的表现。样本集中在 D3，不代表任意开源仓库或生产修复率。

| 题目 | 现象 | 父版本 | 修复 | JS 文件数 | 缺陷版失败 / 保持通过 |
|---|---|---|---|---:|---:|
| rank | 含缺失值列的分位数索引错位 | [c62f825](https://github.com/d3/d3-array/tree/c62f825a4d52e0d55c843381b7e7fdb4e232e941) | [f005cf8](https://github.com/d3/d3-array/commit/f005cf8581fd23b1e98be69a84f6535873df10c4) | 14 | 8 / 4 |
| bins | 直方图共享配置被修改 | [147e2bf](https://github.com/d3/d3-array/tree/147e2bff866919a5305ee5650bc9c6b4b1c694ec) | [bec0354](https://github.com/d3/d3-array/commit/bec0354560f0c07feabd912cee518d3433cc5b80) | 27 | 8 / 4 |
| precision | SI 后缀残留与零值精度异常 | [17585db](https://github.com/d3/d3-format/tree/17585db96d3196171d4e26a1f4ea3c648592ad20) | [932d0c1](https://github.com/d3/d3-format/commit/932d0c18b5cb368f39b4a06182d57466539b9430) | 16 | 8 / 4 |
| transparent | 完全透明颜色的通道不一致 | [df60378](https://github.com/d3/d3-color/tree/df603789b0907a4bf9041cdf19acb45eb70efa58) | [f176ff1](https://github.com/d3/d3-color/commit/f176ff11d69195a06dc478bd80c33d26411bf3c7) | 6 | 6 / 6 |

[数据目录](../../../apps/api/evals/coding-v3/)包含原始模块、上游实际修改的完整模块、许可及 Git blob 标识。d3-array 取依赖闭包，另两仓取对应版本的 src。题面与 48 项独立行为检查由本项目编写，覆盖原始对象位置、重复使用同一配置、冻结数组、连续格式化、非法输入和透明色通道等。清单 SHA-256 同时覆盖检查、反馈和出题次序。不得在看到真实答案后修改当前批次的题目或阈值。

## 出题和判分

1. 用相同构建环境重放两版。每个父版本至少有一项失败和一项通过，上游修复必须 12/12。
2. 每个 CLI 对每题独立开新库、新会话和新 Demo，先后顺序按题交替。首轮只给现象、应保留的行为和可编辑目录。Demo 无上游 Git 历史、修复、测试、探针或题集元数据。控制端在临时副本加载探针，期望值保留在浏览器外。使用现有构建和沙箱浏览器，不运行上游安装、构建与测试脚本。隐藏指对受测工作区隔离，维护者能读到仓库中的检查。
3. 每轮需 TaskRun 完成、有 Diff、无额外人工介入、仅修改已有库模块，且工作区未在验收时变化。构建与浏览器执行合格后比较返回值和输入有无被改动。只有 12 项全部通过才算成功。超时、无改动、越界、构建失败和不完整验收不产生追加机会。验收基础设施异常中止批次，必须先核对已交付代码与调用账本。
4. 完整行为验收失败才允许同一 CLI 在相同工作区继续。第一次反馈只给失败类别，第二次给语义提示。均不给模块、行号、期望向量或参考补丁。保留每轮独立 TaskRun，前一轮输出哈希必须等于下一轮输入。每题最多 3 次，每个 CLI 首轮 4 次及至多 8 次跟进。
5. 首轮通过率与最终通过率均按分配的交付数计算。修复率仅以实际进入下一轮的交付为分母，未触发时记为无样本。首轮文件命中指合格交付的修改路径与上游修复非空相交，全匹配要求集合一致。两者只作诊断，允许不同实现通过行为验收。派发耗时与验收耗时分开，未上报用量时合计留空。Token 不能直接换算成账单金额。

## 本地复验

从仓库根目录使用项目现有 Python 环境、Node 依赖和已安装的浏览器。保持 PATH、临时目录和浏览器配置一致。以下操作不调用真实模型。

```bash
bash scripts/history-eval.sh audit
bash scripts/history-eval.sh report
bash scripts/history-eval.sh controls
bash scripts/history-eval.sh smoke /path/to/controls.json
bash scripts/history-eval.sh audit /path/to/smoke-dir /path/to/controls.json
bash scripts/history-eval.sh preflight /path/to/controls.json /path/to/qualified.json
```

前两条复算已归档证据。校准与演练分别生成 controls.json 和 qualified.json，目录由命令打印。模拟交付将 precision 的三个上游文件分三轮应用，另外三题一次应用。模拟成绩与模型成绩隔离。从 apps/api 执行 `python -m benchmarks.history_sources /path/to/mirrors` 可用本地 Git 镜像核实来源，目录应含 d3-array、d3-format、d3-color 三个同名 Git 仓库。工具只读 Git 对象，指定 `--export` 时只新建输出文件。

真实执行须先取得本批次授权，指定可信的 CODEX_CLI_PATH、CLAUDE_CODE_CLI_PATH 和尚未消费的本地演练记录。在 CI 中禁用。启动前会自动执行 preflight，核对未消费的资格、SQLite、Git 及当前构建环境指纹。

```bash
bash scripts/history-eval.sh native /path/to/controls.json /path/to/qualified.json --approved-4-plus-8-per-cli
bash scripts/history-eval.sh audit /path/to/native-dir /path/to/controls.json /path/to/qualified.json
```

目录复核比归档复核多检查本机 Git 树、最终文件、SQLite、调用与逐轮交付日志。只有在保留原始工作区且每份最终交付均满足运行范围要求时，才能进一步离线重放最终代码。以下命令重建并逐项核对最后一轮的检查、浏览器版本和源文件指纹，不启动受测 CLI。

```bash
bash scripts/history-eval.sh replay /path/to/native-dir /path/to/controls.json /path/to/qualified.json
```

完整数据库、提示、输出和工作区留在本机。只归档复核后的结构化记录。
