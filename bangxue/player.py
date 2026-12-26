"""播放器流程：播放器探测适配、可信入口起播、倍速设置与回读、课程包续播、卡顿恢复与结尾处理。"""
import json
import time

from .page_js import (
    ENTER_JS,
    FIND_PLAYER,
    OPEN_RATE_MENU,
    PACKAGE_LESSONS_JS,
    PICK_2X,
    REPLAY_BUTTON_JS,
    SET_HTML5_RATE,
    SETUP,
    STATE,
    VIDEO_CENTER_JS,
)
from .flow_common import (
    TableReadError,
    _course,
    _norm,
    _on,
    _owned,
    _tabs,
    _wait,
    detail_url,
    find_tab,
)
from .page_guard import BlockedPage, _guard, detect_block
from .catalog import sync_done


def probe_player(driver):
    """按策略链定位播放器：优先标准 HTML5 <video>，兜底 Vue 2 组件适配器。"""
    return driver.eval(FIND_PLAYER) in ("ok", "cached")


def player_kind(driver):
    kind = driver.eval("window.__playerKind || ''")
    return kind if isinstance(kind, str) else ""


def _entry(driver, cid, wid, owned):
    existing = find_tab(driver, cid, wid, "play")
    if existing:
        _guard(driver)
        return existing
    detail = driver.open(detail_url(cid, wid), new_tab=True)
    owned.add(detail.id)
    before = {t.id for t in _tabs(driver)}

    def locate(check_button=True):
        for tab in _tabs(driver):
            is_detail = tab.id == detail.id
            if not is_detail and (tab.id in before or not driver.opened_by(tab, detail)):
                continue
            if not driver.use(tab):
                continue
            if not is_detail and tab.id not in owned:
                if not driver.claim_popup(tab, detail):
                    raise TableReadError("无法确认播放标签来自本次学习入口")
                owned.add(tab.id)
            _guard(driver)
            # The selected page may have redirected after the tab list was read.
            # Keep polling until the returned handle describes the playing page.
            if _course(tab.url, wid, "play") == cid and driver.current_url() == tab.url:
                return ("play", tab)
            if check_button and is_detail and _on(driver, cid, wid, "detail"):
                raw = driver.eval(ENTER_JS)
                if isinstance(raw, str) and raw.startswith("{"):
                    return ("detail", (tab, json.loads(raw)))
        return None

    result, value = _wait(locate, "详情页未显示可用的学习入口")
    if result == "play":
        return value
    detail, coords = value
    _guard(driver)
    if hasattr(driver, "mark_opener"):
        driver.mark_opener(detail)
    driver.hover(coords["x"], coords["y"])
    driver.click(coords["x"], coords["y"])

    def playing():
        # A same-tab redirect keeps the original target; a popup has its own target.
        result = locate(check_button=False)
        return result[1] if result and result[0] == "play" else None

    play = _wait(playing, "点击学习入口后未进入指定课程")
    if play.id != detail.id:
        current_detail = next((t for t in _tabs(driver) if t.id == detail.id), None)
        if current_detail and _course(current_detail.url, wid, "detail") == cid:
            driver.close(current_detail)
    if not driver.use(play) or not _on(driver, cid, wid, "play"):
        raise TableReadError("无法核对刚打开的播放页面")
    return play


def enter_play(driver, cid, wid, log=print):
    try:
        return bool(_entry(driver, cid, wid, set()))
    except TableReadError as exc:
        log(str(exc))
        return False


def _speed_ok(d):
    if not isinstance(d, dict) or d.get("rate") != 2:
        return False
    label = (d.get("label") or "").replace(" ", "")
    return "2.0x" in label or label == "2x" or not label


def set_speed(driver):
    """优先点可见倍速菜单设 2x 并回读界面与速率；无倍速菜单的 HTML5 页面回退标准 playbackRate。"""
    geo = driver.eval(VIDEO_CENTER_JS)
    try:
        g = json.loads(geo) if isinstance(geo, str) else geo
        cx, cy = g["x"], g["y"]
    except Exception:
        cx, cy = 700, 400
    for _ in range(3):
        _guard(driver)
        driver.hover(cx, cy)
        time.sleep(0.8)
        try:
            opened = driver.eval(OPEN_RATE_MENU)
            if opened == "ok":
                time.sleep(1.2)
                driver.eval(PICK_2X)
                time.sleep(1.0)
            else:
                driver.eval(SET_HTML5_RATE)
                time.sleep(0.3)
        except Exception:
            pass
        try:
            raw = driver.eval(STATE)
            d = json.loads(raw) if isinstance(raw, str) else raw
            if _speed_ok(d):
                return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


