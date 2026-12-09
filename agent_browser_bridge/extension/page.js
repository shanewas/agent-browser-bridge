// Agent Browser Bridge - functions injected into pages with chrome.scripting.executeScript.
// Every export is self-contained: no references to module scope, because the function
// body is serialized and runs in the tab's isolated world. Shared helpers live in
// page-lib.js (window.__eabLib), injected once per document by the worker.

export function pageCursor(x, y, isClick) {
  try {
    let style = document.getElementById("__eab_cursor_style");
    if (!style) {
      style = document.createElement("style");
      style.id = "__eab_cursor_style";
      style.textContent = `
        @keyframes __eab_click_pulse {
          0% { transform: translate(-50%, -50%) scale(0.3); opacity: 0.85; }
          100% { transform: translate(-50%, -50%) scale(2.0); opacity: 0; }
        }
        .__eab_cursor_wrap {
          position: fixed !important; pointer-events: none !important; z-index: 2147483647 !important;
          top: 0 !important; left: 0 !important; will-change: transform !important;
          transition: transform 0.08s cubic-bezier(0.2, 0, 0.2, 1) !important;
          filter: drop-shadow(0 2px 4px rgba(0,0,0,0.35)) drop-shadow(0 1px 2px rgba(0,0,0,0.25)) !important;
        }
        .__eab_cursor_svg { display: block !important; transform-origin: 0 0 !important; transition: transform 0.06s ease !important; }
        .__eab_cursor_pressed .__eab_cursor_svg { transform: scale(0.92) translate(1px, 1px) !important; }
        .__eab_cursor_ripple {
          position: fixed !important; pointer-events: none !important; z-index: 2147483646 !important;
          width: 24px !important; height: 24px !important; border-radius: 50% !important;
          border: 2px solid rgba(0, 120, 212, 0.85) !important; background: rgba(0, 120, 212, 0.15) !important;
          animation: __eab_click_pulse 0.35s cubic-bezier(0.1, 0.8, 0.3, 1) forwards !important;
        }
      `;
      (document.head || document.documentElement).appendChild(style);
    }

    let cur = document.getElementById("__eab_cursor");
    if (!cur) {
      cur = document.createElement("div");
      cur.id = "__eab_cursor";
      cur.className = "__eab_cursor_wrap";
      (document.body || document.documentElement).appendChild(cur);
    }

    const el = document.elementFromPoint(x, y);
    let cursorType = "arrow";
    let offsetX = 0;
    let offsetY = 0;
    if (el) {
      const comp = window.getComputedStyle(el);
      const isInput = el.matches("input[type='text'], input[type='password'], input[type='search'], input:not([type]), textarea, [contenteditable='true']");
      const isClickable = comp.cursor === "pointer" || el.matches("button, a, select, [role='button'], [role='checkbox'], [role='radio'], [role='menuitem'], [role='treeitem'], [role='tab'], svg");
      if (isInput) {
        cursorType = "text";
        offsetX = -8;
        offsetY = -12;
      } else if (isClickable) {
        cursorType = "pointer";
        offsetX = -5;
        offsetY = -1;
      }
    }

    let svgHtml = "";
    if (cursorType === "pointer") {
      svgHtml = `<svg class="__eab_cursor_svg" width="22" height="26" viewBox="0 0 22 26" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M6.5 1.5C6.5 0.67 5.83 0 5 0C4.17 0 3.5 0.67 3.5 1.5V11.5L2.3 10.3C1.7 9.7 0.8 9.7 0.2 10.3C-0.3 10.8 -0.3 11.7 0.2 12.3L4.5 16.6C5.9 18 7.8 18.5 9.8 18.5H11.5C14.5 18.5 17 16 17 13V7.5C17 6.67 16.33 6 15.5 6C14.67 6 14 6.67 14 7.5V8.5C14 7.67 13.33 7 12.5 7C11.67 7 11 7.67 11 8.5V7C11 6.17 10.33 5.5 9.5 5.5C8.67 5.5 8 6.17 8 7V1.5C8 0.67 7.33 0 6.5 0" transform="translate(1, 1)" fill="#FFFFFF" stroke="#1A1A1A" stroke-width="1.3" stroke-linejoin="round"/></svg>`;
    } else if (cursorType === "text") {
      svgHtml = `<svg class="__eab_cursor_svg" width="16" height="24" viewBox="0 0 16 24" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M4 2H12M8 2V22M4 22H12" stroke="#111111" stroke-width="2" stroke-linecap="round"/><path d="M5 3H11M8 3V21M5 21H11" stroke="#FFFFFF" stroke-width="0.8" stroke-linecap="round"/></svg>`;
    } else {
      svgHtml = `<svg class="__eab_cursor_svg" width="22" height="24" viewBox="0 0 22 24" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M1.5 1V19.8L5.9 15.6L9.1 22.8L12 21.5L8.8 14.3H15.1L1.5 1Z" fill="#FFFFFF" stroke="#181818" stroke-width="1.5" stroke-linejoin="round"/></svg>`;
    }
    // Static SVG literals from this file only; nothing page-controlled reaches innerHTML.
    cur.innerHTML = svgHtml;
    cur.style.transform = `translate(${x + offsetX}px, ${y + offsetY}px)`;

    if (isClick) {
      cur.classList.add("__eab_cursor_pressed");
      setTimeout(() => cur.classList.remove("__eab_cursor_pressed"), 120);
      const rip = document.createElement("div");
      rip.className = "__eab_cursor_ripple";
      rip.style.left = x + "px";
      rip.style.top = y + "px";
      (document.body || document.documentElement).appendChild(rip);
      setTimeout(() => rip.remove(), 380);
    }
  } catch (e) {}
  return { success: true, x, y };
}

// Synthetic hover fallback: fires pointer/mouse enter-leave events on the element under (x, y).
export function pageMoveAt(x, y) {
  const el = document.elementFromPoint(x, y);
  if (!el) return { success: true, x, y };
  const lastEl = window.__eab_last_hovered_el;
  if (lastEl && lastEl !== el) {
    const outOpts = { bubbles: true, cancelable: true, view: window, clientX: x, clientY: y };
    try {
      lastEl.dispatchEvent(new MouseEvent("mouseout", outOpts));
      lastEl.dispatchEvent(new MouseEvent("mouseleave", outOpts));
      lastEl.dispatchEvent(new PointerEvent("pointerout", outOpts));
      lastEl.dispatchEvent(new PointerEvent("pointerleave", outOpts));
    } catch (e) {}
  }
  window.__eab_last_hovered_el = el;
  const opts = { bubbles: true, cancelable: true, view: window, clientX: x, clientY: y };
  el.dispatchEvent(new PointerEvent("pointerover", opts));
  el.dispatchEvent(new PointerEvent("pointerenter", opts));
  el.dispatchEvent(new MouseEvent("mouseover", opts));
  el.dispatchEvent(new MouseEvent("mouseenter", opts));
  el.dispatchEvent(new PointerEvent("pointermove", opts));
  el.dispatchEvent(new MouseEvent("mousemove", opts));
  return { success: true, x, y, tag: el.tagName, id: el.id, text: (el.innerText || el.value || "").substring(0, 50) };
}

