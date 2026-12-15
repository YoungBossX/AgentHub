# V1 自动化、扩展工具与远程协作

## 从本机开始

通知入口在工作区首页和会话页。已读状态只保存在本浏览器，不会改变待审批、澄清、协作或重试状态。工作台可见时每 20 秒刷新。其余入口在「设置 → 其他设置」。Bot 和 Skill 可生成配置 JSON，复制前请检查提示词、说明及引用资料。导入按新名称或别名创建，默认停用，不覆盖旧条目，不带个人记忆和默认绑定。目标机器必须已有兼容的 Provider 和目标项目。

自动触发、CLI、MCP、远程主机和手机配对默认关闭。只在**启动 API 的进程环境**设置 AGENTHUB_OPERATIONS_CONFIG，值为仓库外自己控制的 JSON 文件绝对路径。限制 64 KiB，UTF-8 无 BOM，禁止把配置放在工作树、共享目录或 Bot 可修改的位置。配置与密钥不进 Git。API 进程读取系统环境，示例中的值仅供替换。新设变量后重启 API。单进程运行，不同时启动多份调度器。

只需要一种功能就只填相应的字段。以下是仅在本机记录结果的最小示例。会话 ID 从聊天页地址获取，选择未归档的内置 Demo。

~~~json
{
  "rules": {
    "daily-check": {"session":"SESSION_ID","trigger":"daily","at":"09:00"}
  }
}
~~~

与配置同目录的同名 .operations.sqlite3 保存规则暂停状态、报告、投递摘要、尝试次数和账号日计数。每个实例单独使用一个配置文件和数据目录，离线备份时另行保留这个目录。停用扩展可移除启动进程中的配置变量并重启。主业务库无新增表。自动化结果会作为系统消息写入会话。

## 每日检查和事件中继

调度器每分钟检查一次，按服务器本地时间在当天约定时间之后补跑一次，不补跑往日。只扫描会话文件浏览器准入的 Demo 源文件，识别 Python 语法错误、冲突标记、跳过测试、调试输出和待处理标记。报告只列部分定位，不代表完整构建或质量保证。暂停阻止新的执行。失败可重试，进程意外退出后旧记录需等待 10 分钟再手动重试。重试复用已写入的会话消息，外部通知仍可能重复。页面显示最近 100 条中属于当前配置的记录。

每个规则绑定一个触发类型。由受信任的**本机中继**先校验平台签名、仓库、用户和事件类型，再投递到 POST /automations/规则名/events。平台回调接收、中继托管和公网入口由操作者管理。不要把主 API 暴露到互联网。请求体最多 65536 字节。

| trigger | 中继提交的 JSON 数据 |
| --- | --- |
| issue | GitHub opened，含 issue.number、title、body，按关键词分类 |
| pr | opened、reopened 或 synchronize，含 number，附加 files 数组，各项含 patch。仅按补丁新增行做静态审查，最多 100 个文件 |
| ci | completed 且 workflow_run.conclusion 为 failure，含 workflow_run.id 和 jobs 数组，作业和步骤有 conclusion。按数组顺序定位首个失败作业和步骤 |
| webhook | text 字符串 |
| slack | event.type 为 message，含 event.text，排除 Bot 和子类型 |
| feishu | event.sender.sender_type 为 user，event.message.content 是含 text 的 JSON 字符串 |
| dingtalk | text.content 字符串，中继应排除机器人自己的通知 |

本机中继和 API 分别配置同一 AGENTHUB_RELAY_SECRET，至少 32 个随机字符。以下 Python 片段只演示请求头计算，不进行发送。delivery 取稳定、唯一的平台投递标识，重发保留同一值。时间偏差限制 300 秒。

~~~python
import hashlib, hmac, os, time
name, delivery = "issue-review", "fixture-001"
body = b'{"action":"opened","issue":{"number":1,"title":"bug"}}'
stamp = str(int(time.time()))
signed = f"{name}.{stamp}.{delivery}.".encode() + body
headers = {
    "Content-Type": "application/json",
    "X-AgentHub-Control": "local-workspace",
    "X-Timestamp": stamp,
    "X-Delivery": delivery,
    "X-Signature": hmac.new(os.environ["AGENTHUB_RELAY_SECRET"].encode(), signed, hashlib.sha256).hexdigest()
}
~~~

规则可加 notify 字段。slack、feishu、dingtalk 分别读取 AGENTHUB_SLACK_HOOK、AGENTHUB_FEISHU_HOOK、AGENTHUB_DINGTALK_HOOK。只支持内置域名的 HTTPS 机器人 Webhook，发送规则名和完成提示。需要平台额外动态签名的机器人应先通过自有中继适配。规则名请勿含机密。外部原文不进自动化记录，事件不会触发写代码的 TaskRun。

## 分析 Bot、账号与 MCP

