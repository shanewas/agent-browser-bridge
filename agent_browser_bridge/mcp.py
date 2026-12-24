"""Model Context Protocol (MCP) server for Agent Browser Bridge.

Implements MCP stdio transport (spec 2025-11-25) exposing 34 browser tools and 17 Windows desktop tools.
"""
import json
import logging
import sys
from typing import Any

from . import __version__
from .client import Edge

SUPPORTED_PROTOCOL_VERSIONS = {"2025-11-25", "2025-06-18", "2025-03-26"}

COMMON_TOOL_PROPERTIES = {
    "tabId": {"type": "integer", "description": "Optional tab ID to target. If omitted, uses pinned or active tab."},
    "highlight": {"type": "boolean", "description": "Whether to draw visual highlight ring and cursor. Default true."},
    "fallback": {"type": "boolean", "description": "Enable ref→text→scan→coords fallback ladder. Default true."},
}

# Human Input Mode override for the input tools: true dispatches this one
# action with human pace and shape, false forces full speed, omitted uses
# the tab's popup toggle.
HUMANIZE_PROPERTY = {
    "humanize": {"type": "boolean", "description": "Human Input Mode for this one action: human pace and path shape. Overrides the tab's popup toggle; omit to use the toggle."},
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "edge_status",
        "description": "Report the state of the bridge: whether the daemon is running, whether the browser extension is connected, your agent label, and the open tabs. Read-only; nothing changes. Call it first when another call fails or returns user_takeover — a user pause shows in this result, and polling it is how you learn the pause has cleared.",
        "inputSchema": {"type": "object", "properties": {**COMMON_TOOL_PROPERTIES}},
    },
    {
        "name": "edge_tabs",
        "description": "List every open tab across all browser windows, with tab IDs, titles, URLs, and which tab is active and pinned to this session. Read-only. Use the returned IDs with edge_tab_switch, edge_tab_close, and the tab-group tools. After switching tabs, take an edge_snapshot before targeting elements on the new page.",
        "inputSchema": {"type": "object", "properties": {**COMMON_TOOL_PROPERTIES}},
    },
    {
        "name": "edge_tab_switch",
        "description": "Make an existing tab the active tab and pin this session to it, so later edge_* calls act on that tab instead of the previously pinned one. Get the ID from edge_tabs. The page changes with the tab: take a fresh edge_snapshot after switching, because refs come from the pinned tab's own snapshot.",
        "inputSchema": {
            "type": "object",
            "properties": {
                **COMMON_TOOL_PROPERTIES,
                "tabId": {"type": "integer", "description": "ID of the tab to switch to, from edge_tabs."},
            },
            "required": ["tabId"],
        },
    },
    {
        "name": "edge_tab_new",
        "description": "Open a new tab at the given URL (default about:blank) and pin this session to it, so later calls act on the new tab. It can open in a new window and join a named tab group; active=false keeps the current tab in front. Returns the new tab's ID. Use edge_navigate when you want to reuse the current tab instead of opening another.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "URL to navigate to. Default about:blank.", "default": "about:blank"},
                "group": {"type": "string", "description": "Optional tab group name to join."},
                "window": {"type": "boolean", "description": "Open in a new window. Default false."},
                "active": {"type": "boolean", "description": "Activate the new tab. Default true."},
                **COMMON_TOOL_PROPERTIES,
            },
        },
    },
    {
        "name": "edge_tab_close",
        "description": "Close the tab with the given ID, from edge_tabs. The tab and everything on its page are discarded, and there is no undo — reopen the URL with edge_tab_new if you need it back. If you close this session's pinned tab, pin another with edge_tab_switch before making page calls.",
        "inputSchema": {
            "type": "object",
            "properties": {
                **COMMON_TOOL_PROPERTIES,
                "tabId": {"type": "integer", "description": "ID of the tab to close, from edge_tabs."},
            },
            "required": ["tabId"],
        },
    },
    {
        "name": "edge_navigate",
        "description": "Navigate the pinned tab to a URL, replacing the current page. wait='load' (default) returns after the page has loaded; wait='none' returns as soon as navigation starts. The visit is added to history, so edge_back can return. Refs from snapshots taken before the navigation no longer match — take a fresh edge_snapshot.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Target URL."},
                "wait": {"type": "string", "enum": ["load", "none"], "default": "load", "description": "'load' returns after the page load event; 'none' returns immediately. Default 'load'."},
                **COMMON_TOOL_PROPERTIES,
            },
            "required": ["url"],
        },
    },
    {
        "name": "edge_back",
        "description": "Move the pinned tab one step back in its browsing history, like the browser's Back button. The page changes, so refs from earlier snapshots may no longer match — take a fresh edge_snapshot before targeting elements. Use edge_forward to undo the move.",
        "inputSchema": {"type": "object", "properties": {**COMMON_TOOL_PROPERTIES}},
    },
    {
        "name": "edge_forward",
        "description": "Move the pinned tab one step forward in its browsing history, undoing an edge_back move. Only possible after the tab has gone back. The page changes, so refs from earlier snapshots may no longer match — take a fresh edge_snapshot before targeting elements.",
        "inputSchema": {"type": "object", "properties": {**COMMON_TOOL_PROPERTIES}},
    },
    {
        "name": "edge_reload",
        "description": "Reload the pinned tab's current page, like the browser's reload button. Unsaved form input and in-page state are discarded. The call returns once the reload has been triggered, not when the new page is ready — confirm with edge_wait (load or idle), then take a fresh edge_snapshot.",
        "inputSchema": {"type": "object", "properties": {**COMMON_TOOL_PROPERTIES}},
    },
    {
        "name": "edge_snapshot",
        "description": "Return a text tree of the pinned tab's page: element roles, names, and ref IDs (e1 in the main frame, f1e2 inside iframes) that the other edge_* tools take as targets. Mode 'interactive' (default) lists actionable elements; 'full' also includes static text; 'compact' drops container headings and indentation. Refs go stale when the page changes — snapshot again after navigation. A truncated tree is flagged in the result.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["interactive", "full", "compact"], "default": "interactive", "description": "'interactive' (default): actionable elements only. 'full': also static text content. 'compact': interactive set without container headings or indentation."},
                "frames": {"type": "boolean", "default": True, "description": "Include elements inside iframes, with frame-prefixed refs such as f1e2. Default true."},
                "maxNodes": {"type": "integer", "default": 400, "description": "Truncate after N nodes (0 = unlimited)."},
                **COMMON_TOOL_PROPERTIES,
            },
        },
    },
    {
        "name": "edge_click",
        "description": "Click one element in the pinned tab. Identify it by ref from an edge_snapshot (preferred), or by a target/selector/text match, or by x/y viewport coordinates; with fallback on, targeting tries ref, then text, then a page scan, then coordinates. The element is scrolled into view before the click. A click can navigate or submit — take a fresh snapshot before the next targeted call. For clicking outside the browser, use desktop_click.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ref": {"type": "string", "description": "Reference ID from snapshot (e.g. 'e1')."},
                "target": {"type": "string", "description": "Target text, CSS selector, or ref."},
                "selector": {"type": "string", "description": "CSS selector."},
                "text": {"type": "string", "description": "Visible element text."},
                "x": {"type": "number", "description": "X coordinate in viewport pixels."},
                "y": {"type": "number", "description": "Y coordinate in viewport pixels."},
                "button": {"type": "string", "enum": ["left", "right", "middle"], "default": "left", "description": "Mouse button to press: 'left' (default), 'right', or 'middle'. Prefer edge_rightclick for context menus."},
                **HUMANIZE_PROPERTY,
                **COMMON_TOOL_PROPERTIES,
            },
        },
    },
    {
        "name": "edge_dblclick",
        "description": "Double-click one element in the pinned tab: two rapid clicks on the same point. Use it to open file or folder items, select a word, or enter edit mode in a grid or list. Identify the element by ref from an edge_snapshot (preferred), or by target/selector/text match, or x/y viewport coordinates; it is scrolled into view first. Use edge_click for an ordinary single click.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ref": {"type": "string", "description": "Reference ID from a snapshot (e.g. 'e1')."},
                "target": {"type": "string", "description": "Target text, CSS selector, or ref."},
                "selector": {"type": "string", "description": "CSS selector."},
                "text": {"type": "string", "description": "Visible element text."},
                "x": {"type": "number", "description": "X coordinate in viewport pixels."},
                "y": {"type": "number", "description": "Y coordinate in viewport pixels."},
                **HUMANIZE_PROPERTY,
                **COMMON_TOOL_PROPERTIES,
            },
        },
    },
    {
        "name": "edge_rightclick",
        "description": "Right-click one element in the pinned tab to open its context menu. Identify the element by ref from an edge_snapshot (preferred), or by target/selector/text match, or x/y viewport coordinates. The menu opens and stays open — nothing in it is selected. Follow with edge_snapshot and edge_click to choose an item, or edge_key with 'Escape' to dismiss it.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ref": {"type": "string", "description": "Reference ID from a snapshot (e.g. 'e1')."},
                "target": {"type": "string", "description": "Target text, CSS selector, or ref."},
                "selector": {"type": "string", "description": "CSS selector."},
                "text": {"type": "string", "description": "Visible element text."},
                "x": {"type": "number", "description": "X coordinate in viewport pixels."},
                "y": {"type": "number", "description": "Y coordinate in viewport pixels."},
                **HUMANIZE_PROPERTY,
                **COMMON_TOOL_PROPERTIES,
            },
        },
    },
    {
        "name": "edge_hover",
        "description": "Move the pointer over one element in the pinned tab and leave it there, without clicking. Use it to reveal hover-only UI: dropdown menus, tooltips, and buttons that appear on hover. Identify the element by ref from an edge_snapshot (preferred), or by target/selector/text match, or x/y viewport coordinates. Follow with edge_snapshot to read what appeared, then edge_click the revealed control.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ref": {"type": "string", "description": "Reference ID from a snapshot (e.g. 'e1')."},
                "target": {"type": "string", "description": "Target text, CSS selector, or ref."},
                "selector": {"type": "string", "description": "CSS selector."},
                "text": {"type": "string", "description": "Visible element text."},
                "x": {"type": "number", "description": "X coordinate in viewport pixels."},
                "y": {"type": "number", "description": "Y coordinate in viewport pixels."},
                **HUMANIZE_PROPERTY,
                **COMMON_TOOL_PROPERTIES,
            },
        },
    },
    {
        "name": "edge_drag",
        "description": "Drag inside the pinned tab: press at 'from', move through intermediate steps, and release at 'to'. Each end is an element target (ref, selector, or text) or an {x, y} object in viewport pixels. Use for sliders, drag-to-reorder lists, range handles, and moving items between containers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "from": {"description": "Source target or {x, y} coordinate."},
                "to": {"description": "Destination target or {x, y} coordinate."},
                "steps": {"type": "integer", "default": 10, "description": "Intermediate pointer steps between press and release; more steps move more smoothly. Default 10."},
                **HUMANIZE_PROPERTY,
                **COMMON_TOOL_PROPERTIES,
            },
            "required": ["from", "to"],
        },
    },
    {
        "name": "edge_fill",
        "description": "Set the value of an input, textarea, or editable element directly, without simulated keystrokes. By default the existing value is cleared first (clear=true); append=true adds to it instead. Use edge_fill when you know the final value. Use edge_type instead when the field reacts to individual keystrokes — autocomplete, masked inputs, search-as-you-type.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ref": {"type": "string", "description": "Target ref (e.g. 'e1')."},
                "target": {"type": "string", "description": "Target text, selector, or ref."},
                "text": {"type": "string", "description": "Text to fill."},
                "append": {"type": "boolean", "default": False, "description": "Append the text to the existing value instead of replacing it. Default false."},
                "clear": {"type": "boolean", "default": True, "description": "Clear the existing value before writing. Default true."},
                **COMMON_TOOL_PROPERTIES,
            },
            "required": ["text"],
        },
    },
    {
        "name": "edge_type",
        "description": "Type text one character at a time with real key events. With ref or target, that element is focused first; with no target, the text goes to whatever element currently has focus. Use it when a field reacts per keystroke — autocomplete, search-as-you-type, masked inputs. Use edge_fill to set a value in one step when per-key events do not matter. delay is the pause between keystrokes in ms (default 20), so long text takes real time.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Text to type."},
                "delay": {"type": "integer", "description": "Delay between keystrokes in ms. Default 20.", "default": 20},
                "ref": {"type": "string", "description": "Reference ID from a snapshot (e.g. 'e1') of the element to type into."},
                "target": {"type": "string", "description": "Target text, CSS selector, or ref of the element to type into."},
                **HUMANIZE_PROPERTY,
                **COMMON_TOOL_PROPERTIES,
            },
            "required": ["text"],
        },
    },
    {
        "name": "edge_key",
        "description": "Press one key or a shortcut combination in the pinned tab, e.g. 'Enter', 'Tab', 'Escape', or 'Ctrl+A'. The key goes to the focused element, or to the page when nothing is focused. Use for submitting with Enter, closing menus and dialogs with Escape, and editing shortcuts. For typing whole strings use edge_type; for keys aimed at native apps or the OS, use desktop_key.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "key": {"type": "string", "description": "Key identifier or combination."},
                **HUMANIZE_PROPERTY,
                **COMMON_TOOL_PROPERTIES,
            },
            "required": ["key"],
        },
    },
    {
        "name": "edge_select",
        "description": "Choose an option in a native <select> dropdown in the pinned tab. Identify the dropdown by ref, target, or selector, and the option by its value attribute (value) or its visible text (label) — pass one of the two. The element receives input and change events, and the result lists all option labels. Custom dropdown widgets are not <select> elements: open those with edge_click and click the option.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ref": {"type": "string", "description": "Reference ID from a snapshot (e.g. 'e1')."},
                "target": {"type": "string", "description": "Target text, CSS selector, or ref."},
                "value": {"type": "string", "description": "Option value attribute."},
                "label": {"type": "string", "description": "Visible option label text."},
                **COMMON_TOOL_PROPERTIES,
            },
        },
    },
    {
        "name": "edge_check_radio",
        "description": "Set a checkbox or radio button in the pinned tab to checked. Identify it by ref, by selector, by its label text (target or text), or by its value attribute. The input is clicked and then forced to checked, so calling it on an already-checked box changes nothing — it never unchecks. Selecting a radio clears the rest of its group, as a user click would. Input and change events fire, and the result reports the final checked state.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ref": {"type": "string", "description": "Target ref (e.g. 'e1')."},
                "selector": {"type": "string", "description": "CSS selector for the input element."},
                "target": {"type": "string", "description": "Label text, selector shorthand, or ref."},
                "text": {"type": "string", "description": "Label text to match."},
                "value": {"type": "string", "description": "Value attribute of the radio/checkbox."},
                **COMMON_TOOL_PROPERTIES,
            },
        },
    },
    {
        "name": "edge_upload",
        "description": "Attach local files to a file input (<input type=file>) in the pinned tab. files must be absolute paths; relative paths are rejected. Target the file input itself by ref, target, or selector — if the page hides it behind a styled button, target the input element. The extension needs 'Allow access to file URLs' enabled, or the call fails with file_access_required. The files are set on the input as if picked in the file dialog.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ref": {"type": "string", "description": "Reference ID from a snapshot (e.g. 'e1')."},
                "target": {"type": "string", "description": "Target text, CSS selector, or ref."},
                "files": {"type": "array", "items": {"type": "string"}, "description": "Absolute paths of files to upload."},
                **COMMON_TOOL_PROPERTIES,
            },
            "required": ["files"],
        },
    },
    {
        "name": "edge_scroll",
        "description": "Scroll the pinned tab. With a target (ref, target, or selector) and no x/y, the element is scrolled into view. Otherwise x and y are pixel deltas: positive y scrolls down, and when neither is given y defaults to 300. Deltas given together with a target scroll at that element's position. The result reports the distance scrolled, or scrolledIntoView for the target-only form.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "Horizontal scroll delta in pixels. Default 0."},
                "y": {"type": "number", "description": "Vertical scroll delta in pixels; positive scrolls down. Default 300 when neither x nor y is given."},
                "ref": {"type": "string", "description": "Reference ID from a snapshot (e.g. 'e1') of the element to scroll to or at."},
                "target": {"type": "string", "description": "Target text, CSS selector, or ref of the element to scroll to or at."},
                "selector": {"type": "string", "description": "CSS selector of the element to scroll to or at. Used only when neither ref nor target is given."},
                **HUMANIZE_PROPERTY,
                **COMMON_TOOL_PROPERTIES,
            },
        },
    },
    {
        "name": "edge_wait",
        "description": "Wait until one condition holds in the pinned tab. Pass exactly one condition: text appearing on the page, a selector matching an element, a ref resolving, the tab URL containing a substring or matching a /regex/flags pattern, load (page finished loading), or idle (no network requests in flight for 500 ms). The result says what matched and how long it waited. On timeout the call returns a timeout error, not success (default timeout 5000 ms).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Wait until this text is present on the page."},
                "selector": {"type": "string", "description": "Wait until an element matches this CSS selector."},
                "ref": {"type": "string", "description": "Wait until this snapshot ref resolves to an element."},
                "url": {"type": "string", "description": "Wait until the tab URL contains this substring, or matches it as a /regex/flags pattern."},
                "load": {"type": "boolean", "description": "Wait until the page has finished loading."},
                "idle": {"type": "boolean", "description": "Wait until no network requests have been in flight for 500 ms."},
                "timeout": {"type": "integer", "default": 5000, "description": "Milliseconds to wait before returning a timeout error. Default 5000."},
                **COMMON_TOOL_PROPERTIES,
            },
        },
    },
    {
        "name": "edge_text",
        "description": "Read the text of one element in the pinned tab — its rendered text, including nested elements. A target is required: a ref from an edge_snapshot (preferred), or a target/selector match; without one the call fails. The result is the element's text only, with no roles or refs. To read a whole page, use edge_snapshot with mode 'full'.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ref": {"type": "string", "description": "Reference ID from a snapshot (e.g. 'e1')."},
                "target": {"type": "string", "description": "Target text, CSS selector, or ref."},
                **COMMON_TOOL_PROPERTIES,
            },
        },
    },
    {
        "name": "edge_eval",
        "description": "Run JavaScript in the pinned tab's main frame and return the result by value; promises are awaited. The code runs with the page's own privileges and can read or change anything on the page, including form values and stored data. Use it to inspect page state or do something the targeted tools cannot express — not as a substitute for them. A page exception comes back as an eval_error result with the exception text.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "JavaScript code to evaluate."},
                **COMMON_TOOL_PROPERTIES,
            },
            "required": ["code"],
        },
    },
    {
        "name": "edge_screenshot",
        "description": "Capture an image of the pinned tab: the visible viewport by default, one element when 'of' gives a ref or selector, or an explicit clip box {x, y, width, height} in viewport pixels. The result includes the capture's scale factor — pass it back as scaleFactor in edge_spotlight when pointing at coordinates read from this image. For anything outside the browser window, use desktop_shot.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "format": {"type": "string", "enum": ["jpeg", "png"], "default": "jpeg", "description": "'jpeg' (default, smaller files) or 'png' (lossless; better for reading small text)."},
                "quality": {"type": "integer", "default": 80, "description": "JPEG quality. Default 80. Ignored when format is 'png'."},
                "clip": {"type": "object", "description": "Bounding box {x, y, width, height}"},
                "of": {"type": "string", "description": "Target element ref or selector to clip to."},
                **COMMON_TOOL_PROPERTIES,
            },
        },
    },
    {
        "name": "edge_console",
        "description": "Return the console messages captured for the pinned tab — log, info, warning and error output plus unhandled exceptions — oldest first. Use it after an action that may have failed inside the page without visible change. Reading keeps the buffer; pass clear=true to empty it after reading so the next call shows only new messages.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "clear": {"type": "boolean", "default": False, "description": "Empty the captured console buffer after returning it. Default false."},
                **COMMON_TOOL_PROPERTIES,
            },
        },
    },
    {
        "name": "edge_dialog",
        "description": "Set how the pinned tab handles JavaScript dialogs (alert, confirm, prompt) that appear after this call. policy 'accept' accepts them automatically, 'dismiss' dismisses them, and 'manual' leaves them for the user. promptText is the value entered when a prompt() is accepted. Set the policy before triggering an action that may open a dialog — an open dialog blocks most other page calls.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "policy": {"type": "string", "enum": ["accept", "dismiss", "manual"], "default": "accept", "description": "'accept' (default) accepts dialogs automatically; 'dismiss' dismisses them; 'manual' leaves them to the user."},
                "promptText": {"type": "string", "description": "Text entered when a prompt() dialog is accepted."},
                **COMMON_TOOL_PROPERTIES,
            },
            "required": ["policy"],
        },
    },
    {
        "name": "edge_history_search",
        "description": "Search the browser's history by text, matching page URLs and titles, most recent first. startTime and endTime (milliseconds since the epoch) limit the window. Read-only: nothing is changed or deleted. Use it to find a page that was visited earlier and get its exact URL — for example before reopening it with edge_tab_new, or before edge_history_delete.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Text to search for in history URLs and titles."},
                "maxResults": {"type": "integer", "description": "Maximum results to return. Default 20.", "default": 20},
                "startTime": {"type": "number", "description": "Only items visited after this time (ms since epoch)."},
                "endTime": {"type": "number", "description": "Only items visited before this time (ms since epoch)."},
                **COMMON_TOOL_PROPERTIES,
            },
        },
    },
    {
        "name": "edge_history_delete",
        "description": "Delete all history entries for one exact URL from the browser's history. The deletion is permanent and cannot be undone. Only that URL is removed — the same page under a different query string counts as a different URL and stays. Open tabs showing the page are not closed. Confirm the exact URL first with edge_history_search.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "URL to remove from history."},
                **COMMON_TOOL_PROPERTIES,
            },
            "required": ["url"],
        },
    },
    {
        "name": "edge_spotlight",
        "description": "Point at one thing in the page so the user sees what you mean: a gradient ring around an element (ring), a dimmed page with the element lit (spotlight), or a dot at coordinates (point). Use ring for a control, spotlight for a whole section, point for a spot on a chart, image or map (point requires a label). A label renders in a chip that always carries your agent name; labels are plain text, max 120 chars, no URLs, no trust or urgency claims. Targets that are or contain password, one-time-code or payment fields are refused (sensitive_target): point at the field's label or error text instead, or pass generic=true to point at the field with a fixed extension-written chip. Multiple matches fail with target_ambiguous unless index picks one. The highlight never scrolls the page and clears on its TTL, on takeover, or via edge_spotlight_clear; check edge_spotlight_status instead of assuming it is still up.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ref": {"type": "string", "description": "Element ref from a snapshot (main frame only)."},
                "target": {"type": "string", "description": "Element name or text to match."},
                "selector": {"type": "string", "description": "CSS selector."},
                "text": {"type": "string", "description": "Visible text to match."},
                "x": {"type": "number", "description": "Point mode: viewport CSS pixel x."},
                "y": {"type": "number", "description": "Point mode: viewport CSS pixel y."},
                "rect": {"type": "object", "description": "Rect to ring: {x, y, width, height} in viewport CSS pixels."},
                "mode": {"type": "string", "enum": ["ring", "spotlight", "point"], "description": "Default: ring for element targets, point for coordinates."},
                "label": {"type": "string", "description": "Short plain-text explanation shown in the chip."},
                "index": {"type": "integer", "description": "Pick the nth match (0-based) when several elements match."},
                "persist": {"type": "boolean", "description": "Instructional step: stay until the next spotlight, a clear, or takeover (hard cap 300s)."},
                "ttlMs": {"type": "integer", "description": "Explicit lifetime, 1000-30000 ms."},
                "generic": {"type": "boolean", "description": "Point at a sensitive field itself with a fixed extension-written chip; your label is suppressed."},
                "mediaTime": {"type": "number", "description": "For a point on a video/audio element: show the dot only within 2s of this media timestamp."},
                "scaleFactor": {"type": "number", "description": "The scale factor of the screenshot the coordinates came from (see screenshot result), echoed back for verification."},
                **COMMON_TOOL_PROPERTIES,
            },
        },
    },
    {
        "name": "edge_set_doing",
        "description": "Set the activity label the tab title shows while you work (\"Deploying the cache rule\"), so the user sees what you are doing from the tab strip. Plain text, max 60 chars, no links. Set it when a stretch of work starts and change it as the work moves; an empty string clears it. The label is stored on your session and rides along until you change it.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "doing": {"type": "string", "description": "What you are doing, in a few words. Empty string clears the label."},
                **COMMON_TOOL_PROPERTIES,
            },
            "required": ["doing"],
        },
    },
    {
        "name": "edge_spotlight_clear",
        "description": "Remove the Spotlight highlight set by edge_spotlight from the pinned tab. Safe to call when nothing is showing: the result reports was_showing, true if a highlight was up and is now cleared. Highlights also end on their own when their TTL expires or the user takes over the tab — use edge_spotlight_status to check the current state.",
        "inputSchema": {
            "type": "object",
            "properties": {
                **COMMON_TOOL_PROPERTIES,
            },
        },
    },
    {
        "name": "edge_spotlight_status",
        "description": "Whether a Spotlight highlight is showing on the tab, and if it ended, why (cleared_reason: expired, esc, pill, takeover, target_gone, scroll, navigation, session_end, settings, replaced, cleared).",
        "inputSchema": {
            "type": "object",
            "properties": {
                **COMMON_TOOL_PROPERTIES,
            },
        },
    },
    {
        "name": "edge_group_list",
        "description": "List the browser's tab groups: each group's ID, title, color, and the window it is in. Read-only. Pass windowId to list only the groups of one window. Use a group ID with edge_group_move to add tabs to that group; use edge_tabs for the open tabs themselves.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "windowId": {"type": "integer", "description": "Only list groups in this window."},
                **COMMON_TOOL_PROPERTIES,
            },
        },
    },
    {
        "name": "edge_group_move",
        "description": "Move tabs into a tab group. With groupId, the tabs join that existing group (see edge_group_list); without it, a new group is created around them, and title and color apply to the new group. Grouping only organises the tab strip — the tabs stay open, their pages are untouched, and this session's pinned tab does not change.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "tabIds": {"type": "array", "items": {"type": "integer"}, "description": "IDs of tabs to group."},
                "groupId": {"type": "integer", "description": "Existing group ID to move into. Omit to create a new group."},
                "title": {"type": "string", "description": "Title to set on the group."},
                "color": {"type": "string", "description": "Color to set on the group (grey, blue, red, yellow, green, pink, purple, cyan, orange)."},
                **COMMON_TOOL_PROPERTIES,
            },
            "required": ["tabIds"],
        },
    },
    {
        "name": "edge_group_ungroup",
        "description": "Remove tabs from their tab groups. The tabs stay open, in place, with their pages untouched — only the grouping is removed. Tabs that are not in any group are ignored. Use edge_group_list to see the current groups, and edge_group_move to put tabs into a group instead.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "tabIds": {"type": "array", "items": {"type": "integer"}, "description": "IDs of tabs to ungroup."},
                **COMMON_TOOL_PROPERTIES,
            },
            "required": ["tabIds"],
        },
    },
    {
        "name": "edge_batch",
        "description": "Run several edge actions in order within a single call, instead of one call per action. Each step is {action, params} or the flat form {action, ...params}, and steps act on the pinned tab. The batch stops at the first failed step and returns every step's result plus which step stopped it. Use for short, predictable sequences such as navigate, wait, snapshot. For exploration, single calls let you react to each result.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "steps": {"type": "array", "description": "List of action objects: [{action, params}] or flat [{action, ...params}]; a params object is merged under the flat keys"},
                **COMMON_TOOL_PROPERTIES,
            },
            "required": ["steps"],
        },
    },
]

