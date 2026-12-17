# 订单退款 · 本机示例

在同一笔订单上试一次重复申请和过期审核。使用虚构订单、内存记录和模拟角色，不连接支付服务，不需要模型账号。关闭进程后本次记录消失，重启会还原四笔示例订单。

## 启动

按[根目录快速开始](../../README.md#快速开始)完成 Node.js 和 Python 依赖安装。在仓库根目录运行以下命令，无需启动工作台或初始化数据库。

```powershell
.venv\Scripts\python.exe examples/refund/serve.py
```

macOS 或 Linux 使用 `.venv/bin/python examples/refund/serve.py`。打开 <http://127.0.0.1:5186/>，按 Ctrl+C 停止。启动器复用仓库锁定的 React 和 Vite，在临时目录构建页面，由同一个 FastAPI 进程提供页面和接口。请仅在本机运行。角色由操作人切换，服务端按传入角色校验动作，未提供用户身份认证。

## 两个窗口验收一笔退款

1. 在窗口 A 保持「客服」，选中 AH-1048 无线降噪耳机，输入 129.00，选择「退差价」并提交。此时无法再申请，累计已退为零。
2. A 切换到「财务」，另开窗口 B 也切换到「财务」。确认两边均显示 RF-1048-01。
3. A 点击「通过并模拟退款」，B 不刷新，直接点「驳回申请」。B 应提示订单已更新。刷新后两边均显示累计已退 129 元，剩余可退 570 元。
4. B 切换回客服，尝试输入 570.01，确认按钮禁用。输入 570.00 后可再次申请。审核通过后，该订单不再提供申请入口。
5. 在 AH-1047 驳回预置申请，切回客服重新提交，在历史申请里核对前一笔驳回记录。

[查看三个步骤的实拍截图](https://youngbossx.github.io/AgentHub/#refund)

## 怎样验证

从仓库根目录执行。浏览器测试使用已安装的 Edge（Windows）或 Chrome，可通过 `AGENTHUB_VALIDATION_BROWSER_CHANNEL` 选择已安装的浏览器。测试在独立端口运行，不改变手工演示中的订单。

```powershell
.venv\Scripts\python.exe -m pytest -q examples/refund
```

- [接口测试](test_refund.py)让六个并发请求争用同一订单，检查只有一笔申请成功。再并发重放相同的审核请求，检查只扣一次。覆盖非法金额、越权、旧版本、驳回重提和全额退款。
- [浏览器测试](smoke.mjs)操作桌面和窄屏页面，验证两端冲突、刷新和历史记录。[服务端](api.py)在同一把锁内校验请求编号、版本、待审状态和金额。相同编号且内容相同的请求返回最新订单，复用编号修改内容会被拒绝。
- [AgentHub 分支恢复测试](../../apps/api/tests/test_parallel_bot_groups.py)将 [amount.ts](src/amount.ts) 和 [actions.ts](src/actions.ts) 作为预设补丁送入临时内置 Demo 工作树。CLI 输出由测试模拟。调度器和 Git 实际执行，首次缺少角色模块时不修改会话，重试后验证集成提交和两个文件的内容。另一个独立测试让两个分支修改同一行，验证冲突阻断合并。联合检查面向内置 Demo，退款行为由上面两组测试负责。

在已配置 AgentHub 测试环境中，可单独运行分支恢复和冲突测试。

```powershell
Set-Location apps/api
..\..\.venv\Scripts\python.exe -m pytest -q tests/test_parallel_bot_groups.py -k "refund_module_recovery or blocked_join_never_promotes"
```
