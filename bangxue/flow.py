"""兼容门面：按职责拆分后的流程 API 统一从这里 re-export。

实现位置：
- `catalog.py`：资源库标签/分页、完整课表抓取与翻页还原、完成同步与回验
- `player.py`：播放器探测适配、入口起播、倍速回读、课程包续播与卡顿/结尾处理
- `page_guard.py`：验证码/登录/限流阻断检测（DETECT_BLOCK）与凭据核验关页（close_owned）
- `page_js.py` / `flow_common.py`：集中的页面 JS 片段与共享底层工具

门面通过动态属性解析与写转发保持 `bangxue.flow.<name>` 导入、调用及 monkeypatch 兼容。
"""
import sys
import types
from typing import TYPE_CHECKING

from . import catalog as _catalog
from . import flow_common as _common
from . import page_guard as _guard_mod
from . import page_js as _page_js
from . import player as _player

if TYPE_CHECKING:  # pragma: no cover - static import surface for editors/type checkers
    from .page_js import *  # noqa: F401,F403
    from .flow_common import *  # noqa: F401,F403
    from .page_guard import *  # noqa: F401,F403
    from .catalog import *  # noqa: F401,F403
    from .player import *  # noqa: F401,F403

_MODULES = (_page_js, _common, _guard_mod, _catalog, _player)


class _FlowFacade(types.ModuleType):
    def __getattribute__(self, name):
        if not (name.startswith("__") and name.endswith("__")) and name not in ("_flow_modules",):
            modules = object.__getattribute__(self, "__dict__").get("_flow_modules", ())
            for mod in modules:
                if name in mod.__dict__:
                    return mod.__dict__[name]
        return super().__getattribute__(name)

    def __setattr__(self, name, value):
        super().__setattr__(name, value)
        if name != "_flow_modules":
            for mod in _MODULES:
                if name in mod.__dict__:
                    mod.__dict__[name] = value

    def __delattr__(self, name):
        if name in object.__getattribute__(self, "__dict__"):
            super().__delattr__(name)

    def __dir__(self):
        names = set(super().__dir__())
        for mod in _MODULES:
            names.update(mod.__dict__)
        return sorted(names)


_REEXPORTS = {}
for _mod in _MODULES:
    for _name, _value in _mod.__dict__.items():
        if (not _name.startswith("__") and not isinstance(_value, types.ModuleType)
                and _name not in ("is_site_url", "parse_qs", "urlsplit")):
            _REEXPORTS[_name] = _value

_REEXPORTS.update({
    "TableReadError": _common.TableReadError,
    "CourseListChanged": _common.CourseListChanged,
    "BlockedPage": _common.BlockedPage,
})
__all__ = sorted(_REEXPORTS)
globals().update(_REEXPORTS)

sys.modules[__name__].__class__ = _FlowFacade
sys.modules[__name__]._flow_modules = _MODULES
