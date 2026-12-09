// Agent Browser Bridge - Control Lock shared logic (worker side, pure functions).
// The lock state machine and the key classification live here so the rules are
// enforced in the extension no matter which client sent the call, and so they
// can be unit-tested under Node without a DOM. The content script (content.js)
// is a plain script and cannot import modules; it carries a mirror of
// classifyKey with a keep-in-sync note.

import { isSensitiveOrigin } from "./spotlight_lib.js";

// A burst reads as one stretch of work: the lock releases this long after the
// last action, on its own timer - not the pill's label timers and not the
// 10 s working-state retirement, which would leave input filtered long after
// the agent visibly stopped.
export const LOCK_IDLE_MS = 3000;

// No burst may hold a tab longer than this. A trickle of actions keeps the
// idle timer fresh forever, so continuity gets its own cap: past it the tab
// force-releases and cannot re-lock until the user resumes or a fresh
// session starts (the barred flag in the state machine).
export const LOCK_MAX_CONTINUOUS_MS = 30000;

// While any tab is locked the worker re-sends lock state on this cadence;
// a content script that hears nothing for LOCK_DEADMAN_MS assumes the
// worker is gone and releases itself. The user is never trapped by a dead
// worker, a reloaded extension, or a lost daemon.
export const LOCK_HEARTBEAT_MS = 2500;
export const LOCK_DEADMAN_MS = 7000;

// ---------------------------------------------------------------------------
// State machine. One lock per tab. States: "unlocked" | "locked" | "paused".
// "paused" is the worker's existing takeover state; the lock module only
// tracks whether input filtering applies and when it must end.
// ---------------------------------------------------------------------------

export function createLockState() {
  return {
    state: "unlocked",
    inflight: 0,
    lockedSince: 0,
    lastActivity: 0,
    barred: false,
  };
}

// An agent command started on the tab. Engages the lock unless the user has
// paused the tab or a forced release barred re-locking.
export function lockActivityStart(lock, now) {
  lock.inflight += 1;
  lock.lastActivity = now;
  if (lock.state === "unlocked" && !lock.barred) {
    lock.state = "locked";
    lock.lockedSince = now;
  }
  return lock;
}

export function lockActivityEnd(lock, now) {
  lock.inflight = Math.max(0, lock.inflight - 1);
  lock.lastActivity = now;
  return lock;
}

// The user took control (pill, trusted page click, Alt+Shift+B). Filtering
// stops at once; the worker's pause gate stops the agent separately.
export function lockTakeover(lock) {
  lock.state = "paused";
  return lock;
}

// The user resumed. Also the only gesture that clears a forced-release bar:
// the user, not the agent, decides the tab may lock again.
export function lockResume(lock) {
  if (lock.state === "paused") lock.state = "unlocked";
  lock.barred = false;
  lock.lockedSince = 0;
  return lock;
}

// A fresh agent session on the tab clears a forced-release bar.
export function lockSessionReset(lock) {
  lock.barred = false;
  if (lock.state !== "paused") lock.state = "unlocked";
  lock.lockedSince = 0;
  return lock;
}

// Periodic check (the worker's sweep). Returns "released" when this tick
// ended the lock, "force-released" when the continuous cap ended it, or
// null when nothing changed.
export function lockTick(lock, now) {
  if (lock.state !== "locked") return null;
  if (now - lock.lockedSince >= LOCK_MAX_CONTINUOUS_MS) {
    lock.state = "unlocked";
    lock.lockedSince = 0;
    lock.barred = true;
    return "force-released";
  }
  if (lock.inflight === 0 && now - lock.lastActivity >= LOCK_IDLE_MS) {
    lock.state = "unlocked";
    lock.lockedSince = 0;
    return "released";
  }
  return null;
}

export function lockFiltering(lock) {
  return lock.state === "locked" && lock.inflight === 0;
}

// ---------------------------------------------------------------------------
// Key classification. While locked, "filter" keys never reach the page:
// scroll keys would move the page under the agent, and printable keys are
// text the user did not mean to give a page they cannot see themselves
// driving (D5: typing is not a takeover signal). Everything the user needs
// to stay in charge passes: Tab (focus can still reach the pill), Escape,
// any modifier chord (Ctrl+F, browser and OS shortcuts), and IME
// composition, which runs through keydown and must not be corrupted.
// ---------------------------------------------------------------------------

const FILTER_KEYS = new Set([
  "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
  " ", "Spacebar", "PageUp", "PageDown", "Home", "End",
  "Enter",
]);

export function classifyKey(e) {
  if (!e || typeof e.key !== "string") return "pass";
  if (e.isComposing || e.keyCode === 229) return "pass";
  if (e.ctrlKey || e.altKey || e.metaKey) return "pass";
  if (e.key === "Tab" || e.key === "Escape") return "pass";
  if (FILTER_KEYS.has(e.key)) return "filter";
  if (e.key.length === 1) return "filter";
  return "pass";
}

// ---------------------------------------------------------------------------
// Where the lock applies. Sensitive origins (the spotlight list: banks,
// payment, password managers, webmail) are never locked (S1) - the user's
// scroll and keyboard stay live there so intervention is never suppressed.
// Non-page schemes have no content script and never reach this check in
// practice, but the function stays total.
// ---------------------------------------------------------------------------

export function lockAppliesToUrl(url) {
  if (typeof url !== "string" || !url) return false;
  if (!/^(https?|file):/i.test(url)) return false;
  if (isSensitiveOrigin(url, [])) return false;
  return true;
}