def package_try_lessons(driver, cid, wid, log=print):
    """课程包：逐个点课时，找到第一个未完成的子课并起播。"""
    t = find_tab(driver, cid, wid, "play")
    if not t:
        return False
    try:
        lessons = json.loads(driver.eval(PACKAGE_LESSONS_JS))
    except Exception:
        return False
    for L in lessons:
        try:
            driver.use(t)
            driver.click(L["x"], L["y"])
            time.sleep(3)
            s = json.loads(driver.eval(STATE))
        except Exception:
            continue
        if s.get("ct", -1) >= 0 and s.get("prog") != "100%":
            log(f"课程包切到未完成子课 #{L['i']+1}")
            return True
        t = find_tab(driver, cid, wid, "play") or t
    return False


def start(driver, cid, wid, confirm=True, log=print):
    ids = set()
    try:
        play = _entry(driver, cid, wid, ids)
        result = _start_player(driver, play, cid, wid, confirm, log)
    except BlockedPage as exc:
        result = {"ok": False, "stage": "blocked", "reason": exc.reason}
    except TableReadError as exc:
        log(str(exc))
        result = {"ok": False, "stage": "entry_failed", "reason": str(exc)}
    tabs = driver.list_tabs() or []
    result.setdefault("owned_tabs", [])
    for t in tabs:
        if t.id not in ids:
            continue
        if result.get("stage") == "blocked":
            # Keep the verification page; an unproven close receipt is unsafe.
            record = {"id": t.id, "url": t.url}
        else:
            try:
                record = _owned(driver, t)
            except (RuntimeError, ValueError):
                record = {"id": t.id, "url": t.url}
        if record not in result["owned_tabs"]:
            result["owned_tabs"].append(record)
    return result


def _start_player(driver, play, cid, wid, confirm, log):
    guard = getattr(driver, "driver", None)
    if guard is not None and not _on(guard, cid, wid, "play"):
        return {"ok": False, "stage": "notab"}
    _guard(driver)
    restart_if_ended(driver, cid, wid)
    time.sleep(0.3)
    if not probe_player(driver):
        time.sleep(3)
        _guard(driver)
        if not probe_player(driver):
            return {"ok": False, "stage": "noplayer"}
    # 先起播（静音+播放），控制栏才可操作；再设倍速并读回
    _guard(driver)
    try:
        driver.eval(SETUP)
    except Exception:
        pass
    time.sleep(1.5)
    ok_speed = set_speed(driver)
    if not ok_speed:
        return {"ok": False, "stage": "rate_mismatch", "reason": "页面倍速未同步，需要检查"}
    _guard(driver)
    try:
        raw = driver.eval(SETUP)
        s1 = json.loads(raw) if isinstance(raw, str) else (raw or {})
        if not isinstance(s1, dict):
            s1 = {}
    except Exception:
        s1 = {}
    if not confirm:
        return {"ok": True, "stage": "unconfirmed", "s1": s1}
    s2 = {}
    growth = -1
    for _ in range(3):   # 起播可能慢：最多采样 3 次，每次 14 秒
        time.sleep(14)
        if not driver.use(play):
            return {"ok": False, "stage": "notab2"}
        _guard(driver)
        if not _on(driver, cid, wid, "play"):
            return {"ok": False, "stage": "notab2"}
        try:
            s2 = json.loads(driver.eval(STATE))
        except Exception:
            return {"ok": False, "stage": "stateparse"}
        growth = (s2.get("ct", -1) - s1.get("ct", -1)) if s1.get("ct", -1) >= 0 else -1
        if growth > 3:
            break
    s2["growth"] = round(growth, 1)
    s2["ok"] = bool(growth > 3)
    return s2


