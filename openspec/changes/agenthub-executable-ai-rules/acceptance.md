# AI 指令审计与离线验证

2026-12-23，Windows，Python 3.12.7，Node 22.23.5，pnpm 10.33.4。基线为 `8629e753c903c84526c6ff448d7cbe8ec7bc38c2`。使用构造输入、隔离测试库和模拟提供方。没有向模型发送请求。

**同一组 262 条回归与反例，基线通过 120 条，本轮通过 262 条。** 原有通过项全部保留。另在隔离副本中逐条撤去 16 个约束，每次都能观测到至少一条回归。这组题围绕本次修改选取，142 条差异包含同类边界的不同参数，不代表 142 个独立缺陷或真实模型通过率。

## 哪些文字会影响执行

从基线 2,619 个跟踪文件中按路径和内容筛查。文档口径包含 Markdown、MDX、MDC、RST 和 TXT，共 1,066 份。另检索了 338 份 JSON、JSONL、TOML、YAML、INI 和 CFG 数据或配置，并从代码追到发送、解析和执行入口。统计按文件分组，未把每条历史记录当作现行指令。

| 文件组 | 基线数量 | 当前处理 |
| --- | ---: | --- |
| [根指令](../../../AGENTS.md)、[Web 指令](../../../apps/web/AGENTS.md)、[Claude 桥接](../../../apps/web/CLAUDE.md) | 3 | 保留默认入口。根指令从 317 行缩至 78 行，按 LF 计从 15,039 字符减至 5,377 字符 |
| `docs/superpowers/plans` 和 OpenSpec 下的 `plan.md`、`implementation-plan.md` | 11 | 7 份项目计划、4 份专项计划，其中 9 份明确面向执行助手。只适用于对应任务，历史命令没有持续授权。计划变更走完整 CI |
| 其余 OpenSpec | 759 | 按变更查阅需求、设计、任务与验收。保留历史版本和例外范围 |
| 其余 `docs` | 278 | 其中 184 份是 `docs/evidence` 下的记录。保留历史回执、评测条件、失败记录与人工复核说明 |
| 其他 | 15 | 包括贡献指南、使用说明、依赖清单、示例和第三方声明。核对贡献指南的命令与链接。评测题面和历史成绩独立保留 |

[检查器](../../../scripts/check_ai_rules.py)按 Git 清单识别约定入口。`pnpm check` 读工作区，`python scripts/check_ai_rules.py --staged` 读暂存对象。CI 按实际提交范围检查，重命名保留新旧路径。没有可比基线时不推断变更日志是否随代码变更，仍检查当前快照并走完整验证。文件名和示例变量检查覆盖已知模式，无法发现所有任意内容里的凭证。

## 规则落点

旧行号按基线根目录 `AGENTS.md` 计算。表中后端模块位于 [apps/api/app](../../../apps/api/app)，对应测试位于 [apps/api/tests](../../../apps/api/tests)。

| 规则来源 | 可执行约束 | 保留给维护者的判断 |
| --- | --- | --- |
| 1–37、243–288 范围与重复命令 | `check_ai_rules`、`test_repository_rules` 核对入口、开发命令、相对链接、私有文件、环境示例、变更记录。开发命令由 `package.json` 定义 | 是否符合任务、能否外发、安装、删除、付费或发布 |
| 38–97、289–317 技术栈与演示 | `test_adapters`、`test_task_runs`、`test_room_browser` 和展示校验覆盖真实文件差异、隔离、后续操作和浏览器流程 | 对照 OpenSpec 确认扩展范围，区分脚本、历史回放和实时模型 |
| 98–154 数据与执行特例 | `test_db_migrations`、`test_database_integrity`、`test_execution_worktrees`、`test_user_code_edits` 和容器验收约束迁移、互斥、来源和测试范围 | 是否允许操作指定数据库、项目或受管主机 |
| 155–242 路径和命令 | `repository_paths`、`guardrails`、`project_command_policy`、`plan_validator` 共同核对路径分量、命令与参数、工作目录、端口、联网布尔值。安装准备不属于运行时命令 | 需要扩大权限时走原审批流程 |
| Bot 行为与配置 | `instruction_contracts`、`agent_instructions`、`run_engine` 与 [Web 校验](../../../apps/web/src/lib/system-prompt.ts) 统一 8,000 个 Unicode 码点上限。旧运行缺失绑定可首次冻结，损坏或冲突的记录停止执行。草稿默认关闭，拒绝输入不随请求校验错误返回 | 用户选择职责、供应方、目标和启用时机 |
| 记忆、Skill、MCP 与交接 | `memory_instructions` 只替换托管块内容，保留区外文本和换行。`external_memory_scan` 校验两个输入后只生成待审建议，该模块目前由测试调用。`skills`、`mcp_connections`、`context_budget` 核对选中内容与实际使用记录 | 是否采纳外部建议、复核交接内容。数据与回执若被同时改写，仅靠摘要无法证明其真实性 |
| 模型决策与回执 | `model_output` 统一处理重复字段、非有限数值和多解。`planner_contracts`、`llm_planner`、`planning`、`group_planner` 在落库和规则回退前检查风险与审批。无 JSON 决策时，只有原请求独立符合规则才可回退 | 真实意图、回答质量、执行记录能否支持自然语言结论 |

