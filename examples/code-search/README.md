# 修复编辑器的跨文件搜索

[打开编程案例](https://youngbossx.github.io/AgentHub/#search)，也可以直接用浏览器打开仓库根目录的 [index.html](../../index.html)。四个示例文件内嵌在页面中，无需网络服务、模型账号或本机代码访问权限。

## 复现问题

1. 保持默认搜索词 `fetchUser(`，点击「复现问题」。两个面板都先显示 `src/api.ts` 和 `src/profile.ts` 中的两行匹配。
2. 旧的 `fetch` 请求最后返回。左侧多出 `return fetch("/users/" + id)`，右侧保留当前关键词的两行结果。
3. 输入 `users[` 或 `user.id`，验证括号和点号按原文匹配。清空搜索框，修复后的列表也会清空。

演示使用预设返回顺序，每轮都让旧查询最后完成。延迟仅用于展示过程。两侧调用同一个匹配函数，区别在于是否允许过期的结果更新页面。

## 看代码

- [latest.ts](latest.ts) 为每次输入分配递增版本号。检查版本可以处理连续输入 A、B、A 的情况。仅比较关键词会让第一次 A 的旧结果通过。
- [match.ts](match.ts) 逐行进行区分大小写的字面匹配，返回文件名、从 1 开始的行号和首次匹配位置。每个命中行只列一次。
- [浏览器检查](check.mjs) 使用仓库锁定的 TypeScript 编译两个函数，核对主页中的实现，再验证乱序返回、特殊字符、清空和窄屏布局。

完成[仓库依赖安装](../../README.md#快速开始)后，在根目录执行以下命令。默认使用已安装的 Edge（Windows）或 Chrome，支持通过 `AGENTHUB_VALIDATION_BROWSER_CHANNEL` 选择浏览器。

```bash
node examples/code-search/check.mjs
```

## 复现协作回放

[分支恢复测试](../../apps/api/tests/test_parallel_bot_groups.py)把两个模块作为预设补丁交给临时内置 Demo 的独立工作树。CLI 和文件写入由测试脚本模拟，调度、Git 集成和联合检查实际运行。两个场景使用不同的临时仓库。

| 入口 | 故障注入 | 恢复条件 |
| --- | --- | --- |
| [合并冲突](https://youngbossx.github.io/AgentHub/#replay) | 匹配分支也新增 `latest.ts`，把 `createGate` 改名为 `createSearchGate`。 | 两个任务均完成，Git 发现文件冲突。指定匹配分支返工，只交付 `match.ts`。 |
| [缺少补丁](https://youngbossx.github.io/AgentHub/?case=retry#replay) | 匹配分支首次未写入代码，产生 `TASK_RUN_NO_CHANGES`。 | 保留请求控制分支的补丁，在新工作树中重试匹配分支。 |

每个场景都检查受阻时会话提交和工作树未变，恢复后核对集成提交与两个文件的内容。主页中的 `search-facts` 与运行状态、执行次数、联合检查及 Git 差异行数逐项比对。搜索行为由上面的浏览器测试单独验证。

```powershell
Set-Location apps/api
..\..\.venv\Scripts\python.exe -m pytest -q tests/test_parallel_bot_groups.py -k "module_recovery and code-search"
```
