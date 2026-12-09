// Agent Browser Bridge - content script, runs in every frame.
// 1. Frame offset handshake: a child frame posts {__eab:"whoami"} to its parent; the parent
//    finds the <iframe> whose contentWindow is the sender (light DOM and shadow roots) and
//    replies with that iframe's content-box origin in top-frame CSS pixels plus the child's
//    index path. Injected page functions reach this through window.__eabFrameInfo (shared
//    isolated world).
// 2. Top-level frames send a keepalive every 10 s so the service worker wakes and reconnects
//    after a daemon restart.
(function () {
  if (window.__eabContentLoaded) return;
  window.__eabContentLoaded = true;

  function allIframes(root) {
    const out = [];
    function visit(node) {
      if (node.shadowRoot) {
        for (const c of node.shadowRoot.children) visit(c);
      }
      if (node.tagName === "IFRAME" || node.tagName === "FRAME") out.push(node);
      for (const c of node.children) visit(c);
    }
    if (root.documentElement) visit(root.documentElement);
    return out;
  }
  window.__eabAllIframes = () => allIframes(document);

  let cached = null;
  let cachedAt = 0;
  const NONE = { x: 0, y: 0, path: [], ok: false };

  function ownInfo() {
    if (window === window.top) return Promise.resolve({ x: 0, y: 0, path: [], ok: true });
    if (cached && Date.now() - cachedAt < 100) return Promise.resolve(cached);
    return new Promise((resolve) => {
      const timer = setTimeout(() => {
        window.removeEventListener("message", onReply);
        resolve(NONE);
      }, 300);
      function onReply(e) {
        const d = e.data;
        if (!d || d.__eab !== "offset" || e.source !== window.parent) return;
        clearTimeout(timer);
        window.removeEventListener("message", onReply);
        cached = { x: d.x, y: d.y, path: d.path || [], ok: d.ok !== false };
        cachedAt = Date.now();
        resolve(cached);
      }
      window.addEventListener("message", onReply);
      try {
        window.parent.postMessage({ __eab: "whoami" }, "*");
      } catch (e) {
        clearTimeout(timer);
        window.removeEventListener("message", onReply);
        resolve(NONE);
      }
    });
  }
  window.__eabFrameInfo = ownInfo;

  window.addEventListener("message", (event) => {
    const d = event.data;
    if (!d || d.__eab !== "whoami") return;
    const frames = allIframes(document);
    const index = frames.findIndex(f => f.contentWindow === event.source);
    if (index < 0) return;
    const owner = frames[index];
    ownInfo().then((info) => {
      const r = owner.getBoundingClientRect();
      try {
        event.source.postMessage({
          __eab: "offset",
          x: info.x + r.left + owner.clientLeft,
          y: info.y + r.top + owner.clientTop,
          path: info.path.concat(index),
          ok: info.ok
        }, "*");
      } catch (e) {}
    });
  });

  // ---- Control Lock -------------------------------------------------------
  // While the worker says this tab is locked, the user's own scroll and
  // keyboard are filtered here, in every frame, so a stray scroll or key
  // cannot move the page under the agent. Clicks are never filtered: a
  // trusted press with no command in flight is the takeover gesture and is
  // reported as LOCK_TAKEOVER. A press while a command is in flight is
  // never reported: the agent's own CDP presses are trusted too, so a
  // mid-command press cannot be told apart from the agent's own input -
  // it is ignored, and the pill and Alt+Shift+B stay the mid-command
  // gestures. Filters likewise suspend while a command is in flight: the
  // agent's own CDP keys and wheel events are trusted, and their default
  // actions are exactly what the filters would eat.
  // Dead-man rule: LOCK_STATE repeats on a heartbeat while locked; if none
  // arrives for LOCK_DEADMAN_MS the worker is gone and the lock releases
  // itself here. Constants and the key classification mirror lock_lib.js
  // (the unit-tested source of truth) - keep them in sync.
  var LOCK_DEADMAN_MS = 7000;
  var lockState = { locked: false, inflight: false };
  var lockDeadman = null;
  var lockScroll = new Map(); // element -> {top, left} positions the lock holds
  var lockRestores = [];      // timestamps of recent scroll restores
  var lockPressAt = 0;
  var lockInflightEndAt = 0;  // last time a command was in flight (state-lag grace)

  var LOCK_FILTER_KEYS = new Set([
    "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
    " ", "Spacebar", "PageUp", "PageDown", "Home", "End", "Enter",
  ]);
  function lockKeyFiltered(e) {
    if (!e || typeof e.key !== "string") return false;
    if (e.isComposing || e.keyCode === 229) return false;
    if (e.ctrlKey || e.altKey || e.metaKey) return false;
    if (e.key === "Tab" || e.key === "Escape") return false;
    if (LOCK_FILTER_KEYS.has(e.key)) return true;
    return e.key.length === 1;
  }

  function lockFiltering() {
    return lockState.locked && !lockState.inflight;
  }

  // True while the agent is acting on this tab, plus a short grace after:
  // the inflight flag reaches this script a message hop behind the worker,
  // so input landing just after a command ends can still be the tail of
  // the agent's own dispatched input.
  function lockAgentActive() {
    return lockState.inflight || (Date.now() - lockInflightEndAt < 500);
  }

  function lockSend(msg) {
    try {
      var p = chrome.runtime.sendMessage(msg);
      if (p && p.catch) p.catch(function () {});
    } catch (e) {}
  }

  function lockReleaseLocal() {
    lockState = { locked: false, inflight: false };
    lockScroll.clear();
    if (lockDeadman) { clearTimeout(lockDeadman); lockDeadman = null; }
  }

  function lockArmDeadman() {
    if (lockDeadman) clearTimeout(lockDeadman);
    lockDeadman = setTimeout(lockReleaseLocal, LOCK_DEADMAN_MS);
  }

  if (chrome.runtime && chrome.runtime.onMessage) {
    chrome.runtime.onMessage.addListener(function (msg) {
      if (!msg || msg.type !== "LOCK_STATE") return;
      var wasLocked = lockState.locked;
      var wasInflight = lockState.inflight;
      lockState = { locked: Boolean(msg.locked), inflight: Boolean(msg.inflight) };
      if (lockState.inflight || wasInflight) lockInflightEndAt = Date.now();
      if (lockState.locked) {
        lockArmDeadman();
        if (!wasLocked) {
          lockScroll.clear();
          var de = document.documentElement;
          if (de) lockScroll.set(de, { top: de.scrollTop, left: de.scrollLeft });
        }
      } else {
        lockReleaseLocal();
      }
    });
  }

  window.addEventListener("wheel", function (e) {
    if (lockFiltering()) e.preventDefault();
  }, { capture: true, passive: false });
  window.addEventListener("touchmove", function (e) {
    if (lockFiltering()) e.preventDefault();
  }, { capture: true, passive: false });
  window.addEventListener("keydown", function (e) {
    if (!lockFiltering()) return;
    // The pill's own buttons stay keyboard-operable: their key events
    // retarget to the banner host element in this document.
    if (e.target && e.target.id === "__eab_banner_host") return;
    if (lockKeyFiltered(e)) e.preventDefault();
  }, true);

  window.addEventListener("pointerdown", function (e) {
    if (!e.isTrusted || !lockState.locked || lockAgentActive()) return;
    var now = Date.now();
    if (now - lockPressAt < 1000) return;
    lockPressAt = now;
    lockSend({ type: "LOCK_TAKEOVER" });
  }, true);

  // Scrollbar drags cannot be prevented at event level, so a scroll that
  // lands while locked and idle is put back. Positions the agent itself
  // sets (in flight) become the new held positions. A page that keeps
  // fighting the restore gives the tab back to the user instead.
  window.addEventListener("scroll", function (e) {
    if (!lockState.locked) return;
    var el = e.target === document || e.target === window ? document.documentElement : e.target;
    if (!el || typeof el.scrollTop !== "number") return;
    if (lockAgentActive()) {
      lockScroll.set(el, { top: el.scrollTop, left: el.scrollLeft });
      return;
    }
    var held = lockScroll.get(el);
    if (!held) {
      lockScroll.set(el, { top: el.scrollTop, left: el.scrollLeft });
      return;
    }
    if (el.scrollTop === held.top && el.scrollLeft === held.left) return;
    el.scrollTop = held.top;
    el.scrollLeft = held.left;
    var now = Date.now();
    lockRestores = lockRestores.filter(function (t) { return now - t < 2000; });
    lockRestores.push(now);
    if (lockRestores.length > 20) {
      lockRestores = [];
      lockSend({ type: "LOCK_TAKEOVER" });
    }
  }, true);

  lockSend({ type: "LOCK_QUERY" });

  if (window !== window.top) return;

  function pingWorker() {
    try {
      if (chrome.runtime && chrome.runtime.sendMessage) {
        chrome.runtime.sendMessage({ type: "KEEPALIVE" }).catch(() => {});
      }
    } catch (e) {}
  }

  pingWorker();
  setInterval(pingWorker, 10000);
})();