export function pageClickAt(x, y) {
  const el = document.elementFromPoint(x, y);
  if (!el) return { success: false, code: "target_not_found", error: `No element at point (${x}, ${y})` };
  try { el.focus(); } catch (e) {}
  const opts = { bubbles: true, cancelable: true, view: window, clientX: x, clientY: y };
  el.dispatchEvent(new PointerEvent("pointerdown", opts));
  el.dispatchEvent(new MouseEvent("mousedown", opts));
  el.dispatchEvent(new PointerEvent("pointerup", opts));
  el.dispatchEvent(new MouseEvent("mouseup", opts));
  el.dispatchEvent(new MouseEvent("click", opts));
  return { success: true, tag: el.tagName, id: el.id, className: el.className, text: (el.innerText || el.value || "").substring(0, 100), x, y };
}

export function pageDblclickAt(x, y) {
  const el = document.elementFromPoint(x, y);
  if (!el) return { success: false, code: "target_not_found", error: `No element at point (${x}, ${y})` };
  const opts = { bubbles: true, cancelable: true, view: window, clientX: x, clientY: y };
  el.dispatchEvent(new MouseEvent("mousedown", opts));
  el.dispatchEvent(new MouseEvent("mouseup", opts));
  el.dispatchEvent(new MouseEvent("click", opts));
  el.dispatchEvent(new MouseEvent("mousedown", opts));
  el.dispatchEvent(new MouseEvent("mouseup", opts));
  el.dispatchEvent(new MouseEvent("click", opts));
  el.dispatchEvent(new MouseEvent("dblclick", opts));
  return { success: true, tag: el.tagName, id: el.id, text: (el.innerText || el.value || "").substring(0, 100), x, y };
}

export function pageRightClickAt(x, y) {
  const el = document.elementFromPoint(x, y);
  if (!el) return { success: false, code: "target_not_found", error: "No element at coordinates" };
  const opts = { bubbles: true, cancelable: true, view: window, clientX: x, clientY: y, button: 2 };
  el.dispatchEvent(new MouseEvent("contextmenu", opts));
  return { success: true, tag: el.tagName, id: el.id };
}

export function pageClickElement(selector, text) {
  let el = null;
  if (selector) {
    el = document.querySelector(selector);
  }
  if (!el && text) {
    const lower = text.toLowerCase().trim();
    const candidates = Array.from(document.querySelectorAll("button, a, input[type='button'], input[type='submit'], [role='button'], label, .btn, span, td, tr"));
    el = candidates.find(c => (c.innerText || c.value || c.textContent || "").toLowerCase().trim() === lower) ||
         candidates.find(c => (c.innerText || c.value || c.textContent || "").toLowerCase().includes(lower));
  }
  if (!el) {
    return { success: false, code: "target_not_found", error: `Element not found: selector="${selector}", text="${text}"` };
  }
  try { el.scrollIntoView({ behavior: "instant", block: "center" }); } catch (e) {}
  try { el.focus(); } catch (e) {}
  const mouseOpts = { bubbles: true, cancelable: true, view: window };
  el.dispatchEvent(new MouseEvent("mousedown", mouseOpts));
  el.dispatchEvent(new MouseEvent("mouseup", mouseOpts));
  el.dispatchEvent(new MouseEvent("click", mouseOpts));
  return { success: true, tag: el.tagName, id: el.id, text: (el.innerText || el.value || "").substring(0, 100) };
}

export function pageDblclickElement(selector, text) {
  let el = null;
  if (selector) {
    el = document.querySelector(selector);
  }
  if (!el && text) {
    const lower = text.toLowerCase().trim();
    const all = Array.from(document.querySelectorAll("tr, div, td, span, button, a"));
    el = all.find(c => (c.innerText || "").trim() === lower) ||
         all.find(c => (c.innerText || "").includes(lower));
  }
  if (!el) {
    return { success: false, code: "target_not_found", error: `Element not found: selector="${selector}", text="${text}"` };
  }
  try { el.scrollIntoView({ behavior: "instant", block: "center" }); } catch (e) {}
  try { el.focus(); } catch (e) {}
  const mouseOpts = { bubbles: true, cancelable: true, view: window };
  el.dispatchEvent(new MouseEvent("mousedown", mouseOpts));
  el.dispatchEvent(new MouseEvent("mouseup", mouseOpts));
  el.dispatchEvent(new MouseEvent("click", mouseOpts));
  el.dispatchEvent(new MouseEvent("mousedown", mouseOpts));
  el.dispatchEvent(new MouseEvent("mouseup", mouseOpts));
  el.dispatchEvent(new MouseEvent("click", mouseOpts));
  el.dispatchEvent(new MouseEvent("dblclick", mouseOpts));
  return { success: true, tag: el.tagName, id: el.id, text: (el.innerText || "").substring(0, 100) };
}

export function pageTypeText(selector, text, clear) {
  let el = null;
  if (selector) {
    el = document.querySelector(selector);
  }
  if (!el) {
    const a = document.activeElement;
    if (a && (a.tagName === "INPUT" || a.tagName === "TEXTAREA" || a.isContentEditable)) {
      el = a;
    }
  }
  if (!el) {
    return { success: false, code: "target_not_found", error: `Input element not found: selector="${selector}"` };
  }
  try { el.scrollIntoView({ behavior: "instant", block: "center" }); } catch (e) {}
  try { el.focus(); } catch (e) {}
  const targetInput = el.shadowRoot ? (el.shadowRoot.querySelector("input, textarea") || el) : el;
  if (clear) {
    el.value = "";
    if (targetInput !== el) targetInput.value = "";
  }
  const val = (clear ? "" : (targetInput.value || el.value || "")) + text;
  el.value = val;
  if (targetInput !== el) targetInput.value = val;
  if (el.setAttribute) el.setAttribute("current-value", val);
  targetInput.dispatchEvent(new Event("input", { bubbles: true }));
  targetInput.dispatchEvent(new Event("change", { bubbles: true }));
  if (targetInput !== el) {
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }
  return { success: true, tag: el.tagName, id: el.id, name: el.name || el.getAttribute("name") || "", value: val };
}

// Native fill, step 1: focus the input under (x, y) (or the label's input) and clear it.
export function pageFillPrepare(mode, shouldClear) {
  const lib = window.__eabLib;
  if (!lib) return { success: false, code: "lib_missing" };
  let el = lib.controlAt(mode);
  if (!el || (el.tagName !== "INPUT" && el.tagName !== "TEXTAREA" && !el.isContentEditable)) {
    const a = lib.deepActive();
    if (a && (a.tagName === "INPUT" || a.tagName === "TEXTAREA" || a.isContentEditable)) {
      el = a;
    }
  }
  if (!el) return { success: false, code: "target_not_found", error: "No input at point" };
  const targetInput = el.shadowRoot ? (el.shadowRoot.querySelector("input, textarea") || el) : el;
  targetInput.focus();
  if (shouldClear) {
    if (targetInput.isContentEditable) {
      const sel = window.getSelection();
      sel.selectAllChildren(targetInput);
      sel.deleteFromDocument();
    } else {
      if (targetInput.select) targetInput.select();
      targetInput.value = "";
      if (el !== targetInput) el.value = "";
    }
  }
  return { success: true };
}

