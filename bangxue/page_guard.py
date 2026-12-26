"""页面守卫：验证码/登录/限流阻断检测、临时页上下文与自有标签凭据核验关闭。"""
from contextlib import contextmanager

from .page_js import DETECT_BLOCK
from .flow_common import (
    BlockedPage,
    TableReadError,
    _tabs,
    _wait,
)


def detect_block(driver):
    """识别登录失效/验证码/4008/下架等系统级阻断，返回原因字符串或空串。"""
    try:
        result = driver.eval(DETECT_BLOCK)
        return result if isinstance(result, str) else ""
    except Exception:
        return ""


def _guard(driver):
    result = driver.eval(DETECT_BLOCK)
    if not isinstance(result, str):
        raise TableReadError("无法读取当前页面")
    if result:
        raise BlockedPage(result)


def close_owned(driver, record):
    if not isinstance(record, dict) or record.get("id") is None or not record.get("url"):
        return "unverified"
    try:
        tabs = _tabs(driver)
        tab = next((t for t in tabs if t.id == record["id"]), None)
        if tab is None:
            return "missing"
        verify_record = getattr(driver, "verify_record", None)
        if tab.url != record["url"] or (not verify_record or not verify_record(tab, record)):
            return "unverified"
        return "closed" if driver.close(tab) else "unverified"
    except Exception:
        return "unverified"


@contextmanager
def _temporary(driver, url, accepts):
    tab = driver.open(url, new_tab=True)
    blocked = False
    try:
        def ready():
            live = next((t for t in _tabs(driver) if t.id == tab.id), None)
            if live is None or not driver.use(live):
                raise TableReadError("无法核对刚打开的标签页")
            _guard(driver)
            return live if accepts(driver.current_url()) else None
        yield _wait(ready, "未进入指定的平台页面，请核对当前登录与页面范围")
    except BlockedPage:
        blocked = True
        raise
    finally:
        live = next((t for t in _tabs(driver) if t.id == tab.id), None)
        if not blocked and live and accepts(live.url):
            driver.close(live)
