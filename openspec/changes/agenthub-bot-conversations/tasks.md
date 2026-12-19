## Bot experience
- [x] 5.1 Direct auto-start and continued custom Bot conversations with isolated tests.
- [x] 5.2 Per-Bot home, personal notes, conversation history and pending work.
- [x] 5.3 Persist named rooms, membership and distinct conversations.
- [x] 5.4 Discuss, mention, quote and transfer tasks with explicit execution boundaries.

## 本地验收记录

2026-12-18，`pnpm check`、OpenSpec 严格校验、76 个前端测试文件的 525 项用例通过。后端扩大回归首次使用内存库，331 项通过，1 项因后台线程缺少 `targetlock` 表失败。改用 `pnpm test:api` 初始化独立文件库，含该用例的 13 个测试文件共 224 项通过。两批有重叠，不累加。数据库结构异常用例触发两条 SQLAlchemy 表达式索引反射警告。

| 范围 | 可复验的检查 | 结果 |
| --- | --- | --- |
| 单 Bot | `test_desktop_direct.py`、`test_native_bot_sessions.py`、`workspace-shell.test.tsx` | 默认手动。显式自动执行只创建一次运行。两套本地 CLI 协议模拟均能新建并续接同一身份。 |
| 助手主页 | `test_bot_home.py`、`bot-home.test.tsx` | 同角色助手分开查询。保存保留其他配置，旧版本编辑冲突被拒绝，点击待办定位原会话。 |
| 群聊 | `test_bot_rooms.py`、`bot-rooms.test.tsx` | 成员编辑、刷新、引用和定向答复通过。拒绝过期版本、跨群引用、停用成员、冒充助手及重复确认。 |
| 转交 | `test_confirm_transfer_same_role_preserves_task_and_start_uses_new_bot` | 未确认、原生会话绑定均被拒绝。转交后仍为原任务，零次运行，手动启动时运行记录绑定接手者。 |
| 迁移 | `test_integrity_migrations.py`、`test_session_organization.py` | 从 v1、v2 隔离文件库离线升级，核验原值及外键。归档阻止访问，确认删除会话后无所属群聊和群消息残留。 |

在 Edge 159 中挂载助手主页和群聊组件，使用项目样式、FastAPI TestClient 和独立 SQLite 库。验证保存记忆、建群、提及、引用、重新加载、改名及 390 像素宽度下的正文可见性与弹窗宽度。没有启动完整桌面客户端、迁移业务库或调用真实模型。

从仓库根复验核心用例，使用项目测试入口初始化后台线程可访问的隔离文件库。

```powershell
pnpm check
pnpm test:web
pnpm test:api -q tests/test_desktop_direct.py tests/test_native_bot_sessions.py tests/test_bot_home.py tests/test_bot_rooms.py tests/test_bot_identities.py tests/test_integrity_migrations.py tests/test_session_organization.py
openspec validate agenthub-bot-conversations --strict
```