POINT = {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2,
         "description": "[x, y] in view pixels of the last desktop_shot of this monitor."}
DESKTOP_COMMON = {
    "monitor": {"oneOf": [{"type": "integer", "minimum": 1}, {"type": "string", "enum": ["primary", "all"]}],
                "description": "Display to act on: a number from desktop_screen, 'primary', or 'all' for one wide view. Default: the last shot's display, else primary."},
    "space": {"type": "string", "enum": ["view", "display"],
              "description": "Coordinate space of the arguments. 'view' (default) is the pixel space of the last shot; 'display' means real display pixels."},
    "maxEdge": {"type": "integer", "minimum": 1, "description": "Long edge of the view space. Default: the last shot's, else 1280."},
}
MODIFIERS = {"type": "string", "description": "Keys to hold during the action, e.g. 'ctrl+shift'."}
WINDOW_SELECTOR = {"type": "object",
                   "properties": {"title": {"type": "string"}, "process": {"type": "string"},
                                  "pid": {"type": "integer", "minimum": 1}},
                   "description": "Window to act on, found at call time by title, process or pid. Coordinates then live in that window's own view, so they stay right when the window moves."}


def _desktop_tool(name: str, description: str, properties: dict, required: list | None = None) -> dict:
    schema = {"type": "object", "properties": {**properties, **DESKTOP_COMMON}}
    if required:
        schema["required"] = required
    return {"name": name, "description": description, "inputSchema": schema}


