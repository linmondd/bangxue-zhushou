"""Unified driver contract tests and flow split / player strategy regression tests."""
from contextlib import nullcontext
import inspect
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from bangxue import catalog, flow, page_guard, page_js, player
from bangxue import drivers
from bangxue.drivers import playwright_driver as pw_mod
from bangxue.drivers.base import Driver, Tab
from bangxue.drivers.playwright_driver import PlaywrightDriver, installed_system_chrome
from bangxue.drivers.webbridge import WebBridgeDriver


def setUpModule():
    env = patch.dict(os.environ, {"BANGXUE_SITE_URL": "https://learning.example.test"})
    env.start()
    unittest.addModuleCleanup(env.stop)


def _make_pw_harness(zoom=100):
    env = {"zoom": "preset", "tabs": [], "eval_error": None, "mouse_error": False,
           "token": "pw-token-1", "mouse_moves": []}
    page = Mock()
    page.url = "https://learning.example.test/course/#/play/c1?workshopId=w1"
    page.is_closed.return_value = False

    def evaluate(js, arg=None):
        if env["eval_error"] is not None:
            raise env["eval_error"]
        if isinstance(js, str) and js.startswith("(zoom)"):
            env["zoom"] = arg
            return None
        if js == "() => window.__bangxuePageToken":
            return env["token"]
        return None

    page.evaluate.side_effect = evaluate

    def move(x, y):
        if env["mouse_error"]:
            raise RuntimeError("mouse unavailable")
        env["mouse_moves"].append((x, y))

    page.mouse.move.side_effect = move
    d = PlaywrightDriver(zoom=zoom, headless=True)
    d._current_page = page
    tab = Tab("pw-target-1", page.url)
    return d, env, tab, {"page": page}


def _make_wb_harness(zoom=100):
    url = "https://learning.example.test/course/#/play/c1?workshopId=w1"
    env = {"zoom": "preset", "tabs": [Tab("wb-target-1", url)], "current_url": url,
           "eval_error": None, "mouse_error": False, "token": "wb-token-1",
           "mouse_moves": [], "commands": []}

    def cmd(action, args):
        env["commands"].append((action, args))
        if action == "list_tabs":
            if env.get("tabs_error"):
                return {"parse_error": "list failed"}
            return {"data": {"tabs": [{"tabId": t.id, "url": t.url} for t in env["tabs"]]}}
        if action == "find_tab":
            env["current_url"] = args["url"]
            return {"data": {"ok": True}}
        if action == "evaluate":
            if env.get("wb_parse_error"):
                return {"parse_error": env["wb_parse_error"]}
            code = args["code"]
            if env["eval_error"] is not None:
                return {"error": str(env["eval_error"])}
            if code == "location.href":
                return {"data": {"value": env["current_url"]}}
            if code.startswith("document.documentElement.style.zoom = "):
                env["zoom"] = json.loads(code.split("=", 1)[1].strip())
                return {"data": {"value": None}}
            if code.startswith("JSON.stringify({token:"):
                return {"data": {"value": json.dumps({"token": env["token"], "url": env["current_url"]})}}
            return {"data": {"value": None}}
        if action == "cdp":
            if env["mouse_error"] and args.get("method") == "Input.dispatchMouseEvent":
                return {"parse_error": "mouse dispatch failed"}
            if args.get("method") == "Input.dispatchMouseEvent":
                env["mouse_moves"].append((args["params"]["x"], args["params"]["y"]))
            return {"data": {"result": True}}
        return {"data": {}}

    d = WebBridgeDriver(zoom=zoom)
    d._cmd = cmd
    tab = Tab("wb-target-1", url)
    d._current = tab
    d._active_url = url
    d._owned_urls[tab.id] = tab.url
    return d, env, tab, {}


