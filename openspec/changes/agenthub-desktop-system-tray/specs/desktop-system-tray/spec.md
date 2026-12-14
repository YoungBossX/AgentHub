## ADDED Requirements

### Requirement: Windows 系统托盘与后台运行
AgentHub SHALL meet the following scope. Windows 开发版和便携版在工作台成功加载后创建原生托盘图标。点击主窗口关闭按钮隐藏到托盘，后台服务保持运行。左键恢复，右键可显示、隐藏、在浏览器打开工作台或退出。

#### Scenario: Windows 系统托盘与后台运行
- **WHEN** 用户使用该功能
- **THEN** 原生窗口及托盘测试覆盖重复隐藏恢复、最小化恢复、托盘创建失败回退和真正退出。保留原有单实例、受信任工作台来源、终端释放与服务关闭逻辑，不设置开机启动。
