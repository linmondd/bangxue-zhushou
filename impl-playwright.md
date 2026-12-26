# Playwright 驱动

默认使用持久化资料目录的浏览器，优先复用本机已安装的 Google Chrome（Windows 与 macOS 均支持；macOS 探测 `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome` 与用户 Applications 目录），未安装系统 Chrome 时才使用 Playwright 内置 Chromium，用户首次手动登录。也可在已明确授权的浏览器中通过调试端口连接。每个页面以稳定目标标识记录创建凭据，点击、读状态和关页均回到同一目标。地址已变化或来源不明的页面不得关闭。

专用浏览器通过独立子进程启动后按 CDP 接入。`shutdown()` 在 `profile_dir` 模式下会关闭登记的自有标签、发送 CDP `Browser.close` 结束整棵专用浏览器进程树（含用户在该专用窗口里手动打开的页面），并以 `terminate`/`kill` 限时兜底；CDP 模式（无 `profile_dir`）只断开连接，不动用户的 Chrome。连接失败会回收已启动的子进程并输出最后一次连接错误摘要。

公共契约与 WebBridge 对齐：`use(tab, retries=None)` 在 `zoom=100` 或空值时把页面缩放重置为空字符串；`eval` 异常返回 `{"error": ...}`；`hover` 成功返回 `True`、失败返回 `False` 不抛异常；`verify_record` 核对目标 ID、URL 与 `window.__bangxuePageToken`。`get_driver` 透传 `executable_path` 与 `timeout`（秒，转换为 Playwright 毫秒超时用于连接、默认上下文与导航）；显式传入 `executable_path` 时不被系统 Chrome 覆盖。内置 Chromium 路径解析按 `PLAYWRIGHT_BROWSERS_PATH` 缓存，日常 `available()` 探测只做文件存在性检查。

离线测试使用模拟站点和临时资料目录。真实平台页面及登录后的学时确认另行验收。