任务计划中可重复的工程验收已有独立入口。数据库迁移和一致性见 `test_db_migrations`、`test_integrity_migrations`，容器见 `test_container_*`，邮箱边界见 `test_email_mentions`，规划器追踪见 `test_planner_trace_context`，记忆快照见 `test_memory_snapshot_consistency`，用量见 `test_bot_usage`。前端反馈、阅读和视觉计划仍需配合界面测试及人工查看。历史指令中的下一步、提交顺序、当时工具版本与批准范围不会自动重放。

## 同题对照

两边均从同一份测试代码收集，基线只替换 `apps/api/app`。每边使用新进程、独立 SQLite、临时目录和相同的迁移文件、Demo、解释器。检查导入路径和 JUnit 的用例集合，双方均无跳过或环境错误。早期缺少 Demo 和初始化库的试跑未计入。最终集合按 `classname::name` 排序，以 LF 连接再计算 SHA-256，得到 `b06b92b6cde7a478b44f7cd4dd4a35cb13babd8ebaf6aed6125ec28a10f69162`。

| 检查组 | 基线通过 | 本轮通过 |
| --- | ---: | ---: |
| 命令、权限、类型和输出边界 | 26/79 | 79/79 |
| 创建 Bot、配置、提示词与诊断 | 42/52 | 52/52 |
| 外部记忆、托管区和原始请求快照 | 11/30 | 30/30 |
| 单人和群组规划 | 34/56 | 56/56 |
| 运行绑定、Skill、MCP 和交接 | 7/45 | 45/45 |

另把同一批 256 个字符串送入 Web 的 `systemPromptError` 和 API 的 `valid_system_prompt`。重复英文、中文、表情、组合字符、带连接符的表情、不可见分隔符和换行，截取到 0、1、3,999～4,001、7,998～8,001 及 8,192 个码点。分别保留原串或在中间插入 NUL、单独的高代理项或低代理项。去重后两端均接受 50 条、拒绝 206 条，与预期一致。这项检查只覆盖校验函数。

## 逐项撤去约束

在候选版本的 16 份临时副本中各改一处，核对每个 Python 源文件，确认其余代码相同。每次只运行表中选择器，不调用外部服务、不在实际代理上改变权限。分母是该组候选版全部通过的用例数，分子是撤去约束后失败的用例数。各组有重叠，不能相加。

| 单处变化 | 选择器编号 | 失败 / 运行 |
| --- | --- | ---: |
| 将 `demo:setup` 加回运行时白名单 | 01 | 1/68 |
| 用一般真值接受联网授权 | 01 | 4/68 |
| 路径只核对最后一段 | 01、10 | 7/72 |
| 去掉共享提示词长度上限 | 01 | 4/68 |
| 允许冻结指令字段自动转型 | 01 | 3/68 |
| 让 JSON 后一个同名字段覆盖前一个 | 01、18 | 6/83 |
| 允许审批字段自动转型 | 01、18 | 3/83 |
| 去掉自动派工前的风险、审批检查 | 18、24 | 7/17 |
| 不检查文档标记出现次数 | 04 | 2/19 |
| 重建托管区时丢弃外侧文字 | 04 | 5/19 |
| 不比较 Skill 的选中摘要 | 14 | 1/6 |
| 不核对 MCP 选择回执 | 17 | 2/5 |
| 交接仍按普通会话记录输入来源 | 09 | 1/1 |
| 让行为偏好同时进入系统和用户数据 | 02 | 4/15 |
| 恢复默认的请求校验错误回显 | 28、30 | 5/37 |
| 无 JSON 决策也一律禁止原请求的安全回退 | 31、32 | 1/6 |