DESKTOP_TOOLS: list[dict[str, Any]] = [
    _desktop_tool("desktop_shot",
                  "Windows only. Capture a display and return the image plus its coordinate space (view, display, scale, monitor). Click coordinates are read off this image. A region shot comes back as space 'region': read it, never click from it.",
                  {"region": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4,
                              "description": "[x, y, width, height] in view pixels to capture instead of the whole display, for small text."},
                   "cursor": {"type": "boolean", "description": "Draw the pointer into the capture. Default true."},
                   "fast": {"type": "boolean", "description": "JPEG and a cheaper resize: faster, slightly softer text. Default false."},
                   "window": WINDOW_SELECTOR}),
    _desktop_tool("desktop_screen",
                  "Windows only. List the displays (numbered from 1, left to right) and the current coordinate space without capturing.", {}),
    _desktop_tool("desktop_cursor",
                  "Windows only. Report where the mouse pointer is right now: its position in view pixels and in real display pixels, and which display it is on. Read-only — the pointer does not move. Use it to confirm the pointer landed where a desktop_click or desktop_move put it, or before reading coordinates off a desktop_shot.", {}),
    _desktop_tool("desktop_notify",
                  "Windows only. Show a short message on the on-screen overlay for the person at the keyboard — for example that you are about to start a visible action, or that a task is finished. The overlay must be running for anything to appear. text is limited to 200 characters and stays for 'seconds' (0.5-30, default 4). Nothing is clicked, typed, or recorded by this call.",
                  {"text": {"type": "string", "maxLength": 200, "description": "Message to show on the overlay. Max 200 characters."},
                   "seconds": {"type": "number", "minimum": 0.5, "maximum": 30, "description": "How long it stays. Default 4."}},
                  ["text"]),
    _desktop_tool("desktop_record",
                  "Windows only. Record the person's own clicks and keys (a screenshot per click) into <data dir>/recordings/<name>/, and on stop write a SKILL.md with numbered steps an agent can replay. The overlay shows a red banner for the whole recording and start refuses when the overlay is off; keys typed into password fields are recorded too and repeated in the skill, so say so before starting.",
                  {"op": {"type": "string", "enum": ["start", "stop", "status"], "description": "'start' begins a recording, 'stop' ends it and writes the SKILL.md, 'status' reports whether a recording is running."},
                   "name": {"type": "string", "pattern": "^[A-Za-z0-9_-]{1,40}$", "description": "Recording name. Default rec-<timestamp>."},
                   "describe": {"type": "string", "maxLength": 200, "description": "One line for the skill's description."}},
                  ["op"]),
    _desktop_tool("desktop_window",
                  "Windows only. The foreground window (title, pid, process) without capturing. Check it before desktop_type or desktop_key: keys go to whatever is in front.", {}),
    _desktop_tool("desktop_click",
                  "Windows only. Move the real mouse pointer to a point and click, acting on whatever application is in front — not only the browser. Read the point off the latest desktop_shot of that monitor, in view pixels; a point outside the view is refused, not clamped. count=2 double-clicks and count=3 selects a line (left button only). For elements inside a web page, edge_click targets them by ref and is more precise.",
                  {"at": POINT, "button": {"type": "string", "enum": ["left", "right", "middle"], "default": "left", "description": "Mouse button to use. Default 'left'."},
                   "count": {"type": "integer", "minimum": 1, "maximum": 3, "description": "2 double-clicks, 3 selects a line (left button only)."},
                   "modifiers": MODIFIERS, "window": WINDOW_SELECTOR}, ["at"]),
    _desktop_tool("desktop_move",
                  "Windows only. Move the pointer without clicking, to reveal a hover state. Take a shot, then click the revealed control.",
                  {"at": POINT, "window": WINDOW_SELECTOR}, ["at"]),
    _desktop_tool("desktop_drag",
                  "Windows only. Press at 'from', drag to 'to', release. 'through' draws one continuous stroke through those waypoints on the way, for freehand drawing or path gestures.",
                  {"from": POINT, "to": POINT,
                   "through": {"type": "array", "items": POINT, "maxItems": 500,
                               "description": "Waypoints in view pixels visited between 'from' and 'to' without lifting the button."},
                   "modifiers": MODIFIERS, "window": WINDOW_SELECTOR}, ["from", "to"]),
    _desktop_tool("desktop_scroll",
                  "Windows only. Scroll with the mouse wheel. The surface under the pointer receives the scroll, or the surface under 'at' when a point is given. direction is 'up', 'down', 'left', or 'right'; amount is the number of wheel notches (default 3). Pass a window selector when the target window is not the one under the pointer. Take a desktop_shot afterwards to confirm the view moved.",
                  {"direction": {"type": "string", "enum": ["up", "down", "left", "right"], "description": "Scroll direction: 'up', 'down', 'left', or 'right'."},
                   "amount": {"type": "integer", "minimum": 1, "description": "Wheel notches. Default 3."},
                   "at": POINT, "modifiers": MODIFIERS, "window": WINDOW_SELECTOR}, ["direction"]),
    _desktop_tool("desktop_type",
                  "Windows only. Type literal text at the current keyboard focus, sent as Unicode so the keyboard layout does not matter. The text goes to the foreground window, whatever it is — check it with desktop_window first, and focus the right field with desktop_focus or a click before typing. For long or non-Latin text, desktop_clipboard with op 'paste' is faster and more reliable.",
                  {"text": {"type": "string", "description": "The exact text to type at the current focus."}}, ["text"]),
    _desktop_tool("desktop_key",
                  "Windows only. Press a key or key combination on the real keyboard: single keys like 'Return', 'Escape', 'Tab', 'F5', 'Page_Down', or combinations like 'ctrl+s', 'alt+Tab', 'ctrl+shift+Escape'. The keys go to the foreground window — check it with desktop_window first. repeat presses the same combination several times (1-100). For keys inside a web page, edge_key aims at the tab; desktop_key is for native apps and OS dialogs.",
                  {"combo": {"type": "string", "description": "Key or combination to press, e.g. 'Return' or 'ctrl+s'."}, "repeat": {"type": "integer", "minimum": 1, "maximum": 100, "description": "Press the combination this many times (1-100). Omit for a single press."}}, ["combo"]),
    _desktop_tool("desktop_hold",
                  "Windows only. Hold a key or key combination down for 'seconds', then release it. Use it to keep a modifier held during a separate action, or to hold an arrow or Page key to keep moving. combo uses the same names as desktop_key — 'ctrl', 'shift', 'alt+shift', a letter, or a function key. seconds runs from 0 to 100, and the call returns only after the key is released.",
                  {"combo": {"type": "string", "description": "Key or combination to hold down, e.g. 'ctrl' or 'alt+shift'."}, "seconds": {"type": "number", "minimum": 0, "maximum": 100, "description": "How long to hold the key down, in seconds (0-100)."}}, ["combo", "seconds"]),
    _desktop_tool("desktop_windows",
                  "Windows only. List every open window with its title, pid, process name, rectangle, and minimized and foreground state. Read-only. Use the returned titles, processes, and pids to aim desktop_focus, or as the window selector on desktop_shot and the pointer tools, so coordinates stay tied to one window even when it moves.", {}),
    _desktop_tool("desktop_focus",
                  "Windows only. Bring one window to the foreground so it receives the keyboard and pointer. Identify it by title, process name, or pid — see desktop_windows for the current values; at least one of the three is needed. If no matching window exists yet, the call waits up to waitSeconds (default 5) for one to appear. Confirm the result with desktop_window before typing or pressing keys.",
                  {"title": {"type": "string", "description": "Title of the window to bring forward, from desktop_windows."}, "process": {"type": "string", "description": "Process name of the window to bring forward, from desktop_windows."},
                   "pid": {"type": "integer", "minimum": 1, "description": "Process ID of the window to bring forward, from desktop_windows."},
                   "waitSeconds": {"type": "number", "minimum": 0, "maximum": 30, "description": "How long to wait for the window. Default 5."}}),
    _desktop_tool("desktop_launch",
                  "Windows only. Start a program directly, without a shell, and wait for its window to appear. command is the executable; args are passed as separate arguments, with no shell quoting, pipes, or redirection. The call waits up to waitSeconds (default 10); title and process narrow which window counts as the program's when several appear. If the program is already running, use desktop_focus instead.",
                  {"command": {"type": "string", "description": "Executable to start, as a path or a name found on PATH. Started directly, without a shell."},
                   "args": {"type": "array", "items": {"type": "string"}, "description": "Arguments for the program, as separate strings."},
                   "waitSeconds": {"type": "number", "minimum": 0, "maximum": 30, "description": "How long to wait for the window. Default 10."},
                   "title": {"type": "string", "description": "Only accept a window with this title as the launched program's window."}, "process": {"type": "string", "description": "Only accept a window owned by this process name as the launched program's window."}}, ["command"]),
    _desktop_tool("desktop_clipboard",
                  "Windows only. Read or write the clipboard text. op 'get' returns the current clipboard text and changes nothing. op 'set' replaces the clipboard with text. op 'paste' sets the clipboard to text and pastes it into the focused window in one step — the reliable route for long or non-Latin text. 'set' and 'paste' overwrite whatever was on the clipboard before.",
                  {"op": {"type": "string", "enum": ["get", "set", "paste"], "description": "'get' reads the clipboard, 'set' writes it, 'paste' writes it and pastes at the focus."},
                   "text": {"type": "string", "description": "Text to put on the clipboard. Needed for op 'set' and 'paste'."}}, ["op"]),
]
TOOLS.extend(DESKTOP_TOOLS)

