"""Playwright 驱动：支持两种模式
1) connect_over_cdp：连接已开调试端口的 Chrome（需 --remote-debugging-port=9222）
2) persistent：使用专用用户目录启动 Chromium（适合非技术用户，只需登录一次）
"""
import os, shutil, subprocess, sys, threading, time, uuid
from pathlib import Path
from weakref import WeakKeyDictionary
from .base import Driver, Tab


_CHROMIUM_EXE_CACHE = {}
_CHROMIUM_CACHE_LOCK = threading.Lock()


def installed_macos_chrome():
    if sys.platform != "darwin":
        return None
    candidates = [
        Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    for path in candidates:
        if path.is_file():
            return path
    found = shutil.which("google-chrome")
    return Path(found) if found else None


def installed_system_chrome():
    """Return a system Google Chrome executable across Windows, macOS and Linux, if present."""
    if sys.platform == "win32":
        return installed_windows_chrome()
    if sys.platform == "darwin":
        return installed_macos_chrome()
    for name in ("google-chrome", "google-chrome-stable"):
        found = shutil.which(name)
        if found and Path(found).is_file():
            return Path(found)
    for candidate in (Path("/usr/bin/google-chrome"), Path("/opt/google/chrome/chrome")):
        if candidate.is_file():
            return candidate
    return None


def _playwright_chromium_executable():
    """Resolve bundled Chromium path once per PLAYWRIGHT_BROWSERS_PATH and cache the path string."""
    key = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")
    with _CHROMIUM_CACHE_LOCK:
        if key in _CHROMIUM_EXE_CACHE:
            return _CHROMIUM_EXE_CACHE[key]
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    try:
        exe = pw.chromium.executable_path
    finally:
        pw.stop()
    with _CHROMIUM_CACHE_LOCK:
        _CHROMIUM_EXE_CACHE[key] = exe
    return exe


def installed_windows_chrome():
    if sys.platform != "win32":
        return None
    import winreg

    key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | view) as handle:
                    value, _ = winreg.QueryValueEx(handle, None)
            except OSError:
                continue
            if isinstance(value, str):
                path = Path(os.path.expandvars(value.strip('"')))
                if path.is_absolute() and path.name.lower() == "chrome.exe" and path.is_file():
                    return path
    for key in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        root = os.environ.get(key)
        if root:
            path = Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe"
            if path.is_file():
                return path
    return None


def _wait_exit(process, timeout):
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        return False
    except Exception:
        pass
    try:
        return process.poll() is not None
    except Exception:
        return True


def _stop_process(process, first_wait=10.0):
    """Reap a spawned browser process: bounded wait, then terminate, then kill."""
    if process is None:
        return
    if first_wait and first_wait > 0 and _wait_exit(process, first_wait):
        return
    try:
        process.terminate()
    except Exception:
        pass
    if _wait_exit(process, 5.0):
        return
    try:
        process.kill()
    except Exception:
        pass
    try:
        process.wait(timeout=5.0)
    except Exception:
        pass


