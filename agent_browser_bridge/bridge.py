#!/usr/bin/env python3
"""
Agent Browser Bridge daemon.
Runs locally on 127.0.0.1:18999 (or configured port).
Bridges commands between local agents and the Microsoft Edge extension over WebSocket.
"""
import argparse
import base64
import collections
import hashlib
import hmac
import http.server
import json
import logging
import logging.handlers
import math
import os
import re
import secrets
import socket
import socketserver
import struct
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__, config
from .desktop import Desktop

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_BODY_BYTES = 16 * 1024 * 1024  # 16 MB
MAX_FRAME_PAYLOAD = 16 * 1024 * 1024  # 16 MB

LOCK_EXEMPT_ACTIONS = frozenset({
    "ping", "status", "tabs", "daemon", "session_start",
    "session_status", "session_stop", "session_list", "session_prune",
    "mcp-config", "extension",
    "history_search", "history_delete",
    "group_list", "group_move", "group_ungroup",
})
PIN_MUTATING_ACTIONS = frozenset({"tab_switch", "switch_tab", "tab_new"})
CLOSING_ACTIONS = frozenset({"tab_close", "close_tab"})
DEADLINE_MARGIN_SEC = 0.5
LOCK_IDLE_EVICT_SEC = 3600.0

#: Actions that still answer while a tab or session is paused by the user: metadata
#: only, never page content (a snapshot would hand the agent whatever the user is
#: typing into the page they just took back).
PAUSE_ALLOW_ACTIONS = frozenset({
    "ping", "status", "tabs", "daemon", "session_start",
    "session_status", "session_stop", "session_list", "session_prune",
    "mcp-config", "extension",
    # Spotlight clear/status only report or remove the agent's own overlay;
    # they never read page content. Draws stay blocked while paused.
    "spotlight_clear", "spotlight_status",
    # set_doing only renames the agent's own activity label; the title of a
    # paused tab keeps reading Paused and the label lands on resume.
    "set_doing",
})
USER_TAKEOVER_ERROR = ("The user took control of this tab. "
                       "Do not retry. Tell the user and wait for them to resume.")
PAUSE_TTL_SEC = 1800.0
FEATURES = ["banner", "takeover", "spotlight", "tab_title"]


def _takeover_result() -> dict:
    return {"success": False, "code": "user_takeover", "error": USER_TAKEOVER_ERROR}


def _tab_paused_result() -> dict:
    return {"success": False, "code": "tab_paused",
            "error": "The user has paused this tab; Spotlight draws wait until they resume. spotlight_clear and spotlight_status still work."}


# Spotlight first ships in extension 4.4.0; an older extension paired with a
# newer daemon must not be told the feature exists.
SPOTLIGHT_MIN_EXTENSION = "4.4.0"


def _clean_label(value, cap: int) -> str | None:
    """A display label from a client: short printable text, or None."""
    if not isinstance(value, str):
        return None
    cleaned = "".join(ch for ch in value if ch.isprintable()).strip()
    if not cleaned:
        return None
    return cleaned[:cap]


def _clean_agent_label(value) -> str | None:
    """An agent display name from a client: short printable text, or None."""
    return _clean_label(value, 40)


def _clean_doing_label(value) -> str | None:
    """An activity label from a client ("Deploying the cache rule"): what
    the agent says it is doing, shown in the tab title next to its name."""
    return _clean_label(value, 60)


def _doing_label_rejected(cleaned: str) -> bool:
    """A doing label never carries a link: the tab title is the user's own
    chrome, and a URL there borrows its trust (the Spotlight label rule)."""
    low = cleaned.lower()
    return "://" in cleaned or "www." in low


def _is_tab_scoped(action: str) -> bool:
    return action not in LOCK_EXEMPT_ACTIONS and not action.startswith("desktop_")


_JS_DECIMAL_RE = re.compile(r"[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?")
_JS_RADIX_RES = (
    (re.compile(r"0[xX][0-9a-fA-F]+"), 16),
    (re.compile(r"0[bB][01]+"), 2),
    (re.compile(r"0[oO][0-7]+"), 8),
)


def _js_number_from_string(text: str) -> float:
    """JavaScript Number(string): the StringNumericLiteral grammar, not
    Python's float() — float() rejects radix forms JS accepts ("0x7")
    and accepts forms JS rejects ("1_0", non-ASCII digits)."""
    s = text.strip(" \t\n\r\v\f             \u2028\u2029  　\ufeff")
    if not s:
        return 0.0
    if s in ("Infinity", "+Infinity"):
        return math.inf
    if s == "-Infinity":
        return -math.inf
    for pattern, base in _JS_RADIX_RES:
        if pattern.fullmatch(s):
            return float(int(s, base))
    if _JS_DECIMAL_RE.fullmatch(s):
        return float(s)
    return float("nan")


def _js_array_to_string(values) -> str:
    """JavaScript Array.prototype.toString: elements joined with commas,
    null/undefined rendered empty, nested arrays flattened by recursion."""
    parts = []
    for item in values:
        if item is None:
            parts.append("")
        elif isinstance(item, bool):
            parts.append("true" if item else "false")
        elif isinstance(item, (list, tuple)):
            parts.append(_js_array_to_string(item))
        elif isinstance(item, float) and item == int(item) and abs(item) < 1e21:
            parts.append(str(int(item)))
        elif isinstance(item, dict):
            parts.append("[object Object]")
        else:
            parts.append(str(item))
    return ",".join(parts)


def _js_number(value) -> float:
    """JavaScript Number(value) for JSON-shaped inputs; NaN when it has none.

    Mirrors the coercion the worker applies to tabIds, including the
    awkward corners: Number([7]) is 7 (an array stringifies first),
    Number("0x7") is 7, Number(null) is 0, and a several-hundred-digit
    integer is Infinity, not an exception.
    """
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        try:
            return float(value)
        except OverflowError:
            return math.inf if value > 0 else -math.inf
    if isinstance(value, str):
        return _js_number_from_string(value)
    if isinstance(value, (list, tuple)):
        return _js_number_from_string(_js_array_to_string(value))
    return float("nan")


def _param_tab_ids(params) -> list | None:
    """The tab IDs a group op will act on, computed the way the worker does.

    The worker coerces with Number() over the tabIds list (wrapping a
    non-list value), so a string, a float or a boolean can all name a tab
    by the time chrome.tabs.group sees them. The pause gate must read the
    same set, or a caller walks a paused tab past it with "7" or true.
    """
    if not isinstance(params, dict):
        return None
    if "tabIds" in params:
        raw = params["tabIds"]
    elif params.get("tabId") is not None:
        raw = [params["tabId"]]
    else:
        return None
    values = raw if isinstance(raw, (list, tuple)) else [raw]
    ids = []
    for value in values:
        number = _js_number(value)
        if math.isfinite(number) and number == int(number):
            ids.append(int(number))
    return ids or None


def _tab_id(tab_info) -> int | None:
    if not isinstance(tab_info, dict):
        return None
    try:
        return int(tab_info.get("id"))
    except (TypeError, ValueError):
        return None

logger = logging.getLogger("edge_bridge")