// Native fill, step 2: make sure the value landed and fire the framework events.
export function pageFillCommit(mode, tVal) {
  const lib = window.__eabLib;
  if (!lib) return { success: false, code: "lib_missing" };
  let el = lib.controlAt(mode);
  if (!el || (el.tagName !== "INPUT" && el.tagName !== "TEXTAREA" && !el.isContentEditable)) {
    el = lib.deepActive() || el;
  }
  if (!el) return { success: false, code: "target_not_found", error: "No input at point" };
  const targetInput = el.shadowRoot ? (el.shadowRoot.querySelector("input, textarea") || el) : el;
  if (!targetInput.isContentEditable && targetInput.value !== tVal) {
    targetInput.value = tVal;
    if (el !== targetInput) el.value = tVal;
  }
  targetInput.dispatchEvent(new Event("input", { bubbles: true }));
  targetInput.dispatchEvent(new Event("change", { bubbles: true }));
  if (el !== targetInput) {
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }
  return { success: true };
}

export function pagePressKey(key) {
  const el = document.activeElement || document.body;
  const opts = { key, code: key, bubbles: true, cancelable: true, view: window };
  el.dispatchEvent(new KeyboardEvent("keydown", opts));
  el.dispatchEvent(new KeyboardEvent("keypress", opts));
  el.dispatchEvent(new KeyboardEvent("keyup", opts));
  if (key === "Enter" && (el.tagName === "INPUT" || el.tagName === "TEXTAREA")) {
    el.dispatchEvent(new Event("change", { bubbles: true }));
    const form = el.closest("form");
    if (form) {
      if (form.requestSubmit) form.requestSubmit();
      else form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    }
  }
  return { success: true, key, target: el.tagName };
}

// With a point, scrolls what a wheel there would: the nearest ancestor that can scroll
// in the requested direction, else the window.
export function pageScroll(x, y, cx, cy) {
  const canScroll = (el) => {
    const cs = window.getComputedStyle(el);
    const open = (v) => v === "auto" || v === "scroll" || v === "overlay";
    return (y !== 0 && open(cs.overflowY) && el.scrollHeight > el.clientHeight)
      || (x !== 0 && open(cs.overflowX) && el.scrollWidth > el.clientWidth);
  };
  let el = cx === undefined ? null : document.elementFromPoint(cx, cy);
  // elementFromPoint stops at shadow hosts; step in so a scroller inside an
  // open shadow root is found instead of falling through to the window.
  while (el && el.shadowRoot) {
    let inner = null;
    try { inner = el.shadowRoot.elementFromPoint(cx, cy); } catch (e) {}
    if (!inner || inner === el) break;
    el = inner;
  }
  while (el && el !== document.body && el !== document.documentElement) {
    if (el.nodeType === 1 && canScroll(el)) {
      el.scrollBy(x, y);
      return { success: true, scrollX: el.scrollLeft, scrollY: el.scrollTop, element: el.tagName.toLowerCase() };
    }
    el = el.parentElement || (el.getRootNode && el.getRootNode().host) || null;
  }
  window.scrollBy(x, y);
  return { success: true, scrollX: window.scrollX, scrollY: window.scrollY };
}

// wait {text}: visible text anywhere in the document, not only an interactive target.
// ponytail: body.innerText skips shadow roots; walk them if a wait on shadow text is needed.
export function pageHasText(text) {
  const hay = document.body ? document.body.innerText || "" : "";
  return hay.includes(String(text)) ? { found: true, text: String(text) } : { found: false };
}

