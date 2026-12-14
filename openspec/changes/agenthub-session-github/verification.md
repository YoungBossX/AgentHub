# 5.4 GitHub 协作状态验收

## 功能与边界

- 工作台使用受本机控制头保护的 `POST /sessions/{id}/git/github`，校验会话工作树、用户确认、远程名称、仓库和审阅版本。当前提交号从服务端读取，客户端不能指定目标 API、其他提交、凭证或命令。
- 仅向 `api.github.com` 发起只读 GET。按完整提交号查询 [Actions](https://docs.github.com/en/rest/actions/workflow-runs#list-workflow-runs-for-a-repository)，另取仓库最近运行。[开放 Issue](https://docs.github.com/en/rest/issues/issues#list-repository-issues) 过滤 PR 标记，[PR](https://docs.github.com/en/rest/pulls/pulls#list-pull-requests) 按提交与同仓库同分支优先排列。没有读取第三方 CI 或分支保护规则。
- 每次点击最多 4 个请求，每项读取首批 30 条，最多展示 10 条，单次响应上限 3 MiB。GitHub 返回身份错误或限流后停止剩余请求。默认不带令牌，API 端支持可选的专用只读凭证。禁用跟随重定向，链接只由已核对仓库和数值编号构造。
- 不保存 GitHub 数据，不上传工作树内容，不修改远程。切换仓库、会话或版本后丢弃旧面板，未完成的旧请求不能覆盖新选择。

## 验收证据

- 后端联合回归 143 项通过，包含 9 项 GitHub 专项测试，以及 Git 拉取、推送、合并、源码导出、命令权限、本地请求与子进程环境检查。前端 62 个测试文件、455 项通过。项目检查和 OpenSpec 严格校验通过。
- Edge 载入真实工作台 Git 组件，使用 FastAPI TestClient、隔离 SQLite 和 Git 仓库，GitHub HTTP 响应由测试传输层模拟。打开页面未联网，点击后分别看到当前提交失败、其他提交成功、去重后的 Issue 和草稿 PR。切换仓库后清空旧状态，模拟限流只请求一次并提示重试时间。页面异常 0，工作区与提交号未变。

- 公开仓库匿名请求收到 GitHub 限流，已停止继续请求。通过 GitHub 插件独立核对 [V1 提交 9ed3b96 的工作流](https://github.com/YoungBossX/AgentHub/actions/runs/49237558675) 为失败。该结果只对应已推送的 4.1 版本。
- 未使用真实私有仓库凭证，未验证真实 GitHub API 成功返回后的完整链路。未做 Electron 整窗验收。