class PlaywrightDriver(Driver):
    name = "playwright"

    def __init__(self, cdp_url="http://127.0.0.1:9222", profile_dir=None, headless=False, zoom=100,
                 executable_path=None, timeout=None):
        super().__init__()
        self.cdp_url = cdp_url
        self.profile_dir = profile_dir
        self.headless = headless
        self.zoom = zoom
        self.executable_path = executable_path
        self.timeout = timeout
        self._timeout_ms = int(timeout * 1000) if timeout else None
        self._pw = None
        self._browser = None
        self._context = None
        self._current_page = None
        self._target_ids = WeakKeyDictionary()
        self._owned_pages = {}
        self._startup_tab = None
        self._process = None

    def _ensure(self):
        if self._context is not None:
            return
        try:
            from playwright.sync_api import sync_playwright
        except Exception as e:
            raise RuntimeError("未安装 playwright：pip install playwright && python -m playwright install chromium") from e
        self._pw = sync_playwright().start()
        try:
            if self.profile_dir:
                self._connect_profile()
            else:
                kwargs = {"timeout": self._timeout_ms} if self._timeout_ms else {}
                self._browser = self._pw.chromium.connect_over_cdp(self.cdp_url, **kwargs)
                self._context = self._browser.contexts[0]
            if self._timeout_ms and self._context is not None:
                try:
                    self._context.set_default_timeout(self._timeout_ms)
                except Exception:
                    pass
        except Exception:
            self.shutdown()
            raise

    def _connect_profile(self):
        # Playwright-owned persistent browsers terminate with the driver, including
        # any tabs the user opens in them. Attach to a separate Chromium process.
        profile = Path(self.profile_dir).expanduser().resolve()
        profile.mkdir(parents=True, exist_ok=True)
        port_file = profile / "DevToolsActivePort"

        last_error = ["未开始连接"]

        def connect():
            try:
                lines = port_file.read_text(encoding="ascii").splitlines()
                if len(lines) < 2:
                    last_error[0] = f"DevToolsActivePort 行数不足（{len(lines)} 行）"
                    return False
                port, path = lines[0].strip(), lines[1].strip()
                if not port.isdecimal() or not path.startswith("/devtools/browser/"):
                    last_error[0] = f"DevToolsActivePort 内容无效：port={port!r}, path={path!r}"
                    return False
                endpoint = f"ws://127.0.0.1:{port}{path}"
                browser = self._pw.chromium.connect_over_cdp(endpoint, timeout=1500)
                self._browser = browser
                try:
                    self._context = browser.contexts[0]
                except Exception:
                    try:
                        browser.close()
                    except Exception:
                        pass
                    self._browser = None
                    raise
                last_error[0] = ""
                return True
            except Exception as exc:
                last_error[0] = f"{type(exc).__name__}: {str(exc)[:200]}"
                return False

        if connect():
            return
        # Distinguish our startup blank from any pre-existing/restored blank tab.
        blank = "about:blank#bangxue-" + uuid.uuid4().hex
        default_exe = self._pw.chromium.executable_path
        fallback_exe = default_exe if default_exe and Path(default_exe).is_file() else None
        executable = self.executable_path or fallback_exe or installed_system_chrome() or default_exe
        args = [str(executable), f"--user-data-dir={profile}",
                "--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1",
                "--no-first-run", "--no-default-browser-check"]
        if self.headless:
            args.append("--headless")
        if os.name != "nt" and os.getuid() == 0:
            args.append("--no-sandbox")
        detached = ({"creationflags": subprocess.DETACHED_PROCESS} if os.name == "nt"
                    else {"start_new_session": True})
        self._process = subprocess.Popen([*args, blank], stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **detached)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if connect():
                page = next((p for p in self._context.pages if p.url == blank), None)
                if page is not None:
                    page.goto("about:blank")
                    self._startup_tab = page
                return
            if self._process.poll() is not None:
                last_error[0] = f"浏览器进程提前退出（退出码 {self._process.returncode}）；{last_error[0]}"
                break
            time.sleep(.1)
        detail = last_error[0] or "20 秒内未完成连接"
        proc, self._process = self._process, None
        self._context = None
        self._browser = None
        _stop_process(proc, first_wait=0)
        raise RuntimeError(f"无法连接专用 Chromium 配置（{detail}），请核对该配置是否已被其他浏览器占用")

    def _chromium_installed(self):
        if self.executable_path is not None:
            return Path(self.executable_path).is_file()
        try:
            if self._pw is not None:
                exe = self._pw.chromium.executable_path
            else:
                exe = _playwright_chromium_executable()
            if exe and Path(exe).is_file():
                return True
        except Exception:
            pass
        return installed_system_chrome() is not None

    def available(self):
        if self._context is not None:
            return True
        if self.profile_dir:
            # 持久模式：只检查 playwright 与 chromium 是否安装，不启动浏览器
            return self._chromium_installed()
        try:
            self._ensure()
            return True
        except Exception:
            return False

    def _pages(self):
        self._ensure()
        return list(self._context.pages)

    def _tab(self, page):
        if page not in self._target_ids:
            session = self._context.new_cdp_session(page)
            try:
                self._target_ids[page] = session.send("Target.getTargetInfo")["targetInfo"]["targetId"]
            finally:
                session.detach()
        return Tab(self._target_ids[page], page.url)

    def _page(self, tab):
        return next((p for p in self._pages() if self._tab(p).id == tab.id), None)

    def list_tabs(self):
        try:
            pages = self._pages()
            if pages:
                # Pump Chromium events before reading the locally cached page collection.
                pages[0].wait_for_timeout(1)
            return [self._tab(p) for p in self._pages()]
        except Exception:
            return None

    def open(self, url, new_tab=True):
        self._ensure()
        page = self._current_page
        created = new_tab or page is None or page.is_closed()
        if created:
            page = self._context.new_page()
            self._active_url = url
        if not created and (not self.owns(self._tab(page)) or not self.current_matches()):
            raise RuntimeError("无法核实当前标签归属")
        try:
            goto_kwargs = {"wait_until": "domcontentloaded"}
            if self._timeout_ms:
                goto_kwargs["timeout"] = self._timeout_ms
            page.goto(url, **goto_kwargs)
        except Exception:
            if created:
                try:
                    page.close()
                except Exception:
                    pass
            raise
        self._current_page = page
        tab = self._tab(page)
        self._owned_pages[tab.id] = page
        self._owned_urls[tab.id] = tab.url
        return tab

    def use(self, tab, retries=None):
        attempts = 1 if retries is None else max(0, int(retries))
        for attempt in range(attempts):
            try:
                page = self._page(tab)
                if page is not None:
                    self._current_page = page
                    page.bring_to_front()
                    self._active_url = page.url
                    zoom = "" if not self.zoom or self.zoom == 100 else str(self.zoom / 100)
                    page.evaluate("(zoom) => document.documentElement.style.zoom = zoom", zoom)
                    return True
            except Exception:
                pass
            if attempt + 1 < attempts:
                time.sleep(0.1)
        return False

    def _select_current(self, url):
        if self._current_page is None or self._current_page.is_closed():
            raise RuntimeError("未能核对当前操作标签")
        if self.current_url() != url or not self.owns(self._tab(self._current_page)):
            raise RuntimeError("未能核对当前操作标签")
        self._active_url = url

    def opened_by(self, tab, parent):
        page = self._page(tab)
        opener = page.opener() if page else None
        return opener is not None and self._tab(opener).id == parent.id

    def current_url(self):
        try:
            return self._current_page.url
        except Exception:
            return None

    def eval(self, js):
        try:
            return self._current_page.evaluate(js)
        except Exception as e:
            return {"error": str(e)[:200]}

    def click(self, x, y):
        # Playwright 鼠标事件是可信事件
        self._current_page.mouse.move(x, y)
        time.sleep(0.3)
        self._current_page.mouse.click(x, y)

    def hover(self, x, y):
        try:
            self._current_page.mouse.move(x, y)
            return True
        except Exception:
            return False

    def owns(self, tab):
        page = self._owned_pages.get(tab.id)
        return page is not None and not page.is_closed() and self._page(tab) is page

    def claim_popup(self, tab, parent):
        if not super().claim_popup(tab, parent):
            return False
        self._owned_pages[tab.id] = self._page(tab)
        return True

    def owned_record(self, tab):
        record = super().owned_record(tab)
        page = self._owned_pages[tab.id]
        # A reconnected driver must prove that this is the original document.
        record["token"] = page.evaluate(
            "(token) => window.__bangxuePageToken ||= token", uuid.uuid4().hex)
        return record

    def verify_record(self, tab, record):
        if record.get("id") != tab.id or record.get("url") != tab.url:
            return False
        page = self._page(tab)
        if page is None:
            return False
        if not record.get("token"):
            return self.owns(tab)
        if record.get("driver") != self.name or page.evaluate(
                "() => window.__bangxuePageToken") != record["token"]:
            return False
        self._owned_pages[tab.id] = page
        self._owned_urls[tab.id] = tab.url
        return True

    def close(self, tab):
        try:
            page = self._page(tab)
            if not self.owns(tab) or page is None or page.url != tab.url:
                return False
            page.close()
            self._owned_urls.pop(tab.id, None)
            self._owned_pages.pop(tab.id, None)
            if self._current_page is page:
                self._current_page = None
            return True
        except Exception:
            return False

    def bring_to_front(self):
        try:
            self._current_page.bring_to_front()
        except Exception:
            pass

    def shutdown(self):
        """回收本驱动资源。

        - `profile_dir` 专用浏览器模式：关闭本驱动登记的自有标签和启动空白页，随后关闭
          整个专用浏览器进程（包括用户在该专用窗口中手动打开的页面）。专用浏览器由本驱动
          拉起，必须回收整棵进程树以释放配置目录锁与缓存句柄，避免残留后台进程。
        - CDP 连接模式（未设 `profile_dir`）：只断开调试连接，不关闭用户的 Chrome。

        每个清理步骤都有独立异常保护，单项失败不会中断后续步骤和子进程回收。
        """
        proc, self._process = self._process, None
        try:
            if self.profile_dir:
                try:
                    if self._context is not None:
                        self.close_all()
                except Exception:
                    pass
                try:
                    if self._startup_tab is not None:
                        page = self._startup_tab
                        if not page.is_closed() and page.url == "about:blank":
                            page.close()
                except Exception:
                    pass
                try:
                    if self._browser is not None:
                        session = self._browser.new_browser_cdp_session()
                        try:
                            session.send("Browser.close")
                        finally:
                            try:
                                session.detach()
                            except Exception:
                                pass
                except Exception:
                    pass
                try:
                    if self._browser is not None:
                        self._browser.close()
                except Exception:
                    pass
        finally:
            try:
                if self._pw is not None:
                    self._pw.stop()
            except Exception:
                pass
            self._pw = self._context = self._browser = self._current_page = None
            for reset in (self._target_ids.clear, self._owned_urls.clear,
                          self._owned_pages.clear):
                try:
                    reset()
                except Exception:
                    pass
            self._startup_tab = None
            _stop_process(proc, first_wait=10.0)
