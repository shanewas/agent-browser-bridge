// Agent Browser Bridge - Human Input Mode shared logic (worker side, pure
// functions). The shapes of agent-dispatched input live here so they can be
// unit-tested under Node without a DOM: cdp.js plays the plans back, this
// module only computes them. Every sampler takes a rand() source so tests
// can seed it; production passes Math.random. Nothing here records, sends
// or persists anything - a plan exists for the duration of one action.

// Press hold while Human Input Mode is on. Replaces the flat pressHoldMs
// setting for as long as the mode is on; mode off never reaches this code.
export const HOLD_MIN_MS = 40;
export const HOLD_MAX_MS = 110;

// Typing cadence: a per-key gap, a longer pause after each space, and an
// occasional quick burst across a common short word. Timing only - the
// stealth browser's typo simulation is deliberately absent: a wrong
// character in a form field is a real risk, not texture.
export const TYPE_GAP_MIN_MS = 60;
export const TYPE_GAP_MAX_MS = 140;
export const WORD_PAUSE_MIN_MS = 180;
export const WORD_PAUSE_MAX_MS = 350;
export const BURST_GAP_MIN_MS = 35;
export const BURST_GAP_MAX_MS = 60;

// A humanized scroll lands as a few eased wheel ticks, never one jump. The
// tick deltas sum exactly to the requested total (see planScrollTicks): a
// scroll that lands short or long would change what the action means.
export const SCROLL_TICKS_MIN = 3;
export const SCROLL_TICKS_MAX = 6;

// The micro-pause the batch runner inserts between steps while the mode
// is on for the tab.
export const BATCH_PAUSE_MIN_MS = 100;
export const BATCH_PAUSE_MAX_MS = 400;

// Mouse paths: this many dispatched move points, with overshoot and a
// correction segment on moves longer than OVERSHOOT_MIN_PX.
export const PATH_POINTS_MIN = 10;
export const PATH_POINTS_MAX = 30;
export const OVERSHOOT_MIN_PX = 400;

const COMMON_WORDS = new Set([
  "the", "and", "you", "that", "for", "are", "with", "this", "have",
  "from", "they", "will", "what", "when", "your", "can", "had", "not",
  "but", "all", "were", "one", "our", "out", "has", "him", "his", "how",
  "now", "way", "who", "did", "get", "let", "say", "she", "too", "use",
  "her", "she", "was", "are", "been", "their", "there", "about", "which",
  "would", "make", "like", "just", "over", "such", "into", "most",
]);

