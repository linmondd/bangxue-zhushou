# WorkBuddy 接入指南

WorkBuddy 推荐用 **MCP 的 `bangxue_agent`** 或直接运行 **`bangxue agent`** 接入本机学习任务。两者操作的是同一个面板状态机，不会各跑一套进度。核心操作与安全规则以 [SKILL.md](SKILL.md) 为唯一事实源；组件或 MCP 不可用时按 [Agent 浏览器流程](docs/agent-browser-fallback.md) 切换，切换前确认原任务已暂停或退出。

## 1. 安装与启动本机服务

任选一种方式安装并先启动面板（面板负责长期跑任务，Agent 会话退出后任务仍继续）：

- 桌面版：从 Releases 下载对应系统压缩包并完整解压，双击「帮学助手」。需要给 WorkBuddy 配 MCP 时，源码安装方式更直接（桌面版内未附带独立 `bangxue-mcp` 入口）。
- 源码安装（Python 3.10+）：
  - Windows PowerShell：`.\install.ps1 -Mcp`（默认装到 `%USERPROFILE%\.bangxue`，可用环境变量 `BANGXUE_HOME` 改目录）。
  - macOS / Linux：`bash install.sh --mcp`（默认装到 `~/.bangxue`，命令链接到 `~/.local/bin`）。
- 安装后启动面板并检查：

```sh
bangxue panel --background
bangxue site --url "https://learning.example.test"
bangxue doctor
```

把 `https://learning.example.test` 换成实际学习平台的 HTTPS 地址；它只是在文档里演示的保留示例域名，仓库不包含任何真实平台地址。首次登录在弹出的学习窗口由本人完成，或运行 `bangxue login`。

## 2. WorkBuddy MCP 配置示例

在 WorkBuddy 的 MCP / 工具服务器设置里添加 stdio 服务器（不同版本的入口名称可能是「MCP 设置」「自定义 MCP」或 JSON 导入，字段结构一致），把 `command` 改成你机器上 `bangxue-mcp` 可执行文件的绝对路径：

```json
{
  "mcpServers": {
    "bangxue": {
      "command": "/path/to/bangxue/venv/bin/bangxue-mcp",
      "args": [],
      "env": {
        "BANGXUE_SITE_URL": "https://learning.example.test"
      }
    }
  }
}
```

说明：

- 上面的 `/path/to/bangxue/...` 是路径占位示意，请换成实际绝对路径（默认安装根目录 `~/.bangxue` 下的 `venv/bin/bangxue-mcp`）。公开分享配置时请隐藏自己的本机用户名目录。
- Windows 路径示例（JSON 中反斜杠需双写，或用正斜杠）：`"command": "C:\\path\\to\\.bangxue\\venv\\Scripts\\bangxue-mcp.exe"`，即 `$BANGXUE_HOME\venv\Scripts\bangxue-mcp.exe`；也可以指向 `bin` 下的 `bangxue-mcp.cmd` 包装脚本（Windows 下若客户端要求 `.exe` 或拒绝 `.cmd`，用 `venv\Scripts\bangxue-mcp.exe` 最稳）。
- 查询本机准确路径：
  - macOS / Linux：`command -v bangxue-mcp` 或 `ls "$HOME/.bangxue/venv/bin/bangxue-mcp"`（写配置建议填 `~/.bangxue/venv/bin/bangxue-mcp` 的实际绝对路径，避免客户端 PATH 不含 `~/.local/bin`）。
  - Windows PowerShell：`(Join-Path $env:USERPROFILE '.bangxue\venv\Scripts\bangxue-mcp.exe')`（若设置了 `BANGXUE_HOME`，把 `$env:USERPROFILE` 换成 `$env:BANGXUE_HOME`）。
- `env.BANGXUE_SITE_URL` 可选：已执行 `bangxue site --url ...` 保存本机平台地址时可以省略；写了则优先用该环境变量。
- 修改 MCP 配置后在 WorkBuddy 里重启/重连该 MCP 服务器；确认工具列表里出现 `bangxue_agent`。

## 3. 用 `bangxue_agent` 跑任务（MCP 主推工具）

`bangxue_agent` 参数：`operation`（必填）、`url`、`tab`、`ids`、`all_classes`、`concurrency`。