// Ref snapshot (spec 7.4). Needs window.__eabLib (page-lib.js); returns code "lib_missing"
// so the worker injects the lib and retries.
export async function pageSnapshot(opts) {
  const L = window.__eabLib;
  if (!L) return { success: false, code: "lib_missing" };
  const o = opts || {};
  const mode = o.mode === "full" ? "full" : (o.mode === "compact" ? "compact" : "interactive");
  const compact = mode === "compact";
  const prefix = o.frameLabel || "";
  const MAX_NODES = o.maxNodes === 0 ? Infinity : (o.maxNodes || 400);
  const refs = new Map();
  const lines = [];
  const nodes = [];
  const iframes = [];
  const info = await L.frameInfo();
  let counter = 0;
  let truncated = 0;

  function newRef(el) {
    counter += 1;
    const ref = `${prefix}e${counter}`;
    refs.set(ref, el);
    return ref;
  }

  function quote(s) {
    return String(s).replace(/"/g, '\\"');
  }

  function attrsFor(el, role) {
    const parts = [];
    const tag = el.tagName.toUpperCase();
    const inner = el.shadowRoot ? el.shadowRoot.querySelector("input, textarea, select") : null;
    const src = inner || el;
    const type = ((src.getAttribute && src.getAttribute("type")) || "").toLowerCase();
    if (role === "textbox" || role === "searchbox" || role === "spinbutton" || role === "slider") {
      const v = src.isContentEditable ? L.collapse(src.innerText) : String(src.value ?? "");
      if (type === "password") {
        parts.push("type=password");
        parts.push(`value="${v ? "••••" : ""}"`);
      } else {
        parts.push(`value="${quote(v.slice(0, 80))}"`);
      }
      const ph = src.getAttribute && src.getAttribute("placeholder");
      if (ph && L.collapse(ph) && L.collapse(ph) !== L.nameOf(el, role)) parts.push(`placeholder="${quote(L.collapse(ph).slice(0, 60))}"`);
    } else if (role === "combobox" || role === "listbox") {
      const sel = tag === "SELECT" ? el : (inner && inner.tagName === "SELECT" ? inner : null);
      if (sel) {
        const chosen = Array.from(sel.selectedOptions || []).map(op => L.collapse(op.textContent)).join(", ");
        parts.push(`value="${quote(chosen.slice(0, 80))}"`);
        parts.push(`options=${sel.options.length}`);
      } else if (src.value !== undefined) {
        parts.push(`value="${quote(String(src.value).slice(0, 80))}"`);
      }
    } else if (role === "checkbox" || role === "radio" || role === "switch" || role === "menuitemcheckbox" || role === "menuitemradio") {
      const checked = src.checked !== undefined ? src.checked : (el.getAttribute("aria-checked") === "true");
      if (checked) parts.push("checked");
    } else if (role === "link") {
      const href = el.getAttribute("href");
      if (href) parts.push(`href=${href.slice(0, 80)}`);
    } else if (role === "file") {
      if (!L.isVisible(el)) parts.push("hidden");
    }
    if (el.disabled || el.getAttribute("aria-disabled") === "true") parts.push("disabled");
    return parts.length ? " " + parts.join(" ") : "";
  }

  function emitNode(el, role, depth) {
    if (counter >= MAX_NODES) { truncated += 1; return; }
    const ref = newRef(el);
    const name = L.nameOf(el, role);
    if (compact) {
      lines.push(`${ref} ${role} "${quote(name)}"`);
    } else {
      lines.push(`${"  ".repeat(depth)}- ${role} "${quote(name)}" [${ref}]${attrsFor(el, role)}`);
    }
    const r = L.rectOf(el);
    const c = L.center(r);
    nodes.push({ ref, role, name, x: c.x + info.x, y: c.y + info.y, w: Math.round(r.width), h: Math.round(r.height), id: el.id || "" });
  }

  function rowHasInteractive(tr) {
    return L.queryAllDeep(tr, "a[href], button, input, select, textarea, [role], [onclick]").some(x => {
      const rr = L.roleOf(x);
      return rr && L.INTERACTIVE_ROLES.has(rr) && rr !== "row" && (rr === "file" || L.isVisible(x));
    });
  }

  function walk(el, depth) {
    for (const child of L.childElements(el)) {
      const tag = child.tagName.toUpperCase();
      if (tag === "SCRIPT" || tag === "STYLE" || tag === "NOSCRIPT" || tag === "TEMPLATE" || child.id === "__eab_cursor" || child.id === "__eab_ring" || child.id === "__eab_banner_host") continue;
      const role = L.roleOf(child);
      const isFile = role === "file";
      if (!isFile && !L.isVisible(child)) continue;

      if (role === "heading") {
        if (compact) continue;
        const level = Number((child.tagName.match(/^H([1-6])$/) || [])[1] || child.getAttribute("aria-level") || 2);
        lines.push(`${"  ".repeat(depth)}- heading "${quote(L.nameOf(child, role))}" level=${level}`);
        continue;
      }
      if (role === "iframe") {
        iframes.push({ line: lines.length, index: L.iframeIndex(child), depth });
        lines.push(`${"  ".repeat(depth)}- iframe "${quote(L.nameOf(child, role))}"`);
        continue;
      }
      if (role === "row") {
        if (rowHasInteractive(child)) {
          emitNode(child, "row", depth);
          walk(child, depth + 1);
        } else if (mode === "full") {
          const t = L.collapse(child.innerText);
          if (t) lines.push(`${"  ".repeat(depth)}- row "${quote(t.slice(0, 120))}"`);
        }
        continue;
      }
      if (role && L.INTERACTIVE_ROLES.has(role)) {
        emitNode(child, role, depth);
        continue;
      }
      if (L.CONTAINER_TAGS.has(tag) || role === "dialog" || role === "navigation" || role === "main" || role === "group" || role === "table") {
        if (compact) { walk(child, depth); continue; }
        const before = lines.length;
        lines.push("");
        walk(child, depth + 1);
        if (lines.length === before + 1) {
          lines.pop();
        } else {
          const label = (role === "table" || tag === "TABLE") ? "table" : (role || tag.toLowerCase());
          const caption = tag === "TABLE" && child.caption ? child.caption.innerText : "";
          const cname = L.collapse(child.getAttribute("aria-label") || child.title || child.getAttribute("name") || caption || "");
          lines[before] = `${"  ".repeat(depth)}- ${label} "${quote(cname.slice(0, 60))}"`;
        }
        continue;
      }
      if (mode === "full") {
        const own = L.ownText(child);
        if (own) lines.push(`${"  ".repeat(depth)}- text "${quote(own.slice(0, 120))}"`);
      }
      walk(child, depth);
    }
  }

  walk(document.body || document.documentElement, 0);
  if (truncated) lines.push(`… ${truncated} more nodes, use mode=full or filter`);
  window.__eab = { gen: o.gen || 0, refs };
  // total counts interactive nodes seen: refs kept plus refs dropped by MAX_NODES.
  return {
    success: true, lines, refs: counter, nodes, iframes, title: document.title, url: location.href,
    path: info.path, placed: info.ok, offset: { x: info.x, y: info.y },
    truncated, total: counter + truncated
  };
}

// Resolve a target expression to viewport coordinates (spec 7.4): ref, CSS selector, exact
// accessible name on interactive roles, associated label, substring on interactive roles.
export async function pageResolve(query, opts) {
  const L = window.__eabLib;
  if (!L) return { found: false, code: "lib_missing" };
  const o = opts || {};
  if (query === undefined || query === null || query === "") return { found: false, code: "bad_params", error: "Empty target query" };
  if (typeof query === "object" && query.x !== undefined && query.y !== undefined) {
    return { found: true, x: Number(query.x), y: Number(query.y) };
  }
  const info = await L.frameInfo();
  const q = String(query).trim();
  const qLower = q.toLowerCase();
  let el = null;
  let ref = "";

  if (/^(f\d+)?e\d+$/.test(q)) {
    if (!window.__eab || !window.__eab.refs) {
      return { found: false, code: "stale_snapshot", error: "snapshot is stale, call snapshot again" };
    }
    el = window.__eab.refs.get(q);
    if (!el) return { found: false, code: "stale_snapshot", error: `ref ${q} is not in the current snapshot, call snapshot again` };
    if (!el.isConnected) return { found: false, code: "stale_ref", error: `ref ${q} was removed from the page, call snapshot again` };
    ref = q;
  }

  const looksLikeSelector = /^[#.\[:]/.test(q) || q.includes(">") || q.includes("[") || (/^[a-z][\w-]*(\s*[>+~]\s*|\s+)[a-z#.\[]/i.test(q) && !/["']/.test(q));
  // A tag followed by # . [ or : is a compound selector (h2.title, input#email);
  // a bare lowercase word may be a tag (main, table) but is tried only after
  // name matching, so a button named "Main" still beats a <main> element.
  const compoundSelector = /^[a-zA-Z][\w-]*[#.[\:]/.test(q);
  const bareTag = /^[a-z][a-z0-9-]*$/.test(q);
  const explicitSelector = o.kind === "selector";
  // The client's fallback ladder asks for exact names only: a substring could be another element.
  const exactOnly = o.kind === "exact";
  if (!el && (explicitSelector || looksLikeSelector || compoundSelector)) {
    let selEl = null;
    let selErr = null;
    try {
      selEl = document.querySelector(q) || L.queryAllDeep(document, q)[0] || null;
    } catch (e) {
      selErr = e;
    }
    if (selEl) {
      el = selEl;
    } else if (explicitSelector) {
      // An explicit selector never falls back to name matching.
      if (selErr) return { found: false, code: "bad_selector", error: `Invalid selector: "${q}"` };
      return { found: false, code: "target_not_found", error: `Target not found: "${q}"` };
    }
  }

  function interactiveCandidates() {
    return L.queryAllDeep(document, "a[href], button, input, select, textarea, [role], [onclick], [contenteditable], summary")
      .map(c => ({ el: c, role: L.roleOf(c) }))
      .filter(x => x.role && L.INTERACTIVE_ROLES.has(x.role) && x.role !== "row" && L.isVisible(x.el));
  }

  function smallest(list) {
    if (list.length === 0) return null;
    let best = list[0];
    let bestArea = Infinity;
    for (const c of list) {
      const r = c.getBoundingClientRect();
      const area = r.width * r.height;
      if (area > 0 && area < bestArea) { best = c; bestArea = area; }
    }
    return best;
  }

  if (!el) {
    const cands = interactiveCandidates();
    el = smallest(cands.filter(x => L.nameOf(x.el, x.role).toLowerCase() === qLower).map(x => x.el));
    if (!el) {
      const labels = L.queryAllDeep(document, "label");
      const matched = labels.filter(l => L.collapse(l.innerText || l.textContent).toLowerCase() === qLower)
        .concat(exactOnly ? [] : labels.filter(l => L.collapse(l.innerText || l.textContent).toLowerCase().includes(qLower)));
      for (const lab of matched) {
        const root = lab.getRootNode();
        let target = lab.htmlFor ? ((root.getElementById && root.getElementById(lab.htmlFor)) || document.getElementById(lab.htmlFor)) : null;
        if (!target) target = lab.querySelector("input, select, textarea, button");
        if (target) { el = target; break; }
      }
    }
    if (!el && !exactOnly) {
      el = smallest(cands.filter(x => L.nameOf(x.el, x.role).toLowerCase().includes(qLower)).map(x => x.el));
    }
  }

  // Exact mode skips the bare-tag fallback too: a name that is also a tag word
  // ("main", "table") must not resolve to the first such element.
  if (!el && bareTag && !explicitSelector && !exactOnly) {
    try {
      el = document.querySelector(q) || L.queryAllDeep(document, q)[0] || null;
    } catch (e) {
      el = null;
    }
  }

  if (!el) return { found: false, code: "target_not_found", error: `Target not found: "${q}"` };

  try {
    el.scrollIntoView({ behavior: "instant", block: "center", inline: "center" });
  } catch (e) {}
  let r = L.rectOf(el);
  let c = L.center(r);
  // Targets with no clickable box (display:none upload inputs exist for programmatic
  // use) skip the covering check: hit-testing them is meaningless.
  let rendered = r.width > 0 && r.height > 0;
  if (rendered) {
    try {
      const cs = window.getComputedStyle(el);
      rendered = cs.display !== "none" && cs.visibility !== "hidden";
    } catch (e) { rendered = false; }
  }
  // Covering check: the click point must hit the target, not a sticky overlay.
  // A top element counts as a hit when it is the target, sits inside it, or is a
  // shadow host above it (browser hit-testing pierces open shadow trees). A plain
  // light-DOM ancestor means the target has pointer-events:none and would miss.
  const hitReaches = (top) => {
    if (!top) return false;
    if (top.id === "__eab_banner_host") return true; // the presence pill never counts as covering a target
    if (top === el || el.contains(top)) return true;
    let node = el;
    for (;;) {
      const root = node.getRootNode ? node.getRootNode() : null;
      if (!root || !root.host) return false;
      if (root.host === top) return true;
      node = root.host;
    }
  };
  if (rendered) {
    let coveredBy = "";
    for (let attempt = 0; attempt < 2; attempt++) {
      const top = document.elementFromPoint(c.x, c.y);
      if (hitReaches(top)) { coveredBy = ""; break; }
      coveredBy = top && top.tagName ? top.tagName.toLowerCase() : "unknown";
      if (attempt === 0 && top) {
        const cr = top.getBoundingClientRect();
        const vh = window.innerHeight || document.documentElement.clientHeight || 800;
        if (vh - cr.bottom >= cr.top) {
          window.scrollBy(0, -(cr.bottom - c.y + 8));
        } else {
          window.scrollBy(0, c.y - cr.top + 8);
        }
        r = L.rectOf(el);
        c = L.center(r);
      }
    }
    if (coveredBy) {
      return { found: false, code: "click_covered",
               error: `Target "${q}" is covered by <${coveredBy}>; scroll it into view or dismiss the overlay` };
    }
  }
  if (o.highlight !== false) L.highlight(r, ref);
  const role = L.roleOf(el);
  // The text action reads the resolved element itself, not whatever sits at
  // its center: containers would return one child, display:none the corner.
  let ownText = null;
  if (o.wantText) {
    const tagName = el.tagName.toLowerCase();
    if (tagName === "input" || tagName === "textarea" || tagName === "select") ownText = el.value || "";
    else ownText = el.innerText || el.textContent || "";
  }
  return {
    found: true,
    rendered,
    x: c.x + info.x,
    y: c.y + info.y,
    // Frame-local center for hit-testing inside the ref's own frame; x/y are top-level for CDP.
    local: { x: c.x, y: c.y },
    width: Math.round(r.width),
    height: Math.round(r.height),
    tag: el.tagName.toLowerCase(),
    id: el.id || "",
    ref,
    role,
    ownText,
    text: L.nameOf(el, role).slice(0, 60)
  };
}

// Main-frame hit-test for a subframe target: at main-frame coords the top element must
// be an iframe (possibly behind one shadow host), not a main-frame overlay.
// Resolves once the viewport has gone `quiet` ms without a resize, or after `max` ms.
// Spotlight target resolution: enumerates matches instead of picking one, and
// never scrolls. The chosen element is stashed in a registry the spotlight
// content script shares (same isolated world), so the treatment binds to the
// live element rather than to a rect snapshot.
export function pageSpotlightResolve(query, opts) {
  const L = window.__eabLib;
  if (!L) return { found: false, code: "lib_missing" };
  const o = opts || {};
  const kind = o.kind || "target";
  const index = (o.index === undefined || o.index === null) ? null : Number(o.index);
  const q = String(query == null ? "" : query).trim();
  if (!q) return { found: false, code: "bad_params", error: "Empty target query" };
  if (/^f\d+e\d+$/.test(q)) {
    return { found: false, code: "unsupported_frame", error: "Spotlight draws in the main frame only for now; subframe targets are not supported yet" };
  }

  let matches = [];
  if (kind === "ref" || /^e\d+$/.test(q)) {
    if (!window.__eab || !window.__eab.refs) {
      return { found: false, code: "stale_snapshot", error: "snapshot is stale, call snapshot again" };
    }
    const el = window.__eab.refs.get(q);
    if (!el) return { found: false, code: "stale_snapshot", error: `ref ${q} is not in the current snapshot, call snapshot again` };
    if (!el.isConnected) return { found: false, code: "stale_ref", error: `ref ${q} was removed from the page, call snapshot again` };
    matches = [el];
  } else if (kind === "selector") {
    let all = [];
    try {
      all = L.queryAllDeep(document, q);
    } catch (e) {
      return { found: false, code: "bad_selector", error: `Invalid selector: "${q}"` };
    }
    matches = all.filter((el) => {
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0;
    });
    if (!matches.length) {
      return { found: false, code: "target_not_found", count: 0, error: `Selector matched no element with a visible box: "${q}"` };
    }
  } else {
    const qLower = q.toLowerCase();
    const cands = L.queryAllDeep(document, "a[href], button, input, select, textarea, [role], [onclick], [contenteditable], summary")
      .map((c) => ({ el: c, role: L.roleOf(c) }))
      .filter((x) => x.role && L.INTERACTIVE_ROLES.has(x.role) && x.role !== "row" && L.isVisible(x.el));
    let pool = cands.filter((x) => L.nameOf(x.el, x.role).toLowerCase() === qLower);
    if (!pool.length) pool = cands.filter((x) => L.nameOf(x.el, x.role).toLowerCase().includes(qLower));
    matches = pool.map((x) => x.el);
  }

  if (!matches.length) {
    return { found: false, code: "target_not_found", count: 0, error: `Target not found: "${q}"` };
  }
  if (index !== null) {
    if (!Number.isInteger(index) || index < 0 || index >= matches.length) {
      return { found: false, code: "target_not_found", count: matches.length, error: `index ${index} is out of range: ${matches.length} match(es) for "${q}"` };
    }
  } else if (matches.length > 1) {
    return {
      found: false, code: "target_ambiguous", count: matches.length,
      candidates: matches.slice(0, 5).map((el) => L.descriptorOf(el)),
      error: `${matches.length} elements match "${q}"; pass index to choose one`,
    };
  }
  const chosenIndex = index === null ? 0 : index;
  const el = matches[chosenIndex];
  const r = el.getBoundingClientRect();
  const rect = { x: r.x, y: r.y, width: r.width, height: r.height };
  const inView = r.bottom > 0 && r.right > 0 && r.top < window.innerHeight && r.left < window.innerWidth;
  if (!window.__eabSpotlightTargets) window.__eabSpotlightTargets = new Map();
  // Monotonic key: a timestamp-plus-size key can collide after a cap eviction
  // and bind a draw to the wrong element.
  window.__eabSpotlightSeq = (window.__eabSpotlightSeq || 0) + 1;
  const key = `spot-${window.__eabSpotlightSeq}`;
  window.__eabSpotlightTargets.set(key, el);
  // Keep the registry small: only the latest few draws can still be re-shown.
  if (window.__eabSpotlightTargets.size > 8) {
    const oldest = window.__eabSpotlightTargets.keys().next().value;
    window.__eabSpotlightTargets.delete(oldest);
  }
  return {
    found: true, count: matches.length, index: chosenIndex, targetKey: key,
    descriptor: L.descriptorOf(el), rect, inView,
    viewport: { w: window.innerWidth, h: window.innerHeight },
    sensitive: L.containsSensitiveInput(el),
    labelText: L.labelText(el),
  };
}

// Spotlight geometry safety: what sits under a point, and whether any of it is
// a sensitive field the treatment must not frame.
export function pageSpotlightHitTest(x, y) {
  const L = window.__eabLib;
  if (!L) return { code: "lib_missing" };
  // Precise, not subtree-wide: the point is sensitive when a sensitive field's
  // own box holds it. Scanning every stack ancestor's whole subtree (the old
  // loop) made any page containing a password field refuse every point.
  const stack = document.elementsFromPoint(x, y) || [];
  let sensitive = stack.some((el) => L.isSensitiveInput(el));
  const top = L.deepFromPoint(x, y);
  let node = top;
  while (node && !sensitive) {
    if (L.isSensitiveInput(node)) sensitive = true;
    node = node.parentElement || (node.getRootNode && node.getRootNode().host) || null;
  }
  if (!sensitive && top && top.querySelectorAll) {
    // A pointer-events:none field inside the hit container never enters the
    // stack; catch it by its own rect within the top element's subtree only.
    const fields = L.queryAllDeep ? L.queryAllDeep(top, "input") : [];
    sensitive = fields.some((f) => {
      if (!L.isSensitiveInput(f)) return false;
      const r = f.getBoundingClientRect();
      return x >= r.left && x <= r.right && y >= r.top && y <= r.bottom;
    });
  }
  const media = top && (top.tagName === "VIDEO" || top.tagName === "AUDIO")
    ? { currentTime: top.currentTime, duration: top.duration }
    : null;
  let targetKey = null;
  if (media && top) {
    if (!window.__eabSpotlightTargets) window.__eabSpotlightTargets = new Map();
    window.__eabSpotlightSeq = (window.__eabSpotlightSeq || 0) + 1;
    targetKey = `spot-${window.__eabSpotlightSeq}`;
    window.__eabSpotlightTargets.set(targetKey, top);
    if (window.__eabSpotlightTargets.size > 8) {
      const oldest = window.__eabSpotlightTargets.keys().next().value;
      window.__eabSpotlightTargets.delete(oldest);
    }
  }
  return { sensitive, descriptor: L.descriptorOf(top), media, targetKey };
}

// Spotlight rect safety: exact, not sampled. Enumerate the document's
// sensitive fields once and test each field's own rect against the FULL
// requested draw rect. Both rects are viewport-space at draw time, so a
// below-fold field's rect simply sits outside the viewport in the same
// space - it must still count, because the stored rect is what renders
// when the user scrolls. Grid-probing the visible intersection missed
// any field that contained no probe point (F1).
export function pageSpotlightRectCheck(rect) {
  const L = window.__eabLib;
  if (!L) return { code: "lib_missing" };
  if (!rect) return { sensitive: false, descriptor: null };
  const left = Number(rect.x), top = Number(rect.y);
  const right = left + Number(rect.width), bottom = top + Number(rect.height);
  if (!(right > left && bottom > top)) return { sensitive: false, descriptor: null };
  const fields = [];
  const seen = new Set();
  const collect = (root) => {
    if (!root || typeof L.enumerateSensitiveFields !== "function") return;
    for (const f of L.enumerateSensitiveFields(root) || []) {
      if (f && !seen.has(f)) { seen.add(f); fields.push(f); }
    }
  };
  collect(document);
  // A stub or framed root whose document cannot enumerate itself still
  // gets its element tree checked; in a real page this is the same set,
  // so only fall back to it when the document collect found nothing.
  if (!fields.length && document.documentElement && document.documentElement !== document) collect(document.documentElement);
  const normRect = (el) => {
    if (!el || !el.getBoundingClientRect) return null;
    const r = el.getBoundingClientRect();
    const fl = r.left !== undefined ? r.left : r.x;
    const ft = r.top !== undefined ? r.top : r.y;
    if (fl === undefined || ft === undefined) return null;
    const fr = r.right !== undefined ? r.right : fl + r.width;
    const fb = r.bottom !== undefined ? r.bottom : ft + r.height;
    return { left: fl, top: ft, right: fr, bottom: fb };
  };
  // A field inside a same-origin frame reports its rect relative to the
  // frame's viewport, not the main page. Walk the frame chain: from the
  // field's document, find the iframe element in the parent document
  // whose contentDocument is that document, add its rect offset, and
  // recurse for nested frames. A chain that cannot be resolved returns
  // null, and the caller fails closed.
  const mainFrameRect = (field) => {
    let r = normRect(field);
    if (!r) return null;
    let doc = null;
    try { doc = field.ownerDocument || null; } catch (e) { return null; }
    let guard = 0;
    while (doc && doc !== document && guard++ < 20) {
      let parentDoc = null;
      try {
        const view = doc.defaultView;
        const parentView = view && view.parent;
        if (parentView && parentView !== view) parentDoc = parentView.document || null;
      } catch (e) { return null; }
      if (!parentDoc) return null;
      let frameEl = null;
      let frames = [];
      try {
        if (typeof L.queryAllDeep === "function") frames = L.queryAllDeep(parentDoc, "iframe") || [];
        else if (parentDoc.querySelectorAll) frames = parentDoc.querySelectorAll("iframe") || [];
      } catch (e) { return null; }
      for (const cand of frames) {
        let candDoc = null;
        try { candDoc = cand.contentDocument || null; } catch (e) { continue; }
        if (candDoc === doc) { frameEl = cand; break; }
      }
      if (!frameEl) return null;
      const fr = normRect(frameEl);
      if (!fr) return null;
      r = { left: r.left + fr.left, top: r.top + fr.top, right: r.right + fr.left, bottom: r.bottom + fr.top };
      doc = parentDoc;
    }
    if (doc && doc !== document) return null;
    return r;
  };
  for (const f of fields) {
    const r = mainFrameRect(f);
    if (!r) return { sensitive: true, descriptor: L.descriptorOf(f) };
    if (r.left < right && r.right > left && r.top < bottom && r.bottom > top) {
      return { sensitive: true, descriptor: L.descriptorOf(f) };
    }
  }
  return { sensitive: false, descriptor: null };
}

export function pageAwaitStill(quiet, max) {
  return new Promise((resolve) => {
    let t;
    const done = () => { removeEventListener("resize", bump); clearTimeout(t); clearTimeout(cap); resolve(true); };
    const bump = () => { clearTimeout(t); t = setTimeout(done, quiet); };
    const cap = setTimeout(done, max);
    addEventListener("resize", bump);
    bump();
  });
}

// The page's mutation state (see page-lib): the worker's snapshot cache
// compares it to skip re-walking an unchanged page.
export function pageMutationState() {
  const L = window.__eabLib;
  if (!L) return { code: "lib_missing" };
  return L.mutationState();
}

// Resolve-wait primitive: resolves true at the first DOM mutation, false at
// the cap. The worker's target resolver waits on this instead of polling the
// page every 100 ms, so a target that appears by mutation is found at once
// and a static page costs one round trip per wait instead of ten per second.
export function pageAwaitMutation(max) {
  return new Promise((resolve) => {
    let settled = false;
    const done = (mutated) => {
      if (settled) return;
      settled = true;
      try { observer.disconnect(); } catch (e) {}
      clearTimeout(cap);
      resolve(mutated);
    };
    const cap = setTimeout(() => done(false), Math.max(0, Number(max) || 0));
    let observer;
    try {
      observer = new MutationObserver(() => done(true));
      observer.observe(document.documentElement || document, { childList: true, subtree: true, attributes: true });
    } catch (e) {
      done(false);
    }
  });
}

export function pageCoverCheck(cx, cy) {
  let top = null;
  try { top = document.elementFromPoint(cx, cy); } catch (e) {}
  if (top && top.id === "__eab_banner_host") {
    // The presence pill sits at top-centre; look underneath it before judging.
    const prev = top.style.display;
    top.style.display = "none";
    try { top = document.elementFromPoint(cx, cy); } catch (e) { top = null; }
    const host = document.getElementById("__eab_banner_host");
    if (host) host.style.display = prev;
  }
  if (top && top.shadowRoot) {
    try { top = top.shadowRoot.elementFromPoint(cx, cy) || top; } catch (e) {}
  }
  if (!top) return { covered: true, covering: "unknown" };
  const tag = top.tagName ? top.tagName.toLowerCase() : "unknown";
  if (tag === "iframe") return { covered: false };
  return { covered: true, covering: tag };
}

// Pick an <option> on the <select> found by ref or at (cx, cy). Matches value first, then
// label (exact, then substring, case-insensitive).
export function pageSelect(ref, cx, cy, value, label) {
  let el = null;
  if (ref && window.__eab && window.__eab.refs) el = window.__eab.refs.get(ref) || null;
  if (!el) el = document.elementFromPoint(cx, cy);
  if (el && el.tagName === "LABEL") el = (el.htmlFor && document.getElementById(el.htmlFor)) || el.querySelector("select") || el;
  if (el && el.tagName !== "SELECT") {
    el = (el.closest && el.closest("select")) || (el.shadowRoot && el.shadowRoot.querySelector("select")) || (el.querySelector && el.querySelector("select")) || null;
  }
  if (!el) return { success: false, code: "not_select", error: "Target is not a <select>" };
  const options = Array.from(el.options);
  const labels = options.map(o => (o.textContent || "").trim());
  const norm = s => String(s ?? "").trim().toLowerCase();
  let opt = null;
  if (value !== undefined && value !== null && value !== "") {
    opt = options.find(o => o.value === String(value)) || options.find(o => norm(o.value) === norm(value));
  }
  if (!opt && label !== undefined && label !== null && label !== "") {
    opt = options.find(o => norm(o.textContent) === norm(label)) || options.find(o => norm(o.textContent).includes(norm(label)));
  }
  if (!opt && value !== undefined && value !== null && value !== "") {
    opt = options.find(o => norm(o.textContent) === norm(value)) || options.find(o => norm(o.textContent).includes(norm(value)));
  }
  if (!opt) return { success: false, code: "option_not_found", error: `No option matches value=${JSON.stringify(value ?? null)} label=${JSON.stringify(label ?? null)}`, options: labels };
  el.focus();
  el.value = opt.value;
  el.dispatchEvent(new Event("input", { bubbles: true }));
  el.dispatchEvent(new Event("change", { bubbles: true }));
  return { success: true, value: opt.value, label: (opt.textContent || "").trim(), options: labels };
}

// Find the file input for an upload target and mark it so the worker can address it over CDP.
// Pierces open shadow roots (Salesforce Lightning, custom elements); temp-reveals hidden inputs.
export function pageMarkUpload(ref, cx, cy) {
  let el = null;
  if (ref && window.__eab && window.__eab.refs) el = window.__eab.refs.get(ref) || null;
  if (!el) el = document.elementFromPoint(cx, cy);
  if (el && el.shadowRoot) {
    try { el = el.shadowRoot.elementFromPoint(cx, cy) || el; } catch (e) {}
  }
  if (!el) return { success: false, code: "target_not_found", error: "No element at point" };
  const isFile = n => n && n.tagName === "INPUT" && (n.getAttribute("type") || "").toLowerCase() === "file";
  const deepQuery = (root, sel) => {
    let found = null;
    try { found = root.querySelector(sel); } catch (e) {}
    if (found) return found;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT);
    let n;
    while ((n = walker.nextNode())) {
      if (n.shadowRoot) {
        found = deepQuery(n.shadowRoot, sel);
        if (found) return found;
      }
    }
    return null;
  };
  let input = isFile(el) ? el : null;
  if (!input && el.tagName === "LABEL") {
    const c = (el.htmlFor && document.getElementById(el.htmlFor)) || el.querySelector("input[type=file]");
    if (isFile(c)) input = c;
  }
  if (!input && el.id) {
    const lab = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
    const c = lab && lab.htmlFor && document.getElementById(lab.htmlFor);
    if (isFile(c)) input = c;
  }
  if (!input) {
    const scope = el.closest("form") || (el.parentElement && el.parentElement !== document.body ? el.parentElement : null);
    if (scope) input = scope.querySelector("input[type=file]") || deepQuery(scope, "input[type=file]");
  }
  if (!input && el.shadowRoot) input = deepQuery(el.shadowRoot, "input[type=file]");
  if (!input) return { success: false, code: "no_file_input", error: "Target is not a file input and none was found in its form or parent" };
  document.querySelectorAll("[data-eab-upload]").forEach(n => n.removeAttribute("data-eab-upload"));
  input.setAttribute("data-eab-upload", "1");
  const cs = window.getComputedStyle(input);
  if (cs.display === "none" || cs.visibility === "hidden" || (input.offsetWidth === 0 && input.offsetHeight === 0)) {
    input.dataset.eabPrevStyle = input.getAttribute("style") || "";
    input.style.setProperty("display", "block", "important");
    input.style.setProperty("visibility", "visible", "important");
    input.style.setProperty("position", "fixed", "important");
    input.style.setProperty("left", "0", "important");
    input.style.setProperty("top", "0", "important");
    input.style.setProperty("width", "4px", "important");
    input.style.setProperty("height", "4px", "important");
    input.style.setProperty("opacity", "0", "important");
  }
  return { success: true, id: input.id || "", name: input.getAttribute("name") || "" };
}

export function pageUnmarkUpload() {
  const restore = root => {
    root.querySelectorAll("[data-eab-upload]").forEach(n => {
      n.removeAttribute("data-eab-upload");
      if (n.dataset.eabPrevStyle !== undefined) {
        const prev = n.dataset.eabPrevStyle;
        delete n.dataset.eabPrevStyle;
        if (prev) n.setAttribute("style", prev);
        else n.removeAttribute("style");
      }
    });
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT);
    let n;
    while ((n = walker.nextNode())) {
      if (n.shadowRoot) restore(n.shadowRoot);
    }
  };
  restore(document);
  return { success: true };
}

// The `eval` action is the product: agents run page JavaScript on purpose. Reachable only
// through the daemon's token-gated /exec, never from page script.
export async function pageEval(code) {
  try {
    let result = eval(code);
    if (result && typeof result.then === "function") result = await result;
    return { success: true, result };
  } catch (e) {
    return { success: false, code: "eval_error", error: e.toString() };
  }
}

// check_radio: check a radio button or checkbox by ref, selector, label text, or value.
export function pageCheckRadio(target, value, isExplicitSelector) {
  let el = null;
  // 1. Ref
  if (target && window.__eab && window.__eab.refs) {
    el = window.__eab.refs.get(target) || null;
  }

  // 2. Explicit selector
  if (!el && isExplicitSelector && target) {
    let selErr = null;
    try {
      el = document.querySelector(target);
    } catch (e) {
      selErr = e;
    }
    if (selErr) {
      return { success: false, code: "bad_selector", error: `Invalid selector: "${target}"` };
    }
    if (!el) {
      return { success: false, code: "target_not_found", error: `Radio/checkbox not found for selector: "${target}"` };
    }
  }

  // 3. Candidate selector: only when it parses and hits a radio, checkbox or label. A bare
  // word is label text, not a tag name: "Option" or "Button" must not match <option>/<button>.
  if (!el && !isExplicitSelector && target && !/^[A-Za-z][\w-]*$/.test(target)) {
    try {
      el = document.querySelector(target);
    } catch (e) {
      // not valid selector syntax; fall through to label text
    }
    if (el && !el.matches("input[type='radio'], input[type='checkbox'], [role='radio'], [role='checkbox'], label")) el = null;
  }

  // 4. Label text or role radio/checkbox
  if (!el && target) {
    const lower = String(target).toLowerCase().trim();
    const candidates = Array.from(document.querySelectorAll("label, [role='radio'], [role='checkbox'], input[type='radio'], input[type='checkbox']"));
    const matchScore = (item) => {
      const txt = (item.innerText || item.textContent || "").trim().toLowerCase();
      const aria = (item.getAttribute && item.getAttribute("aria-label") || "").trim().toLowerCase();
      if (txt === lower || aria === lower) return 2;
      if (txt.includes(lower) || aria.includes(lower)) return 1;
      return 0;
    };
    const exact = candidates.find(item => matchScore(item) === 2);
    const matched = exact || candidates.find(item => matchScore(item) === 1);
    if (matched) {
      if (matched.htmlFor) el = document.getElementById(matched.htmlFor);
      if (!el) el = matched.querySelector("input[type='radio'], input[type='checkbox']");
      if (!el) el = matched;
    }
  }

  // 5. Value
  const val = (value !== undefined && value !== null) ? value : (!el && !isExplicitSelector ? target : null);
  if (!el && val !== undefined && val !== null && val !== "") {
    try {
      const esc = CSS.escape(String(val));
      el = document.querySelector(`input[type="radio"][value="${esc}"], input[type="checkbox"][value="${esc}"]`);
    } catch (e) {}
  }

  if (!el) {
    return {
      success: false,
      code: "target_not_found",
      error: `Radio/checkbox not found: target="${target || ''}", value="${value ?? ''}"`
    };
  }

  try { el.scrollIntoView({ behavior: "instant", block: "center" }); } catch (e) {}
  try { el.focus(); } catch (e) {}

  const label = el.closest("label") || (el.id ? document.querySelector(`label[for="${CSS.escape(el.id)}"]`) : null);
  if (label && label !== el) {
    label.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, cancelable: true }));
    label.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true }));
    label.dispatchEvent(new PointerEvent("pointerup", { bubbles: true, cancelable: true }));
    label.dispatchEvent(new MouseEvent("mouseup", { bubbles: true, cancelable: true }));
    label.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
  }

  const mo = { bubbles: true, cancelable: true, view: window };
  el.dispatchEvent(new PointerEvent("pointerdown", mo));
  el.dispatchEvent(new MouseEvent("mousedown", mo));
  el.dispatchEvent(new PointerEvent("pointerup", mo));
  el.dispatchEvent(new MouseEvent("mouseup", mo));
  el.dispatchEvent(new MouseEvent("click", mo));

  const inp = el.tagName === "INPUT" ? el : el.querySelector("input");
  if (inp) {
    if (!inp.checked) inp.checked = true;
    inp.dispatchEvent(new Event("input", { bubbles: true }));
    inp.dispatchEvent(new Event("change", { bubbles: true }));
  } else {
    // Report the widget's own aria-checked; writing it here would fake the app's state.
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }

  return {
    success: true,
    tag: el.tagName,
    id: el.id || (inp ? inp.id : ""),
    name: el.name || (inp ? inp.name : ""),
    value: (inp ? inp.value : el.value) || "",
    checked: inp ? inp.checked : (el.getAttribute("aria-checked") === "true"),
  };
}