// A small seedable PRNG (mulberry32) for tests. Production code never calls
// this; it passes Math.random.
export function createRng(seed) {
  let a = (typeof seed === "number" ? seed : 0) >>> 0;
  return function () {
    a = (a + 0x6D2B79F5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function sample(rand, min, max) {
  return min + rand() * (max - min);
}

export function samplePressHoldMs(rand = Math.random) {
  return Math.round(sample(rand, HOLD_MIN_MS, HOLD_MAX_MS));
}

export function sampleBatchPauseMs(rand = Math.random) {
  return Math.round(sample(rand, BATCH_PAUSE_MIN_MS, BATCH_PAUSE_MAX_MS));
}

// CDP cannot read the real cursor position, so a tab's first humanized
// action has no known origin. Start from a short approach point near the
// target instead - never from (0,0), which no hand produces.
export function approachStart(target, rand = Math.random) {
  const angle = rand() * Math.PI * 2;
  const dist = sample(rand, 70, 150);
  return {
    x: Math.max(0, Math.round(target.x + Math.cos(angle) * dist)),
    y: Math.max(0, Math.round(target.y + Math.sin(angle) * dist)),
  };
}

function easeInOut(t) {
  return t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
}

function cubic(p0, p1, p2, p3, t) {
  const u = 1 - t;
  return u * u * u * p0 + 3 * u * u * t * p1 + 3 * u * t * t * p2 + t * t * t * p3;
}

// Distribute a total duration over n points as per-point delays (the wait
// before each point). Weights jitter around 1, then the delays are rescaled
// so they sum to the total exactly after rounding.
function spreadDelays(n, totalMs, rand, weightFn) {
  const weights = [];
  let sum = 0;
  for (let i = 0; i < n; i++) {
    const w = weightFn ? weightFn(i) : 0.75 + rand() * 0.5;
    weights.push(w);
    sum += w;
  }
  const delays = weights.map((w) => Math.max(0, Math.round((w / sum) * totalMs)));
  const drift = totalMs - delays.reduce((a, b) => a + b, 0);
  delays[n - 1] += drift;
  return delays;
}

// A mouse path from `from` to `to`: a cubic Bezier with eased point
// spacing and a small decaying wobble. Long moves overshoot the target
// along the direction of travel, then correct back onto it. The first
// point is exactly `from`, the last exactly `to`.
// Returns { points: [{x, y, delayMs}], durationMs }.
export function planMousePath(from, to, rand = Math.random) {
  const dx = to.x - from.x;
  const dy = to.y - from.y;
  const dist = Math.hypot(dx, dy);
  const n = Math.max(PATH_POINTS_MIN, Math.min(PATH_POINTS_MAX, Math.round(dist / 26)));
  const durationMs = Math.round(
    Math.max(280, Math.min(950, 230 + dist * 0.5)) * sample(rand, 0.9, 1.1)
  );

  const ux = dist > 0 ? dx / dist : 0;
  const uy = dist > 0 ? dy / dist : 0;
  const px = -uy;
  const py = ux;

  // The main curve ends at the target, or past it when overshooting.
  const over = dist > OVERSHOOT_MIN_PX ? dist * sample(rand, 0.03, 0.06) : 0;
  const endX = to.x + ux * over;
  const endY = to.y + uy * over;

  const off1 = (rand() * 2 - 1) * dist * 0.12;
  const off2 = (rand() * 2 - 1) * dist * 0.12;
  const c1x = from.x + dx * 0.3 + px * off1;
  const c1y = from.y + dy * 0.3 + py * off1;
  const c2x = from.x + dx * 0.7 + px * off2;
  const c2y = from.y + dy * 0.7 + py * off2;

  // With overshoot, the last stretch of points is the correction: the curve
  // proper takes the first 80% of the eased travel, the rest walks from the
  // overshoot point back onto the target.
  const mainT = over > 0 ? 0.8 : 1;
  const points = [];
  for (let i = 0; i < n; i++) {
    const t = n === 1 ? 1 : i / (n - 1);
    let x;
    let y;
    if (t <= mainT) {
      const ct = easeInOut(mainT === 0 ? 0 : t / mainT);
      x = cubic(from.x, c1x, c2x, endX, ct);
      y = cubic(from.y, c1y, c2y, endY, ct);
    } else {
      const ct = easeInOut((t - mainT) / (1 - mainT));
      x = endX + (to.x - endX) * ct;
      y = endY + (to.y - endY) * ct;
    }
    // A hand is not a spline: a small perpendicular wobble that fades as
    // the target closes in.
    const wob = Math.sin(t * Math.PI * 3) * 1.5 * (1 - t);
    x += px * wob;
    y += py * wob;
    points.push({ x: Math.round(x), y: Math.round(y), delayMs: 0 });
  }
  points[0].x = Math.round(from.x);
  points[0].y = Math.round(from.y);
  points[n - 1].x = Math.round(to.x);
  points[n - 1].y = Math.round(to.y);

  const delays = spreadDelays(n, durationMs, rand);
  delays[0] = 0;
  // Keep the sum exact after zeroing the first delay.
  const drift = durationMs - delays.reduce((a, b) => a + b, 0);
  delays[n - 1] += drift;
  for (let i = 0; i < n; i++) points[i].delayMs = delays[i];
  return { points, durationMs };
}

// A drag is the same path with the button held, slower through the middle
// of the stroke where a hand is careful not to drop what it carries.
export function planDragPath(from, to, rand = Math.random) {
  const plan = planMousePath(from, to, rand);
  const n = plan.points.length;
  const durationMs = Math.round(plan.durationMs * 1.6);
  const delays = spreadDelays(n, durationMs, rand, (i) => {
    const mid = n === 1 ? 0 : Math.sin(Math.PI * (i / (n - 1)));
    return 0.7 + mid * 0.9;
  });
  delays[0] = 0;
  const drift = durationMs - delays.reduce((a, b) => a + b, 0);
  delays[n - 1] += drift;
  for (let i = 0; i < n; i++) plan.points[i].delayMs = delays[i];
  plan.durationMs = durationMs;
  return plan;
}

// Per-key gaps for typing `text`: gaps[i] is the wait after character i.
// A space buys the word-boundary pause; a common short word sometimes runs
// as one quick burst. No character is ever altered, added or removed.
export function planTypingGaps(text, rand = Math.random) {
  const chars = Array.from(String(text));
  const gaps = new Array(chars.length).fill(0);
  let i = 0;
  while (i < chars.length) {
    if (chars[i] === " " || chars[i] === "\n" || chars[i] === "\r" || chars[i] === "\t") {
      gaps[i] = chars[i] === " "
        ? Math.round(sample(rand, WORD_PAUSE_MIN_MS, WORD_PAUSE_MAX_MS))
        : Math.round(sample(rand, TYPE_GAP_MIN_MS, TYPE_GAP_MAX_MS));
      i += 1;
      continue;
    }
    // One word: decide whether it runs as a burst before sampling its gaps.
    let j = i;
    while (j < chars.length && !/\s/.test(chars[j])) j += 1;
    const word = chars.slice(i, j).join("").toLowerCase();
    const burst = word.length >= 2 && word.length <= 5 && COMMON_WORDS.has(word) && rand() < 0.55;
    for (let k = i; k < j; k++) {
      gaps[k] = burst
        ? Math.round(sample(rand, BURST_GAP_MIN_MS, BURST_GAP_MAX_MS))
        : Math.round(sample(rand, TYPE_GAP_MIN_MS, TYPE_GAP_MAX_MS));
    }
    i = j;
  }
  return gaps;
}

// Split a scroll into eased wheel ticks. Each tick is the difference of
// cumulative rounded shares of the total, so the ticks sum exactly to
// the requested totals on both axes and no tick ever moves against the
// requested direction (per-tick rounding could overshoot a small total
// and force a reversing final tick, or round a small total away to
// nothing on every tick).
export function planScrollTicks(deltaX, deltaY, rand = Math.random) {
  const totalX = Math.round(Number(deltaX || 0));
  const totalY = Math.round(Number(deltaY || 0));
  const n = SCROLL_TICKS_MIN + Math.floor(rand() * (SCROLL_TICKS_MAX - SCROLL_TICKS_MIN + 1));
  const weights = [];
  let wsum = 0;
  for (let i = 0; i < n; i++) {
    const w = Math.sin(Math.PI * ((i + 0.5) / n)) * sample(rand, 0.85, 1.15);
    weights.push(w);
    wsum += w;
  }
  const ticks = [];
  let cumWeight = 0;
  let prevX = 0;
  let prevY = 0;
  for (let i = 0; i < n; i++) {
    cumWeight += weights[i];
    const frac = i === n - 1 ? 1 : cumWeight / wsum;
    const cumX = Math.round(frac * totalX);
    const cumY = Math.round(frac * totalY);
    ticks.push({
      deltaX: cumX - prevX,
      deltaY: cumY - prevY,
      delayMs: i === 0 ? 0 : Math.round(sample(rand, 35, 80)),
    });
    prevX = cumX;
    prevY = cumY;
  }
  return ticks;
}
