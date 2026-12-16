# coding-v5 双 CLI 配对协议

沿用[冻结的题面与评分规则](protocol.md)。每题交替安排两种 CLI 的启动顺序，每次最多并行两道题。每份交付使用全新的隔离 Demo、Git 仓库、数据库和会话。提供故障描述、带故障的完整目录、已有源文件索引，不提供故障数、故障路径标注、参考解、判分程序或隐藏向量。控制端保存原始工作区和累计补丁。

- 使用本机 Codex、Claude Code 配置和既有单 Bot 适配器，每个 CLI 首轮 12 次，含修复各最多 36 次。一轮仅允许一次启动。只有范围合规、任务正常完成、有 Diff、未人工介入且 64 项检查全部执行后仍有失败，才允许分级反馈。相同累计补丁不重复计分。执行或判分异常不重发。
- 首轮与最终成功率各以分配数为分母，未判分交付保留在分母。两个故障文件均有修改只代表路径覆盖。首轮新增回归率分母为首轮完整判分数，分子为原先通过的检查至少有一项变成失败的交付。修复率分母为确实进入修复的交付。
- 调用耗时含调度与工具时间，单列本地判分。按 CLI 用量回执汇总，缺失不算零，缓存读取不重复计入。只比较本次默认 CLI 配置，未固定底层模型版本。模拟启动及离线重放均不计入真实成绩。


## 核验方法

在 apps/api 使用项目虚拟环境。默认 audit 复算仓库内归档，report 输出逐题报告。只有带原始批次目录的命令才会检查本机 Git、SQLite、反馈与补丁。replay 在隔离浏览器内重新判分。以下命令不联系模型。

```bash
python -m benchmarks.verify_compound audit
python -m benchmarks.verify_compound report
python -m benchmarks.verify_compound replay --root /external/batch --proof /external/fixture
```

## 独立批次

仅操作员可用。新批次须独立确认外发范围和额度，设置现有 CODEX_CLI_PATH 与 CLAUDE_CODE_CLI_PATH。本地演练在新目录中运行，不能重复消费已使用的回执。native 会调用真实 CLI，禁止在 CI 中执行。continue 只处理尚未开始的任务，遇到未完成的已有目录会停止。

```bash
python -m benchmarks.compound_batch fixture /external/fixture
python -m benchmarks.compound_batch native /external/batch --proof /external/fixture --approved-12-plus-24-per-cli
```

配对归档不含候选源码、密钥、原始命令日志、用户目录或数据库。首轮候选是否与参考版本逐文件一致为事后补充分析，未用于判分。
