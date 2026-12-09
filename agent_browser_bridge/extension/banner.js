// Agent Browser Bridge - presence pill ("banner"), top frame only.
// Plain content script (no modules): assigns window.__eabBanner in load order.
// Draws the states the service worker sends ({type:"BANNER", ...}) inside a closed
// shadow root, reports takeover / resume / hide clicks back as runtime messages, and
// reports genuine user page input as a boolean signal ({type:"USER_INPUT"}) - never a
// key value, a target, or text. The worker decides what that signal means; the agent's
// own CDP input also arrives trusted, so the in-flight guard lives worker-side.
// A "working" pill stays until the worker sends paused/hidden - visibility follows
// the agent's real activity, never a local display timer. Two readability rules
// sit on top of that (San, 2026-12-03: the pill changed too fast to read and
// vanished inconsistently): the doing text never changes faster than
// LABEL_MIN_MS - faster changes coalesce to the latest - and a burst that ends
// lands on a "done" pill that holds DONE_HOLD_MS before fading, so the last
// thing the agent did stays readable. A failed command shows an error pill for
// ERROR_HOLD_MS instead. New activity during either hold resumes in place. While working, a subtle
// animated gradient frame also rings the viewport (its own host, below), so the tab
// the agent is driving is recognisable at a glance.
(function () {
  if (window.__eabBanner) return;

  var HOST_ID = "__eab_banner_host";
  var FRAME_HOST_ID = "__eab_frame_host";
  var PALETTE = ["#5b6abf", "#3f7f6a", "#8a6d3b", "#7a4f8c", "#4f6d8c", "#8c4f5e", "#5e7a3a", "#6a5acd"];
  var state = "hidden"; // hidden | working | paused | done | error
  var agentName = "Agent";
  var verb = null;
  var doing = null;
  var titleEnabled = true;
  var shownAt = 0;
  var minUntil = 0;
  var hideTimer = null;
  var tooltipTimer = null;
  var lastInputSent = 0;
  var LABEL_MIN_MS = 1200;
  var DONE_HOLD_MS = 4000;
  var ERROR_HOLD_MS = 6000;
  var labelAt = 0;      // when the visible doing text last changed
  var lastText = null;  // the doing text the pill currently shows
  var pendingText;      // latest coalesced text waiting out the minimum time
  var labelTimer = null;
  var holdTimer = null; // done / error hold before the real hide
  var errorText = null;
  var tookOverOnce = false;

  try { tookOverOnce = Boolean(localStorage.getItem("__eabTookOver")); } catch (e) {}

  function cleanLabel(s) {
    var t = String(s == null ? "" : s).replace(/[\u0000-\u001f\u007f]/g, "").trim();
    if (!t) t = "Agent";
    return t.slice(0, 24);
  }

  function colorFor(name) {
    var h = 0;
    for (var i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) >>> 0;
    return PALETTE[h % PALETTE.length];
  }

  // ---- DOM -------------------------------------------------------------------
  var host = document.createElement("div");
  host.id = HOST_ID;
  host.style.cssText = "position:fixed!important;top:12px!important;left:50%!important;transform:translateX(-50%)!important;z-index:2147483647!important;pointer-events:none!important;margin:0!important;padding:0!important;border:0!important;width:auto!important;height:auto!important;";

  var shadow = host.attachShadow({ mode: "closed" });
  var style = document.createElement("style");
  style.textContent = [
    ".wrap{display:flex;flex-direction:column;align-items:center;gap:6px;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;opacity:0;transform:translateY(-6px);transition:opacity .15s ease-out,transform .15s ease-out;pointer-events:none}",
    ".wrap.on{opacity:1;transform:translateY(0);pointer-events:none}",
    ".pill{display:flex;align-items:center;gap:8px;height:38px;padding:0 12px;border-radius:999px;background:rgba(17,17,17,.92);backdrop-filter:blur(6px);color:#fff;font-size:13px;font-weight:600;box-shadow:0 4px 16px rgba(0,0,0,.35),0 1px 4px rgba(0,0,0,.25);pointer-events:auto;cursor:pointer;white-space:nowrap;user-select:none;-webkit-user-select:none}",
    ".pill.paused{background:#f5f0e6;color:#1c1a15;cursor:default}",
    ".avatar{width:22px;height:22px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:11px;font-weight:700;color:#fff;flex:none}",
    ".dots i{font-style:normal;animation:blink 1.2s infinite}",
    ".dots i:nth-child(2){animation-delay:.4s}.dots i:nth-child(3){animation-delay:.8s}",
    "@keyframes blink{0%,80%,100%{opacity:.25}40%{opacity:1}}",
    ".verb{font-weight:400;opacity:.75;min-width:0;max-width:46vw;overflow:hidden;text-overflow:ellipsis}",
    ".pill.error{box-shadow:0 4px 16px rgba(185,28,28,.45),0 1px 4px rgba(0,0,0,.25)}",
    ".x{background:none;border:0;color:rgba(255,255,255,.6);font-size:15px;line-height:1;cursor:pointer;padding:2px 3px;flex:none}",
    ".x:hover{color:#fff}",
    ".pill.paused .x{color:rgba(28,26,21,.55)}.pill.paused .x:hover{color:#1c1a15}",
    ".resume{background:#b45309;color:#fff;border:0;border-radius:999px;font-size:12px;font-weight:600;padding:5px 11px;cursor:pointer;flex:none}",
    ".resume:hover{background:#92400e}",
    ".tip{height:30px;display:flex;align-items:center;padding:0 11px;border-radius:999px;background:rgba(17,17,17,.92);color:#fff;font-size:12px;font-weight:500;box-shadow:0 4px 16px rgba(0,0,0,.35);opacity:0;transition:opacity .12s ease-out;pointer-events:none;white-space:nowrap}",
    ".tip.on{opacity:1}",
    ".lastpoint{display:none;height:30px;align-items:center;padding:0 11px;border-radius:999px;background:rgba(17,17,17,.92);color:#fff;font-size:12px;font-weight:500;box-shadow:0 4px 16px rgba(0,0,0,.35);pointer-events:auto;cursor:pointer;white-space:nowrap;max-width:70vw;overflow:hidden;text-overflow:ellipsis}",
    ".lastpoint.on{display:flex}",
    ".wrap.lponly .pill{display:none}",
    ".wrap.dot .pill{padding:0 8px}.wrap.dot .label,.wrap.dot .verb,.wrap.dot .x,.wrap.dot .resume,.wrap.dot .tip{display:none}",
    "@media (prefers-reduced-motion: reduce){.wrap{transition:none}.dots i{animation:none;opacity:1}}"
  ].join("\n");
  shadow.appendChild(style);

  var wrap = document.createElement("div");
  wrap.className = "wrap";
  var pill = document.createElement("div");
  pill.className = "pill";
  var avatar = document.createElement("span");
  avatar.className = "avatar";
  var label = document.createElement("span");
  label.className = "label";
  var verbEl = document.createElement("span");
  verbEl.className = "verb";
  var resumeBtn = document.createElement("button");
  resumeBtn.className = "resume";
  resumeBtn.textContent = "Done";
  resumeBtn.style.display = "none";
  var closeBtn = document.createElement("button");
  closeBtn.className = "x";
  closeBtn.textContent = "\u00d7";
  closeBtn.setAttribute("aria-label", "Hide");
  pill.appendChild(avatar);
  pill.appendChild(label);
  pill.appendChild(verbEl);
  pill.appendChild(resumeBtn);
  pill.appendChild(closeBtn);
  var tip = document.createElement("div");
  tip.className = "tip";
  tip.textContent = "Click to take control";
  var lastpoint = document.createElement("div");
  lastpoint.className = "lastpoint";
  var lastpointTimer = null;
  wrap.appendChild(pill);
  wrap.appendChild(tip);
  wrap.appendChild(lastpoint);
  shadow.appendChild(wrap);

  function clearLastpoint() {
    lastpoint.classList.remove("on");
    wrap.classList.remove("lponly");
    // When the row was the only thing holding the wrap visible (pill hidden),
    // the wrap must hide with it; hide() removes "on" itself on its own path.
    if (state === "hidden") wrap.classList.remove("on");
    if (lastpointTimer) { clearTimeout(lastpointTimer); lastpointTimer = null; }
  }
  function showLastpoint(labelText) {
    lastpoint.textContent = "Last point: " + labelText;
    lastpoint.classList.add("on");
    if (state === "hidden") { wrap.classList.add("on"); wrap.classList.add("lponly"); }
    if (lastpointTimer) clearTimeout(lastpointTimer);
    lastpointTimer = setTimeout(clearLastpoint, 60000);
  }
  lastpoint.addEventListener("click", function (e) {
    if (!e.isTrusted) return;
    e.stopPropagation();
    clearLastpoint();
    send({ type: "SPOTLIGHT_RESHOW" });
  });

  // ---- Viewport frame ------------------------------------------------------------
  // Own host: the pill host is transformed (translateX(-50%)), which would make a
  // fixed-position child resolve against the pill box instead of the viewport.
  // pointer-events:none throughout, so the frame never intercepts a click or a
  // selection, and fixed positioning keeps it out of document flow.
  var frameHost = document.createElement("div");
  frameHost.id = FRAME_HOST_ID;
  frameHost.style.cssText = "position:fixed!important;inset:0!important;z-index:2147483646!important;pointer-events:none!important;margin:0!important;padding:0!important;border:0!important;";
  var frameShadow = frameHost.attachShadow({ mode: "closed" });
  var frameStyle = document.createElement("style");
  frameStyle.textContent = [
    ".frame{position:fixed;inset:0;pointer-events:none;opacity:0;transition:opacity .25s ease-out;border:3px solid rgba(124,108,240,.9);outline:2px solid rgba(15,15,25,.55);outline-offset:-5px;box-shadow:inset 0 0 0 5px rgba(255,255,255,.28)}",
    ".frame.on{opacity:1}",
    "@media (max-width:480px){.frame{display:none}}"
  ].join("\n");
  frameShadow.appendChild(frameStyle);
  var frame = document.createElement("div");
  frame.className = "frame";
  frameShadow.appendChild(frame);

  var frameDim = false; // spotlight mode owns the user's attention
  var locked = false;   // Control Lock engaged (worker-sent, with "working")
  function syncFrame() {
    // The frame marks the lock, not mere activity: a working pill on a tab
    // the lock skips (a sensitive site, the setting off) gets no frame.
    var on = state === "working" && locked;
    frame.classList.toggle("on", on);
    frame.style.opacity = on && frameDim ? "0.4" : "";
  }

  var printStyle = document.createElement("style");
  printStyle.id = "__eab_banner_print";
  printStyle.textContent = "@media print{#" + HOST_ID + ",#" + FRAME_HOST_ID + "{display:none!important}}";

  function mount() {
    if (!document.documentElement) return;
    if (!host.isConnected) document.documentElement.appendChild(host);
    if (!frameHost.isConnected) document.documentElement.appendChild(frameHost);
    if (!printStyle.isConnected && document.head) document.head.appendChild(printStyle);
  }
  mount();
  // A hostile or careless page can remove the host; put it back. The badge in the
  // browser toolbar stays the ground truth - this only covers ordinary breakage.
  var mo = new MutationObserver(function () {
    if (!host.isConnected || !frameHost.isConnected) mount();
  });
  function armObserver() {
    if (document.documentElement) mo.observe(document.documentElement, { childList: true });
  }
  armObserver();

  // ---- Rendering ---------------------------------------------------------------
  function render() {
    agentName = cleanLabel(agentName);
    avatar.textContent = agentName.charAt(0).toUpperCase();
    avatar.style.background = colorFor(agentName);
    pill.classList.remove("done");
    pill.classList.remove("error");
    if (state === "done") {
      pill.classList.remove("paused");
      pill.classList.add("done");
      avatar.textContent = "\u2713";
      avatar.style.background = "#1d7a4c";
      label.textContent = "Done";
      verbEl.textContent = lastText ? " \u00b7 " + lastText : "";
      resumeBtn.style.display = "none";
      tip.classList.remove("on");
    } else if (state === "error") {
      pill.classList.remove("paused");
      pill.classList.add("error");
      avatar.textContent = "!";
      avatar.style.background = "#b91c1c";
      label.textContent = agentName;
      verbEl.textContent = errorText ? " \u00b7 " + errorText : "";
      resumeBtn.style.display = "none";
      tip.classList.remove("on");
    } else if (state === "paused") {
      pill.classList.add("paused");
      label.textContent = "You\u2019re in control";
      verbEl.textContent = "";
      resumeBtn.style.display = "";
      tip.classList.remove("on");
    } else {
      pill.classList.remove("paused");
      label.textContent = agentName;
      verbEl.textContent = " \u00b7 " + (lastText || "Working");
      var dots = document.createElement("span");
      dots.className = "dots";
      dots.innerHTML = "<i>.</i><i>.</i><i>.</i>";
      verbEl.appendChild(dots);
      resumeBtn.style.display = "none";
    }
    wrap.classList.toggle("dot", Boolean(document.fullscreenElement));
    wrap.classList.add("on");
    syncFrame();
    syncTip();
  }

  function currentText() {
    return cleanDoing(doing) || verb || null;
  }

  function applyText(t) {
    lastText = t;
    labelAt = Date.now();
    pendingText = undefined;
    if (labelTimer) { clearTimeout(labelTimer); labelTimer = null; }
  }

  // The visible text never changes faster than LABEL_MIN_MS. A faster change
  // is coalesced: only the latest text is kept, and it lands when the current
  // one's minimum time is up. The tab title reads the same lastText, so pill
  // and title never disagree.
  function offerText(t) {
    if (t === lastText) { pendingText = undefined; return; }
    var wait = labelAt + LABEL_MIN_MS - Date.now();
    if (state !== "working" || wait <= 0) { applyText(t); return; }
    pendingText = t;
    if (!labelTimer) {
      labelTimer = setTimeout(function () {
        labelTimer = null;
        var next = pendingText;
        pendingText = undefined;
        if (next !== undefined && state === "working") { applyText(next); render(); syncTitle(); }
      }, wait);
    }
  }

  var introUntil = 0;
  function syncTip() {
    // While the lock is on, the line under the pill carries the one fact the
    // user needs when their scroll first does nothing: input is paused, and
    // the pill is the way back. The first lock after the feature lands says
    // it is new and where the off switch lives, once.
    if (state === "working" && locked) {
      tip.textContent = Date.now() < introUntil
        ? "New: input locks while your agent works \u00b7 off switch is in the popup"
        : "Your input is paused \u00b7 click to take control";
      tip.classList.add("on");
    } else if (state !== "working") {
      tip.classList.remove("on");
    }
  }

  function show(nextState, msg) {
    if (msg && msg.agent) agentName = msg.agent;
    if (nextState === "working") {
      locked = Boolean(msg && msg.locked);
      if (msg && msg.lockIntro) {
        introUntil = Date.now() + 6000;
        setTimeout(syncTip, 6100);
      }
    }
    // Every working push carries the current label or nothing, so an
    // absent one on a working message is a clear, not a stale keep.
    if (nextState === "working") doing = (msg && msg.doing) || null;
    if (msg && typeof msg.tabTitle === "boolean") titleEnabled = msg.tabTitle;
    if (nextState === "working") clearLastpoint();
    verb = (msg && msg.verb) || null;
    var wasHidden = state === "hidden";
    var prevState = state;
    state = nextState;
    if (holdTimer) { clearTimeout(holdTimer); holdTimer = null; }
    if (nextState === "working") {
      // A fresh burst (from hidden, done or error) labels immediately; a
      // label change mid-burst goes through the minimum-time coalescing.
      if (prevState !== "working" && prevState !== "paused") applyText(currentText());
      else offerText(currentText());
    }
    if (wasHidden) shownAt = Date.now();
    if (msg && msg.mutating) minUntil = Math.max(minUntil, shownAt + 800);
    // Fresh activity cancels a deferred hide (see hide()): the pill now stays
    // for as long as the worker keeps reporting state.
    if (hideTimer) { clearTimeout(hideTimer); hideTimer = null; }
    render();
    syncTitle();
    if (state === "working" && msg && msg.teachTooltip && !locked) {
      showTip();
      setTimeout(function () { tip.classList.remove("on"); }, 2500);
    }
  }

  function hide(force) {
    // A mutating action keeps the pill up for its minimum display time even if
    // the worker's hide lands sooner; a local hide (the x button) is immediate.
    if (!force && minUntil && Date.now() < minUntil) {
      if (hideTimer) clearTimeout(hideTimer);
      hideTimer = setTimeout(function () { hide(false); }, minUntil - Date.now());
      return;
    }
    // A burst that ends lands on the done pill first, so the last action
    // stays readable for DONE_HOLD_MS instead of vanishing with the work.
    if (!force && state === "working") { enterDone(); return; }
    hideNow();
  }

  function enterDone() {
    state = "done";
    if (labelTimer) { clearTimeout(labelTimer); labelTimer = null; }
    pendingText = undefined;
    restoreTitle();
    render();
    if (holdTimer) clearTimeout(holdTimer);
    holdTimer = setTimeout(hideNow, DONE_HOLD_MS);
  }

  function showError(msg) {
    if (msg && msg.agent) agentName = msg.agent;
    if (msg && typeof msg.tabTitle === "boolean") titleEnabled = msg.tabTitle;
    errorText = cleanDoing(msg && msg.error) || "Something went wrong";
    state = "error";
    if (labelTimer) { clearTimeout(labelTimer); labelTimer = null; }
    pendingText = undefined;
    if (hideTimer) { clearTimeout(hideTimer); hideTimer = null; }
    restoreTitle();
    render();
    if (holdTimer) clearTimeout(holdTimer);
    holdTimer = setTimeout(hideNow, ERROR_HOLD_MS);
  }

  function hideNow() {
    if (holdTimer) { clearTimeout(holdTimer); holdTimer = null; }
    state = "hidden";
    restoreTitle();
    minUntil = 0;
    clearLastpoint();
    wrap.classList.remove("on");
    tip.classList.remove("on");
    syncFrame();
    if (hideTimer) { clearTimeout(hideTimer); hideTimer = null; }
  }

  function showTip() {
    tip.classList.add("on");
  }
  function hideTipSoon() {
    setTimeout(function () { tip.classList.remove("on"); }, 60);
  }

  // ---- Tab title ---------------------------------------------------------------
  // While the pill shows, the tab title says what the agent is doing
  // ("Sigil \u2014 Deploying the cache rule"), so the work is visible from
  // the tab strip without switching to the tab. The page's own title is
  // tracked underneath: any title the page sets for itself becomes the
  // one restored when the decoration ends.
  var titleSaved = null; // {original, ours} while decorated
  var titleObserver = null;
  var titleWriting = false;

  function cleanDoing(t) {
    t = String(t == null ? "" : t).replace(/[\u0000-\u001f\u007f]/g, "").trim();
    return t.slice(0, 60);
  }

  function composedTitle() {
    if (state === "paused") return agentName + " \u2014 Paused";
    return agentName + " \u2014 " + (lastText || "Working");
  }

  function writeTitle(t) {
    if (document.title === t) return;
    titleWriting = true;
    try { document.title = t; } catch (e) {}
    titleWriting = false;
  }

  function syncTitle() {
    if (!titleEnabled || state === "hidden" || state === "done" || state === "error") { restoreTitle(); return; }
    var t = composedTitle();
    if (!titleSaved) {
      titleSaved = { original: document.title, ours: t };
      armTitleObserver();
    }
    titleSaved.ours = t;
    writeTitle(t);
  }

  function restoreTitle() {
    if (!titleSaved) return;
    var saved = titleSaved;
    titleSaved = null;
    if (titleObserver) { try { titleObserver.disconnect(); } catch (e) {} titleObserver = null; }
    // Write only when the title is still ours. If the page already
    // replaced it - its observer callback may still be queued behind
    // this hide - the page's newer title stands; writing the saved
    // original over it would clobber the page's own retitle.
    if (document.title === saved.ours) writeTitle(saved.original);
  }

  function armTitleObserver() {
    if (titleObserver || typeof MutationObserver === "undefined" || !document.head) return;
    titleObserver = new MutationObserver(function () {
      if (titleWriting || !titleSaved) return;
      var cur = document.title;
      if (cur === titleSaved.ours) return;
      // The page set its own title under ours: it becomes the restore
      // target, and ours goes back on top.
      titleSaved.original = cur;
      writeTitle(titleSaved.ours);
    });
    try { titleObserver.observe(document.head, { childList: true, subtree: true, characterData: true }); } catch (e) {}
  }

  // ---- User actions --------------------------------------------------------------
  function send(msg) {
    try {
      var p = chrome.runtime.sendMessage(msg);
      if (p && p.catch) p.catch(function () {});
    } catch (e) {}
  }

  pill.addEventListener("mouseenter", function () {
    if (state !== "working") return;
    tooltipTimer = setTimeout(showTip, 150);
  });
  pill.addEventListener("mouseleave", function () {
    if (tooltipTimer) { clearTimeout(tooltipTimer); tooltipTimer = null; }
    if (!locked) hideTipSoon();
  });

  pill.addEventListener("click", function (e) {
    if (!e.isTrusted) return;
    if (e.target === closeBtn || e.target === resumeBtn) return;
    if (state === "working") send({ type: "TAKEOVER" });
  });
  closeBtn.addEventListener("click", function (e) {
    if (!e.isTrusted) return;
    e.stopPropagation();
    hide(true);
    send({ type: "BANNER_HIDE_SESSION" });
  });
  resumeBtn.addEventListener("click", function (e) {
    if (!e.isTrusted) return;
    e.stopPropagation();
    send({ type: "RESUME" });
  });

  // Genuine user input on the page: boolean signal only. Trusted CDP input from the
  // agent also lands here - the worker applies the in-flight guard before acting.
  function onUserInput(e) {
    if (!e.isTrusted) return;
    if (state === "hidden") return;
    // Control Lock: while the tab is locked, the lock filters keystrokes and
    // they are not a takeover signal - only a press takes control.
    if (e.type === "keydown" && locked) return;
    // Spotlight exemption: a press inside the highlighted rect, or typing
    // into the highlighted element, is the user doing what the agent pointed
    // at - not a takeover. The signal stays boolean; no coordinates leave
    // this script, the check happens here against the overlay's own state.
    var sp = window.__eabSpotlight;
    if (sp) {
      if ((e.type === "pointerdown" || e.type === "mousedown") && typeof e.clientX === "number"
          && sp.interactionInside(e.clientX, e.clientY)) return;
      if (e.type === "keydown" && sp.targetFocused()) return;
    }
    var now = Date.now();
    if (now - lastInputSent < 1000) return;
    lastInputSent = now;
    send({ type: "USER_INPUT" });
  }
  // A press or a key yields; moving the mouse and scrolling are just watching,
  // so they get no listener at all. pointerdown covers mouse/touch/pen and
  // mousedown the plain mouse press - the 1 s throttle folds the pair into one
  // signal when both fire for the same click.
  window.addEventListener("pointerdown", onUserInput, true);
  window.addEventListener("mousedown", onUserInput, true);
  window.addEventListener("keydown", onUserInput, true);

  document.addEventListener("fullscreenchange", function () {
    if (state !== "hidden") render();
  });

  // ---- Worker messages -------------------------------------------------------------
  chrome.runtime.onMessage.addListener(function (msg) {
    if (!msg || msg.type !== "BANNER") return;
    if (msg.state === "lastpoint") { showLastpoint(msg.label || ""); return; }
    if (msg.state === "lastpoint_clear") { clearLastpoint(); return; }
    if (msg.state === "frame_dim") { frameDim = Boolean(msg.dim); syncFrame(); return; }
    if (msg.state === "error") { showError(msg); return; }
    if (msg.state === "working") show("working", msg);
    else if (msg.state === "paused") show("paused", msg);
    else if (msg.state === "takenover") {
      // The worker confirms a takeover this tab asked for.
      try { localStorage.setItem("__eabTookOver", "1"); } catch (e) {}
      tookOverOnce = true;
      show("paused", msg);
    } else if (msg.state === "hidden") hide();
  });

  // Ask the worker for the current state on (re)load, so a paused tab that the user
  // reloads comes back showing the paused pill.
  send({ type: "BANNER_QUERY" });

  var fadeTimer = null;
  window.__eabBanner = {
    hideForCapture: function () { host.style.visibility = "hidden"; frameHost.style.visibility = "hidden"; },
    restoreAfterCapture: function () { host.style.visibility = ""; frameHost.style.visibility = ""; },
    // An agent action is heading for the point under the pill: get out of its way.
    fadeForPoint: function (x, y) {
      var r = host.getBoundingClientRect();
      if (x < r.left - 4 || x > r.right + 4 || y < r.top - 4 || y > r.bottom + 4) return;
      host.style.opacity = "0.25";
      pill.style.pointerEvents = "none";
      if (fadeTimer) clearTimeout(fadeTimer);
      fadeTimer = setTimeout(function () {
        host.style.opacity = "";
        pill.style.pointerEvents = "";
      }, 700);
    },
    _state: function () { return state; },
    _setTimings: function (t) {
      if (!t) return;
      if (typeof t.labelMin === "number") LABEL_MIN_MS = t.labelMin;
      if (typeof t.doneHold === "number") DONE_HOLD_MS = t.doneHold;
      if (typeof t.errorHold === "number") ERROR_HOLD_MS = t.errorHold;
    }
  };
})();