class DriverContractMixin:
    def harness(self, zoom=100):
        raise NotImplementedError

    def test_use_signature_matches_base_contract(self):
        for cls in (Driver, PlaywrightDriver, WebBridgeDriver):
            params = inspect.signature(cls.use).parameters
            self.assertIn("tab", params)
            self.assertIn("retries", params)
            self.assertIsNone(params["retries"].default)
        self.assertIsNotNone(inspect.signature(Driver.__init__))

    def test_base_initializes_ownership_fields_and_declares_contract(self):
        class Bare(Driver):
            pass
        bare = Bare()
        self.assertEqual({}, bare._owned_urls)
        self.assertEqual("", bare._active_url)
        for method in ("opened_by", "verify_record", "shutdown"):
            self.assertIn(method, Driver.__dict__)
            self.assertTrue(callable(getattr(type(self.driver_instance), method)))

    def test_use_zoom_reset_and_custom_zoom_semantics(self):
        for zoom, expected in ((100, ""), (None, ""), (0, ""), (80, "0.8")):
            with self.subTest(zoom=zoom):
                d, env, tab, _ = self.harness(zoom=zoom)
                self.assertTrue(d.use(tab, retries=2))
                self.assertEqual(expected, env["zoom"])
                self.assertEqual(tab.url, d._active_url)

    def test_use_missing_tab_returns_false(self):
        d, env, tab, ctx = self.harness()
        env["tabs"] = []
        ctx = patch.object(d, "_page", return_value=None) if isinstance(d, PlaywrightDriver) else nullcontext()
        with ctx:
            self.assertFalse(d.use(tab, retries=2))

    def test_eval_error_returns_normalized_error_dict(self):
        d, env, tab, _ = self.harness()
        d.use(tab)
        env["eval_error"] = RuntimeError("evaluate boom")
        result = d.eval("1 + 1")
        self.assertIsInstance(result, dict)
        self.assertIsInstance(result.get("error"), str)
        self.assertTrue(result["error"])
        if isinstance(d, WebBridgeDriver):
            env["eval_error"] = None
            for raw in ({"parse_error": "timeout"}, {"error": "js exception"}, {"data": None}):
                with patch.object(d, "_cmd", return_value=raw), self.subTest(raw=raw):
                    result = d.eval("1 + 1")
                    self.assertIsInstance(result, dict)
                    self.assertTrue(result.get("error"))

    def test_hover_success_true_and_failure_false_without_raising(self):
        d, env, tab, _ = self.harness()
        d.use(tab)
        self.assertIs(True, d.hover(12, 34))
        env["mouse_error"] = True
        self.assertIs(False, d.hover(12, 34))
        if isinstance(d, WebBridgeDriver):
            env["mouse_error"] = False
            env["tabs_error"] = True
            self.assertIs(False, d.hover(12, 34))

    def test_verify_record_negative_and_positive_contract(self):
        d, env, tab, ctx = self.harness()
        record = {"driver": d.name, "id": tab.id, "url": tab.url, "token": "wrong-token"}
        self.assertFalse(d.verify_record(tab, record))
        record["token"] = env["token"]
        self.assertTrue(d.verify_record(tab, record))
        bad = dict(record, url=tab.url + "#moved")
        self.assertFalse(d.verify_record(tab, bad))


class PlaywrightContractTests(DriverContractMixin, unittest.TestCase):
    def setUp(self):
        self.driver_instance = PlaywrightDriver()

    def harness(self, zoom=100):
        d, env, tab, ctx = _make_pw_harness(zoom=zoom)
        patcher = patch.object(d, "_page", return_value=ctx["page"])
        patcher.start()
        self.addCleanup(patcher.stop)
        return d, env, tab, ctx


class WebBridgeContractTests(DriverContractMixin, unittest.TestCase):
    def setUp(self):
        self.driver_instance = WebBridgeDriver()

    def harness(self, zoom=100):
        return _make_wb_harness(zoom=zoom)

    def test_shutdown_noop_does_not_close_tabs(self):
        d, env, tab, _ = self.harness()
        env["commands"].clear()
        self.assertIsNone(d.shutdown())
        self.assertFalse(any(a == "cdp" and args.get("method") == "Target.closeTarget"
                             for a, args in env["commands"]))


