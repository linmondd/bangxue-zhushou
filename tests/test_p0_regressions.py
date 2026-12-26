"""P0 regressions: recapture persistence, graceful watchdog, lock timeout, MCP thread confinement, driver cleanup."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from bangxue import cli, classes, mcp_server, runner, state
from bangxue.drivers.base import Tab
from bangxue.drivers.playwright_driver import PlaywrightDriver
from bangxue.drivers.webbridge import WebBridgeDriver


class RunnerRecaptureTests(unittest.TestCase):
    def test_done_open_without_owned_tabs_persists_recapture(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            path = Path(tmp) / "class.json"
            st = state.init_state("w1", [{"cid": "c1", "title": "课程 A"}], 1)
            st.update(done=["c1"], done_open=["c1"], active=[], owned_tabs=[])
            state.save(path, st)
            rows = [{"title": "课程 A", "prog": "100%"}]
            with patch.object(classes, "read_class_table", return_value=rows):
                result, reason = runner._inspect_class(
                    Mock(), str(path), "w1", "班级 A", 1, lambda *_: None, {})
            self.assertEqual("attention", result)
            self.assertIn("重读课程表", reason)
            saved = state.load(path)
            self.assertIs(saved.get("recapture"), True)
            self.assertEqual(["c1"], saved["done_open"])


class CliWatchdogTests(unittest.TestCase):
    def test_watch_interval_rejects_non_positive_values(self):
        parser = cli.build_parser()
        for value in ("0", "-5"):
            with self.subTest(value=value), self.assertRaises(SystemExit):
                parser.parse_args(["watch", "--interval", value])
        self.assertEqual(60, parser.parse_args(["watch", "--interval", "60"]).interval)

    def test_watchdog_writes_pause_marker_before_grace_cleanup(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, \
                patch.object(cli.os, "_exit") as exit_mock:
            target = str(Path(tmp) / "task.json")
            state.save(target, {"active": ["c1"]})
            cleaned = []
            cancel = cli._watchdog(0.1, target, grace=5.0)
            try:
                deadline = time.monotonic() + 3.0
                while not state.pause_requested(target) and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(state.pause_requested(target), "超时后应写入 .pause 暂停标记")
                exit_mock.assert_not_called()
                def worker_step():
                    try:
                        if state.pause_requested(target):
                            state.check_pause(target)
                    except state.PauseRequested:
                        pass
                    finally:
                        cleaned.append("driver-and-temp-cleanup")

                worker_step()
                self.assertEqual(["driver-and-temp-cleanup"], cleaned)
            finally:
                cancel.set()
            cancel.thread.join(timeout=2)
            self.assertFalse(cancel.thread.is_alive())
            exit_mock.assert_not_called()

    def test_watchdog_force_exit_only_after_grace_expires(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, \
                patch.object(cli.os, "_exit") as exit_mock:
            target = str(Path(tmp) / "task.json")
            cancel = cli._watchdog(0.05, target, grace=0.2)
            deadline = time.monotonic() + 3.0
            while not exit_mock.called and time.monotonic() < deadline:
                time.sleep(0.02)
            cancel.set()
            self.assertTrue(state.pause_requested(target))
            exit_mock.assert_called_with(3)


class StateLockTimeoutTests(unittest.TestCase):
    def test_lock_wait_timeout_raises_with_owner_pid(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            target = str(Path(tmp) / "state.json")
            code = (
                "import os, sys, time\n"
                "from bangxue.state import acquire_lock\n"
                "lock = acquire_lock(sys.argv[1], wait=True, timeout=5)\n"
                "print('locked', os.getpid(), flush=True)\n"
                "time.sleep(15)\n"
            )
            proc = subprocess.Popen([sys.executable, "-c", code, target],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                parts = proc.stdout.readline().split()
                self.assertEqual("locked", parts[0] if parts else "")
                holder_pid = int(parts[1])
                started = time.monotonic()
                with self.assertRaises(TimeoutError) as caught:
                    state.acquire_lock(target, wait=True, timeout=0.2)
                elapsed = time.monotonic() - started
                self.assertLess(elapsed, 3.0)
                self.assertGreaterEqual(elapsed, 0.15)
                message = str(caught.exception)
                self.assertIn(".lock", message)
                self.assertIn("任务管理器", message)
                self.assertIn(str(holder_pid), message)
            finally:
                proc.kill()
                proc.communicate(timeout=10)


class McpStatusWorkerTests(unittest.TestCase):
    def test_live_status_reads_state_and_browser_on_same_worker_thread(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            path = str(Path(tmp) / "state.json")
            state.save(path, state.init_state("w1", [{"cid": "c1", "title": "A"}], 1))
            st = state.load(path)
            st["active"] = ["c1"]
            state.save(path, st)
            real_load = state.load
            tids = []

            def tracked_load(p):
                tids.append(("load", threading.get_ident()))
                return real_load(p)

            def fake_check(driver, cid, wid):
                tids.append(("check", threading.get_ident()))
                return {"prog": "42%"}

            main_tid = threading.get_ident()
            with patch.object(mcp_server.stmod, "load", side_effect=tracked_load), \
                    patch.object(mcp_server.flow, "check", side_effect=fake_check), \
                    patch.object(mcp_server, "_browser", return_value=Mock()), \
                    patch.object(mcp_server._worker, "submit", wraps=mcp_server._worker.submit) as submit:
                report = mcp_server.bangxue_status(state=path, live=True)
            self.assertEqual(1, submit.call_count)
            self.assertEqual(["load", "check"], [kind for kind, _ in tids])
            worker_tids = {tid for _, tid in tids}
            self.assertEqual(1, len(worker_tids))
            self.assertNotIn(main_tid, worker_tids)
            self.assertIn("42%", report)


class PlaywrightCleanupTests(unittest.TestCase):
    def test_connect_profile_timeout_reaps_process_and_reports_last_error(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            profile = Path(tmp)
            (profile / "DevToolsActivePort").write_text("12345\n/devtools/browser/test\n", encoding="ascii")
            d = PlaywrightDriver(profile_dir=str(profile))
            d._pw = Mock()
            d._pw.chromium.executable_path = str(profile / "chrome.exe")
            d._pw.chromium.connect_over_cdp.side_effect = RuntimeError("cdp handshake refused")
            proc = Mock()
            proc.poll.return_value = None
            proc.wait.side_effect = subprocess.TimeoutExpired("chrome", 5)
            ticks = iter([0.0, 0.1])
            with patch("bangxue.drivers.playwright_driver.subprocess.Popen", return_value=proc), \
                    patch("bangxue.drivers.playwright_driver.time.monotonic", side_effect=lambda: next(ticks, 21.0)), \
                    patch("bangxue.drivers.playwright_driver.time.sleep", return_value=None):
                with self.assertRaises(RuntimeError) as caught:
                    d._connect_profile()
            self.assertIn("cdp handshake refused", str(caught.exception))
            proc.terminate.assert_called_once()
            proc.kill.assert_called_once()
            self.assertIsNone(d._process)

    def test_shutdown_continues_when_steps_fail_and_kills_surviving_process(self):
        d = PlaywrightDriver(profile_dir="profile")
        d._context = Mock()
        d._browser = Mock()
        d._browser.new_browser_cdp_session.side_effect = RuntimeError("cdp session failed")
        d._browser.close.side_effect = RuntimeError("browser close failed")
        d._pw = Mock()
        d._pw.stop.side_effect = RuntimeError("pw stop failed")
        d._startup_tab = Mock(url="about:blank")
        d._startup_tab.is_closed.return_value = False
        d._startup_tab.close.side_effect = RuntimeError("page close failed")
        proc = Mock()
        proc.poll.return_value = None
        proc.wait.side_effect = subprocess.TimeoutExpired("chrome", 10)
        d._process = proc
        browser, pw = d._browser, d._pw
        with patch.object(d, "close_all", side_effect=RuntimeError("close_all failed")):
            d.shutdown()  # must not raise
        proc.terminate.assert_called_once()
        proc.kill.assert_called_once()
        pw.stop.assert_called_once()
        browser.close.assert_called_once()
        self.assertIsNone(d._process)
        self.assertIsNone(d._browser)
        self.assertIsNone(d._context)
        self.assertIsNone(d._pw)

    def test_shutdown_terminate_success_skips_kill(self):
        d = PlaywrightDriver(profile_dir="profile")
        proc = Mock()
        proc.poll.return_value = 0
        proc.wait.side_effect = [subprocess.TimeoutExpired("chrome", 10), 0]
        d._process = proc
        d.shutdown()
        proc.terminate.assert_called_once()
        proc.kill.assert_not_called()
        self.assertIsNone(d._process)


class WebBridgeRegressionTests(unittest.TestCase):
    def test_opened_by_handles_null_data(self):
        d = WebBridgeDriver()
        with patch.object(d, "_cmd", return_value={"data": None}):
            self.assertFalse(d.opened_by(Tab("child", "u2"), Tab("parent", "u1")))
        with patch.object(d, "_cmd", return_value={"data": {"tabs": None}}):
            self.assertFalse(d.opened_by(Tab("child", "u2"), Tab("parent", "u1")))

    def test_open_closes_new_tab_when_owned_record_fails(self):
        d = WebBridgeDriver()
        tab = Tab("new-1", "https://learning.example.test/play")

        def cmd(action, args):
            if action == "navigate":
                return {"data": {"tabId": "new-1"}}
            if action == "cdp":
                return {"data": {"result": True}}
            return {"data": {}}

        with patch.object(d, "list_tabs", return_value=[]), \
                patch.object(d, "_cmd", side_effect=cmd) as command, \
                patch.object(d, "use", return_value=True), \
                patch.object(d, "current_url", return_value=tab.url), \
                patch.object(d, "owned_record", side_effect=RuntimeError("cannot write token")):
            with self.assertRaisesRegex(RuntimeError, "cannot write token"):
                d.open(tab.url, new_tab=True)
        close_calls = [c for c in command.call_args_list
                       if c.args[0] == "cdp" and c.args[1].get("method") == "Target.closeTarget"]
        self.assertTrue(close_calls)
        self.assertEqual("new-1", close_calls[-1].args[1]["params"]["targetId"])
        self.assertNotIn("new-1", d._owned_urls)

    def test_open_fallback_close_target_when_normal_close_fails(self):
        d = WebBridgeDriver()
        tab = Tab("new-2", "https://learning.example.test/play")

        def cmd(action, args):
            if action == "navigate":
                return {"data": {"tabId": "new-2"}}
            return {"data": {}}

        with patch.object(d, "list_tabs", return_value=[]), \
                patch.object(d, "_cmd", side_effect=cmd) as command, \
                patch.object(d, "use", return_value=False), \
                patch.object(d, "owned_record", side_effect=RuntimeError("cannot write token")):
            with self.assertRaises(RuntimeError):
                d.open(tab.url, new_tab=True)
        command.assert_any_call("cdp", {"method": "Target.closeTarget", "params": {"targetId": "new-2"}})
        self.assertNotIn("new-2", d._owned_urls)

    def test_use_resets_zoom_to_empty_at_100_and_sets_zoom_otherwise(self):
        d = WebBridgeDriver(zoom=100)
        tab = Tab("t1", "https://learning.example.test/a")
        with patch.object(d, "list_tabs", return_value=[tab]), \
                patch.object(d, "_cmd", return_value={"data": {"value": tab.url}}), \
                patch.object(d, "current_url", return_value=tab.url), \
                patch.object(d, "bring_to_front", return_value=None), \
                patch.object(d, "eval", return_value=None) as ev:
            self.assertTrue(d.use(tab))
            self.assertIn('document.documentElement.style.zoom = ""', [c.args[0] for c in ev.call_args_list])
            ev.reset_mock()
            d.zoom = 80
            self.assertTrue(d.use(tab))
            self.assertIn('document.documentElement.style.zoom = "0.80"', [c.args[0] for c in ev.call_args_list])

    def test_verify_record_matches_token_and_url_for_reconnect(self):
        d = WebBridgeDriver()
        url = "https://learning.example.test/course/#/play/c1?workshopId=w1"
        tab = Tab("t9", url)
        record = {"driver": "webbridge", "id": "t9", "url": url, "token": "tok-1"}
        with patch.object(d, "use", return_value=True), \
                patch.object(d, "current_url", return_value=url), \
                patch.object(d, "eval", return_value=json.dumps({"token": "tok-1", "url": url})):
            self.assertTrue(d.verify_record(tab, record))
            self.assertIn("t9", d._owned_urls)
        with patch.object(d, "use", return_value=True), \
                patch.object(d, "current_url", return_value=url), \
                patch.object(d, "eval", return_value=json.dumps({"token": "other", "url": url})):
            self.assertFalse(d.verify_record(tab, record))


if __name__ == "__main__":
    unittest.main()
