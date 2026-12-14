# 8 扩展工具与配置共享 验收

新增三个分析 CLI 预设及自定义程序、账号与每日限额、受限本机 MCP 服务、Bot 与 Skill 分享。分析独立于写入型 TaskRun，自动化可按配置交给分析 Bot。

严格 OpenSpec 通过。operator_tools、bot_automation、skills、bot_identities 共 48 项通过，两个设置页组件各 1 项通过。Windows 作业结束释放临时目录延迟已加入重试。仅自定义 Python 进程真实执行，其余 CLI 参数及 MCP 协议使用替身。
