## ADDED Requirements

### Requirement: 永久删除单个会话
AgentHub SHALL meet the following scope. 仅用户在最近或已归档列表明确确认后，可通过本地工作台删除指定会话及其所属的 SQLite 记录。删除不提供恢复，不触碰项目文件、Git 工作树、共享配置、工作区记忆或其他会话。离线维护工具的权限不变。

#### Scenario: 永久删除单个会话
- **WHEN** 用户使用该功能
- **THEN** 验证中文确认与取消、在用会话拒绝、单事务删除与外键冲突回滚、跨会话隔离、列表和当前选择更新。仅用隔离数据验收。
