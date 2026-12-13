# AgentHub 原始设计与 Orca 扩展边界

**需求顺序：先保留《AgentHub- 多Agent协作平台设计》的基础功能，再扩展 Orca 工作流。**
项目仍是本地单用户工作台。既有功能与历史验收见[本地交付核对](local-project-delivery.md)，不是本次完整重新验收的声明。

| PDF 基础线 | 对齐 Orca 时必须保留 |
| --- | --- |
| IM 对话、会话管理、多会话、历史与上下文 | 原会话链接、搜索/置顶/归档、引用、消息置顶、重新生成、图片/文件、行内预览。分栏是布局变更，不替代聊天交互。 |
| 单 Bot、群聊和主控 | 单 Bot 可直接分配工作；群聊可 @ 指定成员，也可让主控规划。任务依赖、调度、失败降级、冲突保护和产出回报不因界面调整而移除。 |
| 两套真实 Agent 平台与自建 Agent | 保留 Codex、Claude Code 和独立标注的脚本兜底；保留可执行档案、System Prompt、受限工具、联系人与能力标签。OpenCode 不是达到“两套”的前提。 |
| 内联网页/文档产物，可展开预览或编辑 | 保留既有 Preview、Diff、制品版本、选区引用与受限编辑。模型或脚本输出不等同验收通过。 |

P2 单列：现有 Web 为主，响应式页面不等于原生手机端；桌面能力单独验收。
PPT 浏览、生产静态/容器部署与源码打包不得用占位、Mock 或预览冒充。

本次先把执行模式接进现有 API：`botMode=direct` 必须指定一个执行 Bot，任务沿用原启动规则；
`botMode=coordinated` 默认交给 Planner，有指定 Worker 时运行既有显式组流程。
任务与审批仍使用同一调度器，默认同一工作树的写入不并行。无显式 Worker 时沿用现有 Planner，
并不把普通 Planner 任务假装成 Orca 的独立 Dispatch。跨机、外部 Bot 连接器、自动定时和多层 Worker
委派不在这次提交内。参考 [Orca Orchestration](https://orca.dev/docs/cli/orchestration)。
