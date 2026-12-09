"""
Agent Browser Bridge
Real-time AI agent control for the browser you already have open, using active
browser sessions, CDP hardware events, and WebSockets, plus the Windows desktop
(screenshot, mouse, keyboard) through the same daemon.
"""
import importlib as _importlib

__version__ = "4.6.0"

# Public names load lazily (PEP 562): importing the package used to pull in
# the client and the daemon server eagerly, which put ~80 ms under every
# CLI cold start before main() ran. The names below resolve on first use.
_LAZY = {
    "Edge": ".client",
    "EdgeClient": ".client",
    "send_cmd": ".client",
    "ensure_bridge_running": ".client",
    "run_server": ".bridge",
    "config": ".config",
}

__all__ = ["__version__", *_LAZY]


def __getattr__(name):
    module_path = _LAZY.get(name)
    if module_path is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = _importlib.import_module(module_path, __name__)
    return module if name == "config" else getattr(module, name)


def __dir__():
    return sorted(__all__)
