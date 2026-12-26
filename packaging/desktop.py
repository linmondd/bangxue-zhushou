"""Double-click launcher for the standalone local control panel."""
import ctypes
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import traceback


def crash_log_path():
    override = os.environ.get("BANGXUE_CRASH_LOG")
    if override:
        return Path(override)
    base = Path(os.environ.get("BANGXUE_HOME") or (Path.home() / ".bangxue"))
    return base / "logs" / "crash.log"


def write_crash_log():
    """Persist the active exception traceback and return the log path written."""
    text = traceback.format_exc()
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    block = f"===== {stamp} pid={os.getpid()} argv={sys.argv!r} =====\n{text}\n"
    for path in (crash_log_path(), Path(tempfile.gettempdir()) / "bangxue-crash.log"):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(block)
            return path
        except OSError:
            continue
    return crash_log_path()


def _show_native_error(title, message, platform_name=None):
    if os.environ.get("BANGXUE_DISABLE_DIALOG") == "1":
        return False
    plat = platform_name or sys.platform
    try:
        if plat == "win32":
            ctypes.windll.user32.MessageBoxW(None, message, title, 0x10)
            return True
        if plat == "darwin":
            def quote(value):
                return str(value).replace("\\", "\\\\").replace('"', '\\"')
            script = f'display dialog "{quote(message)}" with title "{quote(title)}" buttons {{"OK"}} default button "OK"'
            subprocess.run(["osascript", "-e", script], check=False, timeout=30,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
    except Exception:
        return False
    return False


def verify_installed_chrome(root):
    """Exercise the desktop browser driver with an isolated test profile via public APIs."""
    from bangxue.panel import BrowserBackend

    root = Path(root)
    with_chrome = BrowserBackend(root / "chrome-profile")
    try:
        driver = with_chrome.browser()
        chrome = driver.executable_path
        if not chrome or not Path(chrome).is_file():
            raise RuntimeError(f"未检测到可用的系统 Google Chrome 可执行文件：{chrome or '未找到'}")
        driver.headless = True
        try:
            driver.open("data:text/html,<title>Installed Chrome</title>")
            if driver.eval("document.title") != "Installed Chrome":
                raise RuntimeError("系统 Google Chrome 未能打开测试页面")
        finally:
            driver.shutdown()
    finally:
        with_chrome.close()


def _is_test_mode(argv):
    return len(argv) == 2 and argv[0] == "--test-panel"


def _run():
    from bangxue.cli import main as cli
    argv = sys.argv[1:]
    # Use a writable cache when the desktop app needs to install Chromium.
    if sys.platform == "darwin":
        cache = Path.home() / "Library" / "Caches"
    elif os.name == "nt":
        cache = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(cache / "ms-playwright"))
    if _is_test_mode(argv):
        root = Path(argv[1])
        if sys.platform == "win32":
            try:
                verify_installed_chrome(root)
            except Exception:
                (root / "browser-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
                raise
        from bangxue import panel
        panel.main(profile_dir=str(root / "profile"), root=root / "state",
                   open_browser=False,
                   ready=lambda url: (root / "url.txt").write_text(url, encoding="utf-8"))
        return 0
    if not argv or (argv[0] == "panel" and all(a in ("panel", "--background") for a in argv)):
        from bangxue import panel
        panel.main(open_browser="--background" not in argv)
        return 0
    cli(argv)
    return 0


def main():
    argv = sys.argv[1:]
    try:
        return _run()
    except Exception as exc:
        log_path = write_crash_log()
        reason = f"{type(exc).__name__}: {exc}"
        if sys.stderr is not None:
            try:
                sys.stderr.write(f"帮学助手未能启动：{reason}\n完整堆栈已写入 {log_path}\n")
            except Exception:
                pass
        if not _is_test_mode(argv):
            _show_native_error("帮学助手启动失败",
                               f"{reason[:500]}\n\n完整堆栈日志：\n{log_path}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
