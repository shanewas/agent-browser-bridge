"""Unit tests for lock_lib.js (Control Lock state machine, key
classification, URL applicability), run under Node as an ES module import.
Skipped when Node is missing."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "agent_browser_bridge" / "extension" / "lock_lib.js"

pytestmark = pytest.mark.skipif(shutil.which("node") is None,
                                reason="node not installed")

HARNESS = r"""
import {
  createLockState, lockActivityStart, lockActivityEnd, lockTakeover,
  lockResume, lockSessionReset, lockTick, lockFiltering, classifyKey,
  lockAppliesToUrl, LOCK_IDLE_MS, LOCK_MAX_CONTINUOUS_MS,
} from "__LIB__";

const out = {};

// --- state machine -------------------------------------------------------
let l = createLockState();
out.initial = l.state;
lockActivityStart(l, 1000);
out.engaged = l.state;
out.filtering_inflight = lockFiltering(l); // command in flight: suspended
lockActivityEnd(l, 1100);
out.filtering_idle = lockFiltering(l);     // between commands: filtering
out.tick_before_idle = lockTick(l, 1100 + LOCK_IDLE_MS - 1);
out.still_locked = l.state;
out.tick_at_idle = lockTick(l, 1100 + LOCK_IDLE_MS);
out.after_idle = l.state;

// a trickle of actions keeps the idle timer fresh but hits the cap
l = createLockState();
lockActivityStart(l, 0); lockActivityEnd(l, 10);
let trickle = null;
for (let t = 2000; t <= LOCK_MAX_CONTINUOUS_MS + 2000; t += 2000) {
  lockActivityStart(l, t); lockActivityEnd(l, t + 10);
  trickle = lockTick(l, t + 10) || trickle;
}
out.trickle_result = trickle;
out.trickle_barred = l.barred;
lockActivityStart(l, LOCK_MAX_CONTINUOUS_MS + 5000);
out.barred_no_relock = l.state;
lockResume(l);
lockActivityStart(l, LOCK_MAX_CONTINUOUS_MS + 6000);
out.after_resume_relocks = l.state;

// takeover and resume
l = createLockState();
lockActivityStart(l, 0); lockActivityEnd(l, 5);
lockTakeover(l);
out.takeover = l.state;
out.takeover_filtering = lockFiltering(l);
lockActivityStart(l, 100);
out.paused_no_relock = l.state;
lockResume(l);
out.resumed = l.state;

// session reset clears a bar without a user gesture
l = createLockState();
l.barred = true;
lockSessionReset(l);
out.session_reset_barred = l.barred;

// --- key classification ----------------------------------------------------
const k = (e) => classifyKey(e);
out.key_arrow = k({ key: "ArrowDown" });
out.key_space = k({ key: " " });
out.key_pageup = k({ key: "PageUp" });
out.key_letter = k({ key: "a" });
out.key_letter_shift = k({ key: "A", shiftKey: true });
out.key_enter = k({ key: "Enter" });
out.key_tab = k({ key: "Tab" });
out.key_escape = k({ key: "Escape" });
out.key_ctrl_f = k({ key: "f", ctrlKey: true });
out.key_alt = k({ key: "b", altKey: true, shiftKey: true });
out.key_meta = k({ key: "r", metaKey: true });
out.key_ime = k({ key: "a", isComposing: true });
out.key_ime_229 = k({ key: "Process", keyCode: 229 });
out.key_f5 = k({ key: "F5" });
out.key_none = k(null);
out.key_dead = k({ key: "Dead" });

// --- URL applicability ------------------------------------------------------
out.url_page = lockAppliesToUrl("https://example.com/article");
out.url_bank = lockAppliesToUrl("https://www.chase.com/account");
out.url_webmail = lockAppliesToUrl("https://mail.google.com/mail/u/0/");
out.url_paypal = lockAppliesToUrl("https://www.paypal.com/checkout");
out.url_chrome = lockAppliesToUrl("chrome://extensions/");
out.url_empty = lockAppliesToUrl("");
out.url_none = lockAppliesToUrl(undefined);
out.url_file = lockAppliesToUrl("file:///tmp/page.html");

console.log(JSON.stringify(out));
"""


def run_harness():
    script = HARNESS.replace("__LIB__", LIB.as_uri())
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


@pytest.fixture(scope="module")
def results():
    return run_harness()


def test_state_machine_engages_and_releases(results):
    assert results["initial"] == "unlocked"
    assert results["engaged"] == "locked"
    assert results["filtering_inflight"] is False
    assert results["filtering_idle"] is True
    assert results["tick_before_idle"] is None
    assert results["still_locked"] == "locked"
    assert results["tick_at_idle"] == "released"
    assert results["after_idle"] == "unlocked"


def test_trickle_hits_the_continuous_cap(results):
    assert results["trickle_result"] == "force-released"
    assert results["trickle_barred"] is True
    assert results["barred_no_relock"] == "unlocked"
    assert results["after_resume_relocks"] == "locked"


def test_takeover_and_resume(results):
    assert results["takeover"] == "paused"
    assert results["takeover_filtering"] is False
    assert results["paused_no_relock"] == "paused"
    assert results["resumed"] == "unlocked"
    assert results["session_reset_barred"] is False


def test_key_classification(results):
    assert results["key_arrow"] == "filter"
    assert results["key_space"] == "filter"
    assert results["key_pageup"] == "filter"
    assert results["key_letter"] == "filter"
    assert results["key_letter_shift"] == "filter"
    assert results["key_enter"] == "filter"
    assert results["key_tab"] == "pass"
    assert results["key_escape"] == "pass"
    assert results["key_ctrl_f"] == "pass"
    assert results["key_alt"] == "pass"
    assert results["key_meta"] == "pass"
    assert results["key_ime"] == "pass"
    assert results["key_ime_229"] == "pass"
    assert results["key_f5"] == "pass"
    assert results["key_none"] == "pass"
    assert results["key_dead"] == "pass"


def test_url_applicability(results):
    assert results["url_page"] is True
    assert results["url_bank"] is False
    assert results["url_webmail"] is False
    assert results["url_paypal"] is False
    assert results["url_chrome"] is False
    assert results["url_empty"] is False
    assert results["url_none"] is False
    assert results["url_file"] is True
