# AgentHub Portable · Windows x64 · 1.0.0-rc.1

本地单用户候选版，未签名，不是公开发行或无人值守部署包。该应用只应在可信的电脑上运行；不要关闭系统防护或以管理员身份运行。

## 会话终端

进入受管项目会话，在“终端”菜单选择内嵌或独立窗口。Ctrl+反引号显示或隐藏内嵌终端，Ctrl+Shift+反引号新建，Ctrl+Alt+T 打开独立窗口。每个会话最多 6 个内嵌终端，客户端合计最多 12 个。切换会话会隐藏内嵌终端，返回后可从菜单恢复。退出客户端将结束终端进程。

每次新建均需核对起始目录，Windows PowerShell 具有当前用户权限，可访问工作树之外的文件，避免与 Bot 同时修改文件。Ctrl+K 可搜索会话、项目标识和当前任务，在会话中还能保存分屏布局扩展。“辅助工具”提供需确认的工作台截图、本机语音听写和本机 Android 模拟器入口，后两者需要现有 Windows 语音组件或默认 SDK 和设备。

## 首次启动

1. 用 PowerShell 的 `Get-FileHash -Algorithm SHA256 .\文件名.zip` 与可信渠道提供的 SHA-256 核对。校验和只能帮助发现文件变化，不能代替发布者签名。
2. 需要 Windows x64、Git for Windows（`git.exe` 可从 PATH 找到）和创建目录符号链接的权限（通常为 Windows 开发者模式）。内置 Node、Python 和依赖，无需开发仓库、全局 pnpm、全局 Node 或系统 Python。浏览器验收另需本机已安装且能正常启用沙箱的 Edge 或 Chrome。没有在全新 Windows 虚拟机验证所有系统组件组合。
3. 完整解压到固定、短、用户可写的本地 NTFS 目录，例如 `C:\Apps\AH1`。不要在压缩包里直接运行或将目录放入网盘。安装目录和用户配置路径应避免过长或含 #。运行 `AgentHub.exe`。首次启动会在个人配置目录建立独立的本地 Git 演示仓库及 SQLite，可能稍慢。
4. 默认仅监听 127.0.0.1 的 18341（API）和 18342（Web）。若占用，请退出自己的对应实例，或在单次启动环境中设置不同的 `AGENTHUB_API_PORT` 和 `AGENTHUB_WEB_PORT`。不要强行结束其他程序。应用菜单可切到浏览器、缩放或正常退出。

## 能力边界

- 可新建会话、查看实际 Git Diff 和演示前端的本地 Vite 预览。离线试用建议在没有登录外部模型的独立配置中选择前端任务，使用显式脚本回退。脚本回退会修改演示工作树，不是模型回答。静态 staging 也不代表线上部署。
- 不附带 Codex、Claude Code、模型订阅、凭证或模型额度。如需使用，需自行安装和授权外部 CLI；在启动应用前可显式设置 `CODEX_CLI_PATH` 或 `CLAUDE_CODE_CLI_PATH` 为可信本地盘上的绝对 .exe 路径。应用不会自动复制开发环境里的数据库地址、API 密钥或 .env。真实模型调用可能使用外部账户额度，须自行确认，不是本包离线验证的一部分。

## 数据、退出与回退

- 默认配置目录为 `%APPDATA%\AgentHub Portable`，不是开发仓库。SQLite 位于其下的 `workspace\apps\api\data\agenthub.sqlite3`，演示会话工作树在 `workspace\.worktrees`，界面状态另存。关闭窗口或从菜单退出后，请等本地服务退出再重新打开；同一版本和原位置可重新读取会话与 Diff。
- 这是一份免安装目录，**不是随处移动的数据盘**。首次运行后依赖链接指向已解压的程序目录。不要在原地覆盖升级、挪动目录后继续使用旧配置或直接复制数据库／工作树。版本或链接不匹配将拒绝接管已有工作区，暂无自动迁移。
- 试新版时先完整退出旧版，保留原程序和配置。将新版解压到新目录，然后在 PowerShell 从新目录执行 `.\AgentHub.exe --user-data-dir="$env:LOCALAPPDATA\AH-试用2"`，选用从未使用的空路径。这会建立**独立空配置**，不会导入历史数据；以后使用同一个参数打开。回退时退出新版，从旧程序原位置用旧启动参数重新启动。不要将个人配置上传或分享，其中可能含私人项目内容。
- 移除程序前先退出并妥善备份。仅移除解压目录不会移除上面的配置，但依赖链接会失效。保留同一份压缩包与原解压路径，需恢复运行时把相同版本重新解压到原路径。未验证跨版本数据恢复，不建议把现有配置用于新版。

## 来源与第三方声明

- 构建身份见 `resources/runtime/release.json`，运行时版本、摘要、Python wheels 和依赖清单见 `resources/runtime/third-party.json`。演示仓库的 packageManager 字段对齐内置 pnpm；预览包装器禁止自动切换和下载包管理器版本并启用离线模式。
- [Electron 45.3.4](https://releases.electronjs.org/release/v45.3.4) 原版运行时仅更名为 AgentHub.exe；许可见根目录 `LICENSE`、`LICENSES.chromium.html`。应用与压缩包没有 AgentHub 发布者签名。
- [Node.js 24.24.0 LTS](https://nodejs.org/en/blog/release/v24.24.0) 的许可见 `resources/runtime/node/LICENSE`；[pnpm 10.34.10](https://registry.npmjs.org/pnpm/-/pnpm-10.34.10.tgz) 的许可及版本信息在 `resources/runtime/node/pnpm`。
- [CPython 3.14.11 Windows embeddable x64](https://www.python.org/downloads/release/python-31411/) 附许可证 `resources/runtime/python/LICENSE.txt`，随附运行库 vcruntime140.dll 和 vcruntime140_1.dll。各 PyPI 二进制包保留 `python/Lib/site-packages/*.dist-info` 中的元数据与许可。
- Web、演示和测试依赖的原许可和包信息分别随附在运行时的 `web/node_modules`、`deps/apps/demo/node_modules` 及 `deps/node_modules`。保留各原作者权利；这份声明不授予额外的再分发许可。
