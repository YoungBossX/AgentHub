# 本地启动与 Windows 工作树可靠性

## Why
第六阶段需要新版数据库。本地检查曾在 API 无法打开旧库时报告成功。
同批协作用例在 Windows 下使用较深的临时根目录时，Git 范围核验和缓存隔离失败。

## What Changes
- 开发启动器调用已有的只读数据库状态命令。迁移仍需操作员明确选择、停服、独占、外部备份和副本演练。
- 缩短 Windows 下传给 Git 的已验证路径，验证受管任务与缓存隔离在深目录下的行为。不能安全分配时在派发前拒绝，不关闭范围核验。
- 验证分工求助在队友持锁和同时首次写入会话执行记录时都能完成，不重复调度或抢占其他分支的锁。
- 核对连续编程的源码、迁移、测试、文档及发行内容，分开记录本机与 GitHub 验收。
- 在干净检出中按 README 体验首次脚本任务，用公开历史缺陷核验项目登记、代码交接和补丁导出。修复实际流程的阻断与误导，分别记录助手交付和后续操作员修改。

## Capabilities
### New Capabilities
- local-readiness: read-only startup diagnostics and Windows execution path readiness.