export async function pageAssertFocus(mode, uuid, checkOnly) {
  const lib = window.__eabLib;
  if (!lib) return { success: false, code: "lib_missing" };
  const el = lib.controlAt(mode);
  if (!el) return { success: true, focused: false, focusable: false };
  const tag = el.tagName || "";
  const focusable = !el.disabled && (el.isContentEditable || tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (el.tabIndex >= 0 && typeof el.focus === "function"));
  if (!checkOnly) {
    if (!focusable) return { success: true, focused: false, focusable: false };
    try { el.focus(); } catch (e) { return { success: true, focused: false, focusable: false }; }
    await new Promise(r => setTimeout(r, 50));
    try { el.dataset.bridgeAssert = uuid; } catch (e) {}
  }
  const active = document.activeElement;
  const deep = lib.deepActive();
  let focused = active === el || deep === el || (!!deep && !!deep.dataset && deep.dataset.bridgeAssert === uuid) || (!!active && !!active.dataset && active.dataset.bridgeAssert === uuid);
  if (!focused && active && active !== document.body) {
    const owns = ((el.getAttribute && el.getAttribute("aria-owns") || "") + " " + (el.getAttribute && el.getAttribute("aria-controls") || "")).split(/\s+/);
    if (active.id && owns.indexOf(active.id) !== -1) focused = true;
    const role = ((active.getAttribute && active.getAttribute("role")) || "").toLowerCase();
    if (role === "listbox" || role === "option") focused = true;
  }
  if (!focused && !checkOnly) {
    try { delete el.dataset.bridgeAssert; } catch (e) {}
  }
  return { success: true, focused, focusable };
}

export function pageReadback(mode) {
  const lib = window.__eabLib;
  if (!lib) return { success: false, code: "lib_missing" };
  const el = lib.controlAt(mode);
  if (!el || el === document.body || el === document.documentElement) {
    return { success: true, present: false, verifiable: false };
  }
  const tag = el.tagName || "";
  const type = (el.getAttribute && el.getAttribute("type") || "").toLowerCase();
  if (el.isContentEditable) return { success: true, present: true, verifiable: true, value: el.innerText, field: "contenteditable" };
  if (tag === "INPUT" && (type === "checkbox" || type === "radio")) {
    return { success: true, present: true, verifiable: true, value: el.checked };
  }
  if (tag === "SELECT" && !el.multiple) return { success: true, present: true, verifiable: true, value: el.value };
  if ("value" in el) return { success: true, present: true, verifiable: true, value: el.value, field: tag.toLowerCase() };
  return { success: true, present: true, verifiable: false, value: null };
}

export function pageReleaseAssert(uuid) {
  try {
    const marked = document.querySelectorAll('[data-bridge-assert="' + uuid + '"]');
    marked.forEach(m => { delete m.dataset.bridgeAssert; });
  } catch (e) {}
  return { success: true };
}
