"""课表与资源库目录：资源库标签/换一换、分页发现、完整分页课表抓取与翻页还原、完成回验。"""
import json
from collections import Counter

from .site_config import site_url
from .page_js import (
    NEXT_PAGE,
    READ_TABLE,
    _LIBRARY_JS,
    _LIBRARY_NEXT,
    _LIBRARY_PATH,
    _LIBRARY_TABS,
    _TABLE_JS,
)
from .flow_common import (
    CourseListChanged,
    TableReadError,
    _WaitTimeout,
    _course,
    _json,
    _norm,
    _route,
    _tabs,
    _wait,
    _workshop,
    workshop_url,
)
from .page_guard import BlockedPage, _guard, _temporary

__all__ = [
    "BlockedPage", "CourseListChanged", "TableReadError", "_WaitTimeout", "_LIBRARY_PATH",
    "read_table_rows", "workshop_rows", "read_library_tabs", "read_library_classes",
    "capture", "row_completed", "sync_done", "verify",
]


def _rows_key(snapshot):
    return tuple(tuple(sorted(row.items())) for row in snapshot["rows"])


def _pages(driver, read, max_pages=1000, advance=None):
    previous = None
    seen = set()
    count = 0
    total = None
    for page_number in range(1, max_pages + 1):
        last = None

        def loaded():
            nonlocal last
            _guard(driver)
            snap = read()
            if snap.get("waiting"):
                last = None
                return None
            key = _rows_key(snap)
            if (snap.get("page") not in (None, page_number) or
                    (previous is not None and key == previous)):
                last = None
                return None
            # A paginator can change its selection before the AJAX rows arrive.
            if snap != last:
                last = snap
                return None
            return snap

        snapshot = _wait(loaded, f"第 {page_number} 页课程数据未完整加载或仍是上一页")
        key = _rows_key(snapshot)
        if key in seen:
            raise TableReadError("检测到重复分页，已停止读取")
        seen.add(key)
        if page_number == 1:
            total = snapshot.get("total")
        if total != snapshot.get("total"):
            raise TableReadError("读取期间课程总数发生变化")
        count += len(snapshot["rows"])
        if not snapshot.get("rotate") and total is not None and (count > total or (not snapshot["next"] and count != total)):
            raise TableReadError(f"课程数不一致，已读 {count} 行，页面显示 {total} 行")
        yield snapshot
        if not snapshot["next"]:
            return
        if page_number == max_pages or not (advance(snapshot) if advance else driver.eval(NEXT_PAGE) is True):
            raise TableReadError("未能读取全部分页")
        previous = key


def read_table_rows(driver, max_pages=1000):
    expected = driver.current_url()
    def read():
        if driver.current_url() != expected:
            raise TableReadError("读表时页面已改变")
        return _json(driver, READ_TABLE)
    return [r for page in _pages(driver, read, max_pages) for r in page["rows"]]


def workshop_rows(driver, wid):
    with _temporary(driver, workshop_url(wid), lambda u: _workshop(u, wid)):
        return read_table_rows(driver)


def _library(url):
    return _route(url)[:2] == ("/portal", "/centralizedResource")


def _tab_names(driver):
    def read():
        _guard(driver)
        raw = driver.eval("(() => {" + _LIBRARY_TABS + "return JSON.stringify(tabs.map(text));})()")
        names = json.loads(raw) if isinstance(raw, str) else []
        return names or None
    return _wait(read, "资源库未显示可选择的标签")


def read_library_tabs(driver):
    with _temporary(driver, site_url(_LIBRARY_PATH), _library):
        return _tab_names(driver)