~~~json
{
  "accounts": {
    "team": {"variable":"GEMINI_API_KEY","daily":5},
    "offline": {"daily":10}
  },
  "analysts": {
    "review": {"provider":"gemini","executable":"/opt/agenthub/bin/review","accounts":["team"],"timeout":60},
    "formatter": {"provider":"custom","executable":"/opt/agenthub/bin/text-report","args":[],"accounts":["offline"]}
  },
  "servers": {
    "docs": {"port":19121,"tools":["read_docs"]}
  }
}
~~~

- provider 支持 opencode、gemini、cursor、custom。内置预设面向非交互模式，版本差异通过固定 args 覆盖。程序须为受信任的绝对路径，能从 UTF-8 标准输入读取文本，以标准输出返回文本。Windows 不使用 .cmd 或 .bat，可指定 node.exe 并在 args 中提供本机已审核入口文件和固定参数。命令行不填密钥。输出上限 32 KiB，超时 1 至 180 秒。
- 账号 team 的值来自环境变量 AGENTHUB_ACCOUNT_team，只交给该账号配置的 variable。支持 GEMINI_API_KEY、CURSOR_API_KEY、OPENAI_API_KEY、ANTHROPIC_API_KEY、ANALYSIS_KEY。界面点击账号执行。按本地日期统计调用尝试，失败也占配额，不能用于核算 Token 或费用。
- 默认只在手动确认后执行。给规则同时添加 analyst 和 account 会授权自动发送规则摘要给对应分析程序，可能消耗额度。CLI 使用临时工作目录和精简环境，不接收工作树路径。程序仍有当前用户的 OS 权限，提示词不能实现权限隔离，只登记已在程序端禁用危险工具和写入的受信任程序。扩展分析与现有 Codex、Claude Code 写入流程分开。
- MCP 服务由管理员启动和维护。只访问 127.0.0.1 上指定端口的 /mcp，支持 Streamable HTTP 的 JSON 响应。先检查连接，再以 JSON 字符串键值对传参。只显示和调用配置白名单与服务声明 readOnlyHint 的交集。必须信任服务本身，声明无法强制服务只读。无动态脚本安装、SSE 客户端或任意 URL 输入。

## 扩展编码工具和用量

在扩展配置中为本机受信任的工具开启 `allowCode`。以下仅示范协议，需替换程序路径、参数和模型名。工具必须自行限制访问权限，临时目录不能隔离用户账户权限。不要把令牌放进参数。

~~~json
{
  "accounts": {"personal": {"daily": 5, "variable": "ANALYSIS_KEY"}},
  "analysts": {
    "writer": {
      "provider": "custom",
      "executable": "D:/Tools/trusted-writer.exe",
      "args": ["--model", "{model}"],
      "model": "example/model",
      "accounts": ["personal"],
      "allowCode": true,
      "codeFormat": "json"
    }
  }
}
~~~

1. 在 API 进程环境配置 `AGENTHUB_ACCOUNT_personal`，程序只会以 `ANALYSIS_KEY` 收到该账号值。没有凭据需求时可省略 variable。完整参数 `{model}` 替换为模型名。没有该参数时，model 仅作显示，程序使用自身默认设置。不同模型可分别登记，共用账号时共享每日次数。
2. 在已完成的 Diff 中打开「编辑完整源码 / 应用补丁」，读取文件，点「选择编码工具」。输入修改要求，选工具和账号。确认后才会将当前文件相对路径、完整草稿和要求送到本机程序，程序可能联网。不会远程转发到 host。
3. 编码请求以 UTF-8 JSON 送入标准输入，包含 path、source、instruction 和 task。source 最多 24000 字符。工具仍可接受普通分析请求的文本输入。输出上限为 32768 字节。默认 text 返回完整文件原文，不含 Markdown 围栏。json 返回如 `{"code":"更新后的完整文本","usage":{"inputTokens":42,"outputTokens":12}}`。usage 可省略。预设程序及版本须与这些输入输出约定兼容，必要时由操作者提供受信任的包装程序。
4. 核对备选内容后替换草稿，再检查差异并明确应用。生成结果不构成执行或验证成功。原稿变化后需重新核对。今日次数在启动程序前扣除，包括失败尝试。Token 数是本机当天该账号在编码响应中收到的有效报告之和，缺少报告时不估算费用。

## GitHub 协作

在具备共享 Git 历史和已识别 GitHub 远端的会话中打开 Git 面板。读取 Issue、PR 或 CI 后可带入当前聊天草稿，外部文字仅供参考，发送前需检查。对当前提交的失败运行，可读取最新尝试首批 30 个任务中的前 10 个失败任务，每个最多 5 个失败步骤名，不下载构建日志。修复草稿不会自动发送。

创建草稿 PR 需先自行推送会话分支。在 API 端使用独立的 `AGENTHUB_GITHUB_PR_TOKEN`，与只读令牌分开，示例见根目录 `.env.example`。填写目标分支、标题与说明，预览不联网。确认后核查远端分支提交再发送一次创建请求。遇到超时或返回提交不一致，先在 GitHub 核实，避免重复创建。不会推送或合并。受管外部项目快照没有原仓库的 Git 历史，请导出补丁。

## SSH、WSL 和多机接力

