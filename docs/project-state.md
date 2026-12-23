# AgentHub 项目状态

当前交付以“当前快照”为准。下方阶段记录的版本、测试数字和当时提交状态保留原始口径，
不能作为后续源码的验证结论；更早资料见[历史文档索引](history/README.md)。

## 当前快照

2026-12-23 · [剩余真实模型入口与 Windows 探针](change-log.md#真实协作场景与验收依据)完成本机验证。12 个入口展开为 15 个场景，首轮 14 个通过，修正临时目录权限后单独补测通过。两个 CLI 均验证了原生续接，独立分支合并通过联合检查。原 93 个跳过项中累计 92 个有通过记录，剩余的 Windows 瞬时属性在 360 次观察中未出现。9 项回放单独计数。

2026-12-23 · [连续编程与群聊实测](change-log.md#连续编程与群聊的补验结果)在 Windows 隔离项目中通过。Codex 在同一会话连续修改两轮，Claude Code 接手修改另一个文件。两份文件一起通过了 8 个目标样例和 6 个回归样例。另一场群聊完成委派、答复和总结，逐轮核对了包含多行发言的完整历史。两条流程各实测一次，日常 CI 仍默认跳过真实模型调用。

2026-12-23 · [AI 指令审计](../openspec/changes/agenthub-executable-ai-rules/acceptance.md)将可验证的约束放进仓库检查、请求类型和任务启动校验。在同一组 262 条离线用例上，基线通过 120 条，本轮通过 262 条。实际授权、任务是否切题和文字结论是否符合证据仍须人工核对。本轮没有调用外部模型。

2026-12-22 · [CI 与主页发布](local-usage.md#ci-与主页发布)按提交分流。完整检查保留 Ubuntu、Windows、Agent Eval 和双浏览器协作验收，Ubuntu 的 API 用例分三组并行。主页由同一工作流在核对 V1 提交后发布。具体运行结果以对应 SHA 的 Actions 记录为准。

2026-12-22 · [受管项目增量验收](../openspec/changes/agenthub-incremental-project-validation/acceptance.md)支持最多 2,048 个候选文件、16 MiB。两次满容量演练都完成了分工、验收和人工采纳。测试使用模拟写入者，真实 Git 和编译器。带基线 Node 测试的一组在本机 Docker 中通过 3/3，缺失的类型声明仍单独标注。可[配置声明式用例](local-usage.md#为项目添加声明式用例)或启用默认关闭的[隔离项目测试](local-usage.md#隔离项目测试)。

2026-12-21 · [首次脚本任务提速](../openspec/changes/agenthub-first-script-performance/acceptance.md)在 Windows 上保留写入前后的完整工作树核验。6 组首任务对照中，自动发送或手动启动到完成并生成 Diff 的中位耗时从 78.58 秒降至 26.18 秒。测试使用内置脚本和固定的按钮修改指令，不含模型推理时间。

2026-12-21 · [全新安装与真实仓库交付](../openspec/changes/agenthub-local-readiness/clean-install.md)在 Windows 上验证无模型的首次修改、项目导入、跨 CLI 交接、导出补丁和重启后复查。以 d3-format 一次历史修复为例，Codex 和 Claude Code 各调用一次，合并结果通过上游 168 项测试。另做的 348 次边界对照中有 28 次差异，使用工作台的人工编辑入口修正后全部一致。两版补丁独立核验。

2026-12-20 · [第七阶段 7.1–7.4](../openspec/changes/agenthub-in-session-collaboration/acceptance.md)为单 Bot 增加可选的 Claude Code 运行中补充、历史对话分叉与文本快照恢复。受管项目可带入原有未暂存修改，邀请团队复核、分工或择优。群内新增[点名接力和话题分支](local-usage.md#点名接力与话题分支)，普通发言只保存到本地。复用现有数据库结构。四条隔离场景的真实 CLI 验收首轮通过三条，修复分叉结束状态并单独复测后全部通过。详见[验收记录](../openspec/changes/agenthub-in-session-collaboration/acceptance.md#真实-cli-验收)。

2026-12-20 · [本地启动与 Windows 验收](../openspec/changes/agenthub-local-readiness/acceptance.md)覆盖第六阶段的交付检查。`pnpm doctor:local` 和开发启动器会在启动服务前只读核验数据库，旧库需按[迁移指南](database-migrations.md)离线升级。Windows 下缩短 Git 范围检查使用的路径，无法安全分配工作树时提示缩短目录。

2026-12-19 · [连续编程 6.1–6.6](../openspec/changes/agenthub-continuous-coding/acceptance.md)支持单 Bot 排队追问与跨 CLI 交接、群聊按行引用代码、并行开发时求助和局部返工。用户可对候选或合并结果运行本地固定检查，核对差异后手动采纳。临时项目实测了引用讨论、分工求助、同题择优，连续写入与接手分段验证。已有数据库需停服并[备份、演练后升级到 `0005_bot_turns`](database-migrations.md)。操作入口见[连续追问](local-usage.md#连续追问)与[候选验收](local-usage.md#验收受管项目的候选)。

2026-12-18 · [多 Bot 协作 5.5–5.9](../openspec/changes/agenthub-room-teams/acceptance.md)支持独立助手讨论、委派分析、人工介入和会话预算。受管项目可并行分工，或让多位助手独立完成同一道题。用户核对后可将兼容补丁或一个选中方案应用到会话。临时 TypeScript 项目已做 Codex 与 Claude Code 实测。用法见[本地使用指南](local-usage.md#多-bot-自主讨论)，已有数据库需[离线升级到 0004](database-migrations.md)。

2026-12-18 · [单 Bot 与群聊 5.1–5.4](../openspec/changes/agenthub-bot-conversations/specs/bot-conversations/spec.md)增加可选自动执行、原生连续对话、助手主页和会话内独立群聊。群内提及只生成本地讨论记录，模型答复和任务转交分别确认。此阶段引入迁移 `0003_bot_rooms`，验收使用隔离数据库与本地协议模拟。

2026-12-16 · [coding-v5 仓库级复合故障评测](../openspec/changes/agenthub-coding-v5/verification.md)包含 3 个开源项目的 12 道人工注入题。每题在两个实现文件中注入故障，用 64 项检查覆盖目标与相邻行为。24 份局部修复及 12 份带额外回归的对照均被拒绝。随后完成 [12 组真实配对](../openspec/changes/agenthub-coding-v5/paired/results.md)，Codex 12/12，Claude Code 9/12，三次 CLI 异常退出。固定检查未触发修复。[补充检查](../openspec/changes/agenthub-coding-v5/paired/diagnostics.md)发现有效位边界差异和灰阶通道变化。

2026-12-16 · [coding-v4 多语言评测集](../openspec/changes/agenthub-coding-v4/verification.md)覆盖 6 个开源仓库的 30 个历史修复。父版本 89 项失败、91 项通过，上游修复 180/180 通过。另经授权完成 [30 组真实配对](../openspec/changes/agenthub-coding-v4/paired/results.md)。Codex 首轮 30/30，Claude Code 29/30，合计 59/60。唯一未通过的交付为 CLI 异常退出，未触发追加修复。该批仅覆盖源码切片，未测得真实多轮修复率。

2026-12-16 · [coding-v3 历史缺陷评测](../openspec/changes/agenthub-coding-v3/verification.md)重放 3 个公开仓库的 4 个历史缺陷，设 48 项独立检查。Codex 与 Claude Code 同题配对，首轮通过 7/8，1 份交付经类别反馈修复后最终通过 8/8。仅限该组源码切片，不外推模型排名或生产修复率。

2026-12-16 · [coding-v2 仓库级评测](../openspec/changes/agenthub-coding-v2/verification.md)完成 4 道跨模块题的双 CLI 配对和 2 道前后端联合任务，首轮分别通过 8/8 与 2/2。真实批次未触发修复，故障注入的修复结果单列。

2026-12-16 · [coding-v1 真实编程评测](../openspec/changes/agenthub-coding-eval/verification.md)已完成。12 道单文件 TypeScript 修复题在 Codex 与 Claude Code 上各运行一次，24/24 次首次交付通过。独立记录用量及派发耗时，不与 310 条工程回归或历史调度对照合并。

2026-12-16 · V1 新增[Agent Eval 评测与回归](agent-eval.md)，将 310 条离线回归、30 条路由保留题和两轮历史 CLI 交付证据分开管理。CI 配置沿用 API 测试，验证范围见[本机验收记录](../openspec/changes/agenthub-agent-eval/verification.md)。

2026-12-15 · V1 第 10 至 18 阶段已实现单用户本地流程。新建独立项目会话时，仅导入范围内的已提交文本，通过补丁交付。动态并行写入和联合验证仍限内置 Demo。GitHub 草稿 PR、扩展编码、远程、手机及桌面辅助工具需要对应配置或用户确认。见[分阶段验收与限制](../openspec/changes/agenthub-project-delivery/verification.md)及[配置说明](operator-guide.md)。

2026-12-15 · [V1 本机 Docker 资格复测](../openspec/changes/agenthub-session-read-path/verification.md#docker-补测)完整通过 18 项，覆盖原生回归中 17 项 Docker 跳过项。仅固定检查使用容器，默认后端未切换。

2026-12-15 · V1 已优化会话事件、消息及成果读取，未改变执行权限或数据库结构。[本地基准和回归记录](../openspec/changes/agenthub-session-read-path/verification.md)按具体操作给出测量结果。[整体架构设计](../openspec/changes/agenthub-session-read-path/design.md)中的调度、执行和扩展重构仍为提案。

2026-12-14 · V1 手机提交的安全单 Bot Demo 修改可直接入队。[实测记录](../openspec/changes/agenthub-mobile-direct-dispatch/verification.md)保留了自动启动与按钮文案偏差的原始结果。详见[移动端操作说明](operator-guide.md#手机扫码)。

2026-12-14 · V1 本地开发进度见[变更日志](change-log.md)和[扩展指南](operator-guide.md)。
阶段 6.5 至 9 已完成本轮限定范围的离线验收。[测试数据](evidence/remote-mobile/verification.json)仅反映本地测试。
自动化、扩展分析、远程主机与手机控制默认关闭。实际平台、主机和手机互通仍需独立验证。

2026-10-26 CI 专项：`ffd4ca4` 的 main CI 已完整通过，dev 在项目检查之前的 Chrome
启动探针超时。针对该运行差异增加 CI 专用的有限启动重试和总体超时，保留沙箱及
严格失败语义；产品运行时和数据不变。当前修复的远程结果以新提交 CI 为准，原 dev
失败仍保留。[验证记录](../openspec/changes/agenthub-requirement-validation/ci-startup-verification.md)。

2026-10-26 本轮源码交付：用户已授权将前端与预览安全维护的 17 个源码、锁文件、
测试和文档文件提交/推送到 `dev`，并将同一提交快进同步到 `main`。排除构建产物、
本地数据/配置和 E 盘验收记录；下方“尚未提交/推送”为实现验证时的历史状态，实际
交付以 Git 引用为准，本次远程 CI 状态另行核验。

2026-10-26 前端与预览安全维护：`agenthub-frontend-security-refresh` 本地完成。
Next/config 16.4.3、DOMPurify 3.4.17、Demo Vite 7.3.7、Vitest/mocker 4.1.12、测试
Vite 8.1.6 及 ESLint 消费链 Zod 4.6.6 已按实际 importer 验证，Monaco/braces 补丁保留。
预览宿主编辑器路由及解析别名已拒绝，正常 Diff/Worker/失败重试、预览和 HMR 实测通过。
当前全量/生产审计 0 条；本地 53、Web 386、浏览器 31 项及默认构建通过。API 初轮
2948 通过、19 跳过，一项维护期策略变更失效；冻结后所属文件 10 项通过，无未解决
失败，不合并重复测试分母。产品数据库、配置及旧结果保留，尚未提交/推送，Python
依赖维护仍是后续独立任务。[验证与边界](../openspec/changes/agenthub-frontend-security-refresh/verification.md)。

2026-10-26 源码交付：用户授权将下列当前版本准备及联系人回归专项提交、推送到
`dev`；仅包含源码、测试、脚本和文档，排除构建产物、本地配置/数据与独立导学/面经。
此前各阶段的未提交状态是当时记录，实际远程交付以 Git 引用为准，CI 另行核验。

2026-10-26 联系人案例纠正：在独立副本中修复三条原始 QA 建议，并处理后续发现的
初次 GET 覆盖保存状态的竞态。第二次真实原生修复/审查通过，当前 QA 为 passed、
0 条问题；新 `contacts-review-v4` 38/38、原 v3 28/28，源码、Diff 和审查绑定独立复核
通过，冻结版本相关回归 102 项全部通过。旧十项仍为 8/10，第一次纠正的 warning 及
原失败记录不变。产品数据库、配置
和主演示登录基线保留；这是生成案例的纠正与开发验收增强，不是新增联系人产品模块。
[专项验证](../openspec/changes/agenthub-contacts-review-regressions/verification.md)。

2026-10-25 当前版本准备本地完成：修复 Windows 保留端口诊断，提取执行流水线与
Provider 选择边界，提供中文隔离验收入口。修复前完整 API 分组回归 2927 通过、19
跳过；实测异常修复后相关回归 722 通过、2 跳过，审查专项 92 通过。Web 386 与本地
工具 33 的记录保留，前端源码未变。所有验证均有对应版本和原始日志，不合并用例数。

五类中文真实任务各两次，冻结批次严格通过 8/10，两个联系人前端超时。后续副本编码
重试与业务 28/28 通过，原生 QA 可正常完成，但前端有 3 条低风险建议，未计严格恢复
通过。另以当前版本新会话完成真实 HTTP、原生 Planner/编码/QA、独立业务与 Diff 验收，
实际工作台和 Vite iframe/桌面/390px 模拟视口通过，SSE 回放及两种游标续传核对通过。
旧过期回看和选错内置 QA 的 HTTP 失败保留，不覆盖为通过。README/展示页仅改内容，
布局不变；新证据位于 `E:\Docker\rd25`。产品数据库、配置和历史记录保留，临时服务已
停止，尚未提交或推送。[口径与复现说明](workflow-evaluation.md)。

2026-10-24 自适应输入交付：用户已授权将该专项的 17 个源码、测试、脚本及文档文件
提交到 dev，不含构建产物和本地数据。下方未提交状态保留实现时口径，远程交付以
Git 引用及专项 verification 的交付记录为准，未声称新提交 CI 已通过。

2026-10-24 自适应输入：`agenthub-adaptive-composer` 1.1 本地完成。输入框随内容和宽度
调整，短视口引用可展开、操作区保持可达，切换会话重新绑定可见视口；保留原有主题和
输入法/发送约束。README 与根展示页各一处最小文案修正，原有布局、图片和指标不变。
Web 386 项、Web 检查、生产构建、严格 OpenSpec、Edge 离线组件 16 项及展示页六组检查
通过。视口与触控为模拟，未做真机键盘、联网完整工作台或新模型验收；尚未提交/推送。
[实现与验证边界](../openspec/changes/agenthub-adaptive-composer/verification.md)。

2026-10-24 源码交付：按用户授权将聊天交互专项的源码、测试和文档整理为 `dev` 交付，
提交前 Web 377 项、根检查、严格 OpenSpec 及 whitespace 核验通过；不含构建输出、
截图、缓存、数据库或本地配置。下方“未提交/推送”记录各专项当时状态，当前远程
交付和 CI 以对应 Git 引用和工作流为准，不将上一提交通过作为本次 CI 结论。

2026-10-24 聊天交互：`agenthub-chat-interaction-refinement` 1.1 已在本地完成，新增输入法
500ms 防误发送、40px 跟随与 120px 跳转阈值、单层 inset 描边和圆角几何、全局 Esc
取消/双击等分/82% 松手收起、保留完整后缀的文件名省略。Web 377 项、Web 检查、生产
构建及严格 OpenSpec 通过；实际 Edge 离线组件夹具 11 项通过。前端服务启动被自动审批
拒绝，未重试，浏览器结果不等同完整联网工作台或操作系统输入法验收。未变更生产数据、
Adapter 或真实任务指标，尚未提交/推送。
[实现与验收边界](../openspec/changes/agenthub-chat-interaction-refinement/verification.md)。

2026-10-23 交付：阅读体验、用户品牌图标与公开项目介绍已纳入本次用户授权的 `dev`
源码交付。范围包括必要的文档展示图片及来源说明；不含构建输出、数据库、测试日志
或本地 API 配置。下方“未提交/推送”为各专项验收时的历史状态，当前交付以远程 Git
引用为准；本次未改变数据库、Adapter 或真实任务指标。

2026-10-23 品牌：`agenthub-brand-icon` 已将用户设计的图标接入侧栏、浏览器标签页
和 Apple 收藏图标，原始 PNG 保持附件字节不变，沿用亮暗主题。相关 24 项测试、Web
检查及生产构建通过；独立 UI 夹具实际浏览器 6 项通过，未变更产品数据，未提交或推送。
[品牌验收](../openspec/changes/agenthub-brand-icon/verification.md)。

2026-10-23 阅读体验：`agenthub-workbench-reading-experience` 六项优化已落地，保留
此前十条视觉规则。统一对比度和中文排版、压低常规信息层级、按会话管理成果面板意图、
完善消息跟随与新增提示，并按任务/运行/文档版本组织成果。当前失败、历史成功和预览
健康状态仍独立呈现，未修改验收语义或持久化数据。357 项 Web、工具 24 项、新增
浏览器 17 项及视觉不变量 14 项通过；验证使用 E 盘独立 UI 夹具与只读响应，不属于
真实模型指标。本次未提交或推送。
[验收与边界](../openspec/changes/agenthub-workbench-reading-experience/verification.md)。

2026-10-23 UI 优化：`agenthub-workbench-visual-polish` 1.1 已完成，纳入本轮用户授权的
`dev` 源码交付。十条视觉规则已接入现有三栏工作台、亮暗主题、Markdown 与折叠证据区，保留
过程、成果、Diff/预览工作流及键盘分栏操作；未新增运行能力或修改数据库。
Web 345 项、工具 24 项、根检查、生产构建和严格 OpenSpec 均通过；独立 Edge
浏览器 14 项通过。截图、失败复现和最终结果保存在 E 盘独立目录，UI 夹具与模拟剪贴板
不属于真实模型测试或简历指标。[验收与边界](../openspec/changes/agenthub-workbench-visual-polish/verification.md)。
交付仅包含源码、测试与文档，排除构建产物、缓存和本地数据；远程引用与本次 CI
作为发布状态依据，不将历史 CI 成功当作当前提交的结论。

2026-10-23交付：按用户授权将工作流1.4–1.6的相互依赖修复整理为`dev`源码提交，
范围为源码、测试、OpenSpec和说明文档。提交前新增复核326项相关测试及根检查通过；
构建产物、依赖、缓存、数据库、API配置和E盘实测原始数据均不纳入提交。
下方“未提交/未推送”保留各轮验收当时状态；远程交付以Git引用为准，
GitHub CI结论以该提交对应的工作流为准，不将历史CI通过套用到新提交。

2026-10-23：`agenthub-workflow-evaluation` 1.6原生QA协议修复已落地并本地复验，未提交/推送。
只读Claude使用固定JSON Schema与结构化回执，保留真实全文Read、绑定、版本和严格门禁；
漏必填字段仍拒绝，不补造severity。仅新联系人v3夹具提供9个固定后端边界用例。
新自然联系人业务28/28、两个原生QA回执有效，首次仍因旧CSS冗余warning失败。
真实清理只改styles.css，后续在逐文件相同的新隔离Session副本原生QA passed、业务28项
再次通过；原修复阶段的配置遗漏/失败依赖及用量缺失保留，不能称同Session自动恢复。
非空finding完整Schema协议探针通过，评审本身failed/high正确识别夹具缺陷。
56项专项、根检查、工具24、demo-api5、strict及独立复核通过；全量API2909 passed/
19 skipped/1 failed/2 warnings，唯一失败为误选缺失WSL bash。同源码指定Git Bash后
该项1 passed，原全量退出1与单项退出0分别保留。352项源码/测试冻结，产品库、旧归档
2135项及原运行/评审记录核验一致。12条逻辑尝试包含11次真实CLI与一次启动前失败，
自然结果、清理、独立复审和探针分别记录；历史4/5与旧50次分母均不改写。
证据在 `E:/Docker/AgentHub/qa-reliability-20261023-01`，详见
[原生QA协议修复与复验](real-api-stability-validation-20261022.md#2026-10-23-原生qa协议修复与复验)。

2026-10-22：`agenthub-workflow-evaluation` 1.5 已完成本地真实API稳定性迭代，尚未提交/推送。
修复引号文案加约束被误拒绝、换行/否定后缀误入规则、受限修复拒绝合法只读QA文件上下文，
以及收尾报告仍显示queued/规划来源丢失的缺陷。最终源码五类中文各一次，严格4/5、独立
业务均通过；联系人保留后端QA低风险警告和前端JSON缺少必填字段的失败。该QA在独立库
副本显式重试取得有效评审，未改写原结果。最终版本受控业务修复和单次受控启动重试各通过。
完整API2895 passed/19 skipped/2 warnings、Web333、工具24、demo-api5、根检查及strict通过；
90条人工意图语料匹配，370项冻结输入、用量/Diff/状态及41份旧归档核验一致。
中间版本、自然与注入/追加样本分开，未知用量不填零。新证据位于
`E:/Docker/AgentHub/reliability-20261022-01`，详见[稳定性核验](real-api-stability-validation-20261022.md)。
交付核对发现实际业务库仍停在v1；按此前本地迁移授权，以现有离线工具备份、演练后
升级至 `0002_database_integrity`。26表830条旧记录及BLOB逐值相等，完整性、外键及
事件序号核验通过；该库新副本完成ASGI启动、健康接口与关闭。主文件哈希因schema迁移
变化，备份与新哈希分别保留；没有启动常驻业务服务或把副本测试冒充实际HTTP服务。

2026-10-22：`agenthub-workflow-evaluation` 1.4 已实现于本地，尚未提交/推送。
显式中文联系人场景新增28项固定检查，可选择在完整业务失败后执行一次受限修复；
首次结果保留，修复独立计分且计入用量与耗时。源码/策略/会话/范围绑定与原始运行
来源保存在现有执行链及TaskRun JSON中，没有数据库迁移或UI任意业务自动修复。
根检查、Web333、工具24及demo-api5通过；正式初始化隔离库后完整API回归
2867 passed / 19 skipped / 2 warnings，退出0，跳过不计通过。两条完整队列/Diff/浏览器
修复正反例及取消/超时/越界校验通过；编码和Planner为明确测试替身，未新增真实模型指标。
产品库主文件哈希与此前一致，旧交付清单41份文件哈希一致；新验收资料在E盘。
操作与边界见[工作流验收说明](workflow-evaluation.md#中文联系人固定验收与一次受限修复)。

历史交付说明：2026-10-20的改动按用户授权整理为`dev`分支源码提交，排除构建产物、依赖、缓存、
本地数据库及API配置。下文“未提交/未推送”指各轮验收时的快照，最终Git交付以远程引用为准。

2026-10-20 Token/阶段采集及同版中文实测完成：扩展既有CLI结果、TaskRun JSON与工作流报告，
保留用量未知、失败/重试和CLI费用估算边界；不改schema或权限。独立审查发现的MCP包装冲突、
提前终态丢用量、Codex正文判定和取消阶段计时均已先复现再修复，相关185项通过。
完整pnpm test退出0：API2827通过/19跳过、Web333、工具24、demo-api5；根检查组件通过。
同一222项冻结源码/操作器下，普通50次执行完成，严格40/50，独立业务46通过/3失败/1未完整验证；
198条逻辑调用记录中197条用量完整，已知4,382,605 Token，1条未知、完整总量null。
同版独立受控恢复10/10通过、10次显式重试，60个正式隔离库、用量与统计核验完成。
联系人追加修复严格通过及28/28契约，原超时需求另建Session重发通过但根因未确认；
不把追加样本、探针4/5或旧版本拼入正式分母。剩余QA警告及原始失败保留。
所有新增数据/临时文件在E盘，产品及旧结果保留；没有提交、推送或远程CI验收。
定义见[用量与阶段口径](provider-usage-measurements.md)，结果见[本轮验收](chinese-usage-latency-validation-20261020.md)。

2026-10-20 中文真实评测：原批次7/10，普通5/8、注入恢复2/2；原始失败完整保留。
已修复UTF-8子进程管道与中文追问精确demo标题范围识别，保留原有权限；联系人生成代码的
HTML必填约束另经真实Agent追加修复，24项契约通过。B版双轮追问2/2通过，标点补修C的
11专项、330相邻和根检查通过，最终C另一次真实双轮探针及222项源码/操作器核验通过。
7张实际过程、Diff、评审和预览原图，
独立中文指标与源码快照在E盘；英文30项证据和产品库主文件哈希保持。尚未提交或推送，
也未重跑完整回归、Docker资格或远程CI。详见[中文实测记录](chinese-api-validation-20261020.md)。

2026-10-19 真实 API 反馈：当前 `dev` HEAD 为 `0d5a5a2`，以下归并叙述为历史验收。
本地尚未提交的上下文修复 A 已完成根检查、完整回归和10次真实场景验收，8通过/2原生QA警告失败；
后续邮箱路由 B1 的独立追加修复通过两份原生QA及24项业务检查，不能回写原批次。
Unicode组合音标补修 B2 已通过338项相关测试、85条语料与独立复审；2026-10-20最终根检查及完整
回归退出0，API2782 passed/19 skipped/2 warnings，Web333、工具24、demo-api5。最终216项源码及
3项补充文件与冻结快照一致。跳过不算通过，本批未重跑真实Docker资格；两个缓存按用户确认保留。
9张原始截图、冻结源码和分母说明保存在 E 盘；未修改产品 schema、未提交或推送，
也未重新声明远程CI通过。详情见[本轮实测记录](real-api-validation-20261019.md)。

2026-10-19 分支归并：用户要求只保留 `dev`，并授权验证后纳入本地沙箱实现。
已提交内容已快进至 `c13ebb9`，GitHub 默认及唯一远程分支为 `dev`；
该提交的数据库修复 [CI 已通过](https://github.com/YoungBossX/AgentHub/actions/runs/39258085751)。
以下数据库与容器测试数量分别属于各自原始版本，不能相加或视为合并版本通过。
合并版本本地根检查、工具24、Web333、demo-api5、控制器3通过；
后端定向721 passed/17 skipped，真实 Docker 强制资格18 passed/0 skipped，独立审阅无阻断问题。
产品库未升级，默认仍为 native。后续“未提交”等描述属于原始验收快照；
当前交付状态以本节及[归并验收](../openspec/changes/agenthub-container-validation/integration-verification.md)为准。

2026-10-19 数据库专项：用户批准 Native 计划，在 E 盘独立 `codex/database-integrity`
工作树实施外键与事件并发修复，未提交或集成 main。固定 v2、离线升级保留数据、
跨连接/进程编号和请求锁冲突处理已实现；CLI 和最小 Vite HTTP 闭环通过。
最终全量验收尚未通过：API 三次均 2595 passed / 2 skipped / 1 个临时 Git 对象损坏失败，
现有两个 Git 版本均出现该问题，根因未确认。源码、冻结 v1 和备份哈希正常，需独立环境对照。
产品库仍保留原位且本次未升级，PostgreSQL 尚未实施。详见[本地验收记录](database-integrity-verification.md)。

2026-10-19 沙箱第一阶段：两个可信镜像已正式构建并 inspect，本机真实资格
**18 passed / 0 skipped / 0 failed**，包括前后端正反例、资源/网络/只读边界、
跨进程容量、超限导出、运行中取消和 create/check/export 崩溃恢复。
ScriptedMock 真实修改→Diff→Docker固定验证→原生浏览器需求检查及 Vite 预览通过；
独立 current 测试库原有行/BLOB、schema 和旧回执保持不变。根检查、完整 Web333、
本地工具24、demo-api5、Node控制3及strict通过；最后完整原生API **2714 passed /
19 skipped / 0 failed / 0 errors**，1261.91秒。19项为17项由独立强制入口执行的真实Docker资格、
1项POSIX大小写语义、1项本轮未暴露瞬态目录属性的Windows探针。首次临时环境异常记录保留。

pnpm 构建已修复有界下载/安装重试及 legacy deploy 的未使用补丁错误；
固定锁与全局补丁保留，离线生成 demo 依赖子集。局部独立审查无 Critical/Important，
一项长日志末尾诊断丢失的 Minor 保留。此前失败和回归记录见
[验收证据](../openspec/changes/agenthub-container-validation/verification.md)。

实际验收环境为 Desktop4.95.0/Engine29.8.2 的 Linux/amd64/cgroup v2，
不等同独立 Linux/macOS 或真实 Provider 验收。Docker 数据/系统/交换盘、新临时文件和回执
继续位于 `E:/Docker`；系统少量配置/日志仍可能在 C 盘。1.3/1.6本机验收已完成。
原沙箱实现位于 `codex/container-validation` 隔离工作区，现已纳入 `dev` 归并版本。
产品库、三个 Adapter 和默认 native 配置未切换，冻结 v1/v2 迁移未被沙箱改写。
远程手动容器 CI 尚未触发；合并提交另检查常规完整 CI。见 [操作说明](container-validation.md) /
[计划](superpowers/plans/2026-10-18-container-validation.md)。上一轮 `8392b7f` 已推送 main，
[对应 CI](https://github.com/YoungBossX/AgentHub/actions/runs/39125250742) 是旧提交的通过记录。

2026-10-18 交付：用户授权将工作台与意图边界修复提交并推送当前 `main`，随后核验对应
提交的 Actions。提交前根检查通过，完整测试组成分别为 API 2551 passed / 1 skipped、
Web 329（串行）、本地工具 24、demo-api 5；两份专项 strict 验证通过。测试使用外部临时库，
没有操作产品数据、安装依赖或重启服务。远程结论以本次提交的 CI 为准；以下“未提交”
及局部测试数量保留为交付前的历史验收快照。

2026-10-18 后续：`agenthub-intent-boundaries` 1.3 修复中性逗号引导语，保留原有否定/
解释/多动作边界。227 项识别/规划回归、85/85 语料通过；相邻回归 123/124 首轮通过，
1 条临时环境失败隔离复跑通过。原失败措辞的真实 Codex 新运行、Diff、绑定版本的
检查/构建/测试、桌面窄屏标题契约和实际浏览器预览通过。界面默认品牌已显示 AgentHub，
自定义名称和数据保留；29 项 Web 组件串行通过，根检查通过。模型评审未运行，QA
仍为 incomplete，尚未提交或推送。详见 [修复记录](../openspec/changes/agenthub-intent-boundaries/comma-verification.md)。
当时沙箱只完成[候选设计](sandbox-options.md)，未安装 Docker/WSL；
后续本机容器准备及真实资格以本文最新快照为准，原生 CLI 限制和工作树隔离本身仍不是 Docker 沙箱。

2026-10-18：Alembic 提交 `2072231` 已同步并推送 main，对应 [main CI](https://github.com/YoungBossX/AgentHub/actions/runs/39101829077) 通过。用户随后授权迁移本地现有库，停机前原始备份和迁移前一致备份均保存于仓库外；26 表数据保留、完整性/外键和启动检查通过，实际库现为 `0001_local_baseline`。停机收尾通过现有流程中断 81 个未执行历史任务并核验两条失效预览，记录均保留。

上一轮 `agenthub-post-migration-workbench` 1.1 完成本地验收（尚未提交）：两个历史预览输出重新启动，真实 Codex 新运行完成单文件 Diff 和健康预览；版本绑定 check/build/3 项产物测试及四项标题交互检查通过。发送框改为上下分区与对齐工具栏，26 项组件回归、Web 检查和桌面/390px 亮暗视觉通过。模型评审未运行、QA incomplete；首轮指令误判现由 1.3 修复，失败历史保留，详见 [记录](../openspec/changes/agenthub-post-migration-workbench/verification.md)。

以下保留 Alembic 首次实现验收快照：`agenthub-alembic-migrations` 1.1 在独立分支完成本地实现和验收。
固定 SQLite 迁移、离线备份/演练、启动版本检查、seed 原值保留和旧代码替换已验证；
根检查和完整回归通过：API 2515 passed / 1 skipped；Web 326；本地工具 24；demo-api 5。实际产品库没有迁移。用户随后授权提交并推送 `codex/alembic-migrations`；Ubuntu/Python 3.11 与远程 CI 结果以该分支具体提交的 Actions 为准，以上数字仍是 Windows 本地验收快照。
操作方式见[迁移说明](database-migrations.md)，证据边界见[验收记录](alembic-migrations-review.md)。

截至 2026-10-17，AgentHub 仍是本地单用户 Agent Coding Workspace / 强演示 MVP。
核心闭环为：

```text
requirement -> orchestrator plan -> agent execution -> real git diff -> real preview -> deploy card
```

当前基线使用 FastAPI、SQLModel、SQLite、Next.js、Vite React、SSE 和每个 Session
一个持久 canonical 工作树。并行 DAG 第 3 阶段增加显式开启的内置 demo 写 TaskRun
独立执行分支，默认仍保留共享工作树串行路径；未合并分支不会解锁 join、preview/deploy。
第 4 阶段提供服务端 join coordinator：在独立候选工作树合并已验证 patch，记录 prepared
journal 后快进 canonical；冲突保留制品，失败分支可单独重试。集成交付只使用验证过的
canonical 结果。第 5 阶段已增加 DAG/门禁/集成历史 UI，并完成测试适配器真实写文件的
有界并行与串行对照预演、完整回归和冻结。该阶段冻结时 API 1,242 passed / 1 POSIX-only skipped，
Web 109 passed，demo-api 5 passed。详见
[并行 DAG 冻结审查](parallel-dag-freeze-review.md)，不将测试替身声明为真实 provider 演练。
运行时保留 `CodexAdapter`、`ClaudeCodeAdapter` 与
`ScriptedMockAdapter`，真实 provider 不可用时必须诚实失败或显式降级，不能伪造成功。

### OpenSpec 阶段验收记录

表中“本地未提交”等字样属于各阶段冻结时的状态；当前分支、后续归并和未提交修复以顶部快照为准。

| Change | 阶段状态 | 关键证据 |
|---|---:|---|
| `agenthub-container-validation` | 1.1–1.6及F1/F2本机完成，0d5a5a2 已纳入dev | 正式双镜像、真实Docker18项/零跳过，资源/中断/数据/写Diff预览通过；原阶段API2714/19环境跳过、Web333、本地工具24、demo-api5、Node控制3、根/strict通过。首轮临时环境异常和成功复验分别保留；数据/临时文件在E盘，未启用产品Docker后端，未重新运行远程容器资格。见 [说明](container-validation.md) / [证据](../openspec/changes/agenthub-container-validation/verification.md) |
| `agenthub-post-migration-workbench` | 1.1–1.2 Complete（本轮 main 交付） | 历史预览恢复；真实 Codex/Diff/预览与版本验收；发送框对齐和默认品牌显示 AgentHub。本轮完整 Web 329、API 2551/1 skip、根检查通过，自定义名和数据保留，模型 QA 未运行，见 [记录](../openspec/changes/agenthub-post-migration-workbench/verification.md) |
| `agenthub-alembic-migrations` | 1.1 Complete（2072231 已同步 main） | 固定 26 表/23 列兼容、独占备份与副本演练、原值/BLOB 和 seed 配置保留、版本启动检查及旧实现替换；完整实现回归和 main CI 通过。本地真实库随后经用户授权备份、迁移至 current 并启动验证通过，见 [迁移说明](database-migrations.md) / [原实现验收](alembic-migrations-review.md) |
| `agenthub-intent-boundaries` | 1.1–1.2 已交付；1.3 Complete（本轮 main 交付） | 统一结果/保守边界；1.3 修复逗号引导语，85/85 人工语料与真实 Codex 原措辞闭环通过，本轮完整 API 2551/1 skip。首轮环境失败与隔离重跑、模型 QA 未运行等边界见 [1.3 记录](../openspec/changes/agenthub-intent-boundaries/comma-verification.md)；历史指标仍见 [原记录](intent-boundaries-review.md) |
| `agenthub-execution-card-modularity` | 1.1 Complete（本地未提交） | 引擎 4103→3743、卡片 1532→767；所有权与计划/制品职责独立。源码一致性、548/1 skip 生命周期安全、139 相邻、Web 326、根/strict 验证，见 [记录](execution-card-modularity-review.md)。三项总目标完成本地交付，非全部技术债清零 |
| `agenthub-business-contract-coverage` | 1.1 Complete（本地未提交） | 13 组语法/API、旧 10/新 18 浏览器检查与双源码/策略绑定；70 最终专项、53 工作流/55 QA 回归（重叠），先复现再修复两类验收缺口。见 [记录](business-contract-coverage-review.md)；本轮有界大文件拆分另见对应记录 |
| `agenthub-native-qa-evaluation` | 1.1–1.2 Complete（本地未提交） | 十个冻结样本，首次 4/10、最终 6/10，10 次原生 QA 证据已复核；自然/注入与重试/分角色耗时分开，四次失败保留。最后计数修正 37 专项通过，见 [记录](native-qa-evaluation-review.md)。本轮三项有序目标已完成，历史版本与测试范围分别保留 |
| `agenthub-current-local-documentation` | 1.1 Complete（本地未提交） | 当前指南/模型/六接口/交付状态协调，94 章节历史归档逐字保留，69 文档/344 链接检查无缺失。本轮 API 批次 2,293/1 skip，最后维护另复跑 33；Web 326、本地工具 19、demo-api 5、根/strict 通过。来源/载入时序及尚未推送边界见 [核对记录](current-doc-reconciliation-review.md)，现行旧 API 尚待安全重启 |
| `agenthub-local-data-maintenance` | 1.1–1.2 Complete（本地未提交） | 离线 API/维护互斥、WAL/Git/工作树快照、哈希及恢复演练/精确缺失原路径恢复；恢复期目标 DB 独占/文件只新建，容量分类、引用绑定缓存预览与显式隔离/部分回执。最终 33（含清理 12），根检查与 strict 通过。未操作实际产品数据，隔离保留字节而非永久删除；[说明](local-usage.md#一致备份恢复与缓存隔离) / [记录](local-data-maintenance-review.md) |
| `agenthub-workbench-usability` | 1.1–1.2 Complete（本地未提交） | 当前阶段/阻塞/下一步、结构化 Skill 参考文件、稳定消息分页与分段全文。5,000 条夹具初始 80、DOM 最多 200、置顶 16；最终 API 78、Web 326/43 文件、根检查及四组长会话/四组修复兼容浏览器检查通过。完整原文与 Agent 上下文保留；夹具和测量边界见 [记录](workbench-usability-review.md) |
| `agenthub-final-context-budget` | 1.1 Complete（本地未提交） | 应用最终输入字符/字节/图片门禁、四类真实 Planner 格式、原生契约/MCP 提示、冻结来源选择/省略与可折叠历史回执。最终专项 19、执行代次/原生/MCP 等 446、Web 303，亮暗/390px 四组浏览器检查通过；不等于模型 Token 或 CLI 隐式/后续工具上下文统计。[记录](final-context-budget-review.md) |
| `agenthub-review-repair-loop` | 1.1 Complete（本地未提交） | 选择问题、无执行草稿、显式发送/重新生成、源码及目录绑定、启动/输出围栏、重试与当前检查/用户确认历史；最终专项 27、Web 301，沙箱 Edge 1440/390px 亮暗四组交互通过。相邻回归及测试替身/浏览器 API 夹具边界见 [验收记录](review-repair-loop-review.md)，没有真实模型修复或新远程 CI |
| `agenthub-workflow-evaluation` | 1.1–1.5本地完成；1.4/1.5尚未提交 | 中文同版50次历史结果与本轮五类各一次分别保留；原生Planner/编码/QA、固定业务验收、受限修复和显式恢复均有独立证据。完整API2895/19 skip，未把QA警告或追加恢复改成首次通过。见[说明](workflow-evaluation.md)及[本轮核验](real-api-stability-validation-20261022.md)；非通用成功率或新远程CI |
| `agenthub-backend-versioned-validation` | 1.1 Complete（本地未提交） | 内置 FastAPI 临时副本语法/七组 ASGI 契约，源码及执行代次/策略绑定，过期及取消/归属围栏；QA 按 check/test 判定并显示 build 不适用。后端相关 240、Web 298、启动器 19、根检查及 strict OpenSpec 通过。仅固定接口契约，非真实 Provider/完整业务验收；[记录](backend-versioned-validation-review.md) |
| `agenthub-review-defect-hardening` | 1.1–1.2 Complete（已推送 dev） | API Host/Origin/控制头、预览文件及 JS/CSS 边界、默认 Skill 并发预算、结构化诊断和 POSIX Vite URL 兼容。`a831265` 的 [Ubuntu CI](https://github.com/YoungBossX/AgentHub/actions/runs/38675914342) 全部通过：沙箱 Chrome 155.0.8059.39、启动器/路径 19、Web 296/38 文件、API 2,081 passed / 48 skipped、demo-api 5、根检查和空白检查。此前本机全量 2,128/1 skip；最后预览相关 25。保留 `b3afe0e` 首轮启动超时和重跑单项失败历史；[证据](evidence/review-hardening/README.md) |
| `agenthub-controlled-mcp` | 1.1 Complete | 工作区只读文档连接、执行绑定回环网关及受控 Codex 参数；真实 Codex 两次工具调用、Skill 载入、Diff、版本绑定 check/build/3 项产物测试及桌面/窄屏标题验收通过，预览健康。API 全量 2,074 passed / 1 skipped；最后文档额外禁止路径修复后 MCP 23 passed；Web 291、启动器 17、demo-api 5，根检查和 strict OpenSpec 通过。模型 QA 未运行，整体 QA 保持 incomplete。见 [证据](evidence/skills-mcp/README.md) 与 [使用说明](local-usage.md#配置与使用项目文档-mcp) |
| `agenthub-skills` | 1.1 Complete | 工作区技能包、Agent 默认与消息显式选择；Planner/TaskRun 指令加载、冻结快照/重试、版本及兼容性展示。后端相关 506、Web 284，根检查及 strict OpenSpec 通过；实际亮暗/390px/保存版本通过。参考 [使用说明](local-usage.md#配置与使用-skills)。不执行技能脚本，不将指令载入宣称为模型遵循或 QA 通过 |
| `agenthub-requirement-validation` | 1.1–1.2 Complete（已推送 dev） | 冻结登录/标题/按钮需求契约；Edge/Chrome 桌面与窄屏交互、版本过期及 QA 分项。1.2 修复 CI 浏览器配置和响应性测试夹具，新增有界诊断。`d00b767` 的 [Ubuntu CI](https://github.com/YoungBossX/AgentHub/actions/runs/38136564036) 全部通过：启动器 17、Web 279、API 1979 passed / 48 skipped、demo-api 5；不含真实认证或通用业务验收。见 [使用说明](local-usage.md#查看需求交互验收) |
| `agenthub-versioned-validation` | 1.1 Complete（本地未提交） | Vite 前端完成前自动类型检查、可信构建与 3 项产物冒烟测试；同运行/执行代次的源码与策略指纹绑定、过期查询、取消和重启保守处理。后端定向 276、Web 全量 274 通过；根检查及 strict OpenSpec 通过。仅已配置验证，不宣称业务验收；见 [使用说明](local-usage.md#查看分项-qa-结果) |
| `agenthub-layered-qa` | 1.1 Complete（本地未提交） | 新报告持久化规则/模型/命令分项证据；失败不能被模型通过覆盖，本地 staging 拒绝 QA 阻塞；旧证据保守显示。后端相关分批 184、Web 全量 272 后相关 34；根检查及 strict OpenSpec 通过。该阶段未含自动测试，后续由 `agenthub-versioned-validation` 补充 Vite 固定验证配置；仍不宣称完整功能验收。见 [使用说明](local-usage.md#查看分项-qa-结果) |
| `agenthub-local-final-workflow-acceptance` | 1.1 Complete（本地未提交） | 修复小屏输入、选中代码引用及 Planner 缺失引用、同会话重复选择、UTC 弃用；最终原生 Codex/Claude 续改、评审/汇总、真实预览、故障/中断/兜底及重启核对通过。最终 API 1949 passed / 1 skipped，Web 267、本地工具 17、demo-api 5；[记录](local-final-workflow-review.md)。仅本地核心范围，PDF P2 尚有明确未实现项 |
| `agenthub-bounded-code-editing` | 1.1 Complete（本地未提交） | 完整源码/精确补丁/明确应用、用户记录、执行互斥与部分失败/重启围栏；实际编辑/Vite/Claude 续接，历史 Diff 与新基线归属、窄屏/CRLF/长 stdin 通过；API 全量阶段 1,942 passed / 1 skipped，后续相关 132+1，最终 Web 263；[记录](bounded-code-editing-review.md) |
| `agenthub-conversational-agent-creation` | 1.1 Complete（本地未提交） | 无工具配置对话、多轮/手工修改/标签页恢复、明确保存/启用与相同权限校验；真实新 Profile 提示词进入 Claude 文件修改，Diff/Vite/亮暗/窄屏/重启通过；API 1,872 passed / 2 skipped、Web 256；[记录](conversational-agent-creation-review.md) |
| `agenthub-message-regeneration` | 1.1 Complete（本地未提交） | 回复/计划来源、原附件与历史保留、重复/并发/响应丢失/单 API 重启边界；真实 Planner/Claude 生成序号 1→2、匹配 Diff/Vite，原生重新汇总不重跑编码；亮暗/窄屏/切换/重启通过；API 1,845 passed / 1 skipped、Web 249；[记录](message-regeneration-review.md) |
| `agenthub-windows-connection-cleanup` | 1.1 Complete（本地未提交） | 精确匹配 Windows 10054 后补全 socket/Server 清理，处理器归属和其他错误可见；正式入口故障注入、正常退出/预览释放、SSE/当前工作台重启及历史一致通过；API 1,827 passed / 1 skipped、本地 17；[记录](windows-connection-cleanup-review.md) |
| `agenthub-message-attachments` | 1.1 Complete（本地未提交） | 不可变会话附件、隔离校验、有界上下文及真实输入；Codex 文件+图片、Claude 规划/编码文本、实际 Diff/Vite/界面通过；API 1,814 passed / 1 skipped、Web 242、本地 17。当前 Claude 模型拒图仍披露；临时 API 退出问题由上方独立任务定位修复；[记录](message-attachments-review.md) |
| `agenthub-local-dependency-security-refresh` | 1.1 Complete（本地未提交） | 生产审计 12→0、全树 19→1 high（braces 本地深度补丁，原始告警保留）；本地 Monaco/worker 与 DOMPurify 实际绑定，加载失败恢复和模型释放兼容；本地工具 17、Web 237 passed、静态/构建/开发模式浏览器通过；[记录](local-dependency-security-review.md) |
| `agenthub-chat-markdown-rendering` | 1.1 Complete（本地未提交） | 普通消息 Markdown/GFM、独立代码复制、安全链接/惰性图片、原文与引用/置顶；Web 233 passed、静态与生产构建、实际亮暗/窄屏/剪贴板/刷新通过；[记录](chat-markdown-rendering-review.md)。该项发现的 12 条生产依赖告警已由上方安全更新处理 |
| `agenthub-pinned-message-context` | 1.1 Complete（本地未提交） | 同 Session 置顶消息接入规划和执行，预算/来源/截断与历史快照边界；实际 UI → 原生 Planner → Claude 编码 → Vite、取消置顶与重启通过；相关 56 passed，全量 API 1,780 passed / 1 POSIX-only skipped；[记录](pinned-message-context-review.md)。后续富消息能力见上方独立任务 |
| `agenthub-scope-finalization-performance` | 1.1 Complete（本地未提交） | 一次新鲜核验后受限持久化、原采集器/外部判定复验不变；同基线两次脚本任务平均 20.53→14.19 秒，核验阶段 13.09→6.71 秒；实际 Vite 续接/重启历史和原生会话一致通过，API 1,770 passed / 1 POSIX-only skipped；[记录](scope-finalization-performance-review.md)。本地核心终验现见表首任务 |
| `agenthub-scripted-copy-literal-rendering` | 1.1 Complete（本地未提交） | 真实花括号报错/标签和实体解码复现后修复纯文本编码与续接锚点；16 份严格编译/实际 React DOM、三路 13 个渲染/续接/重启检查、5 次独立 QA、样式/历史/来源一致通过；API 1,752 passed / 1 skipped；[记录](scripted-copy-literal-rendering-review.md)。当时观察到的核验耗时由上方新项定位优化，本地核心终验现见表首任务 |
| `agenthub-scripted-login-form-styling` | 1.1 Complete（本地未提交） | 固定 CSS 块/输入语义/实际文件事件、危险样式与失败回滚、样式上下文续接；三路实际 Vite、20 份表单测量/1440/390/320px/键盘焦点、App-only 文案、独立 QA/刷新/重启/来源通过；API 1,736 passed / 1 skipped；[记录](scripted-login-form-styling-review.md)。当时的特殊字符文案缺口由上方新项修复，本地核心终验现见表首任务 |
| `agenthub-login-fallback-target-binding` | 1.1 Complete（本地未提交） | 直接/组/Orchestrator 有界登录与后续目标、中文/旧记忆附注兼容；三路真实脚本文件/Diff/健康 iframe、独立 QA、附加认证无写入拒绝、刷新/重启/来源通过；API 1,723 passed / 1 skipped；[记录](login-fallback-target-binding-review.md)。当时的输入框样式缺口由上方新项补齐，本地核心终验现见表首任务 |
| `agenthub-local-startup-entrypoint` | 1.1–1.2 Complete（已推送 dev） | 无 Bash 统一启动/只读诊断、控制输入隔离、端口/CORS/就绪/退出；原 Windows 运行验收见[记录](local-startup-entrypoint-review.md)。1.2 修复 POSIX 空输入继承与 CI 测试的平台/版本假设；`a7abfe0` 的 [Ubuntu CI](https://github.com/YoungBossX/AgentHub/actions/runs/37921201116) 通过：启动器 17、Web 267、API 1902 passed / 48 skipped、demo-api 5；检查通过。原生 Provider 与本地核心终验现见表首任务 |
| `agenthub-theme-transition-consistency` | 1.1 Complete（本地未提交） | 主题颜色同步、两帧暂停/旧回调围栏及恢复悬停；实际 42 帧/252 色对、快速/跨标签/刷新/亮暗窄屏和真实 Preview 通过；Web 215 passed、后端冻结哈希不变；[记录](theme-transition-consistency-review.md)。纠正前项持久白底判断，实际为切换瞬态 |
| `agenthub-preview-restart-recovery` | 1.1 Complete（本地未提交） | 归属/退出诊断、只清理当前进程、一次显式恢复、高端口与异步选择保持；实际 Vite/异常及正常 API 重启、冷启动门禁、来源/历史通过；API 1,676 passed / 1 skipped、Web 212 passed；[记录](preview-restart-recovery-review.md)。当时暗色截图问题由上方新项进一步诊断及修复 |
| `agenthub-local-time-display` | 1.1 Complete（本地未提交） | 严格 UTC/偏移解析、本地时区/原始值/UTC 展示、SSR/零偏移一致性、排序/搜索/重叠统一；实际上海/纽约/UTC、SSE、刷新/亮暗/窄屏通过；Web 209 passed；[记录](local-time-display-review.md) |
| `agenthub-session-organization` | 1.1 Complete（本地未提交） | 会话置顶/归档/恢复、关键消息置顶/跳转、增量旧库升级、并发列更新与过期响应保护；真实 CLI 运行中整理、浏览器/亮暗/窄屏/刷新/重启通过；API 1,668 passed / 1 skipped、Web 184 passed；[记录](session-organization-review.md) |
| `agenthub-group-result-summary` | 1.1 Complete（本地未提交） | 实际原生协调汇总、冻结提示词/配置、最新运行/制品绑定、owner/lease/权限围栏、失败重试与历史展示；真实 Planner → Claude 编码 → 原生评审 → 原生汇总、亮暗/刷新/重启/SSE 通过；API 1,651 passed / 1 skipped、Web 174 passed；[记录](group-result-summary-review.md) |
| `agenthub-group-auto-execution` | 1.1 Complete（本地未提交） | 默认自动组/独立评审、依赖/重试、重复创建围栏与启动恢复；真实原生 Planner → Claude 编码 → 原生只读评审、浏览器/刷新/重启/SSE 通过；冻结时 API 1,620 passed / 1 skipped、Web 168 passed；[记录](group-auto-execution-review.md)。聚合回复由上方新任务补齐 |
| `agenthub-native-review-artifacts` | 1.1 Complete（本地未提交） | 真实 Claude Read-only 模型成果、文件版本/完整 Read、单 @ 目标、提交/失败围栏、UI/暗色/刷新/重启/SSE 通过；API 1,603 passed / 1 skipped、Web 168 passed；静态及证据哈希通过；[记录](native-review-artifacts-review.md) |
| `agenthub-claude-native-execution` | 1.1 Complete（本地未提交） | Windows 原生启动、受限 SDK 配置、UTF-8/流合并/脱敏及退出围栏；真实 Claude 编码/只读、Diff、哈希与 UI/SSE 通过；定向 235、全量 API 1,564 passed / 1 skipped；[记录](claude-native-execution-review.md) |
| `agenthub-native-group-planner` | 1.1 Complete（本地未提交） | 实际自定义/配置 Planner 整组内容、原子持久化与调用后围栏；真实 Claude CLI Planner → Codex → 独立只读脚本 QA，刷新/提供方/哈希通过；API 1,544 passed / 1 skipped、Web 167 passed；取代上一项自定义 Planner 群聊拒绝边界；[记录](native-group-planner-review.md) |
| `agenthub-multi-agent-mention-routing` | 1.1 Complete（本地未提交） | 多 @ 完整路由、事务与权限校验、串行写/分目标评审；浏览器新真实 Codex + 独立只读脚本评审通过；API 1,511 passed / 1 skipped、Web 167 passed；[记录](multi-agent-mention-routing-review.md) |
| `agenthub-custom-agent-execution` | 1.1 Complete（本地未提交） | 受限自定义档案、别名路由、运行选择、冻结身份/提示词/原生工具策略；浏览器、重启恢复和真实 Codex Diff/提示词标记通过；API 1,491 passed / 1 skipped、Web 163 passed；[记录](custom-agent-execution-review.md) |
| `agenthub-agent-system-prompt` | 1.1 Complete（本地未提交） | 工作区提示词保存/继承、冻结与实际执行；浏览器恢复、真实 Codex 标记及匹配 Diff；API 全量 1,465 passed / 1 skipped、Web 160 passed；[记录](agent-system-prompt-review.md)。自定义 Profile 状态见上方新任务 |
| `agenthub-local-runtime-acceptance` | 1.1 Complete（本地未提交） | 真实 Codex 登录/后续修改、修复后的第三次真实运行与健康 Preview；同步 scope 阻塞修复和 527 项回归、显式 Mock 恢复与多 Session；[记录](local-runtime-acceptance-review.md) |
| `agenthub-review-dependency-handoff` | 1.1 Complete（本地未提交） | 普通 HTTP 后续修改、排队依赖续接与旧 pending QA 恢复；真实脚本文件/Diff/门禁和评审来源；相关 API 205 passed；[记录](review-dependency-handoff-review.md)。健康 Preview/浏览器闭环未验收 |
| `agenthub-scripted-mock-intent-routing` | 1.1 Complete（本地未提交） | 结构化目标路由；登录表单及固定同 Session 按钮后续修改、无写入失败；相关 API 149 passed；[记录](scripted-mock-intent-routing-review.md)。普通第二条聊天/QA/健康 Preview 未验收 |
| `agenthub-worktree-dependency-ignore` | 1.1 Complete（本地未提交） | 新建/复用依赖链接的 Git 干净状态、脏文件/保护控制；基础回归 230 passed / 1 skipped，最终会话/环境 18 passed（含复验）；[记录](worktree-dependency-ignore-review.md) |
| `agenthub-login-plan-target-binding` | 1.1 Complete（本地未提交） | 登录页 frontend/QA 显式目标绑定；相关 API 186 passed；隔离 ScriptedMock 非空 Diff/作用域通过，缺失绑定负例失败；[记录](login-plan-target-binding-review.md)。尚非登录页功能/Preview 闭环通过 |
| `agenthub-resizable-workbench-columns` | 1.1 Complete（本地未提交） | 两侧边界拖动/键盘/复位、本地保存、最小中心空间与响应式兼容；Web 159 passed、真实浏览器拖动；[记录](resizable-workbench-review.md) |
| `agenthub-workbench-theme-toggle` | 1.1 Complete（本地未提交） | 顶部亮/暗按钮、持久化/跨标签/失败回退、图与 Diff 适配；Web 151 passed、实际刷新与窄屏验收；[记录](workbench-theme-review.md) |
| `agenthub-conversation-workbench-ui` | 1.1 Complete（UI，本地未提交） | PDF 对应三视图、依赖/进度/SSE/成果可视化；Web 143 passed、桌面/窄屏验收；[记录](conversation-workbench-ui-review.md)。新聊天至健康 Preview 联动仍有两处后端缺口 |
| `agenthub-windows-codex-sandbox-selection` | 1.1 Complete（本地未提交） | 固定 Windows 原生沙箱选择与精确命令白名单；正式真实三项 3/3、功能 10/10；相关 API 577 passed / 1 skipped；[修复记录](windows-codex-sandbox-review.md) |
| `agenthub-write-completion-validation` | 1.1 Complete（本地未提交） | 写任务新增输出/Diff 门禁、CLI 退出诊断；API 1,352 passed / 1 skipped；Windows 策略与 ACL 限制已复现，真实三项正确失败为 0/3，详见 [本轮记录](write-completion-validation-review.md) |
| `agenthub-external-task-benchmark` | 1.1 Complete（工具与失败证据，本地未提交） | 三项固定外部任务、独立功能验收、88 项相关回归；真实 Codex 验收为 0/3，不声明编码成功 |
| `agenthub-session-memory-snapshot-refresh-ui` | 1.1 Complete（本地工作区，未提交） | 当前会话导航、显式刷新、冲突/过期响应处理；Web 128 passed、后端相关回归 74 passed |
| `agenthub-memory-rule-layer-budget` | 1.1 Complete | 可信规则/偏好/经验分层、16,000 序列化字符预算、作用域排除与准备请求证据；API 全量 1,324 passed / 1 skipped |
| `agenthub-memory-snapshot-content-consistency` | 1.1 Complete | v2 内容与评分时间冻结、TaskRun 绑定校验、原始 Planner 请求证据；95 项记忆测试与完整回归，详见下方证据边界 |
| `agenthub-parallel-dag-execution` | 第 1–5 阶段 Complete | [DAG 冻结审查](parallel-dag-freeze-review.md)、四场景有界预演；不含真实 provider 并行证明 |
| `agenthub-p18b-memory-effectiveness-rehearsal` | 19/19，Complete | [P18b 冻结审查](p18b-freeze-review.md)、[有界证据](p18b-bounded-workflow-evidence.json) |
| `agenthub-p18c-live-memory-compliance-library-app` | 24/24，Complete | [P18c 冻结审查](p18c-freeze-review.md)、[有界证据](p18c-bounded-rehearsal-evidence.json) |
| `agenthub-p19-planner-routing-hardening` | Complete | [P19 冻结审查](p19-freeze-review.md) |
| `agenthub-taskrun-scope-preview-hardening` | 1.1-1.7 Complete | 受保护路径、工作树身份和 preview 边界实现及测试 |
| `agenthub-session-sse-recovery` | 6/6，Complete | Session 级持久游标、标准 SSE 消息帧、原生重连和刷新重试回归 |
| `agenthub-session-sse-heartbeat-polling` | 4/4，Complete | SQLite 周期重放、跨 worker 有界可见性和无载荷空闲心跳 |
| `agenthub-session-sse-backpressure` | 1/1，Complete | 每订阅者单个无载荷合并 wake、固定 high-water 的 100 行 SQLite 回放批次 |
| `agenthub-source-structure-modularization` | 5/5，Complete | API、Planner、workspace shell 拆分及最终验证/文档收尾完成 |
| `agenthub-windows-scope-observation-stability` | 1/1，Complete | Windows 瞬态目录观察兼容；此前 9 项 API 失败闭合 |
| `agenthub-current-baseline-delivery-readiness` | 1/1，Complete | 真实 Codex 有界运行、Windows launcher 修复、全量门禁与候选集审计 |
| `agenthub-production-dependency-security-refresh` | 1/1，Complete | Web 生产依赖审计从 34 项告警降至 0 |
| `agenthub-development-toolchain-security-refresh` | 1/1，Complete | 完整开发/测试依赖审计从 19 条 advisory 降至 0；本机 pnpm shim 恢复 |
| `agenthub-browserslist-security-refresh` | 1/1，Complete | 最终候选审计新增的 2 条 high advisory 闭合；Vite override 不再污染 Demo peer 范围 |
| `agenthub-subprocess-environment-isolation` | 1/1，Complete | 项目子进程最小环境、provider 环境分离及持久证据脱敏 |
| `agenthub-real-adapter-execution-containment` | 1/1，Complete | Codex 原生 workspace sandbox 与 Claude restricted/safe file-only 边界由构造器和命令守卫双重强制 |
| `agenthub-preview-iframe-sandbox` | 1/1，Complete | Preview iframe 最小 sandbox、Permissions Policy 与 no-referrer 边界 |
| `agenthub-generated-project-dependency-pinning` | 1/1，Complete | 生成清单直接依赖与 pnpm 版本精确固定；真实生成项目安装/check/build/audit 通过 |

`openspec list` 中的 `No tasks` 只表示该 change 没有任务清单，不能据此推导功能已实现
或未实现。判断项目状态必须同时核对代码、对应 OpenSpec 制品和
[变更日志](change-log.md)。

## 当前证据边界

2026-10-15 本地完善包括内置 FastAPI 版本绑定验证、代表性工作流评测、评审修复复验、
最终托管上下文预算、阶段提示/Skill 参考编辑/消息分页，以及离线数据维护。
各专项数字为各自批次，不能相加为唯一总数；本地检查不等于新远程 CI。
真实工作流首轮 4/5 与后续独立复验分别保留，不拼成同一版本 5/5。浏览器 API 夹具、
受控 EventSource、测试写入器和脚本 QA 均不能冒充真实模型执行或真实 SSE 网络验证。

### Conversation workbench UI

浅色聊天工作台已具备会话/联系人、对话内计划与成果摘要、真实依赖图和 SSE 事件时间线、
独立成果页与可展开面板；最新失败不能被旧成功掩盖。Web 143 项回归和静态检查通过，
1440×900 / 390×844 浏览器验收有真实截图。

此前新登录页聊天路径暴露确定性计划缺少目标绑定，以及 Windows `node_modules` 符号链接
被 Git 报为未跟踪导致队列受阻；当前 UI 如实展示失败/中断。目标绑定已在独立任务中
修复，相关 API 186 项通过，详见 [修复记录](login-plan-target-binding-review.md)。
依赖链接造成的 Git 脏状态已在独立任务修复，新建或复用初始化会建立该仓库的局部排除
规则；临时真实 Git 夹具的干净状态、脏文件阻塞和完整 scope 检查通过，详见
[验收记录](worktree-dependency-ignore-review.md)。随后本轮新会话浏览器闭环已通过。
此前 ScriptedMock 关键词路由误选标题变更已修复：优先结构化 target/targetText，
临时真实 Git/SQLite 中登录表单及固定依赖前端任务的按钮后续修改通过，相关 API
149 项通过，详见 [修复记录](scripted-mock-intent-routing-review.md)。随后登录 QA 与
动态任务依赖闭合已修复：普通 HTTP 后续消息在完成后、运行前排队、旧 QA 遗留三种
场景可继续执行，相关 API 205 项通过，详见 [验收记录](review-dependency-handoff-review.md)。
初次 UI 验收复用了旧基准 Diff，没有新健康 Preview；历史边界保留在
[UI 验收记录](conversation-workbench-ui-review.md)。之后的新本地验收已通过真实 Codex
登录页和普通后续修改、实际健康 Preview/刷新/历史，以及显式 Mock 恢复与 mock 交付卡。
本轮还修复同步 scope 阻塞 API 和规划角色缺失，相关回归 527 项通过，详见
[完整记录](local-runtime-acceptance-review.md)。该次验收的 Review 为脚本报告、Planner
使用 fallback；后续真实 Claude CLI Planner、编码及只读回复已有各自独立证据。
旧编码任务的 Review artifact 继续标记脚本来源。后续指定 Claude Read-only
评审已产生独立原生 Review 制品和版本证据，不宣称生产部署完成。

既有 Agent.system_prompt 已进入执行指令，并有工作区覆盖与运行冻结；受限自定义
Profile、原生工具策略和别名路由已实现并通过全量回归。多个显式执行角色已进入
整组协调，保留串行写入、分目标只读评审和实际运行来源。自定义 Planner-led group、
默认自动执行协调、指定原生评审和完成后原生汇总已有独立实际运行证据。
会话置顶/归档与关键消息置顶已实现，浏览器/原生运行/重启和最终回归通过。
PDF 对照见
[本地交付核对](local-project-delivery.md)，不以已勾选任务替代实际功能验收。

### External task benchmark

新增三项固定、小型合成 Vite React 任务，使用独立外部 Git 夹具与 SQLite，冻结原始
输入及目标之外的 3/4/3 项 Node 验收。执行从固定 Task plan 开始，沿用注册、v2 快照、
规则 receipt、Worker、Codex、scope、Diff/Review；不验证 Planner、聊天、DAG 或部署。
准备模式不调用 Provider，真实模式不自动切换 Mock。

早期报告为 **0/3**，包括原始 completed 但无修改的报告，以及完成门禁修复后正确
失败为 `TASK_RUN_NO_CHANGES` 的报告；均保持原字节，不追溯改写历史。

当前 Windows Codex `0.162.0-alpha.2` 使用固定显式原生沙箱选择，正式适配器在全新
目录通过三项 **3/3**、独立功能测试 **10/10**。每项有 Provider thread/turn、有效
规则 receipt、通过的 scope 与新增输出门禁、真实非空匹配 Diff；验收脚本及脚手架
未改。单项预验收另为 1/1，不计入三项分母。

当前相关 API 回归 **577 passed / 1 POSIX-only skipped**，`pnpm check` 与严格
OpenSpec 通过；未重复全量 API/Web 测试。这是单次固定合成任务验收，不是通用能力
或稳定成功率证明；模型/上游身份未知，也不验证 Planner、聊天、Preview 或部署。
最新报告与隔离边界见 [Windows 修复记录](windows-codex-sandbox-review.md)，历史失败
见 [基准交付记录](external-task-benchmark-review.md) 和
[完成判定记录](write-completion-validation-review.md)。相关改动及刷新 UI 仍在本地未提交。

### Session memory snapshot refresh UI

快照一致性与规则预算实现已在 `78e90f4` 推送至 `origin/dev` 并核对远端 ref。
随后完成的刷新 UI 尚在本地工作区。聊天侧栏进入记忆设置时携带当前会话，页面只显示
该工作区内所选会话的快照；直接进入或无效选择需要用户显式选择，不展示其他会话的绑定。

“重新加载列表”不刷新快照；“刷新会话快照”使用既有后端 API。更新记忆后需显式
刷新以便后续请求采用变更，历史 TaskRun 绑定保持不变。操作中禁用冲突操作，409 提供
等待任务结束后的重试提示，失败保留旧绑定，卸载或切换后端后的过期响应不更新页面。
UI 只展示 Session 返回的快照 ID，不据此推断快照内容版本或完整性。

本次 Web 全量 **128 passed**、现有后端相关回归 **74 passed**，项目静态检查与
严格 OpenSpec 校验通过；未进行浏览器人工视觉验收或真实 provider 效果演练。
详见 [刷新 UI 设计](../openspec/changes/agenthub-session-memory-snapshot-refresh-ui/design.md)。

### Memory rule layers and serialized budget

当前 Planner 与 coding 请求共用 `memory_rule_budget_v1` 选择策略，继续从既有 v2
冻结内容和评分时间读取。适用的 active、system/user-confirmed 项目规则完整保留，
不要求关键词命中；active 已确认偏好优先作为可选指导，其他经验继续按相关性选择。
warm 规则与 external/untrusted 条目不提升为必选规则，记忆不授予执行权限。

默认预算为完整记忆数组使用 ASCII 转义、排序键与两空格缩进 JSON 序列化后的
16,000 字符，包含内容、身份、排名与选择原因；这是记忆值的预算，不是全文 prompt
或模型 token 上限。可选条目无法容纳时跳过整条并计数，继续考虑较小条目；必选规则
自身超限时请求明确失败，Planner 返回 422，coding 在 adapter 启动前通过原有归属
fencing 保存失败，不截断规则。新执行接管后，旧准备失败不覆盖其状态。

选择先检查 workspace、状态、target 和 role；未知 target/role 排除带相应限制的条目。
现有 MemoryItem 没有 Session 所属字段，因此 session 范围条目不扩大为工作区规则；
target 范围条目必须带 target IDs。user 范围仍属于当前本地单用户的 workspace 边界。
Planner 尚未明确 target 时只选不带 target 限制的适用记忆。

`memorySelection` 与 prepared-request receipt 记录策略版本、用量、分层数量和遗漏
计数，每条记忆保留原始内容哈希及 layer/selectionReason；receipt 另记录脱敏后的
可见字符数与内容哈希。复现选择需要相同策略版本、冻结内容、查询、筛选条件和预算。
历史 v1 内容仍保持 unavailable；未增加数据库迁移、依赖、adapter 或权限。

2026-10-07 的 API 完整回归为 **1,324 passed / 1 POSIX-only skipped**，Web
**109 passed**，demo-api **5 passed**；项目检查、严格 OpenSpec 与空白检查通过。
该结果使用测试 provider 与临时 SQLite/Git，不证明真实 provider 的遵守率或加速。
语义检索、重复/冲突治理、Session 所属绑定及 Skill/MCP 尚未推进。
具体策略见 [规则层与预算设计](../openspec/changes/agenthub-memory-rule-layer-budget/design.md)。

### Memory snapshot content consistency

2026-10-07 的本地工作区候选使用 `memory_snapshot_v2`，在既有 SQLite `meta_json`
保存 eligible active/warm 记忆的内容、版本、角色/目标筛选数据及固定评分时间。相同快照、
查询和筛选条件不会因实时记忆新增、修改、归档或时间流逝而改变结果。Planner 使用其
请求准备时的 Session 快照；编码请求使用 TaskRun 持久绑定，并校验其版本与摘要。

原始 Planner 请求的记忆证据在 fallback 和后续 runtime enrichment 中保持不变；编码
请求通过既有执行 lease/CAS 保存过滤后的 canonical context 与 memory usage receipt。
本轮修复无效计划分支读取不存在属性造成的异常，验证覆盖 provider 错误、格式错误、
非任务回复、无效计划以及 provider 处理期间显式刷新 Session 的情况。

v1 历史快照标记 `legacy_unavailable`，不会注入无法证明的旧记忆；既有 Session 需要
显式刷新后使用 v2。普通删除或归档影响未来快照，历史快照仍保存历史内容。损坏、丢失
或跨工作区的绑定会失败，API 提供有界的 409 恢复提示，不回退到实时记忆表。

本轮记忆定向回归 **95 passed**；在测试进程显式设置 `CODEX_CLI_PATH=codex` 后，
API 全量 **1,293 passed / 1 POSIX-only skipped**，Web **109 passed**，demo-api
**5 passed**；`pnpm check`、strict OpenSpec validation 和 `git diff --check` 通过。
首轮 API 唯一失败为未修改的 CLI health 测试固定期待 `codex` 而环境提供 `codex.exe`，
过程和复验记录见 [变更日志](change-log.md)。测试使用真实临时 SQLite 和测试 provider；
receipt 证明准备的请求内容，不证明真实 provider 的成功或记忆遵守率。本轮未执行独立
Subagent 审查。该快照一致性任务未包含规则分层、长度预算、语义检索或 Skill/MCP。

### P18b

P18b 的 fresh 有界产品工作流证明：

- 普通“你好”消息通过真实路由后保持 0 Task / 0 TaskRun；
- 编码请求通过公开 PlanValidator 和 scheduler `ready` 边界，并创建 queued TaskRun；
- 用户偏好与项目规则 MemoryItem 进入同一 Planner/coding snapshot；
- 证据 SHA-256 为
  `42bfc7a1d61bd6efaa4e6dfc3e7b2b371de7e6e2ae43f7e396ab6cfeab3f968b`。

该演练有意不执行 adapter，因此不声称真实 TaskRun 成功或 changed-files。P18b 的范围是
记忆有效性与执行边界闭合，不是 live provider 成功证明。

为单独满足 provider 可用性记录要求，2026-08-30 的 ephemeral/read-only Codex CLI
探针在 6,234 ms 内返回预期文本，exit 0 且无 tool-call 事件；详见
[provider 探针证据](p18b-provider-probe-evidence.json)。该探针不改变上述 TaskRun/adapter
证据边界，也不声明具体 model 或 upstream provider。

### P18c

P18c 保存了一次 Windows 有界 live-memory 演练的实际指令哈希、MemoryItem ID、
changed-files、Diff/Review、检查、预览和暂存证据。真实 Codex provider turn 完成且
作用域通过；TaskRun 后处理因修复前 Git 文本解码缺陷保持 failed。修复后只从同一
Session/Task/Git 基线补采证据，没有改写 TaskRun 终态，也没有把补采 Diff 宣称为成功运行。

### P19

P19 冻结的是 Planner 路由和相关回归。它不扩大产品范围，也不替代 P18b/P18c 的独立
证据边界。

### Session SSE recovery

Session 事件流保留 TaskRun 内的 `sequence`，并以持久化的 `(created_at, id)` 作为
跨 TaskRun 恢复游标。服务端输出浏览器 `EventSource.onmessage` 可接收的标准消息帧，
重连时优先采用 `Last-Event-ID`；订阅先于 backlog，内存 queue 只负责唤醒，事件内容
始终从 SQLite 按游标顺序重新读取。前端按 Session 保存游标，保持浏览器原生重连，
并对任务刷新执行 single-flight、dirty 合并和有界退避重试。

同进程 queue 继续提供低延迟唤醒；打开的流还会每秒用 fresh SQLite 事务按游标检查
持久事件，因此其他 worker 提交或本地通知丢失不会再让终态滞留到浏览器重连。连续
15 秒没有事件输出时，服务端发送 `: keep-alive` SSE 注释；它不触发 `onmessage`，也不
推进 `Last-Event-ID`。这是面向本地 SQLite 基线的跨进程有界可见性，不宣称分布式消息总线。

本项聚焦 SSE 验证为 22 项通过，Web 为 102 项通过，demo-api 为 5 项通过，
`pnpm check` 与严格 OpenSpec 校验通过。该任务完成时完整 API 保留 9 项已在基线
`d2b8f1b` 复现的 Windows TaskRun scope 路径观察失败，因此没有把它们误归为 SSE
回归。后续 `agenthub-windows-scope-observation-stability` 已单独修复共同根因，当前
完整 API 为 1,150 passed / 1 skipped。

### Session SSE backpressure

同进程通知不再为每个 publish 保存完整 `TaskRunEvent` 或调度一个 callback。每个打开的
Session 订阅现在只保留一个无 payload wake 状态；第一个生产线程调度 event-loop wake，
后续通知在消费者确认前合并。无论客户端暂停期间产生多少事件，本地 subscriber 状态
都不会按事件数增长，SQLite 仍是唯一事件事实源。

初始 backlog、one-shot replay、local wake 和周期 poll 均先捕获本轮固定 high-water
cursor，再以最多 100 行的批次推进。批次到达 high-water 后本轮结束；之后提交的事件
留给下一次 wake、poll 或请求，因此持续生产不能使 one-shot 请求永不结束，也不会让
初始 backlog 永远阻塞 live loop。该上界按行数而非单事件字节数计算，不是事件保留或
payload 大小策略。

RED 证据确认旧实现的 1,000 次 publish 形成 `maxsize=0 / qsize=1000`，且旧 replay
没有批次/high-water 边界。修复后 SSE 聚焦 25 passed，相邻 event producer/Session
queue/target lock 为 95 passed，Web EventSource 回归 15 passed，最终完整 API 为
1,193 passed / 2 skipped；严格 OpenSpec 和独立复核通过。复核发现的持续生产追逐问题
已通过固定 high-water 修复并加入后续事件不丢失回归。

### Source structure modularization

结构优化按 OpenSpec 单任务推进。任务 1.1 已将 agent directory、profile draft、runtime
config、memory settings 的 12 个 HTTP operations 及响应映射移至专用 router；任务 1.2
进一步将 Task/TaskRun、artifact/preview/deployment 和 Session SSE 分别移至三个 router。
`main.py` 从 1,843 行降至 193 行，并保留既有测试使用的 helper/monkeypatch 兼容桥接。

当前与基线完整 OpenAPI schema 的 SHA-256 均为
`f1aa309de4f27c15938497241e40b249a97d91be7c94c003d71d6fd49171c63f`；131 项
聚焦路由回归和 `pnpm check` 通过。结构拆分完成时保留的 9 项基线 scope 失败已由
后续 Windows 目录观察稳定性任务闭合；当前完整 API 为 1,150 passed / 1 skipped。

任务 1.3 已把原 2,127 行 `planning.py` 拆为 415 行稳定入口、586 行意图/目标解析和
1,244 行任务构建模块。`plan_for_message` 以及基线中 65 个 class/function/`TaskSpec`
符号仍可从 `app.planning` 访问；Planner、消息路由和 P18b 聚焦回归共 155 项通过。

任务 1.4 已将原 962 行 `workspace-shell.tsx` 拆为 501 行 composition component、
138 行 SSE refresh hook、235 行 TaskRun/artifact action hook、196 行 header/pipeline
组件和 80 行纯状态 helper。Web ESLint/TypeScript 通过，完整 Vitest 为
13 files / 102 tests passed；DOM 文案、测试标识和 API 调用回归保持通过。

任务 1.5 的结构验证得到 Web 13 files / 102 tests passed，demo-api 5 项通过且
`pnpm check` 通过。其当时保留的 9 项基线失败已有独立后续修复和全量绿色结果，不再是
当前项目失败项。

该历史拆分阶段剩余体积主要在安全关键执行核心 `run_engine.py`（3,501 行）、`task_run_scope.py`
（2,966 行）、`task_runs.py`（2,802 行），以及 `task-card-list.tsx`（1,471 行）、
`api.ts`（1,384 行）、`planning_tasks.py`（1,244 行）和 `preview-card.tsx`（1,086 行）。
这些模块需要新的专项 OpenSpec 与不变量测试，未混入本次行为保持型拆分。

2026-10-16 的 `agenthub-execution-card-modularity` 已另行完成有界拆分：当前引擎
3,743 行，所有权核心独立 419 行；任务卡片入口 767 行，数据 156、计划摘要 213、
制品卡片 408 行。上述旧数字保留历史含义，不能用作当前行数；验证见专项记录。

### Windows scope observation stability

当前 Windows Python 3.12 可在新建目录首次枚举前通过 `lstat().st_file_attributes`
报告未文档化的 `0x10000000` 位，而 Win32 `GetFileAttributesW` 与枚举后的 `lstat()`
均只报告持久目录属性。scope collector 过去把这一观察层瞬态位当作真实身份变化，导致
完整 snapshot fail-closed、空目录缺失，并连锁阻断 fallback 与 scripted write-scope。

当前修复只在 Windows 目录的路径观察层剔除该瞬态位；device、inode、文件类型、其余
属性、reparse、ADS、普通文件 descriptor 和 Git executable 身份仍严格检查。新增 RED
回归先稳定复现该差异；修复后原 9 项与新增 2 项共 11 项通过，相邻安全矩阵为
258 passed / 1 skipped。Node 24.19 + pnpm 10.33.4 完整门禁为 Web 102 passed、API
1,150 passed / 1 skipped、demo-api 5 passed，`pnpm check` 通过。

### Current baseline delivery readiness

最终有界演练在独立注册的外部 Vite 目标上通过公开消息、计划、调度和 TaskRun 链路，
由真实本地 Codex CLI 完成。成功 TaskRun 为
`dd120d84-11ad-4d4f-91f8-799b84aa1970`，指令 SHA-256 为
`23580d1ae4342abcfe4f540c335ee87b33efe81aac774a7623412e93faacdbe6`；最终 Diff
只包含 `src/App.tsx`，1 行增加、1 行删除，patch SHA-256 为
`d78ecf6bd58995c25e58acd6db5d8c128ee0140dfbcc0e98673a9c6eb5ee1519`。
同一演练保存了实际 MemoryItem ID、memory snapshot、provider 事件、Review、通过的
`pnpm check` / `pnpm build` 证据和健康后主动停止的 Preview。首个被护栏拒绝的运行仍
保留为失败，未重写或冒充 provider 成功。

演练暴露并闭合两个 Windows 启动边界：命令护栏现在只额外接受精确 basename
`codex.exe`，Preview 启动层只把精确 Windows `pnpm` token 解析为 `pnpm.cmd`；包装器
名称仍被拒绝，持久证据继续记录可移植的 `pnpm dev` 命令。收尾审计还发现旧停止路径
只终止 `pnpm.cmd` 包装器、遗留 Vite/esbuild 子进程；当前 Windows 停止路径会终止
完整进程树并删除 runner 临时日志，真实 Vite lifecycle smoke 验证停止后相关进程为 0、
日志不存在。机器证据见
[交付就绪证据](current-baseline-delivery-readiness-evidence.json)，人工边界审查见
[交付就绪审查](current-baseline-delivery-readiness-review.md)。

Node 24.19 + pnpm 10.33.4 最终门禁为 Web 13 files / 102 passed、API
1,153 passed / 1 skipped、demo-api 5 passed，`pnpm check`、35 个严格 OpenSpec、
168 个 Markdown 文件相对链接、433 个文本文件 UTF-8 解码和候选集空白检查均通过。

### Development and test dependency security refresh

2026-09-01 的完整 `pnpm audit` 在生产审计归零后仍报告 19 条开发/测试 advisory：
14 high、4 moderate、1 low、0 critical。路径集中在 Demo Vite/esbuild/PostCSS/nanoid、
Web Vitest/Vite、ESLint/js-yaml/brace-expansion 和 jsdom/ws。

当前 Demo manifest 将 Vite 7 floor 提升到 7.3.6，不迁移 Vite 8；Web 工具链在
既有主版本内解析 Vitest 4.1.11、ESLint 9.39.5 和 jsdom 27.4.0。最终锁文件解析
Vite 7.3.6 / 8.0.16、esbuild 0.28.2、PostCSS 8.5.26、nanoid 3.3.18、
js-yaml 4.3.2、brace-expansion 1.1.18 / 5.0.9 和 ws 8.21.3。四个精确
override 仅替换 pnpm 保留的已审计脆弱快照，不扩展为无关依赖大版本升级。

根 manifest 现声明共同 Node 边界 `^20.19.0 || ^22.12.0 || >=24.0.0`。在 conda
`agent` 的 Node 25.7 / pnpm 10.33.4 下，冻结安装、Demo/Web 定向门禁、Next build、
完整 `pnpm check` 和全量测试均通过；全量测试为 Web 102 passed、API 1,152 passed /
2 skipped、demo-api 5 passed。有界 Demo smoke 返回 HTTP 200，仅监听
127.0.0.1:4187，并包含 Vite HMR client、React entry 与 root。

最终完整审计覆盖 630 个依赖、生产审计覆盖 74 个依赖，两者所有严重级别均为 0。
本机 pnpm shim 由兼容 Node 22.11 的用户级 Corepack 0.34.5 重建，普通
`pnpm --version` 返回 10.33.4，未关闭签名校验；受 ACL 保护的全局 Corepack 包未被
破坏性替换。

### Final Browserslist security refresh

2026-09-03 的最终候选 `pnpm audit` 在此前归零后新增报告 Browserslist 4.28.2 的
2 条 high advisory。该快照由 Demo `@vitejs/plugin-react` 与 Web
`eslint-config-next` 经共享 Babel 7 工具链引入；依赖路径得到确认，但没有把 advisory
路径直接表述为已证明可利用的 AgentHub 运行时漏洞。

pnpm 10.33.4 的定向 lock-only 更新没有重选该兼容 transitive，因此根策略仅将
`browserslist <=4.28.6` 映射到首个修复版 4.28.7。锁文件最终只有一个 Browserslist
版本。重新解析同时发现既有全局 Vite override 会把 `@vitejs/plugin-react` 的 Vite 4-8
peer 范围改写成精确 Vite 8，导致使用 Vite 7.3.6 的 Demo 出现 peer conflict。当前
override 已收窄到 `vitest@4.1.11` 与 `@vitest/mocker@4.1.11` 两个实际父依赖：Demo
保持 Vite 7.3.6，Web 测试工具链保持 Vite 8.0.16，冻结安装不再报告 peer conflict。

Node 25.7 / pnpm 10.33.4 下，完整和生产审计均为 0 known vulnerabilities；Demo
check/build、Web check/102 tests/build、根 `pnpm check` 以及 Web 102 + API 1,193 passed /
2 skipped + demo-api 5 的完整测试均通过。该结果是包管理器 advisory 快照，不是“项目
不存在任何安全漏洞”的泛化证明。

### Production dependency security refresh

下文保留 2026-09-01 的历史验收范围；当前依赖状态由
[2026-10-09 安全更新记录](local-dependency-security-review.md) 取代，不能沿用旧零告警结果。

2026-09-01 的 fresh `pnpm audit --prod` 在已交付锁文件上发现 34 项 Web 生产依赖
告警：9 high、21 moderate、4 low、0 critical。路径集中在 Next.js 16.2.6 及其
PostCSS/nanoid/sharp 依赖，以及 Monaco Editor 0.55.1 的 DOMPurify 依赖。

当时 manifest 将 Next.js 与 `eslint-config-next` 的兼容 floor 同步到 16.3.3、将
Monaco Editor 提升到 0.56.0；锁文件解析 Next 16.3.4、PostCSS 8.5.23、
nanoid 3.3.18、sharp 0.35.4 和 Monaco 0.56.0。根 pnpm override 固定
DOMPurify 3.4.13 与 Babel 7.29.6，分别闭合 sanitizer advisories 和升级后暴露的
source-map 任意文件读取 low 告警。最终 `pnpm audit --prod` exit 0，所有严重级别为 0。

Web lint/TypeScript、13 files / 102 tests、Next production build 和完整 `pnpm check`
通过；完整测试为 Web 102 passed、API 1,152 passed / 2 skipped、demo-api 5 passed。
两个 API skip 分别是 POSIX exact-case 与当前 Windows 未暴露瞬态目录位的条件测试，
不是依赖升级回归。

完整（含开发/测试依赖）审计仍有 14 high、4 moderate、1 low，全部位于 Vite/Vitest、
ESLint、jsdom 等工具链路径。它们不属于本次生产依赖任务，必须由后续单独 OpenSpec
升级和验证；因此当前只能声明 Web 生产依赖审计归零，不能声明全依赖审计归零。

### Subprocess environment isolation

2026-09-02 的单任务环境隔离为 Preview、staging build 和本地静态服务建立最小项目
环境，为 Codex、Claude Code、Claude Planner 和相关 CLI 探针建立 provider 专属环境；
数据库、其他 provider 和 AgentHub 控制面密钥不再默认继承。Adapter event、TaskRun
错误、Preview 诊断和 Deployment log 在持久化前执行精确敏感值与 assignment 脱敏。

独立复核发现并闭合 Planner/probe/TaskRun 错误字段旁路及 Claude gateway/corporate TLS
变量兼容缺口。最终 API 为 1,165 passed / 2 skipped，Web 102 tests、Demo TypeScript、
demo-api 5 tests 和严格 OpenSpec 均通过。该边界不等于 OS/container sandbox；selected
provider credential 仍是受信 CLI 的必要权限，任意变换/主动外传属于后续 containment
专项，而不是证据脱敏可以保证的能力。

### Real adapter execution containment

真实适配器的目标仓库执行面现在由固定命令形态约束。Codex 必须使用平台原生
`workspace-write`、`--ask-for-approval never`、ephemeral session，并忽略用户配置和
user/project execpolicy rules；Claude Code 必须同时启用 restricted、safe mode、strict
MCP、显式 `Read,Write,Edit,MultiEdit` 工具集和无会话持久化。两条命令都在用户派生指令
前插入 `--`，防止以短横线开头的文本被 CLI 当作降级参数。

中央命令守卫不再只识别 `codex` basename 或零散 Claude flag，而是独立验证完整命令
形态，并要求 Codex 的 `--cd` 与规范化后的 runner worktree 相同；遗漏沙箱、使用
`danger-full-access`、添加 `--add-dir`、启用 sandbox bypass、遗漏 Claude
restricted/MCP 边界或加入 Bash 工具都会在进程启动前被拒绝。Claude 的受限模式会
忽略项目设置并禁用命令/代码运行与 WebFetch，safe mode 与 strict MCP 再关闭
hook/plugin/MCP 等项目自定义入口。

最终聚焦测试为 69 passed，完整 API 为 1,190 passed / 2 skipped；严格 OpenSpec 和
Python compile 检查通过。独立只读复核发现的 Codex worktree 未绑定及负向用例复合缺失
均已修复并由最终门禁覆盖。

该任务闭合的是“受信 provider CLI 执行不受信目标仓库”边界，不把 Claude 的 CLI
tool-level enforcement 表述为通用 OS/container sandbox，也不声称能够约束被替换的恶意
provider 可执行文件。Codex 子命令继承其原生 sandbox；外部容器、provider-only 网络
endpoint allowlist、跨平台进程树 kill-on-close 和真实 hostile canary 仍是更高强度部署
加固，而非当前本地单用户基线已经验证的能力。

### Preview iframe sandbox

健康 Preview 仍从后端分配的独立 `127.0.0.1:<port>` 加载，右侧产物面板现在固定使用
`allow-forms allow-same-origin allow-scripts`。该集合保留 Vite module/HMR、React
交互、表单和 Preview-origin storage，同时不授予 top navigation、popup、download、
modal、pointer lock 或 presentation。因为 Web shell 与 Preview 使用不同端口，它们
仍是不同 origin；若未来改为同源反向代理，`allow-scripts + allow-same-origin` 必须
重新评审。

iframe 同时使用 `no-referrer`，并通过 Permissions Policy 明确拒绝 camera、microphone、
geolocation、payment、USB 与 clipboard。聚焦组件 9 项、完整 Web 13 files / 102 项、
ESLint 和 TypeScript 均通过；严格 OpenSpec 与独立只读复核通过。该 sandbox 不等于
浏览器网络出口控制：Preview 脚本仍可发起浏览器允许的 fetch/WebSocket/资源请求，
CSP/代理隔离不在当前本地演示任务范围内。

### Generated project dependency pinning

selected-folder provisioning 不再把 9 个前端直接依赖写成 `latest`，而是使用当前仓库
已验证快照的精确版本；生成的 `package.json` 同时声明 `pnpm@10.33.4`，避免 Corepack
在没有 package-manager 约束时自动切换到新的 pnpm 主版本。后端 requirements 现在精确
固定 FastAPI、HTTPX、Uvicorn 与 pytest；其中 HTTPX 是生成的 `TestClient` 健康测试所需
的直接依赖。既有 repairable scaffold 继续完全跳过 skeleton 写入，用户已有 manifests
不会被替换。

全新生成目录的真实 smoke 使用 Node 25.7 / pnpm 10.33.4 完成 install、TypeScript
check、Vite production build、完整 audit（0 known vulnerabilities）及 frozen-lockfile
重装；固定版本的后端健康测试为 1 passed。聚焦 provisioning 为 8 passed，相邻
provisioning/target analysis 为 26 passed，完整 API 为 1,190 passed / 2 skipped，严格
OpenSpec 通过。独立只读复核未发现明确阻断项；其输出截断限制由主代理的完整静态追踪、
生成文件断言和真实 smoke 补足。

该边界只固定生成清单的直接依赖与包管理器。首次批准安装所生成并保留的项目自身
`pnpm-lock.yaml` 才能冻结 JavaScript 传递图；Python 传递依赖锁定仍不在此单任务范围。

## 安全与产品边界

- SQLite 是演示数据库，不要求 Postgres。
- 实时链路使用 SSE，不引入 WebSocket。
- 每个 Session 恰好复用一个受控工作树，不同 Session 不共享工作树。
- adapter 只能在已分配的 Session 工作树或注册目标中运行。
- `.git/`、`.env*`、`secrets/`、`node_modules/`、系统路径和未分配主机路径受保护。
- Preview、staging build 和本地静态服务不继承控制面密钥；Codex、Claude Code、
  Claude Planner 和相关 CLI 探针只接收对应 provider 的环境配置。输出在持久化前执行
  精确敏感值与 secret assignment 脱敏。
- Agent 执行期间不安装依赖；依赖准备只发生在 setup 或明确批准的维护阶段。
- 当前子进程环境与真实适配器 containment 不等于通用外部 OS/container；Preview
  iframe sandbox、生成项目直接依赖固定和 SSE backpressure 已按独立 OpenSpec
  闭合，但这些边界不能替代更高强度的 OS/container 隔离或分布式消息总线。
- Docker sandbox、多用户协作、外部 IM、provider marketplace、PR 自动创建和生产部署
  仍属于延后范围。

## 运行与验证入口

仓库根目录的标准入口为：

```bash
pnpm check
pnpm test
pnpm demo:api:test
```

`scripts/python-env.sh` 使 Bash 包装脚本同时支持显式 `AGENTHUB_PYTHON_BIN`、Unix
`.venv/bin/python`、Windows `.venv/Scripts/python.exe`、Git worktree 主检出目录的共享
`.venv`，以及激活的 Conda 环境。这只解决开发/验证包装脚本的环境定位，不改变
Agent 运行时的命令与路径护栏。

## 交付状态

2026-10-16 用户单独授权将累计本地改进提交并推送至
`codex/local-workspace-improvements`。原验收中的“未提交/推送”描述保留当时快照含义；
本次实际提交号、远程送达和 CI 状态以 Git/GitHub 的对应记录为准。

2026-10-15 本轮只读核对：当前分支 `codex/local-workspace-improvements`，HEAD 为
`f3f4e1b61c7e5d6b0957174da192eb4c4ee4547a`，`git ls-remote --heads origin main dev`
回读两个远程分支均为同一提交。本轮新增代码、文档和 OpenSpec 尚未提交/推送；
此远程基线不包含这些工作区改动，旧 CI 也不为它们背书。

早期 `be48efa`/`fc70f29` 交付叙述保留在历史变更与冻结记录中，不能覆盖上述当前回读。
后续交付仍应核对干净状态、祖先关系、远程实际 SHA 和对应 CI，不能仅凭本地分支名判断。

## 历史与维护

- 旧项目状态快照：[project-state-archive.md](history/project-state-archive.md)
- 旧变更记录：[change-log-archive.md](history/change-log-archive.md)
- 当前工程变更：[change-log.md](change-log.md)

历史文档只用于追溯当时的判断和命令输出；其中的“等待冻结”“后续任务”“正在进行”等
措辞不代表当前状态。
