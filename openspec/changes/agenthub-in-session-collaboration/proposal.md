# 第七阶段 · 编程过程中协作

## Why
用户在直聊中遇到新要求、需要第二意见或已经修改文件时，应能继续同一项编程工作，并掌握哪些内容交给了谁。

## What Changes
- 7.1 为现有自定义 Claude Code 直聊提供可选的运行中补充。仅使用受限的标准输入，区分提交、回显和代码交付。不支持的进程保留排队、中断和恢复。
- 7.2 从历史消息开启隔离的只读旁路对话，保存有界文本快照，恢复时复用人工编辑的预览与确认。
- 7.3 在受管项目中以已核对的现有文本修改为基础组队，保留单 Bot 与人工成果。候选只交付本轮增量。
- 7.4 在群聊中直接请独立 Bot 接力答复，按话题管理回复、成员和授权轮次。普通消息保留本地记录语义。

## Capabilities
### New Capabilities
- in-session-collaboration: bounded operator interventions, forks, working-copy teams and threaded Bot conversations.

## Impact
复用现有 CLI、单机调度、用量和会话存储。保持工作树归属、只读讨论、预算和人工采纳。无自动推送、源项目提交、重置、扩权或新增服务商。
