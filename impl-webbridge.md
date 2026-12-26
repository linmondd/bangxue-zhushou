# WebBridge 驱动

通过本机 `127.0.0.1` 服务操作浏览器。仓库不记录具体平台地址。关页前核对创建来源、目标标识及当前地址，并使用 `Target.closeTarget` 按标识关闭，不使用只针对当前前台标签的通用关闭命令。页面来源无法证明时停止继续操作。

浏览器可见页面应由用户确认后使用。用户手动页面不得清理。当前实现需通过测试验证来源凭据和防误操作行为。

`verify_record` 使用创建凭据写入的 `window.__bangxuePageToken`，在同一次 `evaluate` 中原子核对 token 与 `location.href`，全部一致才重新登记归属并允许关页。协议层限制：`evaluate` 通过 `find_tab` 按 URL 选择执行上下文，当浏览器存在多个相同 URL 的标签时无法唯一选中，`use`/`verify_record` 会明确返回失败而不猜测关闭。

与 Playwright 对齐的契约：`use(tab, retries=None)` 在 `zoom=100` 或空值时执行 `document.documentElement.style.zoom = ""` 重置缩放；`eval` 遇到 `parse_error`、服务端 `error` 或空 `data` 返回 `{"error": ...}`；`hover` 失败返回 `False` 而不抛异常；`shutdown()` 是无害 no-op，不关闭用户浏览器也不关闭标签。
