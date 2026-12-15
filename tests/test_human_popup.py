"""Static wiring checks for the 4.8.0 popup work: the per-tab Human
input toggle and the daemon-start hint in the disconnected state, plus
the CLI --human flag reaching the extension as humanize."""
import json
from pathlib import Path

from tests.fake_extension import FakeExtension
from tests.support import run_cli

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "agent_browser_bridge" / "extension"


def test_popup_has_human_toggle_row():
    html = (EXT / "popup.html").read_text(encoding="utf-8")
    assert 'class="switch" id="humanToggle"' in html
    js = (EXT / "popup.js").read_text(encoding="utf-8")
    assert "HUMAN_STATE_QUERY" in js
    assert "HUMAN_SET" in js
    assert "humanToggle" in js


def test_popup_disconnected_state_shows_daemon_start_command():
    html = (EXT / "popup.html").read_text(encoding="utf-8")
    assert 'id="daemonStartHint"' in html
    assert 'id="daemonStartCopy"' in html
    # The exact command, and the one line about where to run it.
    assert "agent-bridge daemon start" in html
    assert "any terminal, unelevated" in html
    js = (EXT / "popup.js").read_text(encoding="utf-8")
    assert "daemonStartHint" in js
    assert 'writeText("agent-bridge daemon start")' in js


def test_worker_answers_human_messages():
    bg = (EXT / "background.js").read_text(encoding="utf-8")
    assert '"HUMAN_STATE_QUERY"' in bg
    assert '"HUMAN_SET"' in bg
    assert "getHumanMode" in bg and "setHumanMode" in bg


def test_actions_pass_humanize_through():
    actions = (EXT / "actions.js").read_text(encoding="utf-8")
    assert "humanize: p.humanize" in actions
    cdp = (EXT / "cdp.js").read_text(encoding="utf-8")
    assert "setHumanMode" in cdp and "getHumanMode" in cdp


def test_cli_human_flag_reaches_the_extension(daemon):
    seen = []

    def handler(action, params):
        seen.append((action, dict(params)))
        tid = params.get("tabId", 1)
        return {"success": True, "tab": {"id": tid, "title": "t", "url": "http://t"}}

    ext = FakeExtension(daemon.port, handler=handler).connect().run()
    env = {"EDGE_BRIDGE_HOME": str(daemon.home), "EDGE_BRIDGE_PORT": str(daemon.port)}
    code, out, err = run_cli(["--json", "click", "--x", "10", "--y", "10", "--human"], env=env)
    assert code == 0, err
    clicks = [p for a, p in seen if a == "click"]
    assert clicks and clicks[-1].get("humanize") is True
    code, out, err = run_cli(["--json", "click", "--x", "10", "--y", "10"], env=env)
    assert code == 0, err
    clicks = [p for a, p in seen if a == "click"]
    assert "humanize" not in clicks[-1]
    ext.close()
