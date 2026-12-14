# 7 Bot 自动化与外部接入 验收

每日 Demo 源码静态检查，签名中继处理 Issue、PR、CI 和消息分类，写入会话。其他设置可暂停、恢复、重试及查看记录。通知只发送规则名和完成状态。

严格 OpenSpec 通过，test_bot_automation.py 6 项、automation-center 前端 1 项通过。隔离 Git、SQLite 和 HTTP 替身验证，未连接真实平台。PR 需要补丁，CI 需要步骤信息，分类采用固定规则。