def start_pending(driver, st, concurrency, log=print, should_stop=None):
    """Fill available slots one by one; keep state recoverable between starts."""
    if concurrency < 1:
        raise ValueError("并发门数须大于零")
    if st.get("paused_reason") or (should_stop and should_stop()):
        log("任务已暂停")
        return [], None
    wid = st["workshop"]
    courses = st["courses"]
    # An incomplete live table must never be interpreted as zero completed.
    try:
        actual = sync_done(driver, wid, courses)
    except TableReadError as exc:
        reason = getattr(exc, "reason", None)
        if reason in ("login", "captcha", "restriction"):
            st["paused_reason"] = reason
        else:
            st["attention_reason"] = str(exc)
        raise
    st["verified_table_version"] = 1
    st["last_sync"] = time.time()
    done = set(actual)
    st["done"] = sorted(done)
    active = set(st.get("active", []))
    excluded = done | active | set(st.get("failed", {})) | set(st.get("done_open", []))
    started = []
    for course in courses:
        if len(active) >= concurrency or (should_stop and should_stop()):
            break
        cid = course.get("cid")
        if not cid or cid in excluded or course.get("manual"):
            continue
        result = start(driver, cid, wid, log=log)
        owned = st.setdefault("owned_tabs", [])
        for record in result.get("owned_tabs", []):
            if record not in owned:
                owned.append(record)
        if not result.get("ok"):
            why = result.get("reason") or result.get("stage") or "未确认"
            if why in ("login", "captcha", "restriction"):
                st["paused_reason"] = why
            else:
                st["attention_reason"] = why
                st.setdefault("failed", {})[cid] = why
            log(f"未能确认起播 {course['title']}（{why}），已停止补课")
            return started, course
        active.add(cid)
        excluded.add(cid)
        st["active"] = sorted(active)
        started.append(cid)
        log(f"已确认在播 {course['title']}")
    return started, None


def check(driver, cid, wid):
    if not find_tab(driver, cid, wid, "play"):
        return {"ok": False, "stage": "notab"}
    blk = detect_block(driver)
    if blk:
        return {"ok": False, "stage": "blocked", "reason": blk}
    s = None
    for _ in range(2):
        try:
            s = json.loads(driver.eval(STATE))
        except Exception:
            s = None
        if s and s.get("ct", -1) >= 0:
            break
        # 页面重载后缓存失效：重新定位播放器再读
        probe_player(driver)
        time.sleep(1)
    if s is None:
        return {"ok": False, "stage": "stateparse"}
    if s.get("prog") == "100%" and "pKnowledgeId=" in (driver.current_url() or ""):
        try:
            if package_try_lessons(driver, cid, wid):
                s = json.loads(driver.eval(STATE))
        except Exception:
            pass
    return s


def restart_if_ended(driver, cid, wid):
    """视频停在结尾但平台进度不是 100%：点播放器大按钮从头重播。"""
    try:
        s = json.loads(driver.eval(STATE))
    except Exception:
        return False
    ct, dur, prog = s.get("ct", -1), s.get("dur", -1), str(s.get("prog", ""))
    if not (isinstance(ct, (int, float)) and isinstance(dur, (int, float))
            and dur > 0 and ct >= dur - 2 and prog != "100%"):
        return False
    try:
        r = driver.eval(REPLAY_BUTTON_JS)
        d = json.loads(r) if r and isinstance(r, str) else r
        if isinstance(d, dict) and d and "x" in d:
            driver.click(d["x"], d["y"])
            time.sleep(2)
            return True
    except Exception:
        pass
    return False


def resume(driver, cid, wid):
    if not find_tab(driver, cid, wid, "play"):
        return {"ok": False, "stage": "notab"}
    blk = detect_block(driver)
    if blk:
        return {"ok": False, "stage": "blocked", "reason": blk}
    restart_if_ended(driver, cid, wid)
    probe_player(driver)
    return driver.eval(SETUP)


def recover_buffer(driver, cid, wid):
    """Refresh a failed tool-owned play page once, then use its detail entry."""
    tab = find_tab(driver, cid, wid, "play")
    if tab is None or not driver.owns(tab):
        return False
    driver.eval("location.reload()")
    time.sleep(4)
    if driver.use(tab) and _on(driver, cid, wid, "play"):
        _guard(driver)
        if probe_player(driver):
            return True
    if driver.use(tab) and driver.owns(tab):
        driver.eval("location.href = " + json.dumps(detail_url(cid, wid)))
        time.sleep(2)
    return False


def close(driver, cid, wid):
    t = find_tab(driver, cid, wid, "play")
    if not t:
        return False
    if not _on(driver, cid, wid, "play"):
        return False
    return driver.close(t)


def list_play_cids(driver, wid):
    return [cid for t in _tabs(driver) if (cid := _course(t.url, wid, "play"))]