<details>
<summary>复现候选版和对照组的 32 个测试选择器</summary>

以下命令在已按开发文档准备依赖的隔离仓库根目录运行，编号按行从 01 开始。复现基线时保留本次提交的测试、迁移和 Demo，在另一份隔离副本中使用本页列出的基线版本的 `apps/api/app`。使用独立测试库，勿替换日常开发环境的源文件。逐条实验只抽取上表相应的选择器。

```bash
bash scripts/test-api.sh -q --tb=short \
  tests/test_instruction_policy.py \
  tests/test_agent_system_prompt.py \
  tests/test_external_memory_scan.py \
  tests/test_memory_instructions.py \
  tests/test_task_runs.py::test_legacy_run_freezes_prompt_on_first_request_and_corrupt_binding_fails \
  tests/test_task_runs.py::test_omitting_a_behavior_preference_preserves_the_permission_boundary \
  tests/test_task_runs.py::test_unreadable_run_metadata_cannot_turn_into_a_legacy_prompt \
  tests/test_task_runs.py::test_inconsistent_frozen_instructions_fail_before_launch \
  tests/test_turn_handoff.py::test_handoff_does_not_claim_the_recipients_default_skill_was_loaded \
  tests/test_skills.py::test_skill_resources_follow_project_path_rules \
  tests/test_skills.py::test_mentioning_a_resource_name_does_not_attach_its_content \
  tests/test_skills.py::test_yaml_multiline_metadata_and_only_linked_references_are_loaded \
  tests/test_skills.py::test_invalid_skill_content_is_rejected_even_with_a_fresh_digest \
  tests/test_skills.py::test_preparation_checks_selected_skill_receipt_and_role \
  tests/test_skills.py::test_snapshot_identity_digest_and_role_compatibility \
  tests/test_mcp.py::test_mcp_checks_the_frozen_connection_shape_and_binding \
  tests/test_mcp.py::test_preparation_rejects_missing_connection_or_mismatched_receipt \
  tests/test_planning.py::test_planner_cannot_turn_unapproved_or_ambiguous_output_into_work \
  tests/test_planning.py::test_plan_validator_rejects_unsafe_task_graph_files \
  tests/test_planning.py::test_invalid_llm_task_plan_records_validation_failure_before_fallback \
  tests/test_planning.py::test_llm_writer_plan_cannot_override_non_write_intent \
  tests/test_planning.py::test_valid_llm_plan_can_resolve_multiple_actions_without_rule_truncation \
  tests/test_planning.py::test_non_task_conversation_outcomes_do_not_create_tasks \
  tests/test_llm_planner.py::test_direct_planner_entry_never_persists_elevated_work \
  tests/test_llm_planner.py::test_llm_planner_creates_validated_tasks_and_plan_draft \
  tests/test_group_planning.py::test_invalid_native_group_is_atomic_and_never_substitutes_roles \
  tests/test_group_planning.py::test_planner_required_workflow_groups_use_one_valid_native_plan \
  tests/test_agent_creation.py \
  tests/test_project_command_policy.py \
  tests/test_agent_runtime_config.py::test_runtime_config_api_prompt_save_reload_or_rejection \
  tests/test_memory_snapshot_consistency.py::test_planner_fallback_preserves_the_original_memory_request \
  tests/test_llm_planner.py::test_api_planner_invalid_output_creates_no_task
```

</details>

## 提示词和重复代码

删除传递整份任务、Agent 和上下文的渲染包装，三个适配器只接收组装好的正文。对英文、包含换行和表情的中文两组正文逐个比较，6/6 份结果与旧版逐字节相同。清理规划、执行和测试中的无引用导入，保留交接与兼容路径。

