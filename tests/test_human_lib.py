"""Unit tests for human_lib.js (Human Input Mode plan generators), run
under Node as an ES module import with a seeded RNG. Skipped when Node
is missing."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "agent_browser_bridge" / "extension" / "human_lib.js"

pytestmark = pytest.mark.skipif(shutil.which("node") is None,
                                reason="node not installed")

HARNESS = r"""
import {
  createRng, planMousePath, planDragPath, planTypingGaps,
  planScrollTicks, samplePressHoldMs, sampleBatchPauseMs, approachStart,
  HOLD_MIN_MS, HOLD_MAX_MS, BATCH_PAUSE_MIN_MS, BATCH_PAUSE_MAX_MS,
} from "__LIB__";

const out = {};

// --- mouse path -----------------------------------------------------------
function pathSummary(from, to, seed) {
  const plan = planMousePath(from, to, createRng(seed));
  const pts = plan.points;
  // Progress along the direction of travel: the projection of each point
  // onto the from->to axis, as a fraction. Wobble may cost a few px.
  const dx = to.x - from.x, dy = to.y - from.y;
  const len2 = dx * dx + dy * dy || 1;
  let minStep = Infinity;
  let prev = 0;
  for (const p of pts) {
    const proj = ((p.x - from.x) * dx + (p.y - from.y) * dy) / len2;
    minStep = Math.min(minStep, proj - prev);
    prev = proj;
  }
  return {
    count: pts.length,
    first: pts[0],
    last: pts[pts.length - 1],
    durationMs: plan.durationMs,
    delaySum: pts.reduce((a, p) => a + p.delayMs, 0),
    minStepPx: minStep * Math.sqrt(len2),
  };
}
out.path_typical = pathSummary({ x: 100, y: 100 }, { x: 340, y: 280 }, 42);
out.path_long = pathSummary({ x: 0, y: 0 }, { x: 900, y: 500 }, 7);
out.path_short = pathSummary({ x: 50, y: 50 }, { x: 60, y: 55 }, 3);
out.path_still = pathSummary({ x: 10, y: 10 }, { x: 10, y: 10 }, 5);

// --- drag is the same endpoints, slower -----------------------------------
{
  const m = planMousePath({ x: 100, y: 100 }, { x: 700, y: 400 }, createRng(42));
  const d = planDragPath({ x: 100, y: 100 }, { x: 700, y: 400 }, createRng(42));
  out.drag = {
    mouseMs: m.durationMs,
    dragMs: d.durationMs,
    dragDelaySum: d.points.reduce((a, p) => a + p.delayMs, 0),
    first: d.points[0],
    last: d.points[d.points.length - 1],
  };
}

// --- sampled bands ----------------------------------------------------------
{
  const r = createRng(9);
  let mn = Infinity, mx = -Infinity;
  for (let i = 0; i < 2000; i++) {
    const h = samplePressHoldMs(r);
    mn = Math.min(mn, h); mx = Math.max(mx, h);
  }
  out.hold = { min: mn, max: mx, lo: HOLD_MIN_MS, hi: HOLD_MAX_MS };
  const r2 = createRng(11);
  mn = Infinity; mx = -Infinity;
  for (let i = 0; i < 500; i++) {
    const b = sampleBatchPauseMs(r2);
    mn = Math.min(mn, b); mx = Math.max(mx, b);
  }
  out.batchPause = { min: mn, max: mx, lo: BATCH_PAUSE_MIN_MS, hi: BATCH_PAUSE_MAX_MS };
}

// --- typing gaps --------------------------------------------------------------
{
  const text = "the quick brown fox and you know the way home";
  const gaps = planTypingGaps(text, createRng(7));
  const afterSpace = [];
  let burst = 0;
  let inBand = true;
  [...text].forEach((ch, i) => {
    const g = gaps[i];
    if (ch === " ") afterSpace.push(g);
    if (g >= 35 && g < 60) burst += 1;
    const ok = (g >= 35 && g <= 140) || (g >= 180 && g <= 350);
    if (!ok) inBand = false;
  });
  out.typing = { count: gaps.length, textLen: [...text].length, afterSpace, burst, inBand };
  out.typing_empty = planTypingGaps("", createRng(1)).length;
}

// --- scroll ticks sum exactly ---------------------------------------------------
out.scroll = [];
for (const [tx, ty] of [[0, 300], [0, -450], [120, 0], [3, 7], [0, 1], [0, -1], [250, 250], [0, 0], [-77, -33]]) {
  for (const seed of [1, 2, 3]) {
    const ticks = planScrollTicks(tx, ty, createRng(seed));
    out.scroll.push({
      tx, ty, n: ticks.length,
      sumX: ticks.reduce((a, t) => a + t.deltaX, 0),
      sumY: ticks.reduce((a, t) => a + t.deltaY, 0),
    });
  }
}

