"""Behavioural tests for cdp.js Human Input Mode dispatch, run under Node
with a stubbed chrome.debugger. Skipped when Node is missing.

Two contracts: mode OFF dispatches exactly what cdp.js dispatched before
the mode existed (same events, same counts), and mode ON plays the
human_lib plans (many move points ending on target, wheel ticks summing
to the requested delta), with a per-call humanize override beating the
per-tab state in both directions.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "agent_browser_bridge" / "extension"

pytestmark = pytest.mark.skipif(shutil.which("node") is None,
                                reason="node not installed")

HARNESS = r"""
import fs from "node:fs";

const calls = [];
let removedListener = null;

globalThis.chrome = {
  runtime: {},
  debugger: {
    attach(target, version, cb) { cb(); },
    sendCommand(target, method, params, cb) {
      calls.push({ method, params });
      cb({});
    },
    onDetach: { addListener() {} },
  },
  tabs: { onRemoved: { addListener(fn) { removedListener = fn; } } },
  storage: {
    local: { get() { return Promise.resolve({}); } },
    onChanged: { addListener() {} },
  },
};

const cdp = await import(process.argv[2]);
const input = () => calls.filter((c) => c.method.startsWith("Input."));
const moves = () => input().filter((c) => c.params.type === "mouseMoved");
const wheels = () => input().filter((c) => c.params.type === "mouseWheel");
const keys = () => input().filter((c) => c.method === "Input.dispatchKeyEvent");
const reset = () => { calls.length = 0; };

const out = {};

// 1. Mode off: a click is move + press + release, nothing else.
reset();
await cdp.nativeClick(1, 100, 100);
out.off_click = input().map((c) => c.params.type);
out.off_click_xy = [input()[0].params.x, input()[0].params.y];

// 2. Mode off: a scroll is a single wheel event with the full delta.
reset();
await cdp.nativeScroll(1, 500, 300, 0, 300);
out.off_scroll = wheels().map((c) => [c.params.deltaX, c.params.deltaY]);

// 3. Mode off: typing dispatches two key events per character.
reset();
await cdp.nativeType(1, "ab", 0);
out.off_type_keys = keys().length;

// 4. Mode on: the click travels a path and lands exactly on target.
cdp.setHumanMode(1, true);
out.mode_on = cdp.getHumanMode(1);
reset();
const t0 = Date.now();
await cdp.nativeClick(1, 160, 120);
out.on_click_elapsed = Date.now() - t0;
out.on_click_moves = moves().length;
const lastMove = moves()[moves().length - 1];
out.on_click_last_move = [lastMove.params.x, lastMove.params.y];
out.on_click_tail = input().slice(-2).map((c) => c.params.type);

// 5. Mode on: wheel ticks are several and sum to the requested delta.
reset();
await cdp.nativeScroll(1, 500, 300, 0, 300);
out.on_scroll = {
  n: wheels().length,
  sumY: wheels().reduce((a, c) => a + c.params.deltaY, 0),
};

// 6. A per-call humanize:false beats the tab's on state.
reset();
await cdp.nativeClick(1, 200, 200, "left", 1, { humanize: false });
out.override_off = input().map((c) => c.params.type);

// 7. A per-call humanize:true beats the tab's off state, and the path
// continues from the last dispatched cursor position (200,200).
cdp.setHumanMode(1, false);
reset();
await cdp.nativeMove(1, 260, 240, { humanize: true });
out.override_on_moves = moves().length;
const firstMove = moves()[0];
out.override_on_first = [firstMove.params.x, firstMove.params.y];
const lastMove2 = moves()[moves().length - 1];
out.override_on_last = [lastMove2.params.x, lastMove2.params.y];

// 8. A fresh tab has no cursor history: the first humanized click starts
// from a short approach near the target, never from (0,0).
cdp.setHumanMode(2, true);
reset();
await cdp.nativeClick(2, 400, 400);
const first2 = moves()[0];
out.fresh_first = [first2.params.x, first2.params.y];
out.fresh_first_dist = Math.hypot(first2.params.x - 400, first2.params.y - 400);

