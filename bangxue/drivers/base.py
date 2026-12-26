"""驱动抽象：所有浏览器驱动实现同一接口，流程层不关心底层是 WebBridge / Playwright / 其它。"""

class Tab:
    def __init__(self, id, url):
        self.id = id
        self.url = url
    def __repr__(self):
        return f"Tab({self.id}, {self.url[-40:]})"

class Driver:
    """浏览器驱动公共契约。

    约定摘要：
    - `use(tab, retries=None)` 返回布尔值；`zoom` 为 100 或 falsy 时把页面缩放重置为 `""`。
    - `eval(js)` 执行失败返回 `{"error": ...}`，不向流程层抛普通求值异常。
    - `hover(x, y)` 成功返回 `True`，失败返回 `False`（统一不抛异常）。
    - `opened_by` / `verify_record` / `close` 未核实来源时返回 `False`，绝不猜测。
    - `shutdown()` 回收驱动资源；不持有浏览器进程的驱动实现无害 no-op。
    """
    name = "base"

    def __init__(self):
        self._owned_urls = {}
        self._active_url = ""

    def available(self):
        """当前环境是否可用（依赖是否装好、服务是否在线）。"""
        raise NotImplementedError

    def list_tabs(self):
        """返回 [Tab]；查询失败返回 None（区别于空列表）。"""
        raise NotImplementedError

    def open(self, url, new_tab=True):
        """打开 URL，返回 Tab。"""
        raise NotImplementedError

    def use(self, tab, retries=None):
        """把 tab 设为当前操作目标，返回是否成功（失败不猜）。"""
        raise NotImplementedError

    def opened_by(self, tab, parent):
        """判断 tab 是否由 parent 本次点击打开。"""
        raise NotImplementedError

    def verify_record(self, tab, record):
        """核对标签与创建凭据记录是否一致（支持重连后的归属核验）。"""
        raise NotImplementedError

    def shutdown(self):
        """释放驱动资源；无独立资源的驱动执行无害 no-op。"""
        raise NotImplementedError

    def current_url(self):
        raise NotImplementedError

    def eval(self, js):
        raise NotImplementedError

    def click(self, x, y):
        """可信鼠标点击。"""
        raise NotImplementedError

    def hover(self, x, y):
        """移动鼠标（唤出播放器控制栏），不点击；成功 True，失败 False，不抛异常。"""
        raise NotImplementedError

    def owns(self, tab):
        return tab.id in self._owned_urls

    def owned_record(self, tab):
        if not self.owns(tab):
            raise RuntimeError("没有此标签的创建凭据")
        self._owned_urls[tab.id] = tab.url
        return {"driver": self.name, "id": tab.id, "url": tab.url}

    def claim_popup(self, tab, parent):
        if not self.owns(parent) or not self.opened_by(tab, parent):
            return False
        self._owned_urls[tab.id] = tab.url
        return True

    def close(self, tab):
        """关闭指定 tab（调用方负责关前回验）。"""
        raise NotImplementedError

    def bring_to_front(self):
        """激活/焦点模拟，让后台媒体能加载。"""
        raise NotImplementedError

    def _select_current(self, url):
        tab = next((t for t in self.list_tabs() or [] if t.url == url), None)
        if tab is None or not self.use(tab) or self.current_url() != url:
            raise RuntimeError("未能核对当前操作标签")

    def current_matches(self):
        return self.current_url() == self._active_url

    def close_all(self):
        """只关闭本实例记录的页；保留地址已变或来源未知的页。"""
        try:
            tabs = self.list_tabs()
        except Exception:
            return False
        if tabs is None:
            return False
        live = {tab.id: tab for tab in tabs}
        ok = True
        for key, url in list(self._owned_urls.items()):
            try:
                if key not in live:
                    self._owned_urls.pop(key, None)
                elif live[key].url != url or not self.close(live[key]):
                    ok = False
            except Exception:
                ok = False
        return ok
