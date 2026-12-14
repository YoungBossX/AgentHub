# 第一阶段验收记录

2026-12-14 在 Windows 本地 V1 工作区验证，开发起点为 a092bb6。

## 使用方法

1. 打开工作区设置的 Agent 目录（/settings/agents），填写显示名、唯一的 @ 别名和自由职责。例如让两个 Bot 都叫“设计助手”，分别取别名 writer-a、writer-b。
2. 为两者选择编写代码权限，分别使用 Codex 和 Claude Code，授权同一个 Demo 前端目标。可以单独填写模型 ID、推理强度、系统提示词和长期记忆。模型与强度留空时使用对应 CLI 的默认值。
3. 切换到主控协作，在消息开头输入 `@writer-a @writer-b`，或在“常用群组”中依次点选两者，填写群组名称并保存。选取群组只改草稿，点击发送才创建任务。前后端均获授权的 Bot 会在输入框上方显示本次目标选择。
4. 打开执行过程，按别名核对任务、依赖、派发和完成状态。相同工作树上的写入依次执行。单 Bot 模式仅允许一名执行成员；主控协作最多一名主控、六个任务。评审多个目标会按目标分别计数。

## 实际验收

| 检查 | 结果 |
| --- | --- |
| API 专项 | 28 个测试文件 660 项通过，含身份、重名、越权、重试、临时停用、旧别名重用、多目标、原生规划契约、消息再生成、队列及评审 |
| Web | 56 个测试文件 432 项通过，含配置、常用群组、独立选择执行范围与双 Bot 发送 |
| 工程检查 | pnpm check 通过，覆盖桌面脚本、Web ESLint 与 TypeScript、后端和 Demo 检查 |
| 离线浏览器 | 无头 Edge 打开实际 React 组件，保存表单、重载常用群组并切换目标成功；API 由浏览器夹具拦截 |
| 原生双 CLI | 隔离 Git Demo 和测试 SQLite 中，两个显示名均为 Writer、职责均为 UI writer 的独立 Bot 自动依次完成，两份 Diff 与两条运行身份核对通过 |
| OpenSpec | agenthub-bot-identities 严格校验通过 |

真实用例由两个 Bot 的独立记忆分别指定标题和按钮文案。Codex 写入标题
`Orchard Workspace`，Claude Code 再写入按钮 `Open Orchard`。最终
`apps/demo/src/App.tsx` 同时包含两处文案，文件 SHA-256 为
`812bbb22e8cc3d33fd24b3540ca56808f470658a2c09c8f91668ad97e22cb44a`。
原生用例核对了调度顺序、两个 profile ID、实际适配器、两份变更制品和协作组完成证据。

首次两轮真实验收都因 pytest 私有目录的 Windows 访问限制而未产生更改，Codex 被标为失败，下游未运行。
最终只将测试副本放到本轮测试根目录，保留私有库和现有 CLI 沙箱策略，不修改 ACL。
没有使用脚本兜底代替原生调用。浏览器夹具和原生验收是两次独立检查。

## 保存与兼容范围

- 身份以工作区 profile ID 为准，旧角色保留为内部执行模式和兼容默认值。主控规划继续使用现有规划器，原生只读评审仍使用 Claude Code。编写代码支持 Codex 和 Claude Code。用户职责和记忆不能授予工具权限。
- 记忆为手动维护的独立笔记，和模型、强度、职责一起存于现有工作区运行配置的 `_botSettingsV1` 分区，按 profile ID 读取。任务启动时冻结设置。无需新表或迁移。使用旧版本覆盖保存同一工作区的运行配置可能丢失新分区。
- 常用群组在当前浏览器或桌面实例按工作区保存自定义成员 ID 和顺序。改名后按原 ID 解析，成员不可用时拒绝部分加入。群组不跨设备同步。
- 实际模型及强度支持取决于本机 CLI 和账号。本次原生验收使用默认模型，参数选择和拒绝未授权命令通过自动化测试核对。
- 未运行全量 API、完整生产浏览器端到端流程或 GitHub CI。没有改变业务数据库、创建发布包或推送分支。

## 复测入口

- `pnpm check`、`pnpm test:web`
- `pnpm test:api -q tests/test_bot_identities.py tests/test_custom_agents.py tests/test_group_planning.py tests/test_group_auto_execution.py`
- `node scripts/bot-identities-browser-check.mjs` 使用已安装的浏览器，拦截全部网络请求。
- `tests/test_bot_identities_live.py` 默认跳过。仅在明确允许使用本机模型额度时，对单次 `pnpm test:api` 设置 `AGENTHUB_TEST_LIVE_BOT_PAIR=1` 并指定该用例。Windows 上需使用可访问的临时测试根目录和本机原生 CLI。
