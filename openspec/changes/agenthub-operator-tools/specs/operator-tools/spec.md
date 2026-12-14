## ADDED Requirements

### Requirement: 扩展工具与配置共享
AgentHub SHALL meet the following scope. 本机操作者显式配置 OpenCode、Gemini、Cursor 和自定义 CLI 的非交互分析入口、账号与调用限额、只读 MCP 服务。会话仅传入审核过的文本，复用自动化的摘要。支持工作区 Skill 和 Bot 配置分享与导入。

#### Scenario: 扩展工具与配置共享
- **WHEN** 用户使用该功能
- **THEN** 以隔离程序验证超时、输出、账号与配额，模拟本机 MCP 协议并验证白名单。配置往返不迁移凭据和授权，默认不开启执行。
