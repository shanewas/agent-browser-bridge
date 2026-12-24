"""Tests for agent_browser_bridge.mcp server."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path
import pytest
from tests.fake_extension import FakeExtension
from tests.support import free_port

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def mcp_proc(daemon, fake_ext):
    env = dict(
        os.environ,
        EDGE_BRIDGE_HOME=str(daemon.home),
        EDGE_BRIDGE_PORT=str(daemon.port),
        PYTHONUNBUFFERED="1",
    )
    proc = subprocess.Popen(
        [sys.executable, "-u", "-m", "agent_browser_bridge.mcp"],
        cwd=ROOT,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    yield proc
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except Exception:
            proc.kill()


def send_rpc(proc, msg):
    line = json.dumps(msg).encode("utf-8") + b"\n"
    proc.stdin.write(line)
    proc.stdin.flush()
    resp_line = proc.stdout.readline().decode("utf-8").strip()
    return json.loads(resp_line) if resp_line else None


def test_mcp_initialize(mcp_proc):
    resp = send_rpc(
        mcp_proc,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1.0"},
            },
        },
    )
    assert resp["jsonrpc"] == "2.0"
    assert resp["id"] == 1
    assert resp["result"]["protocolVersion"] == "2025-11-25"
    assert resp["result"]["capabilities"]["tools"] == {}
    assert resp["result"]["serverInfo"]["name"] == "agent-browser-bridge"


def test_mcp_notifications_and_ping(mcp_proc):
    # notifications/initialized returns nothing
    line = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode("utf-8") + b"\n"
    mcp_proc.stdin.write(line)
    mcp_proc.stdin.flush()

    # ping returns {}
    resp = send_rpc(mcp_proc, {"jsonrpc": "2.0", "id": 2, "method": "ping"})
    assert resp["id"] == 2
    assert resp["result"] == {}


def test_mcp_tools_list_55_tools(mcp_proc):
    resp = send_rpc(mcp_proc, {"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    tools = resp["result"]["tools"]
    assert len(tools) == 55
    for t in tools:
        assert t["name"].startswith(("edge_", "desktop_"))
        assert t["description"]
        assert t["inputSchema"]["type"] == "object"


def test_mcp_tools_call_status(mcp_proc):
    resp = send_rpc(
        mcp_proc,
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "edge_status", "arguments": {}},
        },
    )
    assert resp["id"] == 4
    assert resp["result"]["isError"] is False
    content = resp["result"]["content"]
    assert len(content) >= 1
    assert content[0]["type"] == "text"
    assert "bridge_running" in content[0]["text"]


def test_mcp_tools_call_pinning(daemon):
    captured_commands = []

    def handler(action, params):
        captured_commands.append((action, dict(params)))
        return {"success": True, "tab": {"id": 42, "title": "PinTab", "url": "http://pin"}}

    ext = FakeExtension(daemon.port, handler=handler).connect().run()
    time.sleep(0.2)

    env = dict(
        os.environ,
        EDGE_BRIDGE_HOME=str(daemon.home),
        EDGE_BRIDGE_PORT=str(daemon.port),
        PYTHONUNBUFFERED="1",
    )
    proc = subprocess.Popen(
        [sys.executable, "-u", "-m", "agent_browser_bridge.mcp"],
        cwd=ROOT,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    # First call: edge_tab
    r1 = send_rpc(
        proc,
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "edge_tab", "arguments": {}},
        },
    )
    assert r1["result"]["isError"] is False

    # Second call: edge_tab - should have pinned tabId: 42
    r2 = send_rpc(
        proc,
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {"name": "edge_tab", "arguments": {}},
        },
    )
    assert r2["result"]["isError"] is False
    assert captured_commands[1][1].get("tabId") == 42

    proc.terminate()
    proc.wait(timeout=2)
    ext.close()


def test_mcp_shutdown_stops_the_session_it_minted(monkeypatch):
    import io

    from agent_browser_bridge import mcp

    calls = []

    class FakeEdge:
        session_token = None

        def __init__(self, **kwargs):
            pass

        def send(self, action, params=None):
            calls.append((action, params, self.session_token))
            if action == "session_start":
                return {"success": True, "sessionToken": "minted-token"}
            return {"success": True}

        def close(self):
            calls.append(("close", None, self.session_token))

    monkeypatch.setattr(mcp, "Edge", FakeEdge)
    mcp.serve(stdin=io.BytesIO(b""), stdout=io.BytesIO())
    assert ("session_stop", {}, "minted-token") in calls
    assert calls[-1][0] == "close"


def test_mcp_shutdown_survives_a_failed_session_stop(monkeypatch):
    import io

    from agent_browser_bridge import mcp

    closed = []

    class FakeEdge:
        session_token = None

        def __init__(self, **kwargs):
            pass

        def send(self, action, params=None):
            if action == "session_start":
                return {"success": True, "sessionToken": "minted-token"}
            raise RuntimeError("daemon gone")

        def close(self):
            closed.append(True)

    monkeypatch.setattr(mcp, "Edge", FakeEdge)
    mcp.serve(stdin=io.BytesIO(b""), stdout=io.BytesIO())
    assert closed == [True]


def test_mcp_unknown_tool_and_malformed(mcp_proc):
    # Unknown tool
    r1 = send_rpc(
        mcp_proc,
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "nope", "arguments": {}},
        },
    )
    assert r1["error"]["code"] == -32602

    # Malformed line
    mcp_proc.stdin.write(b"this is not json\n")
    mcp_proc.stdin.flush()
    resp_line = mcp_proc.stdout.readline().decode("utf-8").strip()
    r2 = json.loads(resp_line)
    assert r2["error"]["code"] == -32700


def test_mcp_non_object_lines_get_invalid_request(mcp_proc):
    # Valid JSON that is not an object must not kill the server (issue #27).
    for raw in (b"[]\n", b"42\n", b'"x"\n'):
        mcp_proc.stdin.write(raw)
        mcp_proc.stdin.flush()
        resp = json.loads(mcp_proc.stdout.readline().decode("utf-8").strip())
        assert resp["id"] is None, resp
        assert resp["error"]["code"] == -32600, resp
    resp = send_rpc(mcp_proc, {"jsonrpc": "2.0", "id": 9, "method": "ping"})
    assert resp["id"] == 9 and resp["result"] == {}


def test_mcp_tool_failure_is_error(daemon):
    def handler(action, params):
        return {"success": False, "code": "target_not_found", "error": "Element not found"}

    ext = FakeExtension(daemon.port, handler=handler).connect().run()
    time.sleep(0.2)

    env = dict(
        os.environ,
        EDGE_BRIDGE_HOME=str(daemon.home),
        EDGE_BRIDGE_PORT=str(daemon.port),
        PYTHONUNBUFFERED="1",
    )
    proc = subprocess.Popen(
        [sys.executable, "-u", "-m", "agent_browser_bridge.mcp"],
        cwd=ROOT,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    r = send_rpc(
        proc,
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {"name": "edge_click", "arguments": {"target": "#missing"}},
        },
    )
    assert r["result"]["isError"] is True
    assert "target_not_found" in r["result"]["content"][0]["text"]

    proc.terminate()
    proc.wait(timeout=2)
    ext.close()


def test_screenshot_returns_an_image_block(mcp_proc):
    # The extension returns the image under dataUrl; reading "data" fell through to a JSON dump.
    send_rpc(mcp_proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                        "params": {"protocolVersion": "2025-11-25"}})
    resp = send_rpc(mcp_proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                               "params": {"name": "edge_screenshot", "arguments": {}}})
    content = resp["result"]["content"]
    assert resp["result"].get("isError") is not True
    image = [c for c in content if c["type"] == "image"]
    assert len(image) == 1
    assert image[0]["mimeType"] == "image/jpeg"
    assert not image[0]["data"].startswith("data:")


def test_request_id_zero_gets_a_response(mcp_proc):
    # JSON-RPC allows id 0; a falsy check treated it as a notification and the client hung.
    resp = send_rpc(mcp_proc, {"jsonrpc": "2.0", "id": 0, "method": "initialize",
                               "params": {"protocolVersion": "2025-11-25"}})
    assert resp is not None and resp["id"] == 0
    assert resp["result"]["serverInfo"]["name"] == "agent-browser-bridge"


def test_tools_list_matches_the_router(mcp_proc):
    send_rpc(mcp_proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                        "params": {"protocolVersion": "2025-11-25"}})
    resp = send_rpc(mcp_proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    listed = {t["name"] for t in resp["result"]["tools"]}
    # Every listed tool must route to something rather than fall through to "Unknown tool".
    for i, name in enumerate(sorted(listed), start=10):
        r = send_rpc(mcp_proc, {"jsonrpc": "2.0", "id": i, "method": "tools/call",
                                "params": {"name": name, "arguments": {}}})
        assert "error" not in r, f"{name} is listed but not routed: {r.get('error')}"


def test_snapshot_schema_has_compact_and_max_nodes(mcp_proc):
    resp = send_rpc(mcp_proc, {"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    snap = next(t for t in resp["result"]["tools"] if t["name"] == "edge_snapshot")
    props = snap["inputSchema"]["properties"]
    assert props["mode"]["enum"] == ["interactive", "full", "compact"]
    assert props["maxNodes"]["type"] == "integer"


def test_snapshot_forwards_mode_and_max_nodes(daemon):
    seen = []

    def handler(action, params):
        seen.append((action, dict(params)))
        return {"success": True, "text": "page", "refs": 0, "truncated": False, "total": 0,
                "tab": {"id": 1, "title": "t", "url": "http://t"}}

    ext = FakeExtension(daemon.port, handler=handler).connect().run()
    time.sleep(0.2)
    env = dict(
        os.environ,
        EDGE_BRIDGE_HOME=str(daemon.home),
        EDGE_BRIDGE_PORT=str(daemon.port),
        PYTHONUNBUFFERED="1",
    )
    proc = subprocess.Popen(
        [sys.executable, "-u", "-m", "agent_browser_bridge.mcp"],
        cwd=ROOT,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        r = send_rpc(proc, {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                            "params": {"name": "edge_snapshot",
                                       "arguments": {"mode": "compact", "maxNodes": 50}}})
        assert r["result"]["isError"] is False
        snaps = [p for a, p in seen if a == "snapshot"]
        assert snaps[-1].get("mode") == "compact"
        assert snaps[-1].get("maxNodes") == 50
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except Exception:
                proc.kill()
        ext.close()


def test_mcp_session_is_named(daemon, mcp_proc):
    names = []
    for _ in range(25):
        time.sleep(0.1)
        _, body = daemon.exec("session_list")
        if body.get("success"):
            names = [s["name"] for s in body.get("sessions", [])]
            if "mcp" in names:
                break
    assert "mcp" in names


class _StubEdge:
    def __init__(self, reply):
        self.reply, self.sent = reply, []

    def send(self, action, params=None, timeout=None):
        self.sent.append((action, dict(params or {})))
        return dict(self.reply)


def _call(edge, name, args):
    from agent_browser_bridge.mcp import handle
    return handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": name, "arguments": args}}, edge)


class _RecordingEdge:
    def __init__(self):
        self.calls = []

    def fill(self, **kwargs):
        self.calls.append(("fill", kwargs))
        return {"success": True}

    def batch(self, **kwargs):
        self.calls.append(("batch", kwargs))
        return {"success": True}


def test_mcp_missing_required_argument_is_an_error_without_calling_the_client():
    edge = _RecordingEdge()
    resp = _call(edge, "edge_fill", {"target": "#x"})
    assert resp["result"]["isError"] is True
    assert "text" in resp["result"]["content"][0]["text"]
    resp = _call(edge, "edge_batch", {})
    assert resp["result"]["isError"] is True
    assert "steps" in resp["result"]["content"][0]["text"]
    assert edge.calls == []


def test_mcp_wrong_typed_required_argument_is_an_error_without_calling_the_client():
    edge = _RecordingEdge()
    resp = _call(edge, "edge_fill", {"text": 123})
    assert resp["result"]["isError"] is True
    assert edge.calls == []


def test_mcp_non_object_arguments_is_an_error_without_calling_the_client():
    from agent_browser_bridge.mcp import handle

    edge = _RecordingEdge()
    resp = handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "edge_fill", "arguments": ["text"]}}, edge)
    assert resp["result"]["isError"] is True
    assert edge.calls == []
    resp = handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": []}, edge)
    assert resp["error"]["code"] == -32602
    assert edge.calls == []


def test_mcp_valid_required_arguments_still_route():
    edge = _RecordingEdge()
    resp = _call(edge, "edge_fill", {"text": "hello"})
    assert resp["result"]["isError"] is False
    assert edge.calls[0][0] == "fill" and edge.calls[0][1]["text"] == "hello"
    resp = _call(edge, "edge_batch", {"steps": []})
    assert resp["result"]["isError"] is False
    assert edge.calls[1] == ("batch", {"steps": [], "tab_id": None})


def test_desktop_tools_are_listed_with_point_schemas():
    from agent_browser_bridge.mcp import TOOLS
    names = {t["name"] for t in TOOLS}
    assert {"desktop_shot", "desktop_screen", "desktop_cursor", "desktop_click", "desktop_move", "desktop_drag",
            "desktop_scroll", "desktop_type", "desktop_key", "desktop_hold", "desktop_window",
            "desktop_notify", "desktop_record"} <= names
    record = next(t for t in TOOLS if t["name"] == "desktop_record")
    assert record["inputSchema"]["properties"]["op"]["enum"] == ["start", "stop", "status"]
    click = next(t for t in TOOLS if t["name"] == "desktop_click")
    assert click["inputSchema"]["properties"]["at"]["minItems"] == 2 and click["inputSchema"]["required"] == ["at"]
    drag = next(t for t in TOOLS if t["name"] == "desktop_drag")
    assert drag["inputSchema"]["required"] == ["from", "to"]
    assert "desktop_wait" not in names


def test_desktop_click_forwards_its_arguments_verbatim():
    edge = _StubEdge({"success": True, "action": "left_click", "at": [1, 2]})
    resp = _call(edge, "desktop_click", {"at": [1, 2], "button": "left", "monitor": 2})
    assert edge.sent == [("desktop_click", {"at": [1, 2], "button": "left", "monitor": 2})]
    assert resp["result"]["isError"] is False


def test_desktop_shot_returns_an_image_block_and_metadata_without_the_data_url():
    edge = _StubEdge({"success": True, "dataUrl": "data:image/png;base64,QUJD", "format": "png",
                      "monitor": 1, "view": [1280, 720], "display": [1920, 1080], "scale": 0.6667, "space": "view"})
    content = _call(edge, "desktop_shot", {})["result"]["content"]
    assert content[0] == {"type": "image", "data": "QUJD", "mimeType": "image/png"}
    assert "dataUrl" not in content[1]["text"] and '"space": "view"' in content[1]["text"]


def test_desktop_fast_shot_is_jpeg_content():
    edge = _StubEdge({"success": True, "dataUrl": "data:image/jpeg;base64,QUJD", "format": "jpeg", "space": "view"})
    content = _call(edge, "desktop_shot", {"fast": True})["result"]["content"]
    assert content[0]["mimeType"] == "image/jpeg"


def test_desktop_unsupported_is_an_error_result():
    edge = _StubEdge({"success": False, "code": "desktop_unsupported", "error": "desktop control runs on Windows only"})
    assert _call(edge, "desktop_screen", {})["result"]["isError"] is True


class _ScrollRecordingEdge:
    def __init__(self):
        self.calls = []

    def scroll(self, **kwargs):
        self.calls.append(kwargs)
        return {"success": True}


def test_edge_scroll_schema_declares_selector():
    from agent_browser_bridge.mcp import TOOLS
    scroll = next(t for t in TOOLS if t["name"] == "edge_scroll")
    assert "selector" in scroll["inputSchema"]["properties"]


def test_edge_scroll_forwards_selector_with_deltas():
    edge = _ScrollRecordingEdge()
    resp = _call(edge, "edge_scroll", {"selector": "#box", "y": 200})
    assert resp["result"]["isError"] is False
    assert edge.calls[0]["selector"] == "#box"
    assert edge.calls[0]["y"] == 200


def test_edge_scroll_forwards_selector_only():
    edge = _ScrollRecordingEdge()
    resp = _call(edge, "edge_scroll", {"selector": "#box"})
    assert resp["result"]["isError"] is False
    assert edge.calls[0]["selector"] == "#box"


def test_edge_scroll_forwards_invalid_selector_verbatim():
    # The MCP layer does not validate CSS; the worker reports bad_selector.
    edge = _ScrollRecordingEdge()
    resp = _call(edge, "edge_scroll", {"selector": "###["})
    assert resp["result"]["isError"] is False
    assert edge.calls[0]["selector"] == "###["


def test_client_scroll_selector_param_precedence(monkeypatch):
    from agent_browser_bridge.client import Edge

    sent = []

    def fake_send(self, action, params=None, timeout=None):
        sent.append((action, dict(params or {})))
        return {"success": True}

    monkeypatch.setattr(Edge, "send", fake_send)
    edge = Edge()
    edge.scroll(selector="#box", y=200)
    assert sent[-1] == ("scroll", {"y": 200, "selector": "#box"})
    edge.scroll(selector="#box")
    assert sent[-1] == ("scroll", {"selector": "#box"})
    # ref wins over target and selector; target wins over selector.
    edge.scroll(ref="e1", target="Main", selector="#box")
    assert sent[-1] == ("scroll", {"ref": "e1"})
    edge.scroll(target="Main", selector="#box")
    assert sent[-1] == ("scroll", {"target": "Main"})
    edge.scroll(y=100)
    assert sent[-1] == ("scroll", {"y": 100})