把七种内置前端编辑的共同指令合并到 `instruction_builder`。对三个适配器分别比较七类编辑、三种未知目标与四种目标文案的组合，再覆盖六个角色分支和两种外部目标来源。144 份完整指令与基线逐字节一致，包含引号、换行、花括号、中文和表情。此处只比对生成文本，无模型参与。

在同一输出约束下，只切换 `planner_providers._request_data_json` 是否再次序列化 `agentSystemPrompt`。原始请求为“修复搜索结果乱序”，无工具，使用 `example` 模型名。把“请使用中文解释每一项修改及其验证范围。”重复 400 遍，用“简”右补齐至 8,000 个字符。表中数字来自组装器的 `textCharacters` 和 `managedBytes`。未设置偏好时，四条路径序列化结果均相同。

| 请求 | 去重前字符 | 去重后字符 | 减少的受管字节 |
| --- | ---: | ---: | ---: |
| OpenAI Responses | 23,170 | 15,141 | 48,029 |
| OpenAI 兼容接口 | 22,296 | 14,267 | 48,029 |
| Anthropic Messages | 23,207 | 15,178 | 48,029 |
| Claude CLI | 22,039 | 14,014 | 24,029 |

直接与基线版本比较时，Responses 与 Messages 的风险枚举还增加了 22 字符，两者净减少 8,007 字符。没有测量真实 Token、网络流量、延迟或费用。

## 为什么保留人工判断

- 逐一移除三个入口都会被发现。把 Web 桥接改成自引用或上级目录、引用不存在的根命令也会失败。单独去掉根文档的任意一节，结构检查都能通过。代码无法从 Git 差异推断用户批准了哪次删除、外发或发布，保留范围与权限约定。
- 只修改工程代码会触发变更记录检查。写入相关说明、只修改一处无关错字都可通过。维护者仍须核对说明是否反映实际变更。
- 固定同一份群组证据，篡改结构化验证状态、执行结果或输入指纹都被拒绝。仅将摘要从“本轮仅编写摘要，未运行测试”改成“本轮已运行所有测试且通过”，两种文字都能通过结构检查。真实结论仍须核对原始回执。
- 三个适配器分别带入和移除越权偏好，路径和联网限制都保持不变。移除文档自定义区会丢失用户备注，托管内容和 Claude 桥接保持不变。保留用户偏好和人工文字，不把它们当成执行权限。
- 本地 Next.js 16.4.6 生成器会修正旧标题级别。对齐安装包后重复生成不再改写文件。保留阅读适用版本说明的要求。静态检查只能验证生成区是否一致。

这些实验验证了已选约束的用途和机器判断的局限。没有验证特定自然语言措辞对真实模型行为的因果影响。

## 本地验收

`pnpm check` 与 `pnpm test` 均通过。工具 80、Web 587、API 4,134、Demo API 5，合计 **4,806 通过、42 跳过、0 失败**。其中 Agent Eval 离线回归 310/310。两个 SQLAlchemy 警告来自异常索引的反射检测。

42 条跳过中，17 条依赖独立的 `sandbox:verify`，7 条需要显式启用受管项目 Docker 测试，14 条需要真实 CLI 授权，2 条仅供手动评测，2 条依赖不同的文件系统或运行时特性。7 条受管项目 Docker 测试均已在专项中执行并通过。

早期两次试跑在源代码编辑期间触发 `evaluation_policy_changed`。第一轮也暴露了普通文本导致安全回退失效的问题。修复后先复测业务反馈 10/10，再完整重跑。最终运行开始和结束时，评测策略覆盖的 310 份源文件与 Git 暂存内容分别保持一致。上述总数只取最后一轮。

使用 Git 的实际跟踪清单与提交对象做检查。单独收集完整 API 及 CI 三组用例，1,078 条验收、2,712 条核心、386 条协作合计 4,176 条，逐项比对无遗漏、无重复。

Windows 专项通过 347 条，另有两条因文件系统和运行时能力跳过，Edge 覆盖九条协作流程。单独启用固定镜像运行 Docker 与浏览器联合验证，8/8 通过。Windows 专项、浏览器、离线反例和全量回归有交集，分开报告。