def read_library_classes(driver, tab_name=None):
    with _temporary(driver, site_url(_LIBRARY_PATH), _library):
        names = _tab_names(driver)
        def state():
            if not _library(driver.current_url()):
                raise TableReadError("资源库页面已改变")
            return _json(driver, "(() => {" + _LIBRARY_JS + "})()")
        def baseline():
            _guard(driver)
            snap = state()
            return None if snap.get("waiting") else snap
        before = _wait(baseline, "资源库初始标签未提供可核实的班级列表")
        chosen = tab_name if tab_name is not None else before["active"]
        if not chosen or names.count(chosen) != 1:
            raise TableReadError(f"无法唯一定位资源库标签「{chosen}」，可选标签有 {'、'.join(names)}")
        switched = before["active"] != chosen
        if switched:
            js = "const tab=tabs.find(t=>text(t)===" + json.dumps(chosen) + ");tab.click();return true;"
            driver.eval("(() => {" + _LIBRARY_TABS + js + "})()")
        def read():
            snap = state()
            if snap.get("active") != chosen:
                return {"waiting": True}
            if (switched and snap.get("panel") == before.get("panel") and
                    snap.get("rows") == before["rows"]):
                # Shared component still showing old items, or no trustworthy pre-switch baseline.
                return {"waiting": True}
            return snap
        def advance(snapshot):
            script = ("const chosen=" + json.dumps(chosen) + ";const rotating=" +
                      json.dumps(bool(snapshot.get("rotate"))) + ";")
            return driver.eval("(() => {" + script + _LIBRARY_NEXT + "})()") is True

        items = []
        known = {}
        previous = None
        for page in _pages(driver, read, max_pages=100, advance=advance):
            for row in page["rows"]:
                wid = row["wid"]
                if wid in known and (not page.get("rotate") or known[wid] != row["title"]):
                    raise TableReadError("资源列表含冲突或重复班级，无法确认范围")
                if wid not in known:
                    known[wid] = row["title"]
                    items.append(row)
            if page.get("rotate"):
                total = page.get("total")
                if total is not None and len(items) > total:
                    raise TableReadError("资源库班级总数与实际项目不符")
                if total == len(items):
                    return items
                if total is not None and not page["next"]:
                    raise TableReadError("换批结束但尚未收齐资源库标明的班级数")
                if previous == len(items) and page["next"]:
                    raise TableReadError("换一换返回重复班级，无法确认已发现全部班级")
            previous = len(items)
        return items


def _read_capture_page(driver, table, wid):
    if not driver.use(table) or not _workshop(driver.current_url(), wid):
        raise TableReadError("无法返回原课程表标签")
    return _json(driver, READ_TABLE)


def _restore_table(driver, table, wid, expected, page_number):
    # The table tab was created for this capture. The platform may route to
    # details with replaceState, so browser history cannot restore it reliably.
    current = driver.current_url()
    if not _course(current, wid, "detail") and not _workshop(current, wid):
        raise TableReadError("原标签已离开本班课程，已停止返回操作")
    driver._active_url = current
    restored_tab = driver.open(workshop_url(wid), new_tab=False)
    driver._active_url = restored_tab.url
    if restored_tab.id != table.id:
        raise TableReadError("返回课程表时浏览器更换了原标签，已停止建表")
    for number, restored in enumerate(_pages(driver, lambda: _read_capture_page(driver, table, wid)), 1):
        if number == page_number and restored == expected:
            return
        if number >= page_number:
            break
    raise TableReadError("详情返回后无法恢复原分页，已停止建表")