// 9. Mode on: typing still dispatches exactly two key events per char.
cdp.setHumanMode(3, true);
reset();
await cdp.nativeType(3, "ab", 0);
out.on_type_keys = keys().length;

// 10. Closing a tab forgets its mode.
cdp.setHumanMode(4, true);
removedListener(4);
out.after_close = cdp.getHumanMode(4);

// 11. A deadline that already passed dispatches no wheel in either mode
// (this is what a scroll whose target resolution ate the deadline sees
// by the time it reaches dispatch).
cdp.setHumanMode(5, false);
reset();
let threw = null;
try { await cdp.nativeScroll(5, 500, 300, 0, 300, { deadlineMs: Date.now() - 1 }); }
catch (e) { threw = e.code; }
out.deadline_off = { threw, wheels: wheels().length };

cdp.setHumanMode(5, true);
reset();
threw = null;
try { await cdp.nativeScroll(5, 500, 300, 0, 300, { deadlineMs: Date.now() - 1 }); }
catch (e) { threw = e.code; }
out.deadline_on = { threw, wheels: wheels().length };

// 12. A deadline landing mid-playback stops the remaining ticks: the
// first tick has no delay and goes out, the rest never dispatch.
reset();
threw = null;
try { await cdp.nativeScroll(5, 500, 300, 0, 300, { deadlineMs: Date.now() + 30 }); }
catch (e) { threw = e.code; }
out.deadline_mid = { threw, wheels: wheels().length };

console.log(JSON.stringify(out));
process.exit(0);
"""


def run_harness(tmp_path):
    harness = tmp_path / "human_cdp_harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    proc = subprocess.run(
        ["node", str(harness), (EXT / "cdp.js").as_uri()],
        capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_harness(tmp_path_factory.mktemp("human_cdp"))


def test_mode_off_dispatch_is_unchanged(results):
    assert results["off_click"] == ["mouseMoved", "mousePressed", "mouseReleased"]
    assert results["off_click_xy"] == [100, 100]
    assert results["off_scroll"] == [[0, 300]]
    assert results["off_type_keys"] == 4


def test_mode_on_click_travels_a_path(results):
    assert results["mode_on"] is True
    assert results["on_click_moves"] >= 10
    assert results["on_click_last_move"] == [160, 120]
    assert results["on_click_tail"] == ["mousePressed", "mouseReleased"]
    # The path takes real time (planned delays), not a teleport.
    assert results["on_click_elapsed"] >= 200


def test_mode_on_scroll_ticks_sum_exactly(results):
    s = results["on_scroll"]
    assert 3 <= s["n"] <= 6
    assert s["sumY"] == 300


def test_per_call_override_beats_tab_state(results):
    assert results["override_off"] == ["mouseMoved", "mousePressed", "mouseReleased"]
    assert results["override_on_moves"] >= 10
    # The path starts where the previous dispatch left the cursor.
    assert results["override_on_first"] == [200, 200]
    assert results["override_on_last"] == [260, 240]


def test_first_action_starts_near_target_not_origin(results):
    assert results["fresh_first"] != [0, 0]
    assert results["fresh_first_dist"] <= 165


def test_mode_on_typing_event_count_unchanged(results):
    assert results["on_type_keys"] == 4


def test_tab_close_forgets_the_mode(results):
    assert results["after_close"] is False


def test_expired_deadline_dispatches_no_wheel(results):
    assert results["deadline_off"] == {"threw": "deadline_exceeded", "wheels": 0}
    assert results["deadline_on"] == {"threw": "deadline_exceeded", "wheels": 0}


def test_deadline_stops_human_playback_midway(results):
    assert results["deadline_mid"]["threw"] == "deadline_exceeded"
    assert results["deadline_mid"]["wheels"] == 1
