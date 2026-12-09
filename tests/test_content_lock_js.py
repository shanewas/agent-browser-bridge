"""Behavioural tests for content.js Control Lock input handling, run under
Node with a stub DOM. Skipped when Node is missing.

Regression covered: the agent's own CDP presses are trusted events, so a
pointerdown reported as a takeover while a command is in flight pauses the
tab against itself (CI e2e, 2026-12-09: every command after the first
click came back user_takeover). A press may only take over when no
command is in flight, plus a short grace for state-message lag.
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

const sent = [];
const listeners = {};
let msgListener = null;

const win = {
  __eabContentLoaded: false,
  addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
  removeEventListener() {},
};
win.top = win;
win.parent = win;
globalThis.window = win;
globalThis.document = {
  documentElement: { scrollTop: 0, scrollLeft: 0, children: [] },
  head: {},
};
globalThis.chrome = {
  runtime: {
    sendMessage(msg) { sent.push(msg); return Promise.resolve({ ok: true }); },
    onMessage: { addListener(fn) { msgListener = fn; } },
  },
};

eval(fs.readFileSync(process.argv[2], "utf8"));

function fire(type, ev) {
  for (const fn of listeners[type] || []) fn(ev);
}
function lockState(locked, inflight) {
  msgListener({ type: "LOCK_STATE", locked, inflight });
}
function press() {
  fire("pointerdown", { isTrusted: true, target: { id: "" } });
}
function takeovers() {
  return sent.filter((m) => m.type === "LOCK_TAKEOVER").length;
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const out = {};
// 1. Locked, command in flight: the agent's own press must not take over.
lockState(true, true);
press();
out.takeover_during_command = takeovers();
// 2. Command just ended: still inside the state-lag grace.
lockState(true, false);
press();
out.takeover_in_grace = takeovers();
// 3. Locked and idle past the grace: a physical press takes over.
await sleep(700);
press();
out.takeover_when_idle = takeovers();
// 4. Key filtering: scroll-class keys are eaten while locked and idle...
let prevented = null;
fire("keydown", { key: "PageDown", target: { id: "" },
                  preventDefault() { prevented = true; } });
out.key_filtered_when_idle = prevented === true;
// ...and pass while a command is in flight (the agent's own typing).
lockState(true, true);
prevented = null;
fire("keydown", { key: "PageDown", target: { id: "" },
                  preventDefault() { prevented = true; } });
out.key_filtered_inflight = prevented === true;

console.log(JSON.stringify(out));
process.exit(0);
"""


def run_harness(tmp_path):
    harness = tmp_path / "content_lock_harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    proc = subprocess.run(
        ["node", str(harness), str(EXT / "content.js")],
        capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_agent_press_during_command_is_not_a_takeover(tmp_path):
    out = run_harness(tmp_path)
    assert out["takeover_during_command"] == 0
    assert out["takeover_in_grace"] == 0


def test_physical_press_when_idle_takes_over(tmp_path):
    out = run_harness(tmp_path)
    assert out["takeover_when_idle"] == 1


def test_key_filtering_suspends_in_flight(tmp_path):
    out = run_harness(tmp_path)
    assert out["key_filtered_when_idle"] is True
    assert out["key_filtered_inflight"] is False
