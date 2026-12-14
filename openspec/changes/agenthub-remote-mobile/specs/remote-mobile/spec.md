## ADDED Requirements

### Requirement: 跨主机协作与移动端
AgentHub SHALL meet the following scope. 允许由操作者显式登记 SSH Windows、Linux 与 WSL 主机，使用固定远端工作进程接收分析 Bot 任务与受限 Demo 源码检查，支持多主机并行协作。独立回环手机入口通过短期二维码配对，只访问指定 Demo 会话。

#### Scenario: 跨主机协作与移动端
- **WHEN** 用户使用该功能
- **THEN** 离线验证固定命令与主机绑定、跨主机汇总和失败隔离，验证配对、过期、撤销、会话限制、进度、Diff、发送、审批和中断。不开公网端口，不发起真实外连。
