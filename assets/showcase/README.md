# 公开主页的界面实拍

2026 年 12 月 17 日，在 V1 的 ac07c88 工作台中回看 12 月 16 日的两批隔离开发任务。原始 SQLite 以只读方式复制，副本里的测试工作区和会话标题改为易读名称。展示使用本机 Edge，关闭 API 生命周期和后台调度，浏览器只允许读取本机 API。没有改动任务正文、分工、模型、补丁或评分，没有重跑模型。

| 素材 | 记录与边界 |
|---|---|
| desk.png、assistants.png、integrated.png | [六个双文件需求](../../openspec/changes/agenthub-workflow-evaluation/adaptive-native-results.md)第六题的智能调度组。工作台局部、Bot 观察与合并验证分别截图。Codex 修改 App.tsx，Claude Code 修改 styles.css。合并验证仅覆盖内置 Demo。 |
| pair.png、stale.png、receipt.png | [coding-v2 联调](../../openspec/changes/agenthub-coding-v2/results.md)慢响应题的两个助手与两段前端补丁。Claude Code 后端先执行，Codex 前端后执行。联合评分使用独立检查，成绩与工作台任务状态分别核对。 |

arch.svg、seq.svg 和 branches.svg 是流程示意图。咨询示例来自[另一组受控实测](../../openspec/changes/agenthub-worker-dialogue/verification.md)。代码中的短标识符只用于区分测试任务。没有包含完整数据库、主机目录、账号信息或未公开的用户项目。
