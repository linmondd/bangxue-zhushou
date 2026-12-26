# 帮学助手

帮学助手是一款本机学习任务管理工具。Agent 准备环境、查找班级并运行选定的学习任务，用户在面板查看进度和待处理事项。账号、验证码和课程数据留在用户自己的电脑上，学习平台地址也仅保存在本机。

核心操作规则与安全红线以 [SKILL.md](SKILL.md) 为唯一事实源；本文只说明下载、安装与入口。

## 下载与首次放行

- [下载 Windows x64 版](https://github.com/linmondd/bangxue-zhushou/releases/latest/download/Bangxue-Windows-x64.zip)（Windows ARM64 对应 `Bangxue-Windows-arm64.zip`）
- [下载 macOS Apple 芯片版](https://github.com/linmondd/bangxue-zhushou/releases/latest/download/Bangxue-macOS-arm64.zip)
- [下载 SHA256 校验清单](https://github.com/linmondd/bangxue-zhushou/releases/latest/download/SHA256SUMS.txt)
- [查看发布记录](https://github.com/linmondd/bangxue-zhushou/releases)

完整解压后双击「帮学助手」，浏览器会打开学习工作台。

- **Windows SmartScreen 首次放行**：若出现「Windows 已保护你的电脑」，确认文件来自本项目 Releases 页后，点击「更多信息」→「仍要运行」。当前发布包未购买代码签名证书，这是系统对未签名应用的常规提示。
- **macOS Gatekeeper 首次放行**：若提示「无法验证开发者」或「已损坏/无法打开」，确认来自本项目 Releases 页并完整解压后，右键点击 `帮学助手.app` →「打开」，再在弹窗中点「打开」；也可到「系统设置 → 隐私与安全性」的安全区域点击「仍要打开」。仍被隔离时，可在终端执行 `xattr -dr com.apple.quarantine /path/to/帮学助手.app`（把路径换成实际解压路径）后重试。

已安装 Google Chrome 的 Windows 和 macOS 电脑会优先复用系统浏览器，减少浏览器组件下载。平台需要首次登录、验证码或人工完成课程时，请按工作台提示处理。运行期间保持助手运行和电脑唤醒。

## Agent 与客户端上手（主推 `bangxue agent` / MCP `bangxue_agent`）

唯一主推入口是 `bangxue agent` 或 MCP `bangxue_agent`，两者都走面板状态机。将这句话发给能在你电脑上运行程序的 Agent（支持 Skill 的客户端可同时加载 [SKILL.md](SKILL.md)）：

> 请先安装并启动 [帮学助手](https://github.com/linmondd/bangxue-zhushou/releases/latest)，优先用 `bangxue agent`（或 MCP `bangxue_agent`）按我给的平台和班级范围执行，把进度和结果显示在工作台。如果安装包、浏览器组件或 Agent 接口用不了，请自动切换到 [备用浏览器流程](https://github.com/linmondd/bangxue-zhushou/blob/main/docs/agent-browser-fallback.md)，用你已有的浏览器或电脑操作工具继续同一范围，在对话里汇报结果。两种方式都以平台课表核验是否完成，保留我手动打开的页面，需要我本人登录或验证时再提醒我。

可通过 `bangxue panel --background` 在后台启动，或者双击桌面版打开结果页。Agent 使用以下命令查询和操作同一任务：

```sh
bangxue agent prepare --url "https://learning.example.test"
bangxue agent discover
bangxue agent discover --tab "栏目名称"
bangxue agent start --tab "栏目名称" --id "从列表取得的班级编号"
bangxue agent status
bangxue agent pause
bangxue agent resume
bangxue agent retry
```

用户明确授权整个栏目时，可用 `start --tab "栏目名称" --all`。若 `login` 为 `opened`，等待本人完成登录后重跑 `prepare`，再继续原指令。若返回 `busy`，用 `status` 跟进。任务运行由本机助手维持。

桌面安装包内的可执行程序也接收同样的参数。调用 Windows 的 `帮学助手.exe` 时，在子命令前提供 `agent --output "本机结果.json" status`，即可从本机文件读取 JSON。使用 MCP 的客户端可调用主推工具 `bangxue_agent`（参数 `operation` 为 `prepare`/`discover`/`start`/`status`/`pause`/`resume`/`retry`）。

### 豆包桌面端「本地电脑」模式前置检查

把豆包接入本机任务前，按顺序确认：

1. 豆包桌面端已更新并登录，对话已进入「本地电脑」模式（云端纯对话模式不能直接操作你的浏览器和本机助手）。
2. 已授予本机执行权限：Windows 允许豆包运行终端/PowerShell 命令；macOS 在「系统设置 → 隐私与安全性」为豆包开启「辅助功能」和「屏幕录制」并按提示重启豆包。
3. 电脑保持唤醒、不锁屏，本机「帮学助手」工作台已打开（或已运行 `bangxue panel --background`），学习平台可在本机浏览器正常访问；本人完成首次登录和验证码。
4. 把上方 Agent 提示词连同平台 HTTPS 地址、授权栏目或班级发给豆包，明确让它优先调用 `bangxue agent`（或 MCP `bangxue_agent`），不要让豆包另外编写脚本与面板同时操作同一批页面。更细的步骤见 [新手使用说明](新手使用说明.md)。

### WorkBuddy 接入

WorkBuddy 优先通过 MCP 配置 `bangxue-mcp` 并调用 `bangxue_agent`；也可直接使用 CLI `bangxue agent`。MCP JSON 配置示例、`bangxue doctor` 正常输出核对与排障见 [impl-workbuddy.md](impl-workbuddy.md)。

## 源码安装与高级命令

Python 3.10+ 支持 CLI、控制面板与 MCP。macOS/Linux 运行 `bash install.sh`，Windows PowerShell 运行 `.\install.ps1`，随后执行 `bangxue panel`。MCP 安装选项为 `bash install.sh --mcp` 或 `.\install.ps1 -Mcp`。安装脚本会在目标 `bin` 目录不在 `PATH` 时打印一行 `export`（或 PowerShell）添加命令与重启终端提示。`install.sh` 检测到系统 Chrome 时默认跳过 Playwright Chromium 下载，需要独立 Chromium 时加 `--download-chromium`。

配置本机平台可运行 `bangxue site --url "https://learning.example.test"`（换成你的学习平台 HTTPS 地址）。已有 WebBridge 环境的 CLI 可复用已登录浏览器，未配置时使用专用资料目录的浏览器（优先系统 Chrome）。全局参数 `--driver`、`--zoom`、`--profile` 需放在子命令前。

`capture`、`start`、`scope`、`run`、`monitor`、`watch`、`audit`、`status`、`stop`、`resume` 属于**高级/排障命令**（见 `bangxue --help` 底部命令分组），用于直接读写状态文件、只读复核或旧脚本兼容，日常任务请改用 `bangxue agent` / `bangxue_agent`。外部定时调度旧范围任务时可用 `run --once`（默认一分钟一轮），独立复核可用 `bangxue audit --scope <范围文件>`。不要与面板同时操作同一范围。

运行期间面板按调度自动巡检并在本地日志定期写汇总，退出后再次打开应用时可从已保存任务继续。`run --max-seconds` 超时先写 `.pause` 暂停标记等待收尾，宽限期满才强退。桌面启动失败会在本机用户数据目录（默认 `~/.bangxue/logs/crash.log`）写入完整堆栈并弹窗提示。

## 验证

```sh
python -m pip install ".[playwright,mcp]" "pyinstaller>=6,<7" pytest
python -m playwright install chromium
python -m pytest tests/ -q
python -m unittest discover -s tests -v
python packaging/build_desktop.py
python packaging/smoke_desktop.py
```

[新手使用说明](新手使用说明.md) · [设计说明](docs/设计说明.md) · [隐私与安全](docs/隐私与安全.md) · [SKILL.md](SKILL.md)