控制机可配置以下字段。别名使用提前登记并核对过主机密钥的 SSH 配置或已有 WSL 发行版名。路径根据控制机修改。SSH 使用批处理、严格主机密钥检查，禁止代理转发和端口转发。只接受固定 Python 模块命令和标准输入请求，不提供交互 Shell。

~~~json
{
  "hosts": {
    "build": {"platform":"linux","alias":"team-build","executable":"C:/Windows/System32/OpenSSH/ssh.exe"},
    "windows": {"platform":"windows","alias":"team-win","executable":"C:/Windows/System32/OpenSSH/ssh.exe"},
    "local-wsl": {"platform":"wsl","alias":"Ubuntu","executable":"C:/Windows/System32/wsl.exe"}
  },
  "peers": {"ui":"build","tests":"windows","review":"local-wsl"}
}
~~~

目标机要有相同版本的 AgentHub API 及可在登录环境导入 app.remote_worker 的 Python 路径。Linux、WSL 使用 python3，Windows 使用 python。目标机自身的 AGENTHUB_API_PORT 指向本机 API，默认 8000。每台目标机只登记自己负责的 Bot，例如 build 的配置如下。

~~~json
{
  "workers": {
    "ui": {"session":"DEMO_SESSION_ID","profile":"CUSTOM_BOT_PROFILE_ID","allowTasks":false}
  }
}
~~~

默认只能检查源码与查看该会话最近 4 条任务和截断 Diff。显式将 allowTasks 改为 true 后，远程任务进入指定会话现有 Bot 规划流程，仍受目标机权限约束。使用独立测试会话，分开不同主机上的文件版本。一次最多选择 6 个 Bot，同时并发最多 4 个。提交前检查选中对象，禁止在任务中另加 @。查看各主机结果后可手动加入接力草稿，编辑后再交给其他 Bot。各主机独立保存 Git 变更，不自动跨机合并。超时先检查进度，避免重复执行。

分析 Bot 也可设置 host 指向已登记主机。目标机需登记同名的本地分析程序和账号，两侧分别计数，认证值只在目标机配置。

两端都需更新到当前版本。选中主机后可先「测试连接」核对服务响应和 Bot 派单权限。会话可为内置 Demo 或已核验的受管项目。仅在两端都明确允许时，符合自动执行条件的直接单 Bot 编码任务才会排队。等待期间重新核对目标会话和指定 Bot。任务提交后，用「跟踪上次派单」按回执读取此次任务的状态与差异。回执仅在本页面保留，切换或刷新后仍可在目标会话查看记录。

## 手机扫码

1. 本机配置添加 mobile 数组，例如 {"mobile":["DEMO_SESSION_ID"]}，重启主 API。只列入允许手机读取代码和控制的会话。
2. 用已配置的 Python 环境，在 apps/api 目录单独运行 python -m app.mobile_gateway。它只监听 127.0.0.1 的 8765 端口。若主 API 改了端口，设置对应的 AGENTHUB_API_PORT。
3. 使用自己信任的 USB 回环映射或加密隧道将手机的 127.0.0.1 端口 8765 映射到电脑的同一回环端口。只转发该端口，避免转发主 API。手机和桌面本机不可信的进程都可能带来风险。
4. 在「设置 → 其他设置」选择会话生成二维码，使用可信扫码工具在手机浏览器打开。两分钟内一次有效，重新生成会撤销此前配对。扫码信息放在网址片段中，请勿截图或转发。
5. 手机授权保存在页面内存，30 分钟过期。页面显示最近 12 条进度，每条 Diff 最多 6000 个字符。发送、批准、拒绝和中断需要确认。批准前核对命令与风险，内容已变化或已过期时需重新检查。可随时在桌面撤销配对。刷新手机页面或重启 API 后需重新扫码。

手机也可以绑定已核验的受管项目会话。短暂断线后页面会恢复进度，保留未确认的输入，绝不自动重发写请求。先查看进度再决定是否重试。授权失效时清空页面上的任务、差异与输入并停止轮询。

## 验收范围

测试采用隔离 SQLite、Git、可控子进程、模拟平台和模拟主机。见 [验收记录](../openspec/changes/agenthub-remote-mobile/verification.md)。Edge 使用手机视口与内存响应，未调用真实模型、外部账号、SSH 或手机。未验证生产网络、客户端版本兼容性及跨设备连接。

后续单独授权的[真实 CLI 与本机手机链路测评](evidence/remote-mobile/live-evaluation.json) 覆盖 Codex、Claude Code 和真实回环服务。该次测评的单 Bot 计划曾需桌面手动启动。9.1 修复后，在手机确认发送给单个 Bot 的内置 Demo 前端或后端修改任务，符合原有自动执行条件时直接入队。依赖或写入锁暂未释放时，调度器会重新检查。手机会显示排队与等待状态。停用设备授权可阻止后续手机操作，已确认提交的任务需单独中断。

不会批量启动修复前的待办。只读、未建立受管快照的外部目录、平台维护或需审批的计划不适用自动派单。英文按钮或标题改字命令末尾的 in the demo app 表示作用范围。若文案本身包含这几个词，请把整段文案放在引号内。
