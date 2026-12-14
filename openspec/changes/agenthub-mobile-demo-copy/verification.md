# 9.1.1 Demo 按钮与标题的英文范围解析 验收

英文改字指令末尾的 in the demo app 不再混入目标文字。保留引号内原文和其他需求的规划边界。

真实 Codex 补测证明手机自动启动与回传，发现文案偏差后未再调用模型。修正解析后，Edge 390 × 844 手机视口通过回环网关和 ScriptedMock 在隔离 Demo 验证按钮精确改为 View Orchard，标题不变，浏览器收到新 Diff。首次本地复测的简化样例缺少内置适配器要求的属性与换行，按 Demo 结构修正后通过。

[最终页面测试](offline-evaluation.json) · [修正解析前的真实模型结果](../agenthub-mobile-direct-dispatch/live-evaluation.json)

两批 API 回归各通过 529 和 348 项，按 JUnit 类和测试名去重共 856 项。第一批覆盖启动、队列、依赖、锁、群组与任务运行。第二批在解析修正后覆盖意图识别、规划、手机端和远程接入，复测全部 15 个手机自动启动用例。两项 OpenSpec 严格校验及 pnpm check:api 通过。未通过实体手机或外部主机验收。
