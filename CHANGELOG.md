# 变更记录

## 0.4.0 — 2026-12-26

- 修复已完成页面无归属凭据时 `recapture` 标记未写入状态文件的问题。
- CLI 超时看门狗改为先写 `.pause` 暂停标记并留出收尾宽限期，期满才兜底强退；`run`/`monitor`/`watch` 退出时回收驱动；`watch --interval` 拒绝非正整数。
- 文件锁等待增加默认 30 秒超时（可配置 `timeout`），超时抛出含占用进程 PID 与排障提示的 `TimeoutError`；锁文件第 1–11 字节记录持锁 PID，第 0 字节锁位置保持兼容。
- MCP `bangxue_status(live=True)` 的状态读取与活体检查合并到同一单线程任务执行，消除竞态。
- Playwright 专用浏览器连接超时或关闭时可靠回收子进程（`terminate`/`kill` 兜底）；改用 CDP `Browser.close` 关闭专用浏览器进程树，修复 `browser.close()` 仅断开 CDP 导致每次空等 10 秒并残留 Chromium 的问题；连接失败报告最后一次错误摘要，清理步骤互相隔离异常。
- WebBridge `opened_by` 兼容 `data: null`，`open` 写入创建凭据失败时回收刚打开的新标签；`verify_record` 通过 `window.__bangxuePageToken` 与 URL 原子核验支持重连关页，并说明 URL 选择上下文的协议限制；`use` 切回 100% 时重置页面缩放。
- 驱动契约统一：`Driver` 基类补齐 `__init__`、`opened_by`、`verify_record`、`shutdown` 声明；双驱动 `use(tab, retries=None)`、`zoom=100` 缩放重置、`eval` 返回 `{"error": ...}`、`hover` 返回布尔值不抛异常、`shutdown` 语义一致（WebBridge 为无害 no-op）。`get_driver` 尊重显式 `executable_path` 并向 `PlaywrightDriver` 透传 `timeout`；内置 Chromium 路径解析结果缓存，避免每次探测重启 Playwright 运行时。
- `flow.py`（原 1035 行）拆分为 `catalog.py`、`player.py`、`page_guard.py`，JS 片段集中到 `page_js.py`，共享底层工具在 `flow_common.py`；`flow.py` 保留为兼容门面，既有导入、私有辅助函数引用与 monkeypatch 路径全部兼容。
- 播放器探测改为策略链：优先标准 HTML5 `<video>`，Vue 2 `__vue__`/`$children` 降为兜底适配器；倍速设置优先可见菜单并回读标签与速率，纯 HTML5 页面无倍速菜单时使用标准 `playbackRate` 设置并回读，标签存在但不一致时仍判 `rate_mismatch`。
- 桌面启动器增加顶层异常捕获：完整堆栈写入用户数据目录 `logs/crash.log`（默认 `~/.bangxue/logs/crash.log`），Windows 用 `MessageBoxW`、macOS 用 `osascript` 原生弹窗提示原因与日志路径并返回非零退出码；`verify_installed_chrome` 改用公共 `shutdown()`/公共属性并核对 `executable_path` 文件存在。
- 补齐 macOS 系统 Chrome 探测（`/Applications/Google Chrome.app/...` 等），`BrowserBackend` 在 Windows 与 macOS 均优先复用系统 Chrome；`install.sh` 检测到系统 Chrome 默认跳过 Chromium 下载（新增 `--download-chromium` 开关），自检改用临时目录清理。
- `install.ps1` 自检改用显式临时目录并在 `finally` 清理，不再在工作目录产生 `__main__` 目录；`install.ps1` 与 `install.sh` 末尾增加 `PATH` 检查及可执行的一行添加命令和重启终端提示；`install.sh` 中 `chrome_bin` 使用 `${chrome_bin}` 花括号界定（修复紧贴全角括号时在 `set -u` / C locale 下被并入变量名导致 `unbound variable` 的问题），并补充真实 Bash 控制流行为测试。
- `build_desktop.py` 构建前清理 `OUT` 与 `delivery/` 旧压缩产物，Windows 包名按架构动态命名 `Bangxue-Windows-{arch}.zip`（x64 / ARM64），修正 Linux `.tar.gz` docstring 说明；`smoke_desktop.py` 同步动态架构包名并隔离测试数据目录。
- 入口收敛与文档单一事实源：`SKILL.md` 明确为唯一核心规则源并主推 `bangxue agent` / MCP `bangxue_agent`；CLI `--help` 增加命令分组，`capture`/`run`/`monitor`/`watch` 等标注为高级/排障命令；充实 `impl-workbuddy.md`（MCP JSON 配置、`bangxue_agent` 操作表、`bangxue doctor` 正常输出与异常核对）；`README.md`、`新手使用说明.md` 增加豆包桌面端「本地电脑」模式前置检查、macOS Gatekeeper 与 Windows SmartScreen 首次放行说明。
- Python 最低版本统一收口为 `>=3.10`（`pyproject.toml`、`install.ps1`、`install.sh`、文档一致），版本号升至 `0.4.0`；保持核心 `dependencies = []`（新增 `-S` 无 site-packages 核心导入测试证明零强制第三方依赖）。
- `smoke_desktop.py` 重构为 `main()` 并支持 Linux `.tar.gz` 分支；退出清理改为 `terminate()` + `wait(30)` 超时后 `kill()` 兜底；`test_real_chromium_panel` 在未下载内置 Chromium 时回退系统 Chrome 执行而不是直接跳过。
- CI 门禁与发布闭环：`.github/workflows/desktop.yml` 新增 `pull_request` 与 `v*` tag 触发；pip 缓存（`setup-python`）与 macOS Playwright 浏览器缓存（`actions/cache`）；Windows 复用系统 Chrome 跳过 `playwright install chromium`；新增 macOS `install.sh --mcp` 实测并与 Windows `install.ps1 -Mcp` 对齐工作目录零残留与 PATH 提示断言；新增 `python -m build` 产包及 `Requires-Python >=3.10`、零强制依赖校验；新增敏感信息扫描必过项（`packaging/privacy_scan.py`）；第三方 Action 全部核对最新稳定 tag 并固定完整 commit SHA；macOS 打包加入 ad-hoc `codesign --force --deep --sign -`；新增 Tag 自动创建 GitHub Release、上传跨平台压缩包并生成 `SHA256SUMS.txt`；强化 `.gitignore` 防止状态/Cookie 文件入库。

