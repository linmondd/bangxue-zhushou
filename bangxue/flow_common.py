"""流程共享底层工具：异常、URL 路由解析、标签查找、轮询与 JSON 读取。"""
import json, re, time
from urllib.parse import parse_qs, urlsplit

from .site_config import is_site_url, site_url

WAIT_SECONDS = 15
POLL_SECONDS = 0.2


class TableReadError(RuntimeError):
    """无法证明页面或课程表完整，调用方应保留已有状态。"""


class CourseListChanged(TableReadError):
    """平台课程清单与状态中的清单不同，需要重新建表。"""


class _WaitTimeout(TableReadError):
    pass


class BlockedPage(TableReadError):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(f"平台阻断：{reason}")


def play_url(cid, wid):
    return site_url(f"/course/#/play/{cid}?workshopId={wid}")


def detail_url(cid, wid):
    return site_url(f"/course/#/detail/{cid}?refresh=1&workshopId={wid}&enrefresh=1")


def workshop_url(wid):
    return site_url(f"/workshop/#/myworkshop/detail?id={wid}")


def _norm(s):
    s = str(s)
    for a, b in [("（", "("), ("）", ")"), ("：", ":"), ("，", ","), ("—", "-"), ("－", "-")]:
        s = s.replace(a, b)
    return "".join(s.split())


def _route(url):
    outer = urlsplit(url or "")
    if not is_site_url(url or ""):
        return "", "", {}
    fragment = urlsplit(outer.fragment)
    return outer.path.rstrip("/"), fragment.path, parse_qs(fragment.query, keep_blank_values=True)


def _course(url, wid, route):
    app, path, query = _route(url)
    match = re.fullmatch("/" + route + r"/([A-Za-z0-9_-]+)", path)
    if app == "/course" and query.get("workshopId") == [wid] and match:
        if route == "play" and "pKnowledgeId" in query:
            parents = query["pKnowledgeId"]
            return parents[0] if len(parents) == 1 and re.fullmatch(r"[A-Za-z0-9_-]+", parents[0]) else None
        return match.group(1)
    return None


def _workshop(url, wid, path="/myworkshop/detail"):
    app, fragment, params = _route(url)
    return app == "/workshop" and fragment == path and params.get("id") == [wid]


def _tabs(driver):
    tabs = driver.list_tabs()
    if tabs is None:
        raise TableReadError("无法核实浏览器标签列表")
    return tabs


def _find(driver, cid, wid, route):
    return next((t for t in _tabs(driver) if _course(t.url, wid, route) == cid), None)


def _on(driver, cid, wid, route):
    return _course(driver.current_url(), wid, route) == cid


def find_tab(driver, cid, wid, route="play"):
    t = _find(driver, cid, wid, route)
    if t and driver.use(t) and _on(driver, cid, wid, route):
        return t
    return None


def _owned(driver, tab):
    make_record = getattr(driver, "owned_record", None)
    if make_record is None:
        raise TableReadError("驱动没有提供标签创建凭据")
    return make_record(tab)


def _wait(probe, message):
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        value = probe()
        if value is not None:
            return value
        if time.monotonic() >= deadline:
            raise _WaitTimeout(message)
        time.sleep(POLL_SECONDS)


def _json(driver, js):
    raw = driver.eval(js)
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        raise TableReadError("页面数据无法解析")
    if not isinstance(data, dict) or data.get("error"):
        raise TableReadError("页面读取失败：" + str(data)[:120])
    return data
