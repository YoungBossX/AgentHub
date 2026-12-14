# AgentHub 会话工作台 · 测试数据与项目经历素材

2026-12-14，Windows 本地 V1，基础提交 d44d05b，包含 6.2 至 6.4 的本地改动。
[结构化结果](verification.json)包含分套件计数、文件模块用例名、Edge 版本和请求顺序。[浏览器复现脚本](smoke.mjs)只对临时构造的 Git 和 SQLite 数据操作。

## 本次验证了什么

| 项目 | 实测 | 范围 |
| --- | --- | --- |
| 6.4 新增用例 | 17 项 | 文件 API 12 项、文件组件 4 项、布局迁移 1 项，已计入下方回归结果 |
| Web 全量 | 66 个测试文件，479 项通过，23.98 秒 | Vitest，4 个 worker |
| API 专项 | 50 项通过，67.32 秒 | 会话文件 12、用户编辑 26、源码归档 4、会话 Git 8，按 JUnit 统计 |
| 文件操作 | 5 类逐一通过 | 新建、编辑、复制、移动或重命名、删除。逐项核对准备前后和确认应用后的文件内容 |
| 历史记录再次应用 | 4 类冲突均阻止写入 | 忽略规则变化、复制源变化、归档、目标被占用 |
| 浏览器闭环 | 1 条文件复制路径 | Edge 通过 Playwright 把请求交给 FastAPI TestClient，访问临时 SQLite 和真实 Git 工作树 |
| 响应式显示 | 1520 × 800 双栏，390 × 780 单栏 | 窄屏文件区域可视宽度和滚动宽度均为 390 像素，本轮页面异常为 0 |

浏览器首次打开对话时文件请求为 0。拖入文件窗格后共 6 次请求，依次为目录、源文件、准备差异、确认应用、刷新目录和重新读取副本。脚本在准备后检查目标不存在，应用后逐字节核对副本，每次请求后都核对原文件未变。只统计文件工作流请求。

## 可用于介绍项目的表述

> 为 AgentHub 实现会话级文件管理，基于 Git 工作树隔离项目文件，将新建、编辑、复制、移动、删除统一接入差异预览和用户确认流程。应用前复核版本、归属与写入条件，新增 17 项自动化用例，并通过 Edge 联动 FastAPI 在隔离工作树验证文件复制。

面试时可用复制举例。复制只新增目标文件，普通写入检查只覆盖目标。若用户确认前原文件已变化，直接应用会复制旧内容。因此在准备时记录源文件哈希，并在从历史记录应用时再次核对。回归用例验证源文件变更后目标不会被创建。

## 复现

在已按项目要求准备依赖、Python 虚拟环境和 Edge 的 Windows 开发机上，从仓库根目录运行以下命令。

~~~powershell
pnpm check
pnpm --filter @agenthub/web test --maxWorkers=4
pnpm test:api tests/test_session_files.py tests/test_user_code_edits.py tests/test_source_archive.py tests/test_session_git.py -q --tb=short
node docs/evidence/session-files/smoke.mjs
~~~

## 数据边界

本次覆盖本机单用户 Demo。浏览器加载实际组件和样式，使用测试客户端转交请求，未启动正式 HTTP 服务，未实测 Monaco 编辑器交互或真实模型。全量 Web 结果和 API 专项均包含既有用例。耗时为单次测试运行数据，不代表产品响应时间。没有测量线上可靠性、用户效率提升或多用户并发性能。

前序分屏和 Bot 观察分别见 [6.2 验收](../../../openspec/changes/agenthub-workspace-tabs/verification.md) 和 [6.3 验收](../../../openspec/changes/agenthub-bot-monitor/verification.md)。不同阶段的全量测试有重叠，不累加。
