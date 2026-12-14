## ADDED Requirements

### Requirement: 进入会话默认单 Bot
AgentHub SHALL meet the following scope. 首次进入会话时默认选择单 Bot，发送请求沿用直接指派规则。手动选择主控协作仍然有效，切换会话时不把协作模式带入新会话。

#### Scenario: 进入会话默认单 Bot
- **WHEN** 用户使用该功能
- **THEN** 检查默认选中状态、输入提示、实际提交的模式、手动切换、跨会话隔离和群组指派。
