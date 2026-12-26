"""Stage 4 checks: Python >=3.10, zero core deps, smoke kill cleanup, privacy scanner and CI gate config."""
import importlib.util
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock

import bangxue

ROOT = Path(__file__).resolve().parents[1]


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, str(ROOT / rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class PythonVersionAndCoreDepsTests(unittest.TestCase):
    def test_pyproject_python_310_zero_deps_and_version_match(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('requires-python = ">=3.10"', text)
        self.assertIn('version = "0.4.0"', text)
        self.assertIn("dependencies = []", text)
        self.assertNotIn('requires-python = ">=3.9"', text)
        self.assertEqual("0.4.0", bangxue.__version__)

    def test_install_scripts_require_310(self):
        ps_raw = (ROOT / "install.ps1").read_bytes()
        self.assertTrue(ps_raw.startswith(b"\xef\xbb\xbf"))
        ps = ps_raw.decode("utf-8-sig")
        self.assertIn("$Minor = 10", ps)
        self.assertIn("Python 3.10+", ps)
        self.assertNotIn("{ 9 }", ps)
        sh = (ROOT / "install.sh").read_text(encoding="utf-8")
        self.assertIn("(3, 10)", sh)
        self.assertNotIn("(3, 9)", sh)
        self.assertNotIn("3.9+", sh)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("Python 3.10+", readme)

    def test_core_modules_import_without_any_site_packages(self):
        code = (
            "import sys\n"
            f"sys.path.insert(0, {str(ROOT)!r})\n"
            "for name in ('bangxue.state', 'bangxue.flow', 'bangxue.catalog', 'bangxue.player', "
            "'bangxue.page_guard', 'bangxue.runner', 'bangxue.monitor', 'bangxue.panel', "
            "'bangxue.cli', 'bangxue.drivers'):\n"
            "    __import__(name)\n"
            "import bangxue.drivers as d\n"
            "assert 'playwright' not in sys.modules and 'mcp' not in sys.modules\n"
            "print('core stdlib-only imports OK')\n"
        )
        proc = subprocess.run([sys.executable, "-S", "-c", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("core stdlib-only imports OK", proc.stdout)


class SmokeCleanupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.smoke = _load("_bangxue_smoke_test", "packaging/smoke_desktop.py")

    def test_stop_process_terminates_and_waits(self):
        proc = Mock()
        proc.wait.return_value = 0
        self.smoke._stop_process(proc)
        proc.terminate.assert_called_once()
        proc.kill.assert_not_called()
        proc.wait.assert_called_once_with(timeout=30)

    def test_stop_process_kills_after_wait_timeout(self):
        import subprocess
        proc = Mock()
        proc.wait.side_effect = [subprocess.TimeoutExpired("gui", 30), 0]
        self.smoke._stop_process(proc)
        proc.terminate.assert_called_once()
        proc.kill.assert_called_once()
        self.assertEqual([{"timeout": 30}, {"timeout": 10}], [c.kwargs for c in proc.wait.call_args_list])

    def test_stop_process_survives_hung_kill(self):
        import subprocess
        proc = Mock()
        proc.wait.side_effect = subprocess.TimeoutExpired("gui", 30)
        self.smoke._stop_process(proc)  # must not raise
        proc.terminate.assert_called_once()
        proc.kill.assert_called_once()


class PrivacyScanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scan = _load("_bangxue_privacy_scan_test", "packaging/privacy_scan.py")

    def test_repository_passes_privacy_scan(self):
        issues, checked = self.scan.scan_repo(ROOT)
        self.assertEqual([], issues, issues)
        self.assertGreater(checked, 50)

    def test_scanner_detects_realistic_leaks(self):
        bad_samples = {
            "domain-url": "visit " + "https://" + "real-course-portal.cn" + "/play now",
            "cookie-header": "Cookie" + ": session_id=" + "abcdef0123456789" + "; Path=/",
            "private-key": "-----BEGIN " + "PRIVATE KEY-----\nMIItest",
            "jwt-token": "eyJ" + "a" * 12 + "." + "b" * 12 + "." + "c" * 12,
            "bearer-token": "Authori" + "zation: Bearer " + "tok_" + "x" * 30,
            "personal-path": "path = " + "C:\\" + "Users\\" + "realperson\\work",
        }
        for expected_rule, text in bad_samples.items():
            with self.subTest(rule=expected_rule):
                rules = {rule for rule, _ in self.scan.scan_text("demo.md", text)}
                self.assertIn(expected_rule, rules)
        posix_bad = "cwd " + "/" + "Users/" + "realperson/project"
        self.assertIn("personal-path", {r for r, _ in self.scan.scan_text("a.md", posix_bad)})
        linux_bad = "cwd " + "/" + "home/" + "realperson/project"
        self.assertIn("personal-path", {r for r, _ in self.scan.scan_text("a.md", linux_bad)})

    def test_scanner_allows_reserved_and_infra_examples(self):
        clean = (
            "https://learning.example.test/portal https://other.invalid https://example.com\n"
            "http://127.0.0.1:9222 https://github.com/linmondd/bangxue-zhushou\n"
            "placeholder " + "/path/to/venv/bin/bangxue-mcp <user>\n"
        )
        self.assertEqual([], self.scan.scan_text("clean.md", clean))

    def test_forbidden_file_names(self):
        for bad in ("bangxue_state.json", "a_scope.json", "x.pause", "x.lock", "cookies.json",
                    "site.json", "release.zip", "a.log", "folder/chrome-profile/prefs"):
            self.assertTrue(self.scan.forbidden_path(bad), bad)
        for ok in ("bangxue/state.py", "pyproject.toml", "tests/test_x.py", "packaging/privacy_scan.py"):
            self.assertEqual("", self.scan.forbidden_path(ok), ok)

    def test_scanner_cli_exits_zero(self):
        proc = subprocess.run([sys.executable, str(ROOT / "packaging" / "privacy_scan.py")],
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("Privacy scan passed", proc.stdout)


class WorkflowGateConfigTests(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / ".github" / "workflows" / "desktop.yml").read_text(encoding="utf-8")

    def test_triggers_and_permissions(self):
        self.assertIn("pull_request:", self.text)
        self.assertIn("tags: ['v*']", self.text)
        self.assertIn("workflow_dispatch:", self.text)
        self.assertIn("contents: read", self.text)
        self.assertIn("contents: write", self.text)
        self.assertIn("if: startsWith(github.ref, 'refs/tags/v')", self.text)

    def test_all_actions_pinned_to_full_commit_sha(self):
        uses_lines = [line for line in self.text.splitlines() if "uses:" in line]
        self.assertGreaterEqual(len(uses_lines), 5)
        for line in uses_lines:
            self.assertRegex(line.strip(), r"^(?:-\s+)?uses:\s+[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}(\s+#\s+v?\d+\.\d+\.\d+)?$")

    def test_gate_order_and_required_steps(self):
        desktop_part = self.text.split("\n  release:", 1)[0]
        markers = [
            "Unit tests (pytest)",
            "Privacy and sensitive-info scan",
            "Exercise Windows source installer",
            "Exercise macOS source installer",
            "Build sdist and wheel",
            "Build desktop package",
            "Smoke test desktop package",
        ]
        positions = [desktop_part.index(m) for m in markers]
        self.assertEqual(sorted(positions), positions)
        for token in ("python -m unittest discover", "python packaging/privacy_scan.py",
                      "install.ps1", "-Mcp", "install.sh", "--mcp", "python -m build",
                      "SHA256SUMS.txt", "gh release create", "gh release upload",
                      "cache: 'pip'", "actions/cache@", "actions/download-artifact@", "actions/upload-artifact@"):
            self.assertIn(token, self.text, token)
        self.assertIn("if: runner.os == 'macOS'\n        run: python -m playwright install chromium", self.text)
        build_script = (ROOT / "packaging" / "build_desktop.py").read_text(encoding="utf-8")
        self.assertIn('"codesign", "--force", "--deep", "--sign", "-"', build_script)


if __name__ == "__main__":
    unittest.main()
