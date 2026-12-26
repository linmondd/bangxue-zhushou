"""bangxue 命令行入口。"""
import argparse, os, re, sys, time
from pathlib import Path

from . import environment, flow, monitor, runner, state as stmod
from .drivers import get_driver
from . import site_config


def _wid(s):
    m = re.search(r"(?:id=)?([a-f0-9]{8}-[a-f0-9-]{27,})", s)
    if not m:
        sys.exit(f"无法从输入解析 workshopId: {s}")
    return m.group(1)


def _watchdog(seconds, *paths, grace=8.0):
    """整轮超时先写 .pause 请求优雅暂停，宽限期内由 finally 收尾，期满仍未退出才兜底强退。

    返回 threading.Event；正常结束时调用方 set() 可撤销看门狗。
    """
    import threading
    finished = threading.Event()
    if not seconds or seconds <= 0:
        return finished
    grace = max(0.0, float(grace))
    targets = tuple(os.fspath(p) for p in paths if p) or ("bangxue_watchdog",)

    def _expire():
        if finished.wait(seconds):
            return
        for target in targets:
            try:
                stmod.request_pause(target)
            except Exception as exc:
                print(f"写入暂停标记失败（{target}）：{exc}", flush=True)
        print(f"⏱ 本轮超过 {seconds} 秒，已写入 .pause 暂停标记，等待最多 {grace:g} 秒清理收尾…", flush=True)
        if finished.wait(grace):
            return
        print(f"收尾宽限期满仍未退出，强制结束进程（退出码 3）；请检查残留浏览器进程", file=sys.stderr, flush=True)
        os._exit(3)

    thread = threading.Thread(target=_expire, name="bangxue-watchdog", daemon=True)
    thread.start()
    finished.thread = thread
    return finished


def _shutdown_driver(driver):
    shutdown = getattr(driver, "shutdown", None)
    if callable(shutdown):
        try:
            shutdown()
        except Exception:
            pass


def _open_state(path):
    try:
        return stmod.load(path)
    except FileNotFoundError:
        sys.exit(f"状态文件不存在: {path}（先运行 bangxue capture）")


def cmd_capture(args):
    d = get_driver(args.driver, zoom=args.zoom, profile_dir=args.profile)
    wid = _wid(args.workshop)
    capture_state(d, wid, args.state, args.concurrency)


def capture_state(driver, wid, path, concurrency, log=print):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    lock = stmod.acquire_lock(str(path))
    if lock is None:
        raise RuntimeError("状态文件正在使用，请稍后重试")
    try:
        if os.path.exists(path):
            old = stmod.load(path)
            if old.get("active") or old.get("owned_tabs") or old.get("paused_reason"):
                raise RuntimeError("已有任务仍在使用这个状态文件。请继续原任务或选择新的状态文件")
        res = flow.capture(driver, wid, log=log)
        if not res or not res.get("courses"):
            raise RuntimeError("没有读到可核对的课程表")
        st = stmod.init_state(wid, res["courses"], concurrency)
        stmod.save(path, st)
        log(f"课表已保存到 {path}，共 {len(res['courses'])} 门")
    finally:
        lock.close()


def cmd_start(args):
    d = get_driver(args.driver, zoom=args.zoom, profile_dir=args.profile)
    return monitor.start_one(d, args.state, args.concurrency)


def cmd_login(args):
    from .drivers.playwright_driver import PlaywrightDriver
    d = PlaywrightDriver(profile_dir=args.profile, headless=False)
    if not d.available():
        sys.exit("浏览器组件尚未就绪，请打开控制面板修复或重新运行安装程序")
    try:
        d.open(site_config.site_url("/portal/"), new_tab=True)
        print(f"请在专用浏览器中登录，最多等待 {args.timeout} 秒。")
        until = time.monotonic() + args.timeout
        while time.monotonic() < until:
            if environment.login_status(d) == "authenticated":
                print("已在平台页面确认登录")
                return
            time.sleep(1)
        sys.exit("未能从平台页面确认登录。请重新登录或在面板里查看状态")
    finally:
        d.shutdown()


