"""Desktop crash logging, Chrome verification cleanup, build artifact naming and installer checks."""
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from bangxue import cli, panel

ROOT = Path(__file__).resolve().parents[1]


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DesktopAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.desktop = _load_module("_bangxue_desktop_test", ROOT / "packaging" / "desktop.py")

    def test_startup_exception_writes_crash_log_returns_nonzero_and_pops_dialog(self):
        d = self.desktop
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, \
                patch.dict(os.environ, {"BANGXUE_HOME": tmp}, clear=False), \
                patch.object(sys, "argv", ["帮学助手"]), \
                patch.object(panel, "main", side_effect=RuntimeError("simulated port bind conflict")), \
                patch.object(d, "_show_native_error", return_value=True) as dialog:
            os.environ.pop("BANGXUE_DISABLE_DIALOG", None)
            result = d.main()
            self.assertEqual(1, result)
            log_file = Path(tmp) / "logs" / "crash.log"
            self.assertTrue(log_file.is_file())
            text = log_file.read_text(encoding="utf-8")
            self.assertIn("Traceback (most recent call last):", text)
            self.assertIn("RuntimeError: simulated port bind conflict", text)
            self.assertIn("desktop.py", text)
            dialog.assert_called_once()
            self.assertIn(str(log_file), dialog.call_args.args[1])
            self.assertIn("simulated port bind conflict", dialog.call_args.args[1])

    def test_startup_failure_subprocess_exit_code_is_nonzero(self):
        code = (
            "import importlib.util, sys\n"
            "from bangxue import panel\n"
            "def boom(**kwargs):\n"
            "    raise OSError('simulated startup crash')\n"
            "panel.main = boom\n"
            f"spec = importlib.util.spec_from_file_location('bx_desktop_sub', {str(ROOT / 'packaging' / 'desktop.py')!r})\n"
            "m = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(m)\n"
            "sys.argv = ['desktop']\n"
            "sys.exit(m.main())\n"
        )
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            env = dict(os.environ, BANGXUE_HOME=tmp, BANGXUE_DISABLE_DIALOG="1", PYTHONUTF8="1")
            proc = subprocess.run([sys.executable, "-c", code], env=env,
                                  capture_output=True, text=True, timeout=30)
            self.assertEqual(1, proc.returncode, proc.stderr)
            text = (Path(tmp) / "logs" / "crash.log").read_text(encoding="utf-8")
            self.assertIn("Traceback (most recent call last):", text)
            self.assertIn("simulated startup crash", text)

    def test_native_dialog_uses_ctypes_messagebox_and_osascript(self):
        d = self.desktop
        with patch.dict(d.os.environ, {"BANGXUE_DISABLE_DIALOG": "0"}), \
                patch.object(d.ctypes, "windll", create=True) as windll:
            windll.user32.MessageBoxW.return_value = 1
            self.assertTrue(d._show_native_error("标题", "内容", platform_name="win32"))
            windll.user32.MessageBoxW.assert_called_once_with(None, "内容", "标题", 0x10)
        with patch.dict(d.os.environ, {"BANGXUE_DISABLE_DIALOG": "0"}), \
                patch.object(d.subprocess, "run") as run:
            self.assertTrue(d._show_native_error('标"题', '路\\径"b', platform_name="darwin"))
            argv = run.call_args.args[0]
            self.assertEqual("osascript", argv[0])
            self.assertEqual("-e", argv[1])
            self.assertIn('display dialog "路\\\\径\\"b"', argv[2])
            self.assertIn('标\\"题', argv[2])

    def test_verify_installed_chrome_public_api_and_path_check(self):
        d = self.desktop

        class StrictDriver:
            def __init__(self, exe):
                self.executable_path = str(exe) if exe else None
                self.headless = False
                self.shutdown_calls = 0

            def __getattribute__(self, name):
                if name in ("_browser", "_process"):
                    raise AssertionError(f"must not access {name}")
                return object.__getattribute__(self, name)

            def open(self, url, new_tab=True):
                return "tab"

            def eval(self, js):
                return "Installed Chrome"

            def shutdown(self):
                self.shutdown_calls += 1

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            fake_chrome = root / "chrome.exe"
            fake_chrome.write_bytes(b"MZ")
            driver = StrictDriver(fake_chrome)
            backend = Mock()
            backend.browser.return_value = driver
            with patch.object(panel, "BrowserBackend", return_value=backend):
                d.verify_installed_chrome(root)
            self.assertGreaterEqual(driver.shutdown_calls, 1)
            backend.close.assert_called_once()
            missing = StrictDriver(root / "missing-chrome.exe")
            backend2 = Mock()
            backend2.browser.return_value = missing
            with patch.object(panel, "BrowserBackend", return_value=backend2):
                with self.assertRaisesRegex(RuntimeError, "Chrome"):
                    d.verify_installed_chrome(root)
            backend2.close.assert_called_once()


class BuildDesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = _load_module("_bangxue_build_test", ROOT / "packaging" / "build_desktop.py")

    def test_dynamic_windows_arch_names(self):
        b = self.build
        with patch.object(b.platform, "machine", return_value="AMD64"), \
                patch.object(sys, "platform", "win32"):
            self.assertEqual("x64", b.windows_arch())
            self.assertEqual("Bangxue-Windows-x64.zip", b.archive_path().name)
        with patch.object(b.platform, "machine", return_value="ARM64"), \
                patch.object(sys, "platform", "win32"):
            self.assertEqual("arm64", b.windows_arch())
            self.assertEqual("Bangxue-Windows-arm64.zip", b.archive_path().name)
        with patch.object(sys, "platform", "linux"):
            self.assertEqual("Bangxue-Linux.tar.gz", b.archive_path().name)
        self.assertIn(".tar.gz", b.__doc__)

    def test_main_cleans_stale_outputs_and_builds_zip(self):
        b = self.build
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, \
                patch.object(sys, "platform", "win32"), \
                patch.object(b.platform, "machine", return_value="AMD64"), \
                patch.object(b, "OUT", Path(tmp) / "build" / "desktop"), \
                patch.object(b, "DEST", Path(tmp) / "delivery"):
            b.OUT.mkdir(parents=True)
            (b.OUT / "stale.txt").write_text("old", encoding="utf-8")
            b.DEST.mkdir(parents=True)
            (b.DEST / "Bangxue-Windows-arm64.zip").write_text("stale arm64", encoding="utf-8")
            (b.DEST / "Bangxue-Windows-x64.zip").write_text("old x64", encoding="utf-8")

            def fake_pyinstaller(argv, cwd=None, **kwargs):
                self.assertFalse((b.OUT / "stale.txt").exists(), "OUT 未在构建前清理")
                pkg = b.OUT / "帮学助手"
                pkg.mkdir(parents=True, exist_ok=True)
                (pkg / "帮学助手.exe").write_bytes(b"fake-exe")
                return subprocess.CompletedProcess(argv, 0)

            with patch.object(b.subprocess, "run", side_effect=fake_pyinstaller):
                archive = b.main()
            self.assertEqual(b.DEST / "Bangxue-Windows-x64.zip", archive)
            self.assertTrue(archive.is_file())
            self.assertFalse((b.DEST / "Bangxue-Windows-arm64.zip").exists())
            with ZipFile(archive) as zf:
                self.assertIn("帮学助手/帮学助手.exe", zf.namelist())


