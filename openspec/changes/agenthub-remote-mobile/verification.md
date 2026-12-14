# 9 跨主机协作与移动端 验收

SSH 与 WSL 固定工作进程把任务交给指定主机的 Demo Bot，支持并发检查、进度与 Diff、人工接力。独立回环手机入口提供一次性配对、发送、审批、拒绝、中断及撤销。默认关闭。

remote_mobile 8 项通过。最终 14 个 API 文件共 233 项、Web 71 个文件共 489 项、pnpm check 和严格 OpenSpec 通过。Edge 159 手机视口通过模拟响应验证。仅离线，未连接真实主机、模型、消息平台或实体手机。

- [分类统计](../../../docs/evidence/remote-mobile/verification.json) 由最终一次 API JUnit 和 Web 测试结果整理。专项测试已包含于回归统计。
- [Edge 复现脚本](../../../docs/evidence/remote-mobile/smoke.mjs) 在仓库根目录运行 node docs/evidence/remote-mobile/smoke.mjs。浏览器请求完全拦截并以构造数据响应。
- QR 固定向量用已有 npm 编码器独立比对。审批变更、过期、撤销和会话隔离由 API 测试覆盖。实际手机隧道与扫码未验证。
- 并发主机测试用同步屏障验证两个请求同时进入，模拟一台失败。远端处理使用隔离 Git 与 SQLite 验证会话绑定和任务规划，未启动模型。

## 后续授权的实测

[2026-12-14 真实 CLI 与回环测评](../../../docs/evidence/remote-mobile/live-evaluation.json) 单独记录了真实模型调用和手动启动步骤。测试端二维码解码范围最初有误，修正后已核对凭证摘要。手机视口连接独立网关，所有响应均来自隔离 API。实体手机、远程主机与平台回调仍未测试。
