## ADDED Requirements

### Requirement: 精简初始助手列表
AgentHub SHALL meet the following scope. 会话侧栏只展示当前模式可指派的内置和自建助手。单 Bot 默认显示前端开发、后端开发、测试验收，主控协作再显示协调员。保留创建入口、完整设置目录、原有运行能力与用户数据。

#### Scenario: 精简初始助手列表
- **WHEN** 用户使用该功能
- **THEN** 检查两种模式下的初始名单，验证预留角色、系统服务及不可用条目不占用侧栏，自建助手可指派，创建链接保留会话。
