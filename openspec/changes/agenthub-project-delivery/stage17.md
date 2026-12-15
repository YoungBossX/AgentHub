# 第 17 阶段 · 本地便携版校验、并行保留与回退

开发者工具 `apps/desktop/upgrade.py` 与现有 `release.py` 共用候选包格式和运行时校验值。只接受本机存档，不下载、安装依赖或发布。需使用受信渠道独立取得的 SHA-256。同一来源的 ZIP 和校验文件不能证明发布者身份。

## 操作

在 Windows 的开发仓库根目录使用 Python 3.11 或更新版本。先完整退出旧客户端，包括托盘进程。每版选不同的、尚不存在的短路径，保留原 ZIP 和目录。以下命令使用示例路径，`$newDigest` 和 `$oldDigest` 分别为可信的 64 位十六进制 SHA-256。

```powershell
$new = @('--archive', 'D:\Releases\new.zip', '--sha256', $newDigest, '--destination', 'D:\AH\new')
python -B apps/desktop/upgrade.py prepare @new
python -B apps/desktop/upgrade.py verify @new
python -B apps/desktop/upgrade.py launch @new --confirm-unsigned
```

`prepare` 在新目录中分设 `program` 和 `profile`。旧数据留在原处，新版首次启动使用空配置。校验会检查压缩包摘要、版本元数据、Electron 与 Node 摘要、项目入口和全部已解压文件，拒绝额外文件、链接、路径别名和不一致内容。中途失败不会自动启动、删除目录或覆盖重试。

回退前完整退出新版，选择之前已通过本工具准备的旧版。回退会重新验证旧版并请求启动原配置。

```powershell
$old = @('--archive', 'D:\Releases\old.zip', '--sha256', $oldDigest, '--destination', 'D:\AH\old')
python -B apps/desktop/upgrade.py rollback @old --confirm-unsigned
```

旧版若是手工解压，请按 `apps/desktop/PORTABLE.md` 使用原路径和原参数。两版不共享数据库，工具不会把新版数据导入旧版，也不会迁移或降级旧库。启动入口仅报告校验及进程启动请求，服务是否就绪须另行验收。

## 2026-12-15 本地证据

- `python -B apps/desktop/upgrade-test.py` 通过 3 项。使用隔离目录、合成双版本 ZIP、替代运行时摘要和进程启动桩，验证旧配置保留、启动参数、拒绝重用目录、错误摘要、危险路径、演练包及已解压文件的增删改。
- `python -B apps/desktop/release-test.py` 原有组包策略 4 项通过。组包白名单包含新增的 `desktop-tools.mjs`。
- 未生成、安装、启动或发布真实候选包，未验证新 Windows 环境和跨版本数据迁移。长稳测试由总验收记录单独说明。