| 步骤 | `operation` | 其它参数示例 | 预期返回 |
| --- | --- | --- | --- |
| 准备环境与登录检查 | `prepare` | `url: "https://learning.example.test"`（可选，未配置平台地址时传） | `login: "authenticated"` 表示已登录；`login: "opened"` 表示已打开登录窗口，等本人登录后重试 |
| 查栏目 | `discover` | 不传 `tab` | `tabs` 为可选栏目列表 |
| 查班级 | `discover` | `tab: "<栏目名>"` | `catalog` 为 `[{wid, title}, ...]` |
| 启动已授权范围 | `start` | `tab: "<栏目名>"`, `ids: ["<wid1>"]`, `concurrency: 1`；整栏目明确授权用 `all_classes: true` | 返回任务状态；Agent 退出后面板仍继续执行 |
| 查进度 | `status` | 无 | 当前任务、班级与课程状态、待处理原因 |
| 暂停 / 继续 / 重试 | `pause` / `resume` / `retry` | 无 | 对应阶段状态；`retry` 只重试待处理任务 |

让 WorkBuddy 直接用自然语言按 `prepare → discover → 用户确认范围 → start → status` 的顺序调用即可。`bangxue_capture`、`bangxue_start`、`bangxue_monitor`、`bangxue_run` 等其它 MCP 工具属于高级/排障接口，日常不要和 `bangxue_agent` 混用同一批任务。

## 4. CLI 备用接入方式

WorkBuddy 若只方便跑终端命令而不方便配 MCP，先确保面板已启动（桌面版运行中或 `bangxue panel --background`），再执行：

```sh
bangxue agent prepare --url "https://learning.example.test"
bangxue agent discover --tab "<栏目名>"
bangxue agent start --tab "<栏目名>" --id "<班级编号>" --concurrency 1
bangxue agent status
```

stdout 是 JSON；若 WorkBuddy 读取标准输出不方便（尤其 Windows windowed 桌面版 `帮学助手.exe`），加 `--output` 写文件再读：

```powershell
& "C:\path\to\帮学助手.exe" agent --output "C:\path\to\result.json" status
```

全局参数 `--driver`、`--zoom`、`--profile` 放在子命令之前，例如 `bangxue --driver playwright --profile "<资料目录>" doctor`。不要让 WorkBuddy 额外写 Playwright/脚本去点同一浏览器的同一批课程页面，避免与面板状态机抢锁或关错页。

## 5. `bangxue doctor` 正常输出怎么核对

前置条件：平台地址已配置（`bangxue site --url ...`、环境变量 `BANGXUE_SITE_URL` 或面板里已保存），并且本机已有可用浏览器/已登录会话。在 WorkBuddy 终端里执行 `bangxue doctor`（如用 `install.ps1` 且 `bin` 未加 PATH，可先执行安装脚本末尾给出的 `$env:Path` 命令，或调用完整路径 `& "$env:USERPROFILE\.bangxue\bin\bangxue.cmd" doctor`）。

正常结果要同时满足两条：

1. 命令退出码为 `0`（PowerShell 检查 `$LASTEXITCODE`，bash 检查 `$?`）。
2. 输出两行，格式如下（版本号、Python 小版本号和驱动名随本机环境变化，驱动为 `playwright` 或 `webbridge` 都正常）：

```text
帮学助手 0.4.0 · Python 3.12.10 · 驱动 playwright
已从平台页面确认当前会话可用
```

第一行核对前缀 `帮学助手 ` 和 ` · Python `、` · 驱动 `；第二行必须是 `已从平台页面确认当前会话可用`。这代表驱动可用且平台页面确认当前会话已登录，但**不代表真实课程页已完成验收**，首次正式跑仍要按 `SKILL.md` 核对起播与课表进度。

常见非零退出与处理：

- `尚未配置学习平台地址` / `请先在面板保存学习平台地址`：先执行 `bangxue site --url "<你的 HTTPS 平台地址>"` 或给 WorkBuddy 配置环境变量 `BANGXUE_SITE_URL`。
- `驱动未就绪`：运行安装脚本（Windows `.\install.ps1 -Mcp`，macOS/Linux `bash install.sh --mcp`），或在面板「手动设置」点「安装 / 修复组件」。
- `平台要求登录，请运行 bangxue login`：在终端运行 `bangxue login` 并在打开的窗口由本人登录，登录完成后重跑 `bangxue doctor`。
- `驱动可用，暂未确认登录`：页面尚在加载或不在平台门户页，稍后重跑 `doctor`，或在面板点「打开登录窗口」「检查登录」。
- 等待文件锁超时（`TimeoutError`，含 PID）：按提示检查是否还有 `bangxue` / `帮学助手` 进程在运行，不要直接删状态文件。

CLI 和 MCP 协议已通过隔离测试。真实 WorkBuddy 客户端与本平台完整验收仍需在目标电脑上单独执行。
