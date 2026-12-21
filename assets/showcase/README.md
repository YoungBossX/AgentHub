# 公开展示素材

## 多 Bot 分工图

2026 年 12 月 21 日，使用 Edge 在本地打开仓库根目录的 [index.html](../../index.html)，截取默认状态下的 `#handoff`。桌面图 `handoff.png` 和窄屏图 `handoff-mobile.png` 分别使用 1440 和 390 像素视口，设备缩放因子为 2。截图时将图外背景设为透明，供 README 嵌入。Pages 直接绘制这张图，无需分发这两个 PNG。

分工图按[第七阶段的带改动组队记录](../../openspec/changes/agenthub-in-session-collaboration/acceptance.md#真实-cli-验收)整理，表达式见[隔离项目题面](../../apps/api/tests/test_in_session_live.py#L46-L50)。图中省略了函数声明。交互对照取[两个公开输入](../../apps/api/app/room_checks.py#L19-L28)，由浏览器本地计算。该对照不计入 CLI 验收。

## 工作台界面实拍

2026 年 12 月 17 日，在 V1 的 ac07c88 工作台中回看 12 月 16 日的两批隔离开发任务。原始 SQLite 以只读方式复制，副本里的测试工作区和会话标题改为易读名称。展示使用本机 Edge，关闭 API 生命周期和后台调度，浏览器只允许读取本机 API。没有改动任务正文、分工、模型、补丁或评分，没有重跑模型。

| 素材 | 记录与边界 |
|---|---|
| desk.png、assistants.png、integrated.png | [六个双文件需求](../../openspec/changes/agenthub-workflow-evaluation/adaptive-native-results.md)第六题的智能调度组。工作台局部、Bot 观察与合并验证分别截图。Codex 修改 App.tsx，Claude Code 修改 styles.css。合并验证仅覆盖内置 Demo。 |
| pair.png、stale.png、receipt.png | [coding-v2 联调](../../openspec/changes/agenthub-coding-v2/results.md)慢响应题的两个助手与两段前端补丁。Claude Code 后端先执行，Codex 前端后执行。联合评分使用独立检查，成绩与工作台任务状态分别核对。 |

arch.svg、seq.svg 和 branches.svg 是流程示意图。咨询示例来自[另一组受控实测](../../openspec/changes/agenthub-worker-dialogue/verification.md)。代码中的短标识符只用于区分测试任务。没有包含完整数据库、主机目录、账号信息或未公开的用户项目。
