## ADDED Requirements

### Requirement: 跨会话通知与待办
AgentHub SHALL meet the following scope. 在当前工作区聚合未归档会话的最新尝试，区分待处理与完成通知，避免泄露日志或重复创建会话事件订阅。

#### Scenario: 跨会话通知与待办
- **WHEN** 用户使用该功能
- **THEN** 展示可筛选的通知，支持本地已读和定位原任务，验证重试、归档与工作区隔离。