_SIMPLE_TYPES = ("string", "number", "integer", "boolean", "array", "object")


def _type_matches(value: Any, type_name: str) -> bool:
    if type_name == "string":
        return isinstance(value, str)
    if type_name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if type_name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if type_name == "boolean":
        return isinstance(value, bool)
    if type_name == "array":
        return isinstance(value, list)
    if type_name == "object":
        return isinstance(value, dict)
    return True


def _invalid_arguments(msg_id: Any, message: str) -> dict:
    # Tool-argument errors use the isError tool-result shape handle() already
    # returns for tool-level failures, rather than a top-level JSON-RPC error.
    res = {"success": False, "code": "invalid_params", "error": message}
    return {"jsonrpc": "2.0", "id": msg_id,
            "result": {"content": [{"type": "text", "text": json.dumps(res, indent=2)}],
                       "isError": True}}


def _validate_arguments(tool_name: Any, args: dict) -> str | None:
    tool = next((t for t in TOOLS if t.get("name") == tool_name), None)
    if tool is None:
        return None
    schema = tool.get("inputSchema") or {}
    properties = schema.get("properties") or {}
    for field in schema.get("required") or []:
        if field not in args:
            return f"{tool_name}: missing required argument '{field}'"
        declared = (properties.get(field) or {}).get("type")
        if declared in _SIMPLE_TYPES and not _type_matches(args[field], declared):
            return f"{tool_name}: argument '{field}' must be of type {declared}"
    return None