class DriverFactoryAndCacheTests(unittest.TestCase):
    def test_explicit_executable_path_and_timeout_passthrough(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            chrome = Path(tmp) / "chrome.exe"
            chrome.touch()
            with patch.object(drivers, "installed_windows_chrome", return_value=chrome), \
                    patch.object(drivers, "installed_system_chrome", return_value=chrome):
                custom = str(chrome) + ".custom"
                explicit = drivers.get_driver("playwright", profile_dir="p", executable_path=custom, timeout=7)
                self.assertEqual(custom, explicit.executable_path)
                self.assertEqual(7, explicit.timeout)
                self.assertEqual(7000, explicit._timeout_ms)
                explicit_none = drivers.get_driver("playwright", profile_dir="p", executable_path=None)
                self.assertIsNone(explicit_none.executable_path)
                auto_profile = drivers.get_driver("playwright", profile_dir="p")
                self.assertEqual(chrome, auto_profile.executable_path)
            wb = drivers.get_driver("webbridge", timeout=7)
            self.assertEqual(7, wb.timeout)

    def test_chromium_path_cached_and_live_file_check(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, \
                patch.dict(pw_mod._CHROMIUM_EXE_CACHE, {}, clear=True):
            fake_exe = Path(tmp) / "chrome.exe"
            fake_exe.write_text("exe", encoding="ascii")
            fake_pw = Mock()
            fake_pw.chromium.executable_path = str(fake_exe)
            sp_factory = Mock()
            sp_factory.return_value.start.return_value = fake_pw
            with patch("playwright.sync_api.sync_playwright", sp_factory), \
                    patch.object(pw_mod, "installed_system_chrome", return_value=None):
                self.assertTrue(PlaywrightDriver(profile_dir=tmp).available())
                self.assertTrue(PlaywrightDriver(profile_dir=tmp).available())
                self.assertEqual(1, sp_factory.return_value.start.call_count)
                fake_exe.unlink()
                self.assertFalse(PlaywrightDriver(profile_dir=tmp).available())
                self.assertEqual(1, sp_factory.return_value.start.call_count)


class FlowSplitCompatibilityTests(unittest.TestCase):
    def test_flow_facade_slim_and_reexports_identity(self):
        lines = Path(flow.__file__).read_text(encoding="utf-8").splitlines()
        self.assertLess(len(lines), 200)
        self.assertIs(flow.capture, catalog.capture)
        self.assertIs(flow.start, player.start)
        self.assertIs(flow.set_speed, player.set_speed)
        self.assertIs(flow.close_owned, page_guard.close_owned)
        self.assertIs(flow.detect_block, page_guard.detect_block)
        self.assertIs(flow.DETECT_BLOCK, page_js.DETECT_BLOCK)
        self.assertIs(flow.TableReadError, catalog.TableReadError)
        self.assertIs(flow.CourseListChanged, catalog.CourseListChanged)

    def test_monkeypatch_on_flow_propagates_and_restores(self):
        from bangxue import flow_common
        orig_speed = player.set_speed
        orig_url = flow_common.site_url
        with patch.object(flow, "set_speed", return_value=True), \
                patch.object(flow, "sync_done", return_value={"x"}):
            self.assertIs(player.set_speed, flow.set_speed)
            self.assertIs(flow_common.site_url, flow.site_url)
        self.assertIs(player.set_speed, orig_speed)
        self.assertIs(flow_common.site_url, orig_url)
        self.assertIs(flow_common.site_url, flow.site_url)
        old = flow.site_url
        try:
            flow.site_url = lambda path: "https://learning.example.test" + path
            self.assertEqual("https://learning.example.test/workshop/#/myworkshop/detail?id=w",
                             flow.workshop_url("w"))
        finally:
            flow.site_url = old
        self.assertIs(flow_common.site_url, flow.site_url)

    def test_detect_block_ignores_error_dict_and_guard_fails_closed(self):
        d = Mock()
        d.eval.return_value = {"error": "bridge timeout"}
        self.assertEqual("", page_guard.detect_block(d))
        with self.assertRaises(flow.TableReadError):
            page_guard._guard(d)


class _SimPlayerDriver:
    """Pure-Python player simulation for driver-independent player logic tests."""

    driver = None

    def __init__(self, mode):
        self.mode = mode
        self.kind = None
        self.rate = 1
        self.label = "1.0x" if mode != "html5" else ""
        self.ct = 5
        self.dur = 100
        self.paused = True

    def hover(self, x, y):
        return True

    def use(self, tab):
        return True

    def current_url(self):
        return "https://learning.example.test/course/#/play/c1?workshopId=w1"

    def eval(self, js):
        if js == page_js.DETECT_BLOCK:
            return ""
        if js == FIND_PLAYER_CONST:
            self.kind = "html5" if self.mode == "html5" else "vue2"
            return "ok"
        if js == "window.__playerKind || ''":
            return self.kind or ""
        if js == player.OPEN_RATE_MENU:
            return "nocur" if self.mode == "html5" else "ok"
        if js == player.PICK_2X:
            if self.mode == "vue2":
                self.rate, self.label = 2, "2.0x"
            elif self.mode == "vue2_bad_label":
                self.rate, self.label = 2, "1.0x"
            return "ok"
        if js == player.SET_HTML5_RATE:
            self.rate = 2
            return 2
        if js == player.VIDEO_CENTER_JS:
            return json.dumps({"x": 50, "y": 50})
        if js == player.SETUP:
            self.paused = False
            return self._state_json()
        if js == player.STATE:
            return self._state_json()
        return None

    def _state_json(self):
        return json.dumps({"ct": self.ct, "dur": self.dur, "rate": self.rate,
                           "label": self.label, "paused": self.paused, "prog": "10%"})


FIND_PLAYER_CONST = page_js.FIND_PLAYER


class PlayerStrategyUnitTests(unittest.TestCase):
    def test_html5_and_vue2_simulated_drivers(self):
        for mode, expected_kind in (("html5", "html5"), ("vue2", "vue2")):
            with self.subTest(mode=mode), patch.object(player.time, "sleep", return_value=None):
                d = _SimPlayerDriver(mode)
                self.assertTrue(player.probe_player(d))
                self.assertEqual(expected_kind, player.player_kind(d))
                self.assertTrue(player.set_speed(d))
                self.assertEqual(2, d.rate)
                result = player._start_player(d, Tab("p1", d.current_url()), "c1", "w1", False, lambda *_: None)
                self.assertTrue(result["ok"], result)
                self.assertEqual("unconfirmed", result["stage"])

    def test_label_mismatch_still_rejects_speed(self):
        d = _SimPlayerDriver("vue2_bad_label")
        with patch.object(player.time, "sleep", return_value=None):
            self.assertFalse(player.set_speed(d))
            result = player._start_player(d, Tab("p1", d.current_url()), "c1", "w1", False, lambda *_: None)
        self.assertEqual("rate_mismatch", result["stage"])
        self.assertFalse(result["ok"])


class _PageEvalDriver:
    driver = None

    def __init__(self, page):
        self.page = page

    def eval(self, js):
        try:
            return self.page.evaluate(js)
        except Exception as exc:
            return {"error": str(exc)[:200]}

    def hover(self, x, y):
        try:
            self.page.mouse.move(x, y)
            return True
        except Exception:
            return False


VUE2_DOM = """
<div class="current-rate" style="width:60px;height:20px">1.0x</div>
<ul style="display:none"><li>1.0x</li><li id="r2" style="width:40px;height:20px">2.0x</li></ul>
<script>
var rateState = 1;
var sourcePlayer = {
  rate: 1, _paused: true,
  play: function(){ this._paused = false; },
  paused: function(){ return this._paused; },
  getCurrentTime: function(){ return 12; },
  getDuration: function(){ return 60; },
  mute: function(){},
  muted: function(){ return true; },
  getPlaybackRate: function(){ return rateState; }
};
document.querySelector(".current-rate").onclick = function(){
  document.querySelector("ul").style.display = "block";
};
document.getElementById("r2").onclick = function(){
  rateState = 2;
  document.querySelector(".current-rate").textContent = "2.0x";
};
var rootVm = {$children: [], childData: null};
var childVm = {$children: [], innerPlayer: sourcePlayer};
rootVm.$children.push(childVm);
document.querySelector(".current-rate").__vue__ = rootVm;
</script>
"""


class PlayerDomStrategyBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise unittest.SkipTest("需要可选 Playwright 依赖")
        cls._pw_ctx = sync_playwright().start()
        kwargs = {"headless": True}
        if not Path(cls._pw_ctx.chromium.executable_path).is_file():
            chrome = installed_system_chrome()
            if not chrome:
                cls._pw_ctx.stop()
                raise unittest.SkipTest("Chromium 与系统 Chrome 均未安装")
            kwargs["executable_path"] = str(chrome)
        cls.browser = cls._pw_ctx.chromium.launch(**kwargs)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls._pw_ctx.stop()

    def _page(self, html):
        page = self.browser.new_page(viewport={"width": 800, "height": 600})
        self.addCleanup(page.close)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto("about:blank")
        page.set_content(html)
        return page, errors

    def test_pure_html5_video_without_vue(self):
        page, errors = self._page('<video id="v" style="width:640px;height:360px" muted></video>')
        d = _PageEvalDriver(page)
        with patch.object(player.time, "sleep", return_value=None):
            self.assertTrue(player.probe_player(d))
            self.assertEqual("html5", player.player_kind(d))
            self.assertTrue(player.set_speed(d))
        self.assertEqual(2, page.evaluate("document.querySelector('video').playbackRate"))
        self.assertEqual([], errors)

    def test_vue2_simulated_component_adapter(self):
        page, errors = self._page(VUE2_DOM)
        d = _PageEvalDriver(page)
        with patch.object(player.time, "sleep", return_value=None):
            self.assertTrue(player.probe_player(d))
            self.assertEqual("vue2", player.player_kind(d))
            self.assertTrue(player.set_speed(d))
        st = json.loads(page.evaluate(player.STATE))
        self.assertEqual(2, st["rate"])
        self.assertEqual("2.0x", st["label"])
        self.assertEqual([], errors)

    def test_html5_preferred_over_vue2_when_both_present(self):
        page, errors = self._page('<video style="width:640px;height:360px" muted></video>' + VUE2_DOM)
        d = _PageEvalDriver(page)
        self.assertTrue(player.probe_player(d))
        self.assertEqual("html5", player.player_kind(d))
        self.assertEqual([], errors)


if __name__ == "__main__":
    unittest.main()