def _capture_id(driver, table, wid, page, index, page_number):
    if _read_capture_page(driver, table, wid) != page:
        raise TableReadError("课程表内容已改变，无法确认当前行")
    js = (_TABLE_JS + "const row=rows[" + str(index) + "];" + r"""
const action = row.querySelector("td:last-child .edit-block") ||
               row.querySelector("td:last-child a,td:last-child button") || row.cells[5];
action.scrollIntoView({block:"center"});
const r=action.getBoundingClientRect();
return {x:r.x+r.width/2,y:r.y+r.height/2,row:items[rows.indexOf(row)]};
""")
    target = _json(driver, "(() => {" + js + "})()")
    if target.get("row") != page["rows"][index]:
        raise TableReadError("点击前课程行发生变化")
    before = {t.id for t in _tabs(driver)}
    if hasattr(driver, "mark_opener"):
        driver.mark_opener(table)
    driver.click(target["x"], target["y"])

    def opened():
        live = _tabs(driver)
        current = next((t for t in live if t.id == table.id), None)
        if current is None:
            raise TableReadError("课程表标签已关闭")
        if not _workshop(current.url, wid):
            if not driver.use(current):
                raise TableReadError("无法核对课程表跳转")
            _guard(driver)
            cid = _course(current.url, wid, "detail") or _course(current.url, wid, "play")
            if cid:
                return current, cid
            raise TableReadError("课程操作离开了原表，未保存不完整的课表")
        candidates = []
        for tab in live:
            if tab.id in before:
                continue
            cid = _course(tab.url, wid, "detail") or _course(tab.url, wid, "play")
            if cid:
                candidates.append((tab, cid))
            elif getattr(driver, "opened_by", lambda *_: False)(tab, table) and driver.use(tab):
                _guard(driver)
        if len(candidates) > 1:
            raise TableReadError("课程点击后出现多个详情页，无法确认课程编号")
        return candidates[0] if candidates else None

    try:
        child, cid = _wait(opened, "未打开课程详情页")
    except BlockedPage:
        raise
    except _WaitTimeout:
        if not driver.use(table) or not _workshop(driver.current_url(), wid):
            raise TableReadError("无法返回原课程表")
        _guard(driver)
        return ""
    if child.id == table.id:
        _restore_table(driver, table, wid, page, page_number)
        return cid
    if not driver.claim_popup(child, table) or not driver.use(child):
        raise TableReadError("课程页来源不明，请重新读取")
    _guard(driver)
    if not driver.close(child):
        raise TableReadError("课程详情未能安全关闭，已停止建表")
    if not driver.use(table):
        raise TableReadError("关闭课程详情后无法返回原表")
    return cid


def capture(driver, wid, log=print):
    with _temporary(driver, workshop_url(wid), lambda url: _workshop(url, wid)) as table:
        courses = []
        pages = _pages(driver, lambda: _read_capture_page(driver, table, wid))
        for page_number, page in enumerate(pages, 1):
            for index, row in enumerate(page["rows"]):
                cid = _capture_id(driver, table, wid, page, index, page_number)
                courses.append({**row, "i":len(courses), "cid":cid,
                                "manual":not (row["type"].startswith("视频") or row["type"] == "课程包")})
                log(f"[{len(courses)-1}] {'OK' if cid else 'MISS'} {row['title'][:24]}")
        ids = [row["cid"] for row in courses if row["cid"]]
        if len(ids) != len(set(ids)):
            raise TableReadError("不同课程行返回了相同的课程编号，请重新核对课程表")
        log(f"已映射 {len(ids)}/{len(courses)} 门课程")
        return {"workshop":wid, "courses":courses}


def row_completed(row):
    return (row.get("prog", "").strip() == "100%"
            or (row.get("act") or "").strip() in ("立即回看", "回看", "已完成"))


def sync_done(driver, wid, courses):
    rows = workshop_rows(driver, wid)
    count = Counter(_norm(r.get("title", "")) for r in rows)
    saved_count = Counter(_norm(c.get("title", "")) for c in courses)
    if count != saved_count:
        raise CourseListChanged("当前课程表与已保存的课程清单不一致，请重新读取课程表")
    completed = {_norm(r["title"]) for r in rows if row_completed(r)}
    return {c["cid"] for c in courses if c.get("cid") and _norm(c["title"]) in completed
            and count[_norm(c["title"])] == 1}


def verify(driver, wid, title):
    try:
        rows = workshop_rows(driver, wid)
    except BlockedPage as exc:
        return {"confirmed": False, "reason": exc.reason}
    except TableReadError as exc:
        return {"confirmed": False, "reason": str(exc)}
    matches = [r for r in rows if _norm(r["title"]) == _norm(title)]
    if len(matches) != 1:
        return {"confirmed": False, "reason": "ambiguous_title" if matches else "course_row_not_found",
                "rows": len(rows)}
    row = matches[0]
    return {"confirmed": row_completed(row), "prog": row["prog"], "act": row["act"]}