def handle(msg: dict, edge: Edge) -> dict | None:
    """Handle a single JSON-RPC 2.0 message."""
    method = msg.get("method")
    msg_id = msg.get("id")

    # Notifications
    if msg_id is None or method in ("notifications/initialized", "notifications/cancelled"):
        return None

    if method == "initialize":
        params = msg.get("params", {})
        client_ver = params.get("protocolVersion")
        proto_ver = client_ver if client_ver in SUPPORTED_PROTOCOL_VERSIONS else "2025-11-25"
        # The client names itself here; until now the handler dropped it. It labels
        # the presence pill in the user's browser. An explicit flag or the
        # AGENT_BRIDGE_AGENT_NAME environment variable (already on the Edge
        # instance) outranks it, so only fill an empty label.
        info = params.get("clientInfo")
        if getattr(edge, "agent", None) is None and isinstance(info, dict):
            name = info.get("name")
            if isinstance(name, str) and name.strip():
                edge.agent = name.strip()[:40]
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": proto_ver,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "agent-browser-bridge", "version": __version__},
                "instructions": (
                    "If a call returns code user_takeover, the user has paused you from "
                    "their browser. Do not retry or work around it: tell the user, and "
                    "wait until they resume you from the pill, the popup, or the shortcut. "
                    "Poll edge_status if you need to know when the pause clears. "
                    "Speed: every call pays a full round trip, so group predictable "
                    "sequences into one edge_batch call instead of one call per action."
                ),
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        params = msg.get("params", {})
        if not isinstance(params, dict):
            return {"jsonrpc": "2.0", "id": msg_id,
                    "error": {"code": -32602, "message": "Invalid params: params must be an object"}}
        tool_name = params.get("name", "")
        args = params.get("arguments", {})
        if not isinstance(args, dict):
            return _invalid_arguments(msg_id, "Invalid arguments: arguments must be an object")
        validation_error = _validate_arguments(tool_name, args)
        if validation_error is not None:
            return _invalid_arguments(msg_id, validation_error)

        # Route tool call
        if tool_name == "edge_status":
            res = edge.status()
        elif tool_name in ("edge_tabs", "edge_tab"):
            res = edge.tab() if tool_name == "edge_tab" else edge.tabs()
        elif tool_name == "edge_tab_switch":
            res = edge.tab_switch(tab_id=args.get("tabId"))
        elif tool_name == "edge_tab_new":
            res = edge.tab_new(
                url=args.get("url", "about:blank"),
                group=args.get("group"),
                window=args.get("window", False),
                active=args.get("active", True),
            )
        elif tool_name == "edge_tab_close":
            res = edge.tab_close(tab_id=args.get("tabId"))
        elif tool_name in ("edge_navigate", "edge_nav"):
            res = edge.nav(url=args.get("url", ""), wait=args.get("wait", "load"), tab_id=args.get("tabId"))
        elif tool_name == "edge_back":
            res = edge.back(wait=args.get("wait", "load"), tab_id=args.get("tabId"))
        elif tool_name == "edge_forward":
            res = edge.forward(wait=args.get("wait", "load"), tab_id=args.get("tabId"))
        elif tool_name == "edge_reload":
            res = edge.reload(wait=args.get("wait", "load"), tab_id=args.get("tabId"))
        elif tool_name == "edge_snapshot":
            res = edge.snapshot(
                mode=args.get("mode", "interactive"),
                frames=args.get("frames", True),
                tab_id=args.get("tabId"),
                max_nodes=args.get("maxNodes", 400),
            )
        elif tool_name == "edge_click":
            res = edge.click(
                target=args.get("target"),
                selector=args.get("selector"),
                text=args.get("text"),
                ref=args.get("ref"),
                x=args.get("x"),
                y=args.get("y"),
                button=args.get("button", "left"),
                tab_id=args.get("tabId"),
                fallback=args.get("fallback", True),
                humanize=args.get("humanize"),
            )
        elif tool_name == "edge_dblclick":
            res = edge.dblclick(
                target=args.get("target"),
                selector=args.get("selector"),
                text=args.get("text"),
                ref=args.get("ref"),
                x=args.get("x"),
                y=args.get("y"),
                tab_id=args.get("tabId"),
                fallback=args.get("fallback", True),
                humanize=args.get("humanize"),
            )
        elif tool_name == "edge_rightclick":
            res = edge.rightclick(
                target=args.get("target"),
                selector=args.get("selector"),
                text=args.get("text"),
                ref=args.get("ref"),
                x=args.get("x"),
                y=args.get("y"),
                tab_id=args.get("tabId"),
                fallback=args.get("fallback", True),
                humanize=args.get("humanize"),
            )
        elif tool_name == "edge_hover":
            res = edge.hover(
                target=args.get("target"),
                selector=args.get("selector"),
                text=args.get("text"),
                ref=args.get("ref"),
                x=args.get("x"),
                y=args.get("y"),
                tab_id=args.get("tabId"),
                fallback=args.get("fallback", True),
                humanize=args.get("humanize"),
            )
        elif tool_name == "edge_drag":
            res = edge.drag(
                from_target=args.get("from"),
                to_target=args.get("to"),
                steps=args.get("steps", 10),
                tab_id=args.get("tabId"),
                fallback=args.get("fallback", True),
                humanize=args.get("humanize"),
            )
        elif tool_name == "edge_fill":
            res = edge.fill(
                target=args.get("target"),
                text=args.get("text", ""),
                ref=args.get("ref"),
                append=args.get("append", False),
                clear=args.get("clear", True),
                tab_id=args.get("tabId"),
                fallback=args.get("fallback", True),
            )
        elif tool_name == "edge_type":
            res = edge.type(
                text=args.get("text", ""),
                delay=args.get("delay", 20),
                ref=args.get("ref"),
                target=args.get("target"),
                tab_id=args.get("tabId"),
                fallback=args.get("fallback", True),
                humanize=args.get("humanize"),
            )
        elif tool_name == "edge_key":
            res = edge.key(key=args.get("key", ""), tab_id=args.get("tabId"), humanize=args.get("humanize"))
        elif tool_name == "edge_select":
            res = edge.select(
                target=args.get("target"),
                ref=args.get("ref"),
                value=args.get("value"),
                label=args.get("label"),
                tab_id=args.get("tabId"),
                fallback=args.get("fallback", True),
            )
        elif tool_name == "edge_check_radio":
            res = edge.check_radio(
                ref=args.get("ref"),
                selector=args.get("selector"),
                target=args.get("target"),
                text=args.get("text"),
                value=args.get("value"),
                tab_id=args.get("tabId"),
                fallback=args.get("fallback", True),
            )
        elif tool_name == "edge_upload":
            res = edge.upload(
                target=args.get("target"),
                ref=args.get("ref"),
                files=args.get("files", []),
                tab_id=args.get("tabId"),
                fallback=args.get("fallback", True),
            )
        elif tool_name == "edge_scroll":
            res = edge.scroll(
                x=args.get("x"),
                y=args.get("y"),
                ref=args.get("ref"),
                target=args.get("target"),
                selector=args.get("selector"),
                tab_id=args.get("tabId"),
                humanize=args.get("humanize"),
            )
        elif tool_name == "edge_wait":
            res = edge.wait(
                text=args.get("text"),
                selector=args.get("selector"),
                ref=args.get("ref"),
                url=args.get("url"),
                load=args.get("load", False),
                idle=args.get("idle", False),
                timeout=args.get("timeout", 5000),
                tab_id=args.get("tabId"),
            )
        elif tool_name == "edge_text":
            res = edge.text(target=args.get("target"), ref=args.get("ref"), tab_id=args.get("tabId"))
        elif tool_name == "edge_eval":
            res = edge.eval(code=args.get("code", ""), tab_id=args.get("tabId"))
        elif tool_name == "edge_screenshot":
            res = edge.screenshot(
                format=args.get("format", "jpeg"),
                quality=args.get("quality", 80),
                clip=args.get("clip"),
                of=args.get("of"),
                tab_id=args.get("tabId"),
            )
        elif tool_name == "edge_console":
            res = edge.console(clear=args.get("clear", False), tab_id=args.get("tabId"))
        elif tool_name == "edge_dialog":
            res = edge.dialog(
                policy=args.get("policy", "accept"),
                prompt_text=args.get("promptText"),
                tab_id=args.get("tabId"),
            )
        elif tool_name == "edge_history_search":
            res = edge.history_search(
                text=args.get("text", ""),
                max_results=args.get("maxResults", 20),
                start_time=args.get("startTime"),
                end_time=args.get("endTime"),
            )
        elif tool_name == "edge_history_delete":
            res = edge.history_delete(url=args.get("url", ""))
        elif tool_name == "edge_spotlight":
            res = edge.spotlight(
                ref=args.get("ref"),
                target=args.get("target"),
                selector=args.get("selector"),
                text=args.get("text"),
                x=args.get("x"),
                y=args.get("y"),
                rect=args.get("rect"),
                mode=args.get("mode"),
                label=args.get("label"),
                index=args.get("index"),
                persist=bool(args.get("persist", False)),
                ttl_ms=args.get("ttlMs"),
                generic=bool(args.get("generic", False)),
                media_time=args.get("mediaTime"),
                scale_factor=args.get("scaleFactor"),
                tab_id=args.get("tabId"),
            )
        elif tool_name == "edge_spotlight_clear":
            res = edge.spotlight_clear(tab_id=args.get("tabId"))
        elif tool_name == "edge_spotlight_status":
            res = edge.spotlight_status(tab_id=args.get("tabId"))
        elif tool_name == "edge_set_doing":
            res = edge.set_doing(args.get("doing"), tab_id=args.get("tabId"))
        elif tool_name == "edge_group_list":
            res = edge.group_list(window_id=args.get("windowId"))
        elif tool_name == "edge_group_move":
            res = edge.group_move(
                tab_ids=args.get("tabIds", []),
                group_id=args.get("groupId"),
                title=args.get("title"),
                color=args.get("color"),
            )
        elif tool_name == "edge_group_ungroup":
            res = edge.group_ungroup(tab_ids=args.get("tabIds", []))
        elif tool_name == "edge_batch":
            res = edge.batch(steps=args.get("steps", []), tab_id=args.get("tabId"))
        elif tool_name.startswith("desktop_"):
            res = edge.send(tool_name, dict(args))
        else:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32602, "message": f"Unknown tool: {tool_name}"},
            }

        # Content mapping
        is_error = not res.get("success", False)
        if tool_name == "edge_snapshot" and not is_error:
            tab_line = ""
            if res.get("tab"):
                t = res["tab"]
                tab_line = f"tab {t.get('id')} \"{t.get('title', '')}\" {t.get('url', '')}\n"
            content = [{"type": "text", "text": tab_line + res.get("text", "")}]
        elif tool_name in ("edge_screenshot", "desktop_shot") and not is_error and res.get("dataUrl"):
            data_str = res["dataUrl"]
            if "," in data_str:
                data_str = data_str.split(",", 1)[1]
            mime_type = "image/png" if (res.get("format") or args.get("format")) == "png" else "image/jpeg"
            if tool_name == "desktop_shot":
                # The agent needs view, scale, space and monitor to click; the bytes are in the image block.
                meta = {k: v for k, v in res.items() if k != "dataUrl"}
                text = json.dumps(meta, indent=2)
            else:
                text = f"Screenshot: {len(data_str)} bytes base64"
            content = [
                {"type": "image", "data": data_str, "mimeType": mime_type},
                {"type": "text", "text": text},
            ]
        else:
            content = [{"type": "text", "text": json.dumps(res, indent=2)}]

        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "content": content,
                "isError": is_error,
            },
        }

    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve(stdin=None, stdout=None) -> None:
    """Serve the MCP server on stdio using binary streams to avoid CRLF mutation on Windows."""
    in_stream = stdin or sys.stdin.buffer
    out_stream = stdout or sys.stdout.buffer

    edge = Edge(pin=True, auto_start=True)
    mint = edge.send("session_start", {"name": "mcp", **({"agent": edge.agent} if getattr(edge, "agent", None) else {}), **({"doing": edge.doing} if getattr(edge, "doing", None) else {})})
    if mint.get("success") and mint.get("sessionToken"):
        edge.session_token = mint["sessionToken"]
    else:
        print(f"agent-bridge-mcp: no daemon session ({mint.get('code')}); running tokenless",
              file=sys.stderr)

    try:
        while True:
            line = in_stream.readline()
            if not line:
                break
            line_str = line.decode("utf-8", errors="replace").strip()
            if not line_str:
                continue

            try:
                msg = json.loads(line_str)
            except Exception:
                err_resp = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": "Parse error"},
                }
                out_stream.write(json.dumps(err_resp).encode("utf-8") + b"\n")
                out_stream.flush()
                continue

            if not isinstance(msg, dict):
                err_resp = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": "Invalid Request"},
                }
                out_stream.write(json.dumps(err_resp).encode("utf-8") + b"\n")
                out_stream.flush()
                continue

            try:
                resp = handle(msg, edge)
            except Exception as e:
                logging.getLogger("edge_bridge.mcp").exception("tool call failed")
                resp = {
                    "jsonrpc": "2.0",
                    "id": msg.get("id"),
                    "error": {"code": -32603, "message": f"Internal error: {e}"},
                }
            if resp is not None:
                out_stream.write(json.dumps(resp).encode("utf-8") + b"\n")
                out_stream.flush()
    finally:
        if mint.get("success") and mint.get("sessionToken"):
            try:
                edge.send("session_stop", {})
            except Exception:
                pass
        edge.close()


def main(argv=None) -> int:
    serve()
    return 0


if __name__ == "__main__":
    sys.exit(main())
