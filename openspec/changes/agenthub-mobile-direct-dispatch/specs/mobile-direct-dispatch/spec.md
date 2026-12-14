## ADDED Requirements

### Requirement: 手机单 Bot 任务自动启动
AgentHub SHALL meet the following scope. 只在已配对手机明确确认发送后，将本次新建、符合现有自动执行策略的单 Bot Demo 写入任务交给已有调度器。保留手动计划边界和原有审批，不启动历史待办。

#### Scenario: 手机单 Bot 任务自动启动
- **WHEN** 用户使用该功能
- **THEN** 不需要桌面启动即可创建一次运行并回传进度和 Diff。等待依赖或目标锁时保留调度意图，重复唤醒不重复执行。只读、平台、外部目标或需审批计划不得被提权。