def cmd_doctor(args):
    from . import __version__
    d = get_driver(args.driver, zoom=args.zoom, profile_dir=args.profile)
    print(f"帮学助手 {__version__} · Python {sys.version.split()[0]} · 驱动 {d.name}")
    if not d.available():
        sys.exit("驱动未就绪。请打开控制面板安装浏览器组件，或检查所选的驱动")
    try:
        result = environment.check_session(d)
        if result == "authenticated":
            print("已从平台页面确认当前会话可用")
        elif result == "login":
            sys.exit("平台要求登录，请运行 bangxue login")
        else:
            sys.exit("驱动可用，暂未确认登录。请在学习窗口检查平台页面")
    finally:
        if hasattr(d, "shutdown"):
            d.shutdown()


def _read(path, default):
    try:
        return stmod.load(path)
    except FileNotFoundError:
        return default


def cmd_stop(args):
    from . import control
    d = get_driver(args.driver, zoom=args.zoom, profile_dir=args.profile)
    return control.stop(d, args.scope, args.state_dir, args.state)


def cmd_resume(args):
    from . import control
    return control.resume(args.scope, args.state_dir, args.state)


def cmd_panel(args):
    from . import panel
    panel.main(profile_dir=args.profile, open_browser=not args.background)


def cmd_scope(args):
    d = get_driver(args.driver, zoom=args.zoom, profile_dir=args.profile)
    classes = flow.read_library_classes(d, args.tab)
    if not classes:
        sys.exit("未读到班级列表（请确认已登录、资源库页面可访问）")
    data = {"name": args.tab or "所选资源栏目",
            "classes": classes, "created_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    stmod.save(args.out, data)
    print(f"✅ 已生成范围文件 {args.out}，共 {len(classes)} 个班")
    for i, c in enumerate(classes, 1):
        print(f"  {i}. {c['title'][:40]}")


def cmd_audit(args):
    from . import audit
    d = get_driver(args.driver, zoom=args.zoom, profile_dir=args.profile)
    report = Path(args.report) if args.report else Path(args.state_dir) / "audit.json"
    return audit.check(d, args.scope, report)


def cmd_run(args):
    d = get_driver(args.driver, zoom=args.zoom, profile_dir=args.profile)
    cancel = _watchdog(args.max_seconds, os.path.join(args.state_dir, "_scope_state.json"))
    try:
        if args.loop:
            return runner.run_loop(d, args.scope, args.state_dir, args.concurrency, args.interval)
        else:
            return runner.run_cycle(d, args.scope, args.state_dir, args.concurrency)
    finally:
        cancel.set()
        _shutdown_driver(d)


def cmd_status(args):
    if args.state_dir:
        prog = _read(os.path.join(args.state_dir, "_scope_state.json"), {})
        titles = {}
        scope = _read(args.scope, {}) if args.scope else {}
        for c in scope.get("classes", []):
            titles[c.get("wid")] = c.get("title", "")
        print(f"范围: {scope.get('name', '-')}")
        cur = prog.get("current")
        print(f"当前班: {titles.get(cur, cur or '-')}")
        selected = set(titles) if args.scope else None
        completed = set(prog.get("done", []))
        skipped = set(prog.get("skipped", {}))
        if selected is not None:
            completed &= selected
            skipped &= selected
        print(f"已完成班: {len(completed)}   待处理班: {len(skipped)}   暂停: {prog.get('paused_reason', '无')}")
        print("各班级进度:")
        for fn in sorted(os.listdir(args.state_dir) if os.path.isdir(args.state_dir) else []):
            if not fn.endswith(".json") or fn.startswith("_"):
                continue
            wid = fn[:-5]
            if selected is not None and wid not in selected:
                continue
            st = _read(os.path.join(args.state_dir, fn), None)
            if not st:
                continue
            done = len(set(st.get("done", [])))
            total = len(st.get("courses", []))
            act = len(st.get("active", []))
            pr = st.get("paused_reason", "")
            tail = f"  ⏸{pr}" if pr else ""
            if wid in skipped:
                tail += f"  待处理：{prog.get('skipped', {}).get(wid)}"
            print(f"  {titles.get(wid, wid)[:30]:<32} {done}/{total}  在播{act}" + tail)
        return
    st = _open_state(args.state)
    done = len(set(st.get("done", [])))
    active = st.get("active", [])
    total = len(st["courses"])
    unmapped = len([c for c in st["courses"] if not c.get("cid")])
    print(f"班级: {st['workshop']}")
    print(f"完成: {done}/{total}  在播: {len(active)}  待关: {len(st.get('done_open', []))}  未映射: {unmapped}")
    if args.live and active:
        d = get_driver(args.driver, zoom=args.zoom, profile_dir=args.profile)
        for cid in active:
            s = flow.check(d, cid, st["workshop"])
            info = next((c for c in st["courses"] if c.get("cid") == cid), {})
            print(f"  {info.get('title','?')[:24]} {s.get('prog','?')} {s.get('ct')}/{s.get('dur')} paused={s.get('paused')}")


def cmd_monitor(args):
    d = get_driver(args.driver, zoom=args.zoom, profile_dir=args.profile)
    cancel = _watchdog(args.max_seconds, args.state)
    try:
        if args.loop:
            return monitor.run_loop(d, args.state, args.interval)
        return monitor.run_one(d, args.state)
    finally:
        cancel.set()
        _shutdown_driver(d)


def positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("请输入大于零的整数")
    return number


def cmd_watch(args):
    """常驻看门狗：每 N 秒巡检所有有在播页的班，只动工具自己记录的标签。"""
    d = get_driver(args.driver, zoom=args.zoom, profile_dir=args.profile)
    print(f"看门狗启动：每 {args.interval} 秒巡检 {args.state_dir}（只动工具记录的标签）")
    try:
        while True:
            for fn in sorted(os.listdir(args.state_dir)):
                if not fn.endswith(".json") or fn.startswith("_"):
                    continue
                p = os.path.join(args.state_dir, fn)
                try:
                    st = stmod.load(p)
                except Exception:
                    continue
                if not st.get("active"):
                    continue
                try:
                    monitor.run_one(d, p, log=print)
                except Exception as e:
                    print(f"看门狗巡检失败 {fn[:8]}：{e}")
            time.sleep(args.interval)
    finally:
        _shutdown_driver(d)


_CLI_EPILOG = """命令分组:
  主推入口（对用户和 Agent 唯一推荐，统一走面板状态机）:
    panel、agent（MCP 对应 bangxue_agent），以及准备命令 site、login、doctor
  高级 / 排障命令（直接读写单班或范围状态文件，不与面板任务混用同一范围）:
    capture、start、scope、run、monitor、watch、audit、status、stop、resume
"""


def build_parser():
    p = argparse.ArgumentParser(
        prog="bangxue",
        description="帮学助手 CLI。主推 bangxue agent / 面板（MCP 用 bangxue_agent）；其余底层命令见高级/排障分组。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=_CLI_EPILOG,
    )
    p.add_argument("--driver", default="auto", choices=["auto", "webbridge", "playwright"],
                   help="浏览器驱动（默认自动）")
    p.add_argument("--zoom", type=positive_int, default=100,
                   help="页面缩放百分比（100=不缩放；80/66/60 可让控件更紧凑，等效浏览器比例缩小）")
    p.add_argument("--profile", default=os.path.expanduser("~/.bangxue/profile"),
                   help="Playwright 持久化登录目录（默认 ~/.bangxue/profile）")
    sub = p.add_subparsers(dest="cmd", required=True)

    from . import panel_client
    panel_cli = sub.add_parser("panel", help="主推：打开本机图形控制面板（统一任务状态机）")
    panel_cli.add_argument("--background", action="store_true", help="在后台运行，不自动打开面板标签")
    panel_cli.set_defaults(fn=cmd_panel)
    panel_client.add_parser(sub)

    config = sub.add_parser("site", help="设置本机学习平台地址")
    config.add_argument("--url", required=True)
    config.set_defaults(fn=lambda args: print("本机学习平台已设置为 " + site_config.save(args.url)))

    c = sub.add_parser("capture", help="高级/排障：提取课程表并生成独立状态文件")
    c.add_argument("--workshop", required=True, help="专题班链接或 workshopId")
    c.add_argument("--state", default="bangxue_state.json")
    c.add_argument("--concurrency", type=positive_int, default=5)
    c.set_defaults(fn=cmd_capture)

    s = sub.add_parser("start", help="高级/排障：对单班状态文件直接起播指定数量课程")
    s.add_argument("--state", default="bangxue_state.json")
    s.add_argument("--concurrency", type=positive_int, default=5)
    s.set_defaults(fn=cmd_start)

    t = sub.add_parser("status", help="查看进度（单班或按范围汇总）")
    t.add_argument("--state", default="bangxue_state.json")
    t.add_argument("--state-dir", default=None, help="传目录则汇总所有班级进度")
    t.add_argument("--scope", default=None, help="范围文件（用于显示班名）")
    t.add_argument("--live", action="store_true", help="实时读取在播状态")
    t.set_defaults(fn=cmd_status)

    scp = sub.add_parser("scope", help="高级/排障：从资源库生成范围文件（日常用 agent discover）")
    scp.add_argument("--tab", default=None, help="资源库里的栏目名（默认当前栏目）")
    scp.add_argument("--out", default="bangxue_scope.json")
    scp.set_defaults(fn=cmd_scope)

    check = sub.add_parser("audit", help="只读复核所选范围的真实课程表，不修改完成状态")
    check.add_argument("--scope", required=True, help="要复核的范围文件")
    check.add_argument("--state-dir", default="bangxue_classes", help="报告默认保存目录")
    check.add_argument("--report", default=None, help="复核报告路径")
    check.set_defaults(fn=cmd_audit)

    stp = sub.add_parser("stop", help="暂停任务并核对可关闭的任务页面")
    stp.add_argument("--scope", default=None)
    stp.add_argument("--state", default=None)
    stp.add_argument("--state-dir", default="bangxue_classes")
    stp.set_defaults(fn=cmd_stop)

    rsm = sub.add_parser("resume", help="解除暂停")
    rsm.add_argument("--scope", default=None)
    rsm.add_argument("--state", default=None)
    rsm.add_argument("--state-dir", default="bangxue_classes")
    rsm.set_defaults(fn=cmd_resume)

    lg = sub.add_parser("login", help="首次登录：打开浏览器登录学习平台并保存登录态")
    lg.add_argument("--timeout", type=positive_int, default=300)
    lg.set_defaults(fn=cmd_login)

    dc = sub.add_parser("doctor", help="环境自检：Python/驱动/登录状态")
    dc.set_defaults(fn=cmd_doctor)

    r = sub.add_parser("run", help="高级/排障：按范围文件直接巡检（日常用 agent start）")
    r.add_argument("--scope", default="bangxue_scope.json", help="范围文件（班级列表）")
    r.add_argument("--state-dir", default="bangxue_classes", help="各班状态文件目录")
    r.add_argument("--concurrency", type=positive_int, default=5)
    mode = r.add_mutually_exclusive_group()
    mode.add_argument("--loop", dest="loop", action="store_true", help="持续巡检（默认）")
    mode.add_argument("--once", dest="loop", action="store_false", help="只运行一轮，供外部调度")
    r.set_defaults(loop=True)
    r.add_argument("--interval", type=positive_int, default=1, help="循环间隔分钟")
    r.add_argument("--max-seconds", type=positive_int, default=1200, help="单轮硬超时秒数")
    r.set_defaults(fn=cmd_run)

    m = sub.add_parser("monitor", help="高级/排障：对单班状态文件跑巡检（可 --loop）")
    m.add_argument("--state", default="bangxue_state.json")
    m.add_argument("--loop", action="store_true")
    m.add_argument("--interval", type=positive_int, default=1, help="循环间隔分钟")
    m.add_argument("--max-seconds", type=positive_int, default=900, help="单轮硬超时秒数")
    m.set_defaults(fn=cmd_monitor)

    w = sub.add_parser("watch", help="高级/排障：常驻看门狗，每 N 秒巡检所有在播班")
    w.add_argument("--state-dir", default="bangxue_classes")
    w.add_argument("--interval", type=positive_int, default=60, help="巡检间隔秒数（须大于零）")
    w.set_defaults(fn=cmd_watch)
    return p


def main(argv=None):
    # Redirected output in Windows PowerShell may default to a legacy code
    # page. Agent clients and log collectors need a predictable encoding.
    if os.name == "nt":
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure") and not stream.isatty():
                stream.reconfigure(encoding="utf-8")
    p = build_parser()
    args = p.parse_args(argv)
    if args.cmd in ("stop", "resume") and not (args.scope or args.state):
        p.error("请指定 --scope 或 --state 以选定任务")
    try:
        result = args.fn(args)
    except (OSError, RuntimeError, ValueError) as exc:
        p.exit(1, f"操作未完成：{exc}\n")
    if result in ("attention", "busy"):
        p.exit(1)



if __name__ == "__main__":
    main()