def setup_logging(home_dir: Path):
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    log_file = home_dir / "bridge.log"
    handler = logging.handlers.RotatingFileHandler(
        log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    formatter = logging.Formatter("[%(asctime)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    handler.setFormatter(formatter)
    logger.addHandler(handler)


# --- Failure diagnostics ---------------------------------------------------
# One bounded line per failed authenticated command, in the same rotating
# log, so a failure can be inspected after the fact. Only allowlisted
# fields are recorded: the action and the error code are mapped through
# the fixed sets below (anything else becomes "other"), the tab id and
# batch step are integers or "-", and the elapsed time and stage come from
# the dispatch itself. Arguments, error text, URLs and page content never
# reach the log. The context is per-thread and reset at the start of every
# request, because a keep-alive connection reuses its handler thread.

_KNOWN_ACTIONS = frozenset({
    "back", "batch", "check", "check_radio", "click", "close_tab", "console",
    "dblclick", "desktop_click", "desktop_cursor", "desktop_drag",
    "desktop_focus", "desktop_hold", "desktop_key", "desktop_launch",
    "desktop_move", "desktop_notify", "desktop_record", "desktop_screen",
    "desktop_scroll", "desktop_shot", "desktop_type", "desktop_wait",
    "desktop_window", "desktop_windows", "dialog", "drag", "elements",
    "eval", "fill", "forward", "get_active_tab", "get_text", "group_list",
    "group_move", "group_ungroup", "history_delete", "history_search",
    "hover", "interactive", "key", "list_tabs", "move", "nav", "ping",
    "reload", "reload_extension", "rightclick", "screenshot", "scroll",
    "select", "select_radio", "session_list", "session_prune",
    "session_start", "session_status", "session_stop", "set_doing",
    "snapshot", "spotlight", "spotlight_clear", "spotlight_status", "status",
    "switch_tab", "tab", "tab_close", "tab_new", "tab_switch", "tabs",
    "text", "type", "upload", "wait", "wait_for",
})

_KNOWN_CODES = frozenset({
    "bad_body", "bad_doing", "bad_host", "bad_name", "bad_params",
    "bad_request", "bad_selector", "bad_token", "browser_context",
    "click_covered", "deadline_exceeded", "desktop_aborted", "desktop_busy",
    "desktop_error", "desktop_launch_disabled", "desktop_unavailable",
    "desktop_unsupported", "eval_error", "extension_offline",
    "extension_outdated", "forbidden", "group_unsupported", "internal_error",
    "label_rejected", "lib_missing", "missing_token", "no_active_tab",
    "no_file_input", "not_found", "not_select", "option_not_found",
    "stale_ref", "stale_snapshot", "step_failed", "tab_busy", "tab_closed",
    "tab_not_found", "tab_paused", "target_ambiguous", "target_not_found",
    "timeout", "unknown_action", "unknown_session", "unsupported_frame",
    "user_takeover", "window_not_found",
})

_DIAG_STAGES = frozenset({"dispatch", "lock_wait", "extension_reply", "desktop"})

_diag = threading.local()


def _diag_reset() -> None:
    _diag.action = None
    _diag.tab_id = None
    _diag.step = None
    _diag.stage = "dispatch"
    _diag.lock_ms = None
    _diag.reply_ms = None


def _diag_begin(action, tab_id=None) -> None:
    _diag_reset()
    _diag.action = action
    _diag.tab_id = tab_id if type(tab_id) is int else None


def _log_command_failure(status, code, elapsed_ms, *, action=None, tab_id=None,
                         step=None, stage=None) -> None:
    a = action if action is not None else getattr(_diag, "action", None)
    a = a if a in _KNOWN_ACTIONS else "other"
    c = code if code in _KNOWN_CODES else "other"
    t = tab_id if tab_id is not None else getattr(_diag, "tab_id", None)
    t = t if type(t) is int else "-"
    s = step if step is not None else getattr(_diag, "step", None)
    s = s if type(s) is int else "-"
    st = stage if stage is not None else getattr(_diag, "stage", "dispatch")
    if st not in _DIAG_STAGES:
        st = "dispatch"
    try:
        ms = max(0, int(elapsed_ms))
    except (TypeError, ValueError):
        ms = 0
    logger.info("command_failed action=%s code=%s tab=%s step=%s status=%s "
                "elapsed_ms=%d stage=%s", a, c, t, s, status, ms, st)


def _chromium_major(ua: str | None) -> int | None:
    if not ua:
        return None
    m = re.search(r"(?:Chrome|Edg|Chromium)/(\d+)", ua)
    return int(m.group(1)) if m else None


def parse_version(v: str | None) -> tuple[int, ...]:
    if not v:
        return (0, 0, 0)
    parts = []
    for p in str(v).split("."):
        try:
            parts.append(int(p.split("-")[0]))
        except ValueError:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


class WebSocketConnection:
    def __init__(self, sock: socket.socket):
        self.sock = sock
        self.closed = False
        self._write_lock = threading.Lock()
        self.grace_timer: threading.Timer | None = None
        # The pairing challenge sent on connect; a pairing hello answers it with
        # an HMAC proof over this nonce instead of the raw token.
        self.challenge_nonce: str | None = None

    def send_frame(self, opcode: int, data: bytes) -> bool:
        if self.closed:
            return False
        length = len(data)
        header = bytearray([0x80 | (opcode & 0x0F)])
        if length < 126:
            header.append(length)
        elif length <= 0xFFFF:
            header.append(126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(127)
            header.extend(struct.pack("!Q", length))
        payload = bytes(header) + data
        with self._write_lock:
            try:
                self.sock.sendall(payload)
                return True
            except Exception:
                self.closed = True
                return False

    def send_text(self, text: str) -> bool:
        return self.send_frame(1, text.encode("utf-8"))

    def send_ping(self, data: bytes = b"") -> bool:
        return self.send_frame(9, data)

    def send_pong(self, data: bytes = b"") -> bool:
        return self.send_frame(10, data)

    def close_with_code(self, code: int = 1000, reason: str = ""):
        if not self.closed:
            try:
                payload = struct.pack("!H", code) + reason.encode("utf-8")
                self.send_frame(8, payload)
            except Exception:
                pass
            self.closed = True
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                self.sock.close()
            except Exception:
                pass

    def close(self):
        self.close_with_code(1000)


class HeldCommand:
    def __init__(self, cmd_id: str, payload: dict, event: threading.Event, deadline: float):
        self.id = cmd_id
        self.payload = payload
        self.event = event
        self.deadline = deadline


class BridgeState:
    def __init__(self, port: int, home: Path, token: str, pairing_required: bool = True,
                 heartbeat_sec: float = 20.0, pong_timeout_sec: float = 45.0,
                 lock_timeout_sec: float = 10.0, daemon_version: str | None = None,
                 session_idle_ttl_sec: float | None = None):
        self.port = port
        self.home = home
        self.token = token
        self.pairing_required = pairing_required
        self.heartbeat_sec = heartbeat_sec
        self.pong_timeout_sec = pong_timeout_sec
        self.daemon_version = daemon_version or os.environ.get("EDGE_BRIDGE_TEST_DAEMON_VERSION") or __version__

        self.lock = threading.RLock()
        self.ext: WebSocketConnection | None = None
        self.ext_version: str | None = None
        self.ext_ua: str | None = None
        self.timings: dict[str, dict] = {}
        self.ext_instance: str | None = None
        self.rejected_instance: str | None = None
        self.ext_accepted: bool = False
        self.extension_outdated: bool = False

        self.held: collections.deque[HeldCommand] = collections.deque()
        self.pending: dict[str, threading.Event] = {}
        self.results: dict[str, dict] = {}
        self.lock_timeout_sec = lock_timeout_sec
        self.sessions: dict[str, dict] = {}
        if session_idle_ttl_sec is None:
            session_idle_ttl_sec = config.session_idle_ttl_seconds()
        try:
            session_idle_ttl_sec = float(session_idle_ttl_sec)
        except (TypeError, ValueError):
            session_idle_ttl_sec = config.DEFAULT_SESSION_IDLE_TTL_SEC
        # Non-positive means "expire immediately or never"; neither is the
        # configured intent, so fall back like the env reader does.
        self.session_idle_ttl_sec = (session_idle_ttl_sec if session_idle_ttl_sec > 0
                                     else config.DEFAULT_SESSION_IDLE_TTL_SEC)
        # Refcount of commands currently dispatched for a session; expiry
        # never touches a session while this is non-zero for its token.
        self.session_inflight: dict[str, int] = {}
        # The one tokenless pin (#17): all session-less clients share it, a
        # single-operator convenience that follows switch/new like a session.
        self.cli_pin: int | None = None
        self.cli_pin_closed: bool = False
        self.tab_locks: dict[int, list] = {}
        # One pointer, one keyboard: desktop actions run one at a time whatever arrives.
        self.desktop = Desktop()
        self.desktop_lock = threading.Lock()

        # Presence pill / takeover state. paused_tabs maps a tab id to its pause
        # expiry (time.time()); the owning session is bookkeeping for /status
        # only, because the pause check itself is tab-absolute.
        self.paused_tabs: dict[int, float] = {}
        self.paused_by: dict[int, str | None] = {}
        self.paused_sessions: set[str] = set()
        self.desktop_paused: bool = False
        self.last_agent: str | None = None

        self.last_seen: float = 0.0
        self.last_pong: float = 0.0
        self.last_ping_sent: float = 0.0

    def mark_seen(self):
        self.last_seen = time.time()

    def mark_pong(self):
        self.last_pong = time.monotonic()
        self.mark_seen()

    def is_active_locked(self, ws: WebSocketConnection) -> bool:
        return self.ext is ws and self.ext_accepted and not ws.closed

    def accept_extension_locked(self, ws: WebSocketConnection, version: str | None,
                                instance: str | None = None):
        """Make ws the extension connection. Called only once ws has passed hello/pairing (or the
        pairing-off grace window), so a socket that never authenticates cannot displace the live one."""
        if ws.grace_timer:
            ws.grace_timer.cancel()
            ws.grace_timer = None
        if ws.closed:
            return
        old = self.ext
        if old is not ws:
            if old is not None:
                # Commands sent on the old socket can never be answered once it is
                # replaced; fail them now rather than leaving callers to time out.
                for cmd_id, event in list(self.pending.items()):
                    self.results[cmd_id] = {"success": False, "code": "extension_offline",
                                            "error": "Edge extension disconnected while the command was in flight."}
                    event.set()
                old.close()
            self.ext = ws
            now = time.monotonic()
            self.last_pong = now
            self.last_ping_sent = now
        self.ext_version = version
        self.ext_instance = instance
        self.ext_accepted = True
        self.extension_outdated = False
        self.mark_seen()
        self._drain_held_locked()

    def _drain_held_locked(self):
        now = time.time()
        while self.held:
            item = self.held.popleft()
            if now < item.deadline and self.ext and not self.ext.closed:
                # A command held across a reconnect still answers to a pause the
                # user set while it waited; it is completed here, never sent.
                p_action = item.payload.get("action") if isinstance(item.payload, dict) else None
                p_params = item.payload.get("params") if isinstance(item.payload, dict) else None
                p_tab = p_params.get("tabId") if isinstance(p_params, dict) else None
                blocked = None
                if isinstance(p_action, str):
                    blocked = self.pause_blocked_locked(
                        p_action, tab_id=p_tab if isinstance(p_tab, int) else None,
                        tab_ids=_param_tab_ids(p_params) if p_action in ("group_move", "group_ungroup") else None)
                if blocked is not None:
                    self.results[item.id] = blocked
                    item.event.set()
                    continue
                self.pending[item.id] = item.event
                self.ext.send_text(json.dumps(item.payload))

    def pause_blocked_locked(self, action: str, tab_id: int | None = None,
                             session_token: str | None = None,
                             tab_ids: list | None = None) -> dict | None:
        """The takeover result when this call is paused, else None. Caller holds the lock."""
        if action in PAUSE_ALLOW_ACTIONS:
            return None
        now = time.time()
        if action.startswith("desktop_"):
            return _takeover_result() if self.desktop_paused else None
        if session_token is not None and session_token in self.paused_sessions:
            return _takeover_result()
        if tab_id is not None:
            exp = self.paused_tabs.get(tab_id)
            if exp is not None:
                if exp > now:
                    # A spotlight draw on a paused tab gets its own code, as
                    # the agent guide promises; other actions keep takeover.
                    return _tab_paused_result() if action == "spotlight" else _takeover_result()
                del self.paused_tabs[tab_id]
                self.paused_by.pop(tab_id, None)
        if tab_ids and action in ("group_move", "group_ungroup"):
            # Group ops name their tabs in the plural, so the single-tab
            # gate above never sees them. Moving a tab the user has taken
            # over rearranges the strip under their hands; it waits like
            # any other touch of that tab. group_list is read-only
            # metadata and is not gated here.
            for tid in tab_ids:
                exp = self.paused_tabs.get(tid)
                if exp is None:
                    continue
                if exp > now:
                    return _takeover_result()
                del self.paused_tabs[tid]
                self.paused_by.pop(tid, None)
        return None

    def set_tab_pause_locked(self, tab_id: int, paused: bool, by: str | None = None) -> None:
        if paused:
            self.paused_tabs[tab_id] = time.time() + PAUSE_TTL_SEC
            self.paused_by[tab_id] = by
        else:
            self.paused_tabs.pop(tab_id, None)
            self.paused_by.pop(tab_id, None)

    def live_paused_tabs_locked(self) -> list[int]:
        now = time.time()
        return [t for t, exp in self.paused_tabs.items() if exp > now]

    def on_ws_closed(self, ws: WebSocketConnection):
        with self.lock:
            if ws.grace_timer:
                ws.grace_timer.cancel()
                ws.grace_timer = None
            if self.ext is ws:
                self.ext = None
                self.ext_accepted = False
                self.ext_instance = None
                # Commands already sent to this socket will never be answered;
                # fail them now instead of letting callers wait out the timeout.
                for cmd_id, event in list(self.pending.items()):
                    self.results[cmd_id] = {"success": False, "code": "extension_offline",
                                            "error": "Edge extension disconnected while the command was in flight."}
                    event.set()

    def session_create_locked(self, name: str | None = None, agent: str | None = None, doing: str | None = None) -> str:
        token = str(uuid.uuid4())
        if not name:
            name = "s-" + token[:8]
        now = time.time()
        self.sessions[token] = {"tabId": None, "tabClosed": False, "warned": set(),
                                "name": name, "created": now, "lastActivity": now,
                                "agent": agent, "doing": doing}
        if agent:
            self.last_agent = agent
        return token

    def session_stop_locked(self, token: str | None) -> bool:
        # The one teardown path: session_stop and idle expiry both end here.
        # Today a session owns no socket, tab, or lock of its own (its pinned
        # tab belongs to the browser, its tab lock is keyed by tab id and is
        # evicted on close/idle), so removing the entry is the whole teardown;
        # keep it that way by adding future cleanup here, not at call sites.
        if not token or token not in self.sessions:
            return False
        del self.sessions[token]
        self.session_inflight.pop(token, None)
        self.paused_sessions.discard(token)
        return True

    def session_touch_locked(self, token: str | None, now: float | None = None) -> None:
        sess = self.sessions.get(token) if token else None
        if sess is not None:
            sess["lastActivity"] = time.time() if now is None else now

    def session_dispatch_begin_locked(self, token: str | None, now: float | None = None) -> None:
        if not token or token not in self.sessions:
            return
        self.session_touch_locked(token, now=now)
        self.session_inflight[token] = self.session_inflight.get(token, 0) + 1

    def session_dispatch_end_locked(self, token: str | None) -> None:
        if not token:
            return
        count = self.session_inflight.get(token, 0)
        if count <= 1:
            self.session_inflight.pop(token, None)
        else:
            self.session_inflight[token] = count - 1

    def session_expire_idle_locked(self, now: float | None = None) -> list[str]:
        if now is None:
            now = time.time()
        expired = []
        for token, sess in list(self.sessions.items()):
            if self.session_inflight.get(token, 0) > 0:
                continue
            last = sess.get("lastActivity", sess.get("created", now))
            try:
                last = float(last)
            except (TypeError, ValueError):
                continue
            if now - last > self.session_idle_ttl_sec:
                expired.append(token)
        for token in expired:
            logger.info("Session %s expired after %.0fs idle", token[:8], self.session_idle_ttl_sec)
            self.session_stop_locked(token)
        return expired

    def session_prune_locked(self, now: float | None = None) -> int:
        if now is None:
            now = time.time()
        expired = self.session_expire_idle_locked(now=now)
        closed = [t for t, s in list(self.sessions.items())
                  if s.get("tabClosed") and self.session_inflight.get(t, 0) == 0]
        for token in closed:
            self.session_stop_locked(token)
        return len(expired) + len(closed)

    def session_list_locked(self, now: float | None = None) -> list[dict]:
        if now is None:
            now = time.time()
        self.session_expire_idle_locked(now=now)
        return [{"name": s.get("name", "s-?"), "tabId": s.get("tabId"),
                 "tabClosed": s.get("tabClosed", False),
                 "age_s": int(now - s.get("created", now))}
                for s in self.sessions.values()]

    def tab_lock_locked(self, tab_id: int) -> threading.Lock:
        now = time.monotonic()
        entry = self.tab_locks.get(tab_id)
        if entry is None:
            for tid, (_, used) in list(self.tab_locks.items()):
                if now - used > LOCK_IDLE_EVICT_SEC:
                    del self.tab_locks[tid]
            entry = [threading.Lock(), now]
            self.tab_locks[tab_id] = entry
        entry[1] = now
        return entry[0]

    def tab_lock_evict_locked(self, tab_id: int) -> None:
        self.tab_locks.pop(tab_id, None)


def _heartbeat_worker(state: BridgeState, stop_event: threading.Event):
    while not stop_event.is_set():
        time.sleep(0.1)
        to_close = None
        with state.lock:
            ws = state.ext
            if ws and not ws.closed:
                now = time.monotonic()
                if state.last_ping_sent > 0 and (now - state.last_pong > state.pong_timeout_sec):
                    logger.warning("Extension pong timeout (%.1fs); closing socket", now - state.last_pong)
                    to_close = ws
                elif now - state.last_ping_sent >= state.heartbeat_sec:
                    state.last_ping_sent = now
                    ws.send_text('{"ping": true}')

        if to_close:
            to_close.close()
            state.on_ws_closed(to_close)


def _valid_session_name(name) -> bool:
    if not isinstance(name, str) or not 1 <= len(name) <= 40:
        return False
    return all("a" <= c <= "z" or "A" <= c <= "Z" or "0" <= c <= "9" or c in "_-" for c in name)


def _strip_session_token(obj) -> None:
    if isinstance(obj, dict):
        obj.pop("sessionToken", None)
        for v in obj.values():
            _strip_session_token(v)
    elif isinstance(obj, list):
        for v in obj:
            _strip_session_token(v)


class BridgeRequestHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = config.http_idle_seconds()

    def log_message(self, format, *args):
        logger.info("%s %s", self.address_string(), format % args)

    def _respond(self, status: int, data: dict | list | None = None) -> bool:
        body = json.dumps(data).encode("utf-8") if data is not None else b""
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            if body:
                self.wfile.write(body)
                self.wfile.flush()
            return True
        except OSError:
            return False

    def _check_host(self) -> bool:
        host_header = self.headers.get("Host", "")
        port = self.server.state.port
        allowed = {
            f"127.0.0.1:{port}",
            f"localhost:{port}",
            f"[::1]:{port}",
            "127.0.0.1",
            "localhost",
            "[::1]",
        }
        return host_header.lower() in allowed

    def _is_browser_request(self) -> bool:
        if self.headers.get("Origin"):
            return True
        for h in self.headers:
            if h.lower().startswith("sec-fetch-"):
                return True
        return False

    def _read_body(self):
        raw = self.headers.get("Content-Length", "0")
        try:
            length = int(raw)
        except (TypeError, ValueError):
            return None, "Malformed Content-Length"
        if length < 0 or length > MAX_BODY_BYTES:
            return None, f"Body too large (max {MAX_BODY_BYTES} bytes)"
        if length == 0:
            return {}, None
        try:
            return json.loads(self.rfile.read(length).decode("utf-8")), None
        except Exception as e:
            return None, f"Malformed JSON body: {e}"

    def _read_exact(self, n: int) -> bytes | None:
        buf = bytearray()
        while len(buf) < n:
            try:
                chunk = self.connection.recv(n - len(buf))
            except (socket.timeout, OSError):
                return None
            if not chunk:
                return None
            buf.extend(chunk)
        return bytes(buf)

    def do_GET(self):
        _diag_reset()
        if not self._check_host():
            self._respond(421, {"success": False, "code": "bad_host", "error": "Invalid host"})
            return

        state = self.server.state

        if urlsplit(self.path).path == "/status":
            state.mark_seen()
            with state.lock:
                ext_connected = bool(state.ext and not state.ext.closed)
                ws_active = bool(state.ext and not state.ext.closed and state.ext_accepted)
                ext_ver = state.ext_version
                ext_inst = state.ext_instance
                rej_inst = state.rejected_instance
                ext_outdated = state.extension_outdated
                pending_count = len(state.pending) + len(state.held)
                session_count = len(state.sessions)
                pin_tab = state.cli_pin
                last_seen = state.last_seen
                paused_count = len(state.live_paused_tabs_locked())
                desktop_paused = state.desktop_paused
                agent_label = state.last_agent
                ext_ua = state.ext_ua
                timings = {
                    a: {"n": t["n"],
                        "avg_ms": round(t["total_ms"] / t["n"], 2),
                        "avg_ext_ms": round(t["ext_ms"] / t["n"], 2),
                        "max_ms": round(t["max_ms"], 2)}
                    for a, t in state.timings.items() if t["n"]
                }

            payload = {
                "bridge_running": True,
                "daemon_version": state.daemon_version,
                "pid": os.getpid(),
                "extension_version": ext_ver,
                "extension_instance": ext_inst,
                "rejected_instance": rej_inst,
                "extension_outdated": ext_outdated,
                "extension_connected": ext_connected,
                "websocket_active": ws_active,
                "last_seen_seconds_ago": round(time.time() - last_seen, 1) if last_seen > 0 else None,
                "pending": pending_count,
                "sessions": session_count,
                "features": [f for f in FEATURES
                             if f != "spotlight" or not ext_ver
                             or parse_version(ext_ver) >= parse_version(SPOTLIGHT_MIN_EXTENSION)],
                "paused_tabs": paused_count,
                "desktop_paused": desktop_paused,
                "browser_ua": ext_ua,
                "chromium_major": _chromium_major(ext_ua),
                "timings": timings,
                "agent": agent_label,
                "pin": pin_tab,
                "pairing_required": state.pairing_required,
                "data_dir": str(config.home()),
            }
            token_hdr = self.headers.get(config.TOKEN_HEADER)
            authed = bool(token_hdr) and hmac.compare_digest(
                token_hdr.encode("utf-8", "replace"), state.token.encode("utf-8"))
            if not authed:
                # The full payload is a fingerprinting kit for any local process
                # (pid, data dir, agent name, pairing state), so an unauthenticated
                # probe gets only what liveness checks and the onboarding page need.
                payload = {k: payload[k] for k in (
                    "bridge_running", "daemon_version", "extension_connected",
                    "websocket_active", "extension_outdated")}
            self._respond(200, payload)
            return

        if urlsplit(self.path).path == "/ws":
            upgrade = self.headers.get("Upgrade", "").lower()
            conn_hdr = self.headers.get("Connection", "").lower()
            if upgrade != "websocket" or "upgrade" not in conn_hdr:
                self._respond(400, {"success": False, "code": "bad_request", "error": "Expected WebSocket Upgrade"})
                return

            origin = self.headers.get("Origin", "")
            if not origin or not (origin.startswith("chrome-extension://") or origin.startswith("extension://")):
                self._respond(403, {"success": False, "code": "forbidden", "error": "Origin not allowed"})
                return

            key = self.headers.get("Sec-WebSocket-Key")
            if not key:
                self._respond(400, {"success": False, "code": "bad_request", "error": "Missing Sec-WebSocket-Key"})
                return

            accept_str = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()

            self.send_response(101, "Switching Protocols")
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", accept_str)
            self.end_headers()

            # The Origin header is spoofable by any local process, so the new socket stays a
            # candidate and does not touch the live extension connection until it is accepted.
            ws_conn = WebSocketConnection(self.connection)
            # Challenge first: a current extension answers with an HMAC proof over
            # this nonce, so the pair token never crosses the wire. Extensions that
            # predate the challenge ignore the frame and hello as before.
            ws_conn.challenge_nonce = secrets.token_hex(32)
            ws_conn.send_text(json.dumps({"type": "challenge", "nonce": ws_conn.challenge_nonce}))
            if not state.pairing_required:
                # Legacy mode (pairing=0): extensions older than 2.0 send no hello;
                # without pairing they are accepted after a short grace window.
                def grace_timeout():
                    with state.lock:
                        if state.ext is ws_conn:
                            return
                        current = state.ext
                        if (current is not None and state.ext_accepted and not current.closed
                                and time.monotonic() - state.last_pong <= state.pong_timeout_sec):
                            # A live extension holds the slot; a socket that sent no hello
                            # must not displace it (see accept_extension_locked).
                            return
                        state.accept_extension_locked(ws_conn, None)
                with state.lock:
                    ws_conn.grace_timer = threading.Timer(1.0, grace_timeout)
                    ws_conn.grace_timer.daemon = True
                    ws_conn.grace_timer.start()

            self.close_connection = True
            self.connection.settimeout(60.0)
            self._run_ws_loop(ws_conn)
            return

        if urlsplit(self.path).path in ("/poll", "/result"):
            self._respond(404, {"success": False, "code": "not_found", "error": "/poll and /result are removed in v2; use WebSocket /ws"})
            return

        self._respond(404, {"success": False, "code": "not_found", "error": "Unknown path"})

    def _run_ws_loop(self, ws_conn: WebSocketConnection):
        msg_buffer = bytearray()
        msg_opcode = None
        state = self.server.state

        try:
            while not ws_conn.closed:
                hdr = self._read_exact(2)
                if not hdr:
                    break
                fin = (hdr[0] >> 7) & 1
                opcode = hdr[0] & 0x0F
                has_mask = (hdr[1] >> 7) & 1
                length = hdr[1] & 0x7F
                if length == 126:
                    ext = self._read_exact(2)
                    if not ext:
                        break
                    length = struct.unpack("!H", ext)[0]
                elif length == 127:
                    ext = self._read_exact(8)
                    if not ext:
                        break
                    length = struct.unpack("!Q", ext)[0]

                mask = None
                if has_mask:
                    mask = self._read_exact(4)
                    if not mask:
                        break

                if length > MAX_FRAME_PAYLOAD:
                    logger.warning("Frame payload %d exceeds 16MB cap; closing 1009", length)
                    ws_conn.close_with_code(1009, "Message too big")
                    break

                payload = self._read_exact(length) if length > 0 else b""
                if payload is None:
                    break

                if has_mask and mask and payload:
                    m = mask * (len(payload) // 4) + mask[:len(payload) % 4]
                    payload = (int.from_bytes(payload, "big") ^ int.from_bytes(m, "big")).to_bytes(len(payload), "big")

                with state.lock:
                    active = state.is_active_locked(ws_conn)
                    if active:
                        state.mark_seen()

                if opcode == 9:  # Ping
                    ws_conn.send_pong(payload)
                elif opcode == 10:  # Pong
                    if active:
                        state.mark_pong()
                elif opcode == 8:  # Close
                    break
                else:
                    if opcode != 0:
                        msg_opcode = opcode
                        msg_buffer = bytearray(payload)
                    else:
                        msg_buffer.extend(payload)

                    if fin:
                        if msg_opcode == 1:
                            try:
                                data = json.loads(msg_buffer.decode("utf-8"))
                                self._handle_ws_json(data, ws_conn)
                            except Exception as e:
                                logger.debug("Failed to handle WS text: %s", e)
                        msg_buffer = bytearray()
                        msg_opcode = None
        finally:
            ws_conn.close()
            state.on_ws_closed(ws_conn)

    @staticmethod
    def _hello_authorized(state, hello: dict, ws_conn: WebSocketConnection) -> bool:
        """Pairing check for an extension hello. Current extensions answer the
        connect challenge with proof = HMAC-SHA256(token, nonce), so the token
        itself never crosses the wire; the legacy raw-token hello the store
        extension still sends is accepted as well."""
        proof = hello.get("proof")
        nonce = getattr(ws_conn, "challenge_nonce", None)
        if isinstance(proof, str) and nonce:
            expected = hmac.new(state.token.encode("utf-8"), nonce.encode("utf-8"),
                                hashlib.sha256).hexdigest()
            if hmac.compare_digest(proof.encode("utf-8"), expected.encode("utf-8")):
                return True
        token = hello.get("token")
        return isinstance(token, str) and hmac.compare_digest(
            token.encode("utf-8"), state.token.encode("utf-8"))

    def _handle_ws_json(self, data: dict, ws_conn: WebSocketConnection):
        state = self.server.state
        if not isinstance(data, dict):
            return

        if "hello" in data and isinstance(data["hello"], dict):
            hello = data["hello"]
            version = hello.get("version")
            if not isinstance(version, str):
                version = None
            if state.pairing_required:
                if not self._hello_authorized(state, hello, ws_conn):
                    # Closing only this socket: the accepted extension, if any, stays connected.
                    logger.warning("Pairing check failed for extension hello; closing 4001")
                    ws_conn.close_with_code(4001, "pairing_failed")
                    return
            instance = hello.get("instance")
            if not isinstance(instance, str):
                instance = None
            with state.lock:
                if (instance is not None
                        and state.ext_instance is not None
                        and state.ext and not state.ext.closed and state.ext_accepted
                        and instance != state.ext_instance):
                    logger.warning("Another browser instance connected (%s vs active %s); closing 4002",
                                   instance, state.ext_instance)
                    state.rejected_instance = instance
                    ws_conn.close_with_code(4002, "another browser is connected")
                    return
                if state.rejected_instance == instance:
                    state.rejected_instance = None
                state.accept_extension_locked(ws_conn, version, instance)
                ua = hello.get("ua")
                state.ext_ua = ua if isinstance(ua, str) else None

        with state.lock:
            if not state.is_active_locked(ws_conn):
                # Pongs and results from a socket that has not been accepted are ignored.
                return

        if data.get("pong") is True:
            state.mark_pong()

        if isinstance(data.get("control"), str):
            # Presence-pill control frames from the extension, the only client of
            # this socket. Fields are validated like everything else here; the
            # is_active check above already refused unaccepted sockets.
            control = data["control"]
            ack = None
            with state.lock:
                if control == "takeover":
                    tab_id, paused = data.get("tabId"), data.get("paused")
                    if isinstance(tab_id, int) and isinstance(paused, bool):
                        state.set_tab_pause_locked(tab_id, paused, by="extension")
                        ack = {"tabId": tab_id, "paused": paused}
                elif control == "desktop":
                    paused = data.get("paused")
                    if isinstance(paused, bool):
                        state.desktop_paused = paused
                        ack = {"desktop": True, "paused": paused}
                elif control == "snapshot":
                    tabs = data.get("pausedTabs")
                    if isinstance(tabs, list):
                        now = time.time()
                        state.paused_tabs = {t: now + PAUSE_TTL_SEC for t in tabs
                                             if isinstance(t, int)}
                        state.paused_by = {t: "extension" for t in state.paused_tabs}
                        ack = {"snapshot": True, "pausedTabs": sorted(state.paused_tabs)}
            if ack is not None and isinstance(data.get("id"), str):
                try:
                    ws_conn.send_text(json.dumps({"control_ack": data["id"], **ack}))
                except Exception:
                    pass
            return

        if "id" in data and "result" in data:
            cmd_id = data["id"]
            result = data["result"]
            if not isinstance(cmd_id, str) or not isinstance(result, dict):
                logger.warning("Dropping malformed extension result: id=%r result type=%s",
                               cmd_id, type(result).__name__)
                return
            with state.lock:
                if cmd_id in state.pending and state.is_active_locked(ws_conn):
                    err = result.get("error") if isinstance(result, dict) else ""
                    code = result.get("code") if isinstance(result, dict) else ""
                    is_unknown = (isinstance(err, str) and err.startswith("Unknown action")) or code == "unknown_action"
                    if is_unknown and (state.ext_version is None or parse_version(state.ext_version) < parse_version(config.MIN_EXTENSION_VERSION)):
                        state.extension_outdated = True
                        result = {
                            "success": False,
                            "code": "extension_outdated",
                            "error": f"Extension {state.ext_version or 'older than 2.0.0'} is connected; daemon {state.daemon_version} needs extension {config.MIN_EXTENSION_VERSION} or newer. Update it from the Edge Add-ons store, or reload the unpacked extension from {config.extension_dir()}."
                        }
                    state.results[cmd_id] = result
                    ev = state.pending.pop(cmd_id)
                    ev.set()

    def do_POST(self):
        _diag_reset()
        if not self._check_host():
            self._respond(421, {"success": False, "code": "bad_host", "error": "Invalid host"})
            return

        state = self.server.state

        if urlsplit(self.path).path == "/exec":
            if self._is_browser_request():
                self._respond(403, {"success": False, "code": "browser_context", "error": "/exec is not reachable from browser context"})
                return

            token_hdr = self.headers.get(config.TOKEN_HEADER)
            if not token_hdr:
                self._respond(401, {"success": False, "code": "missing_token", "error": "X-Bridge-Token header required"})
                return
            if not hmac.compare_digest(token_hdr.encode("utf-8", "replace"), state.token.encode("utf-8")):
                self._respond(401, {"success": False, "code": "bad_token", "error": "Invalid token"})
                return

            req, err = self._read_body()
            if err is not None or not isinstance(req, dict):
                self._respond(400, {"success": False, "code": "bad_body", "error": err or "Invalid JSON object"})
                return

            action = req.get("action")
            if not isinstance(action, str) or not action:
                self._respond(400, {"success": False, "code": "bad_body", "error": "Missing action field"})
                return

            params = req.get("params") or {}
            if not isinstance(params, dict):
                self._respond(400, {"success": False, "code": "bad_body", "error": "params must be an object"})
                return
            timeout = config.call_timeout(req.get("timeout", 20))
            _diag_begin(action, params.get("tabId"))
            t_req = time.perf_counter()
            req_agent = _clean_agent_label(req.get("agent"))
            req_doing = _clean_doing_label(req.get("doing"))
            session_token = req.get("sessionToken")
            if session_token is not None and not isinstance(session_token, str):
                self._respond(200, {"success": False, "code": "unknown_session",
                                    "error": "Unknown or expired sessionToken. Mint one with session_start."})
                return

            if action == "session_start":
                name = params.get("name")
                if name is not None and not _valid_session_name(name):
                    self._respond(200, {"success": False, "code": "bad_name",
                                        "error": "Invalid session name: use 1-40 chars of A-Z a-z 0-9 _ -."})
                    return
                agent = _clean_agent_label(params.get("agent")) or req_agent
                if params.get("agent") and agent is None:
                    self._respond(200, {"success": False, "code": "bad_name",
                                        "error": "Invalid agent label: use 1-40 printable characters."})
                    return
                doing = _clean_doing_label(params.get("doing")) or req_doing
                if params.get("doing") and doing is None:
                    self._respond(200, {"success": False, "code": "bad_doing",
                                        "error": "Invalid doing label: use 1-60 printable characters."})
                    return
                if doing and _doing_label_rejected(doing):
                    self._respond(200, {"success": False, "code": "label_rejected",
                                        "error": "A doing label is plain text; links are not allowed."})
                    return
                with state.lock:
                    token = state.session_create_locked(name, agent=agent, doing=doing)
                    sess_name = state.sessions[token]["name"]
                self._respond(200, {"success": True, "sessionToken": token, "name": sess_name,
                                    "agent": agent, "doing": doing})
                return

            if action in ("session_status", "session_stop"):
                with state.lock:
                    sess = state.sessions.get(session_token) if session_token else None
                    if sess is None:
                        self._respond(200, {"success": False, "code": "unknown_session",
                                            "error": "Unknown or expired sessionToken. Mint one with session_start."})
                        return
                    if action == "session_stop":
                        stop_tab = sess.get("tabId")
                        was_paused = session_token in state.paused_sessions or (
                            stop_tab is not None and stop_tab in state.paused_tabs)
                        state.session_stop_locked(session_token)
                        if stop_tab is not None:
                            state.paused_tabs.pop(stop_tab, None)
                            state.paused_by.pop(stop_tab, None)
                        ext_ws = state.ext if state.ext_accepted else None
                        if was_paused and stop_tab is not None and ext_ws is not None and not ext_ws.closed:
                            try:
                                ext_ws.send_text(json.dumps(
                                    {"control": "state", "tabId": stop_tab, "paused": False}))
                            except Exception:
                                pass
                        self._respond(200, {"success": True, "stopped": True})
                        return
                    now = time.time()
                    self._respond(200, {"success": True, "name": sess.get("name", "s-?"),
                                        "tabId": sess["tabId"], "tabClosed": sess["tabClosed"],
                                        "agent": sess.get("agent"), "doing": sess.get("doing"),
                                        "paused": session_token in state.paused_sessions or (
                                            sess.get("tabId") is not None
                                            and sess.get("tabId") in state.paused_tabs),
                                        "age_s": int(now - sess.get("created", now))})
                    return

            if action in ("session_list", "session_prune"):
                # Lazy expiry: no timer thread. Listing/pruning is where the
                # daemon already sweeps sessions, so idle expiry rides along;
                # a session nobody ever lists/prunes simply stays listed
                # until someone does, which is harmless.
                with state.lock:
                    if action == "session_prune":
                        dropped = state.session_prune_locked()
                        self._respond(200, {"success": True, "dropped": dropped})
                        return
                    items = state.session_list_locked()
                self._respond(200, {"success": True, "sessions": items})
                return

            session = None
            if session_token is not None:
                with state.lock:
                    session = state.sessions.get(session_token)
                if session is None:
                    _log_command_failure(200, "unknown_session",
                                         (time.perf_counter() - t_req) * 1000)
                    self._respond(200, {"success": False, "code": "unknown_session",
                                        "error": "Unknown or expired sessionToken. Mint one with session_start."})
                    return

            if action == "set_doing":
                # The activity label: stored on the session (it rides every
                # later frame, like the agent label) and forwarded at once
                # to the tab it describes, so a showing title updates live.
                raw_doing = params.get("doing")
                if raw_doing is not None and not isinstance(raw_doing, str):
                    self._respond(200, {"success": False, "code": "bad_params",
                                        "error": "set_doing needs doing as a string (an empty string clears it)."})
                    return
                cleaned_doing = _clean_doing_label(raw_doing)
                if raw_doing and cleaned_doing is None:
                    self._respond(200, {"success": False, "code": "bad_doing",
                                        "error": "Invalid doing label: use 1-60 printable characters."})
                    return
                if cleaned_doing and _doing_label_rejected(cleaned_doing):
                    self._respond(200, {"success": False, "code": "label_rejected",
                                        "error": "A doing label is plain text; links are not allowed."})
                    return
                tab_hint = params.get("tabId")
                target_tab = tab_hint if isinstance(tab_hint, int) and not isinstance(tab_hint, bool) \
                    else (session.get("tabId") if session else None)
                if target_tab is not None:
                    doing_agent = (_clean_agent_label(session.get("agent")) if session else None) or req_agent
                    res, _sc = self._dispatch_once(state, "set_doing", {"tabId": int(target_tab)},
                                                   time.time() + timeout, True,
                                                   agent=doing_agent, doing=cleaned_doing)
                    if not (isinstance(res, dict) and res.get("success")):
                        # The label did not land: the session keeps its old
                        # one, so daemon, worker and client stay in step.
                        _log_command_failure(
                            _sc, res.get("code") if isinstance(res, dict) else None,
                            (time.perf_counter() - t_req) * 1000)
                        self._respond(200, res)
                        return
                    res = {**res, "doing": cleaned_doing}
                if session_token is not None:
                    with state.lock:
                        sess_now = state.sessions.get(session_token)
                        if sess_now is not None:
                            sess_now["doing"] = cleaned_doing
                if target_tab is not None:
                    self._respond(200, res)
                    return
                self._respond(200, {"success": True, "doing": cleaned_doing})
                return

            tab_scoped = _is_tab_scoped(action)
            if session is not None and tab_scoped and action not in PIN_MUTATING_ACTIONS:
                with state.lock:
                    closed = session["tabClosed"]
                if closed:
                    _log_command_failure(200, "tab_closed",
                                         (time.perf_counter() - t_req) * 1000)
                    self._respond(200, {"success": False, "code": "tab_closed",
                                        "error": "Session tab is closed. Use switch or new to re-pin."})
                    return

            if session is None and tab_scoped and action not in PIN_MUTATING_ACTIONS \
                    and params.get("tabId") is None:
                with state.lock:
                    pin_closed = state.cli_pin_closed
                if pin_closed:
                    _log_command_failure(200, "tab_closed",
                                         (time.perf_counter() - t_req) * 1000)
                    self._respond(200, {"success": False, "code": "tab_closed",
                                        "error": "Pinned tab is closed. Use switch or new to re-pin."})
                    return

            if tab_scoped and params.get("tabId") is not None and type(params["tabId"]) is not int:
                self._respond(200, {"success": False, "code": "bad_params",
                                    "error": "tabId must be an integer"})
                return

            if action == "batch":
                # Hold the session in flight for the whole batch, including
                # its sleep steps, not just each dispatched step.
                if session_token is not None:
                    with state.lock:
                        state.session_dispatch_begin_locked(session_token)
                try:
                    self._exec_batch(state, session_token, session, params, timeout,
                                     agent=_clean_agent_label(session.get("agent")) if session else req_agent,
                                     doing=(session.get("doing") if session else None) or req_doing)
                finally:
                    if session_token is not None:
                        with state.lock:
                            state.session_dispatch_end_locked(session_token)
                return

            _strip_session_token(params)
            forward_tab = self._resolve_forward_tab(state, session, params, tab_scoped, action)
            agent_label = (_clean_agent_label(session.get("agent")) if session else None) or req_agent
            doing_label = (session.get("doing") if session else None) or req_doing
            if agent_label:
                with state.lock:
                    state.last_agent = agent_label
            with state.lock:
                blocked = state.pause_blocked_locked(action, tab_id=forward_tab,
                                                     session_token=session_token,
                                                     tab_ids=_param_tab_ids(params) if action in ("group_move", "group_ungroup") else None)
            if blocked is not None:
                _log_command_failure(200, blocked.get("code"),
                                     (time.perf_counter() - t_req) * 1000,
                                     stage="dispatch")
                self._respond(200, blocked)
                return
            res, status_code = self._dispatch_guarded(state, action, params, time.time() + timeout,
                                                      tab_scoped, forward_tab, session_token=session_token, agent=agent_label, doing=doing_label)
            self._after_result(state, session_token, session, action, params, forward_tab, res)
            if not (isinstance(res, dict) and res.get("success")):
                _log_command_failure(status_code,
                                     res.get("code") if isinstance(res, dict) else None,
                                     (time.perf_counter() - t_req) * 1000)
            self._respond(status_code, res)
            return

        if urlsplit(self.path).path in ("/poll", "/result"):
            self._respond(404, {"success": False, "code": "not_found", "error": "/poll and /result are removed in v2; use WebSocket /ws"})
            return

        self._respond(404, {"success": False, "code": "not_found", "error": "Unknown path"})

    def _resolve_forward_tab(self, state, session, params, tab_scoped, action=None):
        if not tab_scoped:
            return None
        explicit = params.get("tabId")
        if explicit is not None:
            if type(explicit) is not int:
                return None
            params["tabId"] = explicit
            return explicit
        if action in CLOSING_ACTIONS:
            return None
        if session is not None:
            with state.lock:
                pin = session["tabId"]
            if pin is not None:
                params["tabId"] = pin
                return int(pin)
        elif session is None:
            with state.lock:
                pin = state.cli_pin
            if pin is not None:
                params["tabId"] = pin
                return int(pin)
        return None

    def _dispatch_guarded(self, state, action, params, deadline, tab_scoped, forward_tab,
                          session_token=None, agent=None, doing=None):
        # Narrowest activity hook: every real command for a session, single
        # or batch step, funnels through here, while session_start/status/
        # stop/list/prune and /status never do. Touching at dispatch also
        # marks the session in flight until the command finishes.
        if session_token is not None:
            with state.lock:
                state.session_dispatch_begin_locked(session_token)
        try:
            tab_lock = None
            if forward_tab is not None:
                with state.lock:
                    tab_lock = state.tab_lock_locked(forward_tab)
                # Waiting for the lock counts against the deadline, so a queued call can't run after its caller gave up.
                # The stage is set before each wait, so a failure line names
                # the wait that expired, not a guess from the result code.
                _diag.stage = "lock_wait"
                t_lock = time.perf_counter()
                acquired = tab_lock.acquire(timeout=max(0.0, min(state.lock_timeout_sec, deadline - time.time())))
                _diag.lock_ms = (time.perf_counter() - t_lock) * 1000
                if not acquired:
                    return ({"success": False, "code": "tab_busy", "tabId": forward_tab,
                             "error": f"Tab {forward_tab} is busy; another call holds its lock"}, 200)
                _diag.stage = "dispatch"
            try:
                # Execution-time recheck: the pause may have landed while this call
                # waited on the tab lock, and an admission-time pass proves nothing
                # about the moment the action actually runs.
                with state.lock:
                    blocked = state.pause_blocked_locked(action, tab_id=forward_tab,
                                                         session_token=session_token,
                                                         tab_ids=_param_tab_ids(params) if action in ("group_move", "group_ungroup") else None)
                if blocked is not None:
                    return (blocked, 200)
                return self._dispatch_once(state, action, params, deadline, tab_scoped, agent=agent, doing=doing)
            finally:
                if tab_lock is not None:
                    tab_lock.release()
        finally:
            if session_token is not None:
                with state.lock:
                    state.session_dispatch_end_locked(session_token)

    @staticmethod
    def _dispatch_desktop(state, action, params, deadline):
        wait = max(0.0, min(state.lock_timeout_sec, deadline - time.time()))
        _diag.stage = "lock_wait"
        t_lock = time.perf_counter()
        acquired = state.desktop_lock.acquire(timeout=wait)
        _diag.lock_ms = (time.perf_counter() - t_lock) * 1000
        if not acquired:
            return ({"success": False, "code": "desktop_busy",
                     "error": "another desktop action is running; retry shortly"}, 200)
        _diag.stage = "desktop"
        try:
            with state.lock:
                blocked = state.pause_blocked_locked(action)
            if blocked is not None:
                _diag.stage = "dispatch"
                return (blocked, 200)
            return (state.desktop.handle(action, params, remaining=deadline - time.time()), 200)
        finally:
            state.desktop_lock.release()

    @staticmethod
    def _record_timing(state, action, total_ms, ext_ms):
        with state.lock:
            t = state.timings.get(action)
            if t is None:
                t = state.timings[action] = {"n": 0, "total_ms": 0.0, "ext_ms": 0.0, "max_ms": 0.0}
            t["n"] += 1
            t["total_ms"] += total_ms
            t["ext_ms"] += ext_ms
            if total_ms > t["max_ms"]:
                t["max_ms"] = total_ms

    def _dispatch_once(self, state, action, params, deadline, tab_scoped, agent=None, doing=None):
        if action.startswith("desktop_"):
            return BridgeRequestHandler._dispatch_desktop(state, action, params, deadline)
        t_start = time.perf_counter()
        fwd_params = dict(params)
        if tab_scoped:
            fwd_params["deadlineMs"] = int(max(time.time(), deadline - DEADLINE_MARGIN_SEC) * 1000)
        cmd_id = str(uuid.uuid4())
        event = threading.Event()
        cmd_payload = {"id": cmd_id, "action": action, "params": fwd_params}
        if agent:
            cmd_payload["agent"] = agent
        if doing:
            cmd_payload["doing"] = doing
        elif action == "set_doing":
            # An explicit clear: the worker must see the key with a null
            # value, or it cannot tell "cleared" from "not mentioned".
            cmd_payload["doing"] = None
        t_sent = None
        with state.lock:
            live = bool(state.ext and not state.ext.closed and state.ext_accepted)
            if live:
                state.pending[cmd_id] = event
                if not state.ext.send_text(json.dumps(cmd_payload)):
                    state.pending.pop(cmd_id, None)
                    live = False
                else:
                    t_sent = time.perf_counter()
        if not live:
            return ({"success": False, "code": "extension_offline",
                     "error": "Edge extension is not connected. Open Edge and check the Agent Browser Bridge popup shows Connected."}, 504)
        # From here the call is waiting on the extension's reply; that wait
        # is measured apart from the tab-lock wait in _dispatch_guarded.
        _diag.stage = "extension_reply"
        rem = max(0.01, deadline - time.time())
        finished = event.wait(timeout=rem)
        _diag.reply_ms = (time.perf_counter() - (t_sent or t_start)) * 1000
        with state.lock:
            state.pending.pop(cmd_id, None)
            if finished:
                res = state.results.pop(cmd_id, None)
                if res is not None:
                    t_end = time.perf_counter()
                    self._record_timing(state, action,
                                        (t_end - t_start) * 1000,
                                        (t_end - (t_sent or t_start)) * 1000)
                    if (action.startswith("spotlight") and isinstance(res, dict)
                            and not res.get("success")
                            and (res.get("code") == "unknown_action"
                                 or str(res.get("error", "")).startswith("Unknown action"))
                            and state.ext_version is not None
                            and parse_version(state.ext_version) < parse_version(SPOTLIGHT_MIN_EXTENSION)):
                        res = {"success": False, "code": "extension_outdated",
                               "error": f"Extension {state.ext_version} is connected; Spotlight needs extension {SPOTLIGHT_MIN_EXTENSION} or newer. Update it from the Edge Add-ons store, or reload the unpacked extension from {config.extension_dir()}."}
                    return (res, 200)
            state.results.pop(cmd_id, None)
            return ({"success": False, "code": "timeout",
                     "error": "Command timed out waiting for Edge extension response"}, 504)

    def _after_result(self, state, session_token, session, action, params, forward_tab, res):
        if not isinstance(res, dict):
            return
        if forward_tab is not None and (res.get("code") == "tab_not_found"
                                        or (action in CLOSING_ACTIONS and res.get("success"))):
            with state.lock:
                state.tab_lock_evict_locked(forward_tab)
        if session is None and session_token is None:
            # Tokenless pin (#17), mirroring the session rules below: switch/new
            # set it, the first successful tab-bound result sets it while empty,
            # an explicit tabId is a one-shot override that leaves it alone.
            tab_info = res.get("tab") if isinstance(res.get("tab"), dict) else None
            tab_id = _tab_id(tab_info)
            with state.lock:
                if action in PIN_MUTATING_ACTIONS and res.get("success") and tab_id is not None:
                    state.cli_pin = tab_id
                    state.cli_pin_closed = False
                elif state.cli_pin is None and forward_tab is None and res.get("success") \
                        and tab_id is not None:
                    state.cli_pin = tab_id
                if forward_tab is not None and forward_tab == state.cli_pin:
                    if res.get("code") == "tab_not_found":
                        if not state.cli_pin_closed:
                            logger.warning("Pinned tab %s closed; tokenless calls are now sticky tab_closed", forward_tab)
                        state.cli_pin_closed = True
                    elif action in CLOSING_ACTIONS and res.get("success"):
                        # A close sent through the bridge is deliberate: clear
                        # the pin so the next call re-resolves, as Edge does.
                        state.cli_pin = None
                        state.cli_pin_closed = False
            return
        if session is None or session_token is None:
            return
        with state.lock:
            sess = state.sessions.get(session_token)
            if sess is None:
                return
            tab_info = res.get("tab") if isinstance(res.get("tab"), dict) else None
            tab_id = _tab_id(tab_info)
            if action in PIN_MUTATING_ACTIONS and res.get("success") and tab_id is not None:
                sess["tabId"] = tab_id
                sess["tabClosed"] = False
            elif sess.get("tabId") is None and res.get("success") and tab_id is not None:
                sess["tabId"] = tab_id
            if forward_tab is not None and forward_tab == sess.get("tabId"):
                if res.get("code") == "tab_not_found" \
                        or (action in CLOSING_ACTIONS and res.get("success")):
                    sess["tabClosed"] = True
                    if "tab_closed" not in sess["warned"]:
                        sess["warned"].add("tab_closed")
                        logger.warning("Session tab %s closed; session is now sticky tab_closed", forward_tab)


    def _exec_batch(self, state, session_token, session, params, timeout, agent=None, doing=None):
        steps = params.get("steps") or []
        if not isinstance(steps, list):
            _log_command_failure(400, "bad_body", 0, action="batch", stage="dispatch")
            self._respond(400, {"success": False, "code": "bad_body", "error": "steps must be a list"})
            return
        _strip_session_token(params)
        results = []
        top_tab = params.get("tabId")
        deadline = time.time() + timeout
        for i, step in enumerate(steps):
            if not isinstance(step, dict):
                err = f"step {i + 1} needs an action string"
                results.append({"success": False, "code": "bad_params", "error": err})
                _log_command_failure(200, "bad_params", 0, action="batch", step=i, stage="dispatch")
                self._respond(200, {"success": False, "code": "bad_params", "error": err,
                                    "stoppedAt": None, "results": results})
                return
            s_action = step.get("action")
            if not isinstance(s_action, str) or not s_action:
                err = f"step {i + 1} needs an action string"
                results.append({"success": False, "code": "bad_params", "error": err})
                _log_command_failure(200, "bad_params", 0, action="batch", step=i, stage="dispatch")
                self._respond(200, {"success": False, "code": "bad_params", "error": err,
                                    "stoppedAt": s_action, "results": results})
                return
            pause = 0.0
            if s_action in ("sleep", "wait_ms"):
                try:
                    pause = max(0.0, float(step.get("ms", 100)) / 1000.0)
                except (TypeError, ValueError):
                    pass
            # The caller stops listening shortly after the deadline, so no step may start or sleep past it.
            if time.time() + pause >= deadline:
                err = (f"Step {i + 1} ({s_action}) doesn't fit in what is left of the batch's {timeout:g} s, "
                       "so it and the steps after it did not run")
                results.append({"success": False, "code": "timeout", "error": err})
                _log_command_failure(200, "timeout", 0, action=s_action, step=i, stage="dispatch")
                self._respond(200, {"success": False, "code": "timeout", "error": err,
                                    "stoppedAt": s_action, "results": results})
                return
            if s_action in ("sleep", "wait_ms"):
                time.sleep(pause)
                results.append({"action": "sleep", "success": True, "ms": step.get("ms", 100)})
                continue
            if s_action == "batch":
                # The extension runs a nested batch's steps without its per-tab checks.
                err = "a batch step can't be another batch"
                results.append({"success": False, "code": "bad_params", "error": err})
                _log_command_failure(200, "bad_params", 0, action=s_action, step=i, stage="dispatch")
                self._respond(200, {"success": False, "code": "bad_params", "error": err,
                                    "stoppedAt": "batch", "results": results})
                return
            s_params = {k: v for k, v in step.items() if k not in ("action", "params")}
            nested = step.get("params")
            if isinstance(nested, dict):
                merged = dict(nested)
                merged.update(s_params)
                s_params = merged
            if "tabId" not in s_params and top_tab is not None:
                s_params["tabId"] = top_tab
            s_tab_scoped = _is_tab_scoped(s_action)
            if s_tab_scoped and s_params.get("tabId") is not None and type(s_params["tabId"]) is not int:
                err = "tabId must be an integer"
                results.append({"success": False, "code": "bad_params", "error": err})
                _log_command_failure(200, "bad_params", 0, action=s_action, step=i, stage="dispatch")
                self._respond(200, {"success": False, "code": "bad_params", "error": err,
                                    "stoppedAt": s_action, "results": results})
                return
            step_doing = doing
            is_doing_step = s_action == "set_doing"
            if is_doing_step:
                # A batch step gets the same treatment as the top-level
                # action: validate the label, carry it on this step's own
                # frame, and store it on the session once the step lands.
                raw_step = s_params.get("doing")
                if raw_step is not None and not isinstance(raw_step, str):
                    err = "set_doing needs doing as a string (an empty string clears it)"
                    results.append({"success": False, "code": "bad_params", "error": err})
                    _log_command_failure(200, "bad_params", 0, action=s_action, step=i, stage="dispatch")
                    self._respond(200, {"success": False, "code": "bad_params", "error": err,
                                        "stoppedAt": s_action, "results": results})
                    return
                cleaned_step = _clean_doing_label(raw_step)
                if raw_step and cleaned_step is None:
                    err = "Invalid doing label: use 1-60 printable characters."
                    results.append({"success": False, "code": "bad_doing", "error": err})
                    _log_command_failure(200, "bad_doing", 0, action=s_action, step=i, stage="dispatch")
                    self._respond(200, {"success": False, "code": "bad_doing", "error": err,
                                        "stoppedAt": s_action, "results": results})
                    return
                if cleaned_step and _doing_label_rejected(cleaned_step):
                    err = "A doing label is plain text; links are not allowed."
                    results.append({"success": False, "code": "label_rejected", "error": err})
                    _log_command_failure(200, "label_rejected", 0, action=s_action, step=i, stage="dispatch")
                    self._respond(200, {"success": False, "code": "label_rejected", "error": err,
                                        "stoppedAt": s_action, "results": results})
                    return
                step_doing = cleaned_step
            forward_tab = self._resolve_forward_tab(state, session, s_params, s_tab_scoped, s_action)
            _diag.action = s_action
            _diag.step = i
            _diag.tab_id = forward_tab if type(forward_tab) is int else None
            _diag.stage = "dispatch"
            t_step = time.perf_counter()
            res, step_status = self._dispatch_guarded(state, s_action, s_params, deadline, s_tab_scoped, forward_tab,
                                            session_token=session_token, agent=agent, doing=step_doing)
            self._after_result(state, session_token, session, s_action, s_params, forward_tab, res)
            if not (isinstance(res, dict) and res.get("success")):
                _log_command_failure(step_status,
                                     res.get("code") if isinstance(res, dict) else None,
                                     (time.perf_counter() - t_step) * 1000)
            if is_doing_step:
                if res and res.get("success"):
                    # Later steps in this batch carry the new label too.
                    doing = step_doing
                    if session_token is not None:
                        with state.lock:
                            sess_now = state.sessions.get(session_token)
                            if sess_now is not None:
                                sess_now["doing"] = step_doing
            results.append(res)
            if res and res.get("success") is False and step.get("stopOnError", True) is not False:
                self._respond(200, {"success": False, "code": res.get("code") or "step_failed",
                                    "error": res.get("error"), "stoppedAt": s_action, "results": results})
                return
        self._respond(200, {"success": True, "count": len(results), "results": results})


class BridgeServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    # Windows SO_REUSEADDR lets a second daemon bind a port the first already listens on.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, server_address, RequestHandlerClass, state: BridgeState):
        self.state = state
        super().__init__(server_address, RequestHandlerClass)

    def server_bind(self):
        # HTTPServer.server_bind calls socket.getfqdn(), which can block ~30 s on macOS hosts
        # without a resolvable FQDN, before the socket listens. The name is never used.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def run_server(host="127.0.0.1", port=None, home=None, require_pairing=None) -> None:
    if port is None:
        port = config.port()
    if home is None:
        home = config.home()
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)

    if require_pairing is None:
        cfg = config.read_config()
        if "pairing" in cfg:
            require_pairing = cfg["pairing"] != "0"
        else:
            # Pairing is the default: without it any local process can impersonate
            # the extension on the WebSocket channel. Persist the choice so it is
            # visible in the config file and survives restarts; pairing=0 is the
            # legacy opt-out for pre-pairing extensions.
            require_pairing = True
            cfg["pairing"] = "1"
            config.write_config(cfg)

    token = config.ensure_token()
    setup_logging(home)

    state = BridgeState(
        port=port,
        home=home,
        token=token,
        pairing_required=require_pairing,
        heartbeat_sec=config.heartbeat_seconds(),
        pong_timeout_sec=config.pong_timeout_seconds(),
        lock_timeout_sec=config.lock_timeout_seconds(),
        session_idle_ttl_sec=config.session_idle_ttl_seconds(),
    )

    stop_event = threading.Event()
    server = BridgeServer((host, port), BridgeRequestHandler, state=state)

    hb_thread = threading.Thread(target=_heartbeat_worker, args=(state, stop_event), daemon=True)
    hb_thread.start()

    pid_file = config.pid_path()
    pid_file.write_text(str(os.getpid()), encoding="utf-8")
    import atexit
    atexit.register(lambda: pid_file.unlink(missing_ok=True))
    logger.info("Starting Agent Browser Bridge daemon v%s on %s:%d (pid %d)", state.daemon_version, host, port, os.getpid())

    try:
        server.serve_forever()
    finally:
        stop_event.set()
        try:
            server.server_close()
        except Exception:
            pass
        try:
            state.desktop.close()
        except Exception as e:
            logger.warning("Desktop layer did not close cleanly: %s", e)
        with state.lock:
            if state.ext:
                try:
                    state.ext.close()
                except Exception:
                    pass
        try:
            pid_file.unlink(missing_ok=True)
        except OSError:
            pass
        logger.info("Daemon stopped")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Agent Browser Bridge daemon")
    parser.add_argument("--port", type=int, default=None, help="Port to listen on")
    pairing_group = parser.add_mutually_exclusive_group()
    pairing_group.add_argument("--require-pairing", action="store_true", help="Require pairing token (the default)")
    pairing_group.add_argument("--no-pairing", action="store_true",
                               help="Disable pairing (legacy: the extension channel accepts any local process)")
    args = parser.parse_args(argv)

    pairing = None
    if args.require_pairing or args.no_pairing:
        pairing = bool(args.require_pairing)
        cfg = config.read_config()
        cfg["pairing"] = "1" if pairing else "0"
        config.write_config(cfg)

    try:
        run_server(port=args.port, require_pairing=pairing)
    except KeyboardInterrupt:
        return 0
    except Exception as e:
        logger.error("Daemon crashed: %s", e, exc_info=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