// --- scroll ticks: cumulative distribution (no reversal, no vanishing) --------
out.scrollAdv = [];
{
  let altCalls = 0;
  const rngs = {
    const99: () => 0.99,
    const0: () => 0,
    alternating: () => (altCalls++ % 2 ? 0.99 : 0.01),
  };
  for (const [tx, ty] of [[0, 0], [0, 1], [0, -1], [0, 3], [0, -3], [0, 0.4], [0, 200], [0, -450], [3, 7], [-450, 200]]) {
    for (const [name, rng] of Object.entries(rngs)) {
      altCalls = 0;
      const ticks = planScrollTicks(tx, ty, rng);
      out.scrollAdv.push({
        tx, ty, rng: name, n: ticks.length,
        dxs: ticks.map((t) => t.deltaX),
        dys: ticks.map((t) => t.deltaY),
      });
    }
  }
}

// --- approach start ---------------------------------------------------------------
{
  const s = approachStart({ x: 500, y: 300 }, createRng(1));
  out.approach = { x: s.x, y: s.y, dist: Math.hypot(s.x - 500, s.y - 300) };
}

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


def test_path_starts_at_origin_and_ends_on_target(results):
    for key, frm, to in (
        ("path_typical", (100, 100), (340, 280)),
        ("path_long", (0, 0), (900, 500)),
        ("path_short", (50, 50), (60, 55)),
        ("path_still", (10, 10), (10, 10)),
    ):
        p = results[key]
        assert (p["first"]["x"], p["first"]["y"]) == frm, key
        assert (p["last"]["x"], p["last"]["y"]) == to, key


def test_path_point_count_and_duration_bands(results):
    for key in ("path_typical", "path_long", "path_short", "path_still"):
        p = results[key]
        assert 10 <= p["count"] <= 30, key
        assert p["delaySum"] == p["durationMs"], key
    # A typical click approach lands in the spec's ~300-600 ms band...
    assert 300 <= results["path_typical"]["durationMs"] <= 650
    # ...and duration scales with distance.
    assert results["path_long"]["durationMs"] > results["path_typical"]["durationMs"]


def test_path_progress_is_monotonic_ish(results):
    # The wobble may cost a few px of projection, never a step backwards.
    assert results["path_typical"]["minStepPx"] >= -4
    assert results["path_short"]["minStepPx"] >= -4


def test_drag_is_slower_than_the_mouse_path(results):
    d = results["drag"]
    assert d["dragMs"] > d["mouseMs"]
    assert d["dragDelaySum"] == d["dragMs"]
    assert (d["first"]["x"], d["first"]["y"]) == (100, 100)
    assert (d["last"]["x"], d["last"]["y"]) == (700, 400)


def test_hold_and_batch_pause_bands(results):
    h = results["hold"]
    assert h["min"] >= h["lo"] and h["max"] <= h["hi"]
    b = results["batchPause"]
    assert b["min"] >= b["lo"] and b["max"] <= b["hi"]


def test_typing_gaps(results):
    t = results["typing"]
    assert t["count"] == t["textLen"]
    assert t["inBand"] is True
    # Every space buys the word-boundary pause.
    assert t["afterSpace"] and all(180 <= g <= 350 for g in t["afterSpace"])
    # The sample text is full of common short words: bursts show up.
    assert t["burst"] > 0
    assert results["typing_empty"] == 0


def test_scroll_ticks_sum_exactly(results):
    for s in results["scroll"]:
        assert 3 <= s["n"] <= 6
        assert s["sumX"] == s["tx"], s
        assert s["sumY"] == s["ty"], s


def test_scroll_ticks_never_reverse_or_vanish(results):
    for s in results["scrollAdv"]:
        assert 3 <= s["n"] <= 6, s
        for axis, total_key in (("dxs", "tx"), ("dys", "ty")):
            total = round(s[total_key])
            deltas = s[axis]
            assert sum(deltas) == total, s
            if total == 0:
                assert all(d == 0 for d in deltas), s
                continue
            sign = 1 if total > 0 else -1
            # No tick may move against the requested direction.
            assert all(d * sign >= 0 for d in deltas), s
            # A non-zero total must actually move.
            assert any(d != 0 for d in deltas), s
            # Large totals clear every tick's share by a wide margin.
            if abs(total) >= 100:
                assert all(d != 0 for d in deltas), s


def test_approach_start_is_near_the_target(results):
    a = results["approach"]
    assert 55 <= a["dist"] <= 165
    assert not (a["x"] == 0 and a["y"] == 0)