class InstallerAndDocsTests(unittest.TestCase):
    def test_install_ps1_temp_selfcheck_and_path_hint(self):
        raw = (ROOT / "install.ps1").read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), "含中文的 install.ps1 必须保留 UTF-8 BOM 供 Windows PowerShell 5.1 正确解析")
        text = raw.decode("utf-8-sig")
        self.assertNotIn("BrowserBackend(__name__)", text)
        self.assertIn("bangxue-check-", text)
        self.assertIn("Remove-Item -Recurse -Force $CheckDir", text)
        self.assertIn("BANGXUE_CHECK_DIR", text)
        self.assertIn("PATH", text)
        self.assertIn("$env:Path =", text)
        self.assertIn("重启终端", text)
        self.assertNotIn('"__main__"', text)

    def test_install_sh_system_chrome_switch_and_path_hint(self):
        text = (ROOT / "install.sh").read_text(encoding="utf-8")
        self.assertIn("find_system_chrome", text)
        self.assertIn("--download-chromium", text)
        self.assertIn("Google Chrome.app/Contents/MacOS/Google Chrome", text)
        self.assertIn("跳过 Playwright Chromium 下载", text)
        self.assertIn("PATH", text)
        self.assertIn("export PATH=", text)
        self.assertIn("重启终端", text)
        bash = shutil.which("bash")
        if bash:
            proc = subprocess.run([bash, "-n", str(ROOT / "install.sh")], capture_output=True, text=True)
            self.assertEqual(0, proc.returncode, proc.stderr)

    def test_install_sh_real_bash_control_flow(self):
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("需要 bash 执行 install.sh 控制流测试")

        def to_posix(p):
            out = subprocess.run(
                [bash, "-c", 'cygpath -u "$1" 2>/dev/null || printf "%s" "$1"', "_", str(p)],
                capture_output=True, text=True, check=True,
            ).stdout.strip()
            return out

        def write_lf(path, content):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode("utf-8"))
            path.chmod(0o755)

        build_dir = ROOT / "build"
        build_dir.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True, dir=str(build_dir)) as tmp:
            root = Path(tmp).resolve()
            real_python = to_posix(sys.executable)
            wrapper = (
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                'if [ "${1:-}" = "-m" ] && [ "${2:-}" = "pip" ]; then exit 0; fi\n'
                'if [ "${1:-}" = "-m" ] && [ "${2:-}" = "playwright" ]; then\n'
                '  printf "%s\\n" "playwright $*" >> "$FAKE_CALLS_LOG"\n'
                "  exit 0\n"
                "fi\n"
                'exec "$REAL_PYTHON" "$@"\n'
            )
            fake_bin = root / "fakebin"
            write_lf(fake_bin / "google-chrome", "#!/usr/bin/env bash\nexit 0\n")
            install_script = to_posix(ROOT / "install.sh")

            def run_case(label, script_args, prepend_fake_chrome, bin_already_in_path, lc_all):
                case_base = root / f"{label} home"
                case_bin = root / f"{label} bin"
                calls_log = root / f"{label}-calls.log"
                browsers_path = root / f"{label}-pw-browsers"
                write_lf(case_base / "venv" / "bin" / "python", wrapper)
                write_lf(case_base / "venv" / "bin" / "bangxue", "#!/usr/bin/env bash\necho SHIM_BANGXUE_OK\n")
                write_lf(case_base / "venv" / "bin" / "bangxue-mcp", "#!/usr/bin/env bash\necho SHIM_MCP_OK\n")
                env = dict(os.environ)
                env.update({
                    "MSYS": "winsymlinks:copy",
                    "BANGXUE_HOME": to_posix(case_base),
                    "BANGXUE_BIN_DIR": to_posix(case_bin),
                    "PLAYWRIGHT_BROWSERS_PATH": to_posix(browsers_path),
                    "REAL_PYTHON": real_python,
                    "FAKE_CALLS_LOG": to_posix(calls_log),
                    "PYTHON": real_python,
                    "LC_ALL": lc_all,
                })
                prefix_parts = []
                if prepend_fake_chrome:
                    prefix_parts.append(to_posix(fake_bin))
                if bin_already_in_path:
                    prefix_parts.append(env["BANGXUE_BIN_DIR"])
                prefix = ":".join(prefix_parts)
                argv = [bash, "-c", 'export PATH="$1:$PATH"; shift; exec bash "$@"',
                        "_", prefix or "/nonexistent-prefix", install_script, *script_args]
                proc = subprocess.run(argv, env=env, cwd=str(root), capture_output=True, text=True, timeout=60)
                self.assertEqual(0, proc.returncode, f"{label} failed:\nstdout={proc.stdout}\nstderr={proc.stderr}")
                calls = calls_log.read_text(encoding="utf-8") if calls_log.is_file() else ""
                return proc.stdout, calls

            for lc_all in ("C.UTF-8", "C"):
                with self.subTest(lc_all=lc_all, mode="auto_chrome"):
                    out_auto, calls_auto = run_case(
                        f"auto_{lc_all.replace('.', '_')}", ["--mcp"],
                        prepend_fake_chrome=True, bin_already_in_path=False, lc_all=lc_all)
                    self.assertIn("跳过 Playwright Chromium 下载", out_auto)
                    self.assertNotIn("unbound variable", out_auto + calls_auto)
                    self.assertNotIn("playwright install", calls_auto)
                    self.assertIn("不在 PATH", out_auto)
                    self.assertIn("export PATH=", out_auto)
                    self.assertIn("重启终端", out_auto)

            out_force, calls_force = run_case("force_dl", ["--mcp", "--download-chromium"],
                                              prepend_fake_chrome=True, bin_already_in_path=True, lc_all="C")
            self.assertIn("playwright install chromium", calls_force)
            self.assertNotIn("当前不在 PATH", out_force)

    def test_powershell_not_creating_dunder_main_dir(self):
        ps = shutil.which("powershell") or shutil.which("pwsh")
        if not ps or os.name != "nt":
            self.skipTest("PowerShell 仅在本机或 Windows CI 执行")
        script = r'''
$ErrorActionPreference = "Stop"
$CheckDir = Join-Path ([System.IO.Path]::GetTempPath()) ("bangxue-check-test-" + [guid]::NewGuid().ToString("N"))
$PreviousCheckDir = $env:BANGXUE_CHECK_DIR
try {
    $env:BANGXUE_CHECK_DIR = $CheckDir
    $env:BANGXUE_PYTHON = "''' + sys.executable.replace("'", "''") + r'''"
    & $env:BANGXUE_PYTHON -c "import os; print(os.path.isdir(os.environ['BANGXUE_CHECK_DIR']))"
} finally {
    if ($null -eq $PreviousCheckDir) { Remove-Item Env:BANGXUE_CHECK_DIR -ErrorAction SilentlyContinue } else { $env:BANGXUE_CHECK_DIR = $PreviousCheckDir }
    if (Test-Path $CheckDir) { Remove-Item -Recurse -Force $CheckDir -ErrorAction SilentlyContinue }
}
'''
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            proc = subprocess.run([ps, "-NoProfile", "-Command", script], cwd=tmp,
                                  capture_output=True, text=True, timeout=30)
            self.assertEqual(0, proc.returncode, proc.stderr)
            self.assertFalse((Path(tmp) / "__main__").exists())

    def test_help_grouping_and_primary_entry_consistency(self):
        help_text = cli.build_parser().format_help()
        self.assertIn("命令分组", help_text)
        self.assertIn("主推", help_text)
        self.assertIn("高级", help_text)
        self.assertIn("bangxue_agent", help_text)
        for word in ("capture", "monitor", "watch"):
            self.assertIn(word, help_text)

    def test_doctor_success_output_matches_workbuddy_doc(self):
        fake_d = Mock()
        fake_d.name = "playwright"
        fake_d.available.return_value = True
        with patch.object(cli, "get_driver", return_value=fake_d), \
                patch("bangxue.environment.check_session", return_value="authenticated"), \
                patch("sys.stdout", new_callable=io.StringIO) as out:
            cli.cmd_doctor(cli.build_parser().parse_args(["doctor"]))
            lines = out.getvalue().strip().splitlines()
        self.assertEqual(2, len(lines))
        self.assertRegex(lines[0], r"^帮学助手 .+ · Python .+ · 驱动 playwright$")
        self.assertEqual("已从平台页面确认当前会话可用", lines[1])

    def test_docs_rules_single_source_and_platform_notes(self):
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        for marker in ("bangxue_agent", "bangxue agent", "SKILL.md"):
            self.assertIn(marker, skill)
        for i in range(1, 7):
            self.assertIn(f"{i}. ", skill)
        self.assertIn("唯一核心规则源", skill)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        newbie = (ROOT / "新手使用说明.md").read_text(encoding="utf-8")
        for doc in (readme, newbie):
            self.assertIn("本地电脑", doc)
            self.assertIn("SmartScreen", doc)
            self.assertIn("Gatekeeper", doc)
            self.assertIn("SKILL.md", doc)
            self.assertIn("bangxue_agent", doc)
        workbuddy = (ROOT / "impl-workbuddy.md").read_text(encoding="utf-8")
        self.assertGreater(len(workbuddy.splitlines()), 50)
        for token in ("mcpServers", "bangxue-mcp", "bangxue doctor", "已从平台页面确认当前会话可用", "bangxue_agent"):
            self.assertIn(token, workbuddy)


if __name__ == "__main__":
    unittest.main()