## 0.3.2 — 2026-11-22

- 面板首屏显示任务进度、核验结果、排队班级和待处理事项。手动设置可展开，任务运行时可直接暂停。
- Agent 通过桌面版、CLI 或 MCP 准备环境、读取班级、按授权范围启动和恢复任务。面板显示同一份状态。
- 准备流程复用可用浏览器与学习窗口登录态。Windows 源码安装也优先使用系统 Chrome。需要本人登录或验证时，提示在学习窗口完成。
- Windows 状态读写遇到短暂文件占用时会重试，避免工作台在巡检期间丢失连接。

## 0.3.1 — 2026-11-22

- Windows 控制面板优先使用电脑上已安装的 Google Chrome，并为学习窗口使用独立资料目录。
- 浏览器组件下载失败时保留本机安装日志。
- 桌面构建从解压后的压缩包启动检查，并在 Windows 上用空浏览器缓存实际启动系统 Chrome。

## 0.3.0 — 2026-11-21

- 合并现场巡检与桌面控制面板。课程表完整分页、班级身份和完成凭据是完成任务的前提。
- 页面关闭同时核对创建来源、稳定目标标识、地址和页面凭据，来源不明页面保留。
- 支持课程包子课续播、倍速界面回读、播放结尾回验，以及一次受控的加载失败恢复。
- 旧任务进入新版时重新读取完成凭据。课程表变化且没有活动页面时自动重建清单。
- 本机平台地址通过 `bangxue site` 或控制面板配置，仓库不携带实际站点、班级或账号数据。
- 新增本地环境自检、后台浏览器回归、桌面构建验证与跨平台工作流。

## 0.2.0

- 新增桌面控制面板、按班级勾选和可选并发，以及原生应用构建流程。
- 完整读取分页课程表，核对范围、页面归属与完成证据，暂停、续跑及异常汇总复用同一套状态。
- CLI 的 run 默认持续巡检，外部定时调用改用 --once。MCP 保留单轮入口，并提供后台持续模式。

## 0.1.1 — 2026-11-20

- 删除 `scripts/` 旧脚本（与 `bangxue/` 重复且带硬编码），文档只指向唯一实现。
- 新增 `.gitignore`：状态文件、范围文件、登录态、日志一律不入库。
- 补充开源仓库说明与隐私边界；无行为变更。
- 安装包重建并在全新虚拟环境复验。

## 0.1.0 — 2026-11-20

- 首个可用版本：CLI（capture/start/status/scope/stop/resume/login/doctor/run/monitor）、
  MCP 服务、WebBridge / Playwright 双驱动、范围自动续班、进度汇总与暂停恢复。
- 一键安装：`install.sh`（macOS/Linux）、`install.ps1`（Windows）。
