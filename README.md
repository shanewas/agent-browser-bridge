# Agent Browser Bridge

[![PyPI - Version](https://img.shields.io/pypi/v/agent-browser-bridge?color=0078D4&logo=pypi&logoColor=white&label=PyPI)](https://pypi.org/project/agent-browser-bridge/)
[![Edge Add-ons](https://img.shields.io/badge/Edge%20Add--ons-v4.2.0-0078D4?logo=microsoftedge&logoColor=white)](https://microsoftedge.microsoft.com/addons/detail/agent-browser-bridge/dfkieodkfepoidihjapiggpjmfapanpd)
[![Chrome Web Store](https://img.shields.io/chrome-web-store/v/lknjdleggnheadkkjfngphdbcglalmmg?color=4285F4&logo=googlechrome&logoColor=white&label=Chrome%20Web%20Store)](https://chromewebstore.google.com/detail/lknjdleggnheadkkjfngphdbcglalmmg)
[![GitHub Release](https://img.shields.io/github/v/release/shanewas/agent-browser-bridge?color=2ea44f&logo=github&label=Release)](https://github.com/shanewas/agent-browser-bridge/releases/latest)
[![shanewas/agent-browser-bridge MCP server](https://glama.ai/mcp/servers/shanewas/agent-browser-bridge/badges/score.svg)](https://glama.ai/mcp/servers/shanewas/agent-browser-bridge)
[![PyPI - Python Version](https://img.shields.io/pypi/pyversions/agent-browser-bridge?color=3776AB&logo=python&logoColor=white)](https://pypi.org/project/agent-browser-bridge/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](https://github.com/shanewas/agent-browser-bridge/blob/main/LICENSE)
[![GitHub Sponsors](https://img.shields.io/badge/Sponsor-GitHub%20Sponsors-ea4aaa?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/shanewas)

Let an AI agent drive the Microsoft Edge window you already have open, on the active tab on your screen. On Windows the same daemon also drives the desktop itself: screenshots, mouse and keyboard for the dialogs and native apps a browser extension cannot reach.

Automating a clean browser profile drops existing cookies and auth state. Agent Browser Bridge attaches to your running browser instead, keeping active logins and extensions available while sending trusted Chrome DevTools Protocol events directly to the page.

A single background daemon provides the MCP server, CLI, and Python library.

Tested on Microsoft Edge. The extension uses standard MV3 and speaks CDP, so other Chromium browsers may work, but Edge is the only tested target.

---

## Install

```bash
pip install agent-browser-bridge
```

Python 3.10 or newer, with no third-party packages at install time or runtime. The optional `desktop` extra adds Pillow for the Windows desktop half (`pip install "agent-browser-bridge[desktop]"`).

### Windows

When `agent-bridge` isn't recognized after install (Python's `Scripts` folder isn't on your PATH), run commands with `py -m`:

```powershell
py -m agent_browser_bridge daemon start
py -m agent_browser_bridge setup
```

To add `Scripts` to your user PATH automatically, run `py -m agent_browser_bridge setup --fix-path` and reopen your terminal. If you're using `pipx`, run `pipx ensurepath`. To check launcher and environment health, run `py -m agent_browser_bridge doctor`.

Then install the companion extension directly from the
**[Microsoft Edge Add-ons store](https://microsoftedge.microsoft.com/addons/detail/agent-browser-bridge/dfkieodkfepoidihjapiggpjmfapanpd)** (**Agent Browser Bridge**) or the **[Chrome Web Store](https://chromewebstore.google.com/detail/lknjdleggnheadkkjfngphdbcglalmmg)**, or load the extension from the local folder while developing:

```bash
agent-bridge extension open     # opens the bundled extension directory
```

Turn on **Developer mode** at `edge://extensions`, select the opened extension folder, and pick that
directory. Start the daemon and verify Edge connected:

```bash
agent-bridge daemon start
agent-bridge daemon status
```

```text
Daemon: running on 127.0.0.1:18999 (PID 24188)
Extension: 4.2.0 (connected)
```

CLI commands and Python's `with Edge()` start the daemon on first use if it isn't running, but
`daemon start` brings the extension online right away.

### Upgrading from Edge Agent Bridge

`pip install -U edge-agent-bridge` moves an existing install over: it installs
`agent-browser-bridge` and leaves a small compatibility shim so `edge-bridge`, `edge`,
`python -m edge_agent_bridge` and `from edge_agent_bridge import Edge` keep working.
From then on, upgrade with `pip install -U agent-browser-bridge`. Nothing else changes:
same port, same data directory, same MCP server key and tool names, and the store
extension updates in place under its new name.

---

## Wire it into an agent

```bash
agent-bridge setup
```

That detects the MCP clients on your machine and registers the server with each one. Claude Code,
Cursor, Windsurf, Gemini CLI, Codex CLI and VS Code are covered. JSON config files are backed up
before they're touched, and a file that doesn't parse is left alone and reported.

To see the config without writing anything:

```bash
agent-bridge mcp-config --client claude
agent-bridge mcp-config --client cursor
```

The server speaks stdio JSON-RPC and exposes 55 tools: 38 `edge_*` tools for the browser and
17 `desktop_*` tools for the Windows desktop. The `edge_` prefix keeps the browser tools from
colliding with Playwright MCP in a mixed setup. [`docs/agent-guide.md`](docs/agent-guide.md) is written for
the agent rather than for you: snapshot first, act by ref, re-snapshot after navigation.

---

## Tools

The MCP server exposes 55 tools. Browser tools carry the `edge_` prefix; desktop tools
carry the `desktop_` prefix and are Windows only.

### Browser (`edge_*`) — 38

| Tool | What it does |
| --- | --- |
| `edge_back` | Navigate backwards in tab history. |
| `edge_batch` | Execute a list of action steps sequentially in a single call. |
| `edge_check_radio` | Check a radio button or checkbox by ref, selector, label text, or value attribute. |
| `edge_click` | Click an element by ref, CSS selector, text, or coordinates. |
| `edge_console` | Get recent console messages, errors, and unhandled exceptions. |
| `edge_dblclick` | Double-click an element by ref, selector, text, or coordinates. |
| `edge_dialog` | Configure browser dialog handling policy (accept, dismiss, manual). |
| `edge_drag` | Drag from one target element/coordinate to another. |
| `edge_eval` | Evaluate a JavaScript expression in the main frame context. |
| `edge_fill` | Set text value of an input or textarea element. |
| `edge_forward` | Navigate forward in tab history. |
| `edge_group_list` | List open tab groups with their titles, colors, and window IDs. |
| `edge_group_move` | Move tabs into a tab group (existing groupId, or a new group with optional title/color). |
| `edge_group_ungroup` | Remove tabs from their tab group(s). |
| `edge_history_delete` | Delete a URL from browsing history. |
| `edge_history_search` | Search browsing history by text query over URLs and titles. |
| `edge_hover` | Move cursor over an element by ref, selector, text, or coordinates. |
| `edge_key` | Press a keyboard key or shortcut, such as Enter, Tab or Ctrl+A. |
| `edge_navigate` | Navigate active tab to a URL. |
| `edge_reload` | Reload the current page. |
| `edge_rightclick` | Right-click an element by ref, selector, text, or coordinates. |
| `edge_screenshot` | Capture screenshot of the viewport or a specific element. |
| `edge_scroll` | Scroll the viewport or an element into view. |
| `edge_select` | Select an option in a dropdown (<select>) element. |
| `edge_set_doing` | Set the activity label the tab title shows while you work ("Deploying the cache rule"), so the user sees… |
| `edge_snapshot` | Take a semantic accessibility snapshot with element roles, names and reference IDs. |
| `edge_spotlight` | Point at one thing in the page so the user sees what you mean: a gradient ring around an element (ring), a… |
| `edge_spotlight_clear` | Clear the Spotlight highlight on the tab. |
| `edge_spotlight_status` | Whether a Spotlight highlight is showing on the tab, and if it ended, why (cleared_reason: expired, esc,… |
| `edge_status` | Get status of the daemon, extension connection, and open tabs. |
| `edge_tab_close` | Close a specific tab. |
| `edge_tab_new` | Open a new tab with the given URL and re-pin session to it. |
| `edge_tab_switch` | Switch active tab and re-pin the session to it. |
| `edge_tabs` | List all open tabs across all Edge windows. |
| `edge_text` | Read text content of an element. |
| `edge_type` | Type text character-by-character with realistic key events. |
| `edge_upload` | Upload file(s) to a file input. |
| `edge_wait` | Wait for a condition: text, selector, ref, url regex, load, or network idle. |

### Desktop (`desktop_*`) — 17

| Tool | What it does |
| --- | --- |
| `desktop_click` | Move the pointer to a view-pixel point and click. |
| `desktop_clipboard` | Get, set, or set and paste clipboard text. |
| `desktop_cursor` | Where the pointer is, in view and display pixels, and which display it is on. |
| `desktop_drag` | Press at 'from', drag to 'to', release. |
| `desktop_focus` | Bring a window to the front. |
| `desktop_hold` | Hold a key or combination down for a number of seconds. |
| `desktop_key` | Press a key or combination: 'Return', 'Escape', 'Tab', 'ctrl+s', 'alt+Tab', 'ctrl+shift+Escape', 'F5', 'Page_Down'. |
| `desktop_launch` | Start a program without a shell and wait for its window to appear. |
| `desktop_move` | Move the pointer without clicking, to reveal a hover state. |
| `desktop_notify` | Show a short notice on the on-screen overlay for the person at the keyboard, such as what you are about to do… |
| `desktop_record` | Record the person's own clicks and keys (a screenshot per click) into <data dir>/recordings/<name>/, and on… |
| `desktop_screen` | List the displays (numbered from 1, left to right) and the current coordinate space without capturing. |
| `desktop_scroll` | Scroll the surface under the pointer, or under 'at'. |
| `desktop_shot` | Capture a display and return the image plus its coordinate space (view, display, scale, monitor). |
| `desktop_type` | Type literal text at the keyboard focus, as Unicode, independent of the keyboard layout. |
| `desktop_window` | The foreground window (title, pid, process) without capturing. |
| `desktop_windows` | List the open windows with their title, pid, process, rect, minimized and foreground state. |

---

## Snapshot and refs

The agent reads the page as a tree of roles, names and current values, each interactive node
carrying a short id:

```text
$ agent-bridge snapshot
tab 1459 "Files - Example App" http://localhost:8080/files
page "Files - Example App" url=http://localhost:8080/files
- heading "Files" level=1
- textbox "Search" [e1] value=""
- button "Upload" [e2]
- file "Choose file" [e3] hidden
- table "Files"
  - row "12080 spec.pdf 2026-09-01" [e4]
    - button "Open" [e5]
```

Every action that takes a target accepts one of those refs, so `click e5` hits the button that was
actually named in the tree. A ref that no longer resolves returns `stale_ref`, and a ref from a
snapshot taken before the last navigation returns `stale_snapshot`. Neither one silently clicks
something else, which is the failure mode that makes text matching unusable on dense pages.

Values come back too, which is what makes "fill in the rest of this form" work: the agent can see
which fields you already filled. Passwords are masked. Hidden `input[type=file]` nodes are listed
anyway and tagged `hidden`, because upload buttons almost always hide the real input. Inside an
iframe a ref carries its frame, as in `f31e1`, including cross-origin frames.

---

## Python

```python
from agent_browser_bridge import Edge

with Edge() as browser:
    snap = browser.snapshot()
    print(snap["text"])

    browser.fill("e1", "spec")
    browser.click("e5")
    browser.wait(text="Opened")
    print(browser.console())
```

The daemon starts on first use. `Edge` pins itself to the tab of its first result, so a later call
can't drift onto a different tab because you switched windows in the meantime. Bare CLI commands share one daemon-side pin instead: `switch` and `new` set it, tab-less commands keep acting on that tab, and `--tab` stays a one-shot override; several agents at once still need one session each. Methods return the
raw result dict and never raise on a failed action: check `success`, read `code` and `error`.

---

## Command line

```bash
agent-bridge snapshot                      # tree with refs; --full adds static text
agent-bridge snapshot --compact --max-nodes 50  # terse refs-only lines; 0 = unlimited
agent-bridge elements                      # interactive nodes with coordinates
agent-bridge click e5                      # ref, CSS selector or visible text
agent-bridge fill e1 "AI agents"
agent-bridge type "slow typing" --delay 30 # per-key events, for autocomplete widgets
agent-bridge key Enter
agent-bridge select e6 --label 日本語
agent-bridge upload e3 C:/tmp/spec.pdf    # WSL /mnt/<drive>/... paths translate automatically
agent-bridge wait --text Opened
agent-bridge wait --idle                   # no in-flight requests; ignores WebSockets
agent-bridge screenshot out.jpg --of e4
agent-bridge eval "document.title"         # prints the returned value (here: the page title)
agent-bridge console                       # console output, exceptions, dialogs
agent-bridge nav https://example.com
agent-bridge new https://example.com --group Agent
agent-bridge close --tab 1459
agent-bridge history search "quarterly report"  # search titles/URLs; --max-results, --start-time/--end-time
agent-bridge history delete https://example.com/page
agent-bridge group list                     # tab groups; --window-id filters
agent-bridge group move 1459 1460 --title Agent --color blue   # omit --group-id for a new group
agent-bridge group ungroup 1459
agent-bridge batch '[{"action":"click","target":"e5"},{"action":"sleep","ms":50},{"action":"fill","target":"e1","text":"spec"}]'
agent-bridge run steps.json --stop-on-error  # batch from a file holding one JSON array of steps
agent-bridge session start --name agent-a  # prints sessionToken=<uuid>; --new always mints
agent-bridge session list                  # named pins; prune drops closed-tab sessions
agent-bridge session status --session <uuid>
agent-bridge session stop --session <uuid>
agent-bridge click e5 --session <uuid>   # session pin; --tab is a one-shot override
agent-bridge click e5 --no-fallback      # disable the ref→text→scan→coords ladder
agent-bridge doctor                      # diagnose daemon, extension, token, pairing
agent-bridge logs --tail 50              # daemon log (--follow streams)
agent-bridge daemon stop                 # only if /status confirms bridge.pid; --force for a hung daemon
```

`--json` prints the raw result as a single line and sets the exit code: 0 on success, 1 when the
action failed, 2 when the daemon is unreachable, 3 on a usage error. `--no-highlight` turns off the
ring drawn around the element about to be acted on.

Each CLI call pays roughly 600 ms of Python startup. For anything repetitive use MCP, the Python
API, or `run` (one process for a whole step file).

---

## The presence pill and taking a tab back

While the agent works in a tab, a small pill at the top centre of the page names it
("Agent Working...", or a plain verb: Clicking, Typing, Navigating, Reading). The name comes
from the client — `--agent-name`, `$AGENT_BRIDGE_AGENT_NAME`, `Edge(agent=...)`, or the MCP
client's own name. The pill is how you take the tab back:

- Click the pill, press **Alt+Shift+B**, or just start typing and clicking in the page
  yourself: the agent pauses on that tab.
- Paused calls answer `user_takeover`. Tab metadata still reads; page content does not.
- Nothing resumes the agent over the API. Only you resume, from the pill, the extension
  popup's Pause/Resume controls, or the shortcut. The pause also clears when the session
  stops, the tab closes, or 30 minutes pass.
- The toolbar icon mirrors the state (green dot working, amber bars paused), the popup shows
  the same status line, and the desktop layer pauses from the popup the same way.

The tab itself says what the agent is doing: while the pill shows, the tab title reads
"Agent — activity" ("Sigil — Deploying the cache rule"), with the activity set by the agent
(`edge-bridge doing "..."`, MCP `edge_set_doing`) or falling back to the current verb. The
page's own title is restored exactly when the work ends, and a popup toggle turns the
decoration off.

The pill never gets in the agent's way: snapshots skip it, screenshots hide it, and an action
headed for the point under it fades it first.

## Spotlight: the agent can point

The pill says the agent is working in the window; Spotlight lets it point at one thing
inside the page. The agent picks an element (or raw coordinates) and a short label, and
the extension draws a gradient ring around it — or dims the page with the element lit,
or drops a dot on a chart or image. The label chip always shows which agent is speaking.

The pointing is deliberately constrained, because an agent that can write on any page
could also imitate one:

- Labels are plain text with a length cap. URLs and trust or urgency claims
  ("verified", "session expired", "re-enter your password") are rejected.
- Password, one-time-code and payment fields are never framed. The agent can point at
  the field's label or error text, or — with a fixed chip the extension writes itself —
  at the field. On banking, payment, password-manager and webmail sites Spotlight is
  off unless you allowlist the host in the popup.
- A highlight never blocks your input and never scrolls the page. Esc or the pill
  dismisses it, taking the tab back clears it, and it expires on its own timer.
- Every highlight is written to a local log in the extension (time, page, target,
  label, how it cleared; labelled ones keep a small capture). Nothing leaves the
  machine. Popup settings: Spotlight on/off, never dim, label duration, allowlist.

---

## Desktop (Windows)

```bash
pip install "agent-browser-bridge[desktop]"
```

The daemon drives the Windows desktop through the same token and port as the browser. An agent
takes a screenshot, reads it, acts with coordinates read off that image, then takes another
screenshot to confirm. OS file dialogs, installers, native applications and pages the extension
cannot attach to all become reachable.

```bash
agent-bridge desktop shot                  # writes <data dir>/shot.png, prints view/display/scale
agent-bridge desktop shot look.png --monitor 2 --region 100,80,400,120   # one part, for small text
agent-bridge desktop screen                # list displays (numbered left to right) without capturing
agent-bridge desktop click 640,360 --button right --count 2 --modifiers ctrl
agent-bridge desktop move 640,360          # reveal a hover state, then shot, then click
agent-bridge desktop drag 100,100 400,300
agent-bridge desktop drag 100,100 400,300 --through "200,50;300,150"   # one stroke through waypoints
agent-bridge desktop scroll down 3 --at 640,360
agent-bridge desktop window               # which window has the keyboard, before typing
agent-bridge desktop type "hello"
agent-bridge desktop key ctrl+s --repeat 2
agent-bridge desktop hold shift 2
agent-bridge desktop wait 1.5
agent-bridge desktop cursor                # where the pointer is, in both spaces
agent-bridge desktop notify "filling the form now" --seconds 5   # a notice on the overlay
agent-bridge desktop record start --name expense-claim --describe "file one expense"
agent-bridge desktop record stop           # writes <data dir>/recordings/expense-claim/SKILL.md
```

MCP tools: `desktop_shot`, `desktop_screen`, `desktop_cursor`, `desktop_window`, `desktop_click`,
`desktop_move`, `desktop_drag`, `desktop_scroll`, `desktop_type`, `desktop_key`, `desktop_hold`,
`desktop_notify`, `desktop_record`, `desktop_windows`, `desktop_focus`, `desktop_launch`,
`desktop_clipboard`. `desktop_shot` returns the image inline plus the coordinate
space and the foreground `window`. Python: `Edge().send("desktop_click", {"at": [640, 360]})`.

While a desktop action runs, a small strip in the top-right corner of the primary display says
so. It never takes focus and stays out of screenshots on Windows 10 2004 and later;
`EDGE_BRIDGE_NO_OVERLAY=1` turns it off. `desktop notify` puts an agent's own short notice there.

`desktop record` watches you instead of the agent: it keeps your clicks and keys, a screenshot
per click, and on stop writes a `SKILL.md` of numbered steps with the images, which an agent can
follow later with the same tools. The strip turns red for the whole recording and refuses to
start without the strip. The bridge's own injected input is left out, so an agent can keep
working while you demonstrate. Text composed through an IME never reaches a keyboard hook, so
Japanese or Chinese input is not captured; the recorder stops itself after 2000 events or 30
minutes.

Coordinates are **view pixels**: the pixel space of the last `shot` of that display, which is
scaled down to a 1280 long edge by default. The daemon scales them back up; never convert
yourself. A point outside the view is refused, not clamped. Every shot result carries `space`
(`view`, `display`, or `region`); a region shot is a crop with its own origin and says not to
click from it. Pass `--space display` to use real display pixels. Each display has its own view
starting at 0,0; `--monitor all` captures every display as one wide image for finding things,
then capture the one display before clicking.

Windows only: elsewhere every desktop action answers `desktop_unsupported`, and without Pillow
`desktop_unavailable`. Start the daemon from your own shell: one started by a scheduled task or
a service cannot move the cursor, and an elevated one cannot pair with Edge, though it still
drives unelevated desktop apps. `agent-bridge doctor` reports both halves.

---

## Security model

The trust boundary is your OS user account. Anything running as you can already read your files and
your browser profile, so the daemon doesn't try to defend against it.

- The daemon binds `127.0.0.1` only, and checks the `Host` header against the loopback names so a
  DNS rebinding attempt gets a 421 rather than a command.
- `/exec` requires the token written to the data directory at first start, mode 0600 on POSIX.
  A request carrying an `Origin` or `Sec-Fetch-*` header is refused outright, so a page you are
  browsing can't reach the daemon even if it guesses the token.
- `/ws` requires an `Origin` beginning `chrome-extension://`, which keeps stray local clients off
  the extension channel, though a local process could forge that header. Pairing is therefore on by
  default: paste the token into the extension popup once, and unpaired sockets are rejected. The
  extension answers the daemon's challenge with an HMAC proof, so the token itself never crosses
  the wire. `agent-bridge daemon start --no-pairing` turns pairing off (legacy mode, for
  pre-pairing extensions); any local process can then impersonate the extension.
- WebSocket frames above 16 MB close the connection, and the socket carries a read timeout, so a
  local client can't make the daemon buffer without bound or pin a worker thread forever.
- Nothing leaves the machine: no telemetry, no outbound requests of any kind.

`desktop record` installs keyboard and mouse hooks for as long as it runs, so everything you
type, passwords included, lands in `events.jsonl` and, as `Type "..."` steps, in `SKILL.md` in
your data directory. It starts only on an explicit `record start`, the red strip stays up until
`record stop` (an agent's notices appear inside that red strip), and nothing is uploaded.
Scrub the skill before sharing it and delete the folder when it has served its purpose.

`eval` runs arbitrary JavaScript in the page with your session. It's there on purpose, and it's
the reason to think about which agent you hand this to. Actions that destroy state need an explicit
tab id: `tab_close` without one is an error rather than a guess.

The extension asks for `debugger`, which is what makes input trusted and screenshots possible.
While it is attached, Edge shows its "is debugging this browser" bar under a Chromium policy
no extension can dismiss.

---

## Measured benchmarks

Against live Edge tabs, from `tests/e2e/test_benchmark.py`. These are one machine's numbers;
the timings move with the host, so the suite treats them as advisory and gates on the
correctness assertions instead.

| Gate | What | Conditions | Result |
| :--- | :--- | :--- | :--- |
| BM-01 | WebSocket latency | 200 sequential calls | P50 9.09 ms, P95 14.35 ms |
| BM-02 | Action batching | 50 ops batched against sequential | 7.9x, 140 ms against 1103 ms |
| BM-03 | Native click burst | 100 rapid CDP clicks | 100/100 with `isTrusted: true` |
| BM-04 | Typing integrity | 55 chars of Unicode, symbols and Japanese | byte-exact in 216 ms |
| BM-05 | CSS `:hover` cascade | multi-tier pure CSS dropdown | `sub1` then `sub2` opened, target clicked |
| BM-06 | CDP mouse drag | 300 px over 15 steps | dropped in 612 ms |
| BM-07 | DOM scanner | 3,000 synthetic elements | 2,253 interactive found in 134.8 ms |
| BM-08 | Screenshot | viewport capture and base64 decode | 111.2 ms average, 99.8 KB |
| BM-09 | Tab query | open tabs and active tab id | 12 tabs in 11.9 ms |

```bash
python -m pytest tests/e2e/test_benchmark.py -q -s
```

---

## Development

```bash
python -m pytest -q -m "not e2e"   # hermetic, no browser needed
python -m pytest -q -m e2e         # drives a real Edge
python scripts/build_extension.py  # syncs the manifest version, zips to dist/
```

The hermetic suite runs a real daemon against a fake extension over a real WebSocket, so it covers
the wire protocol without Edge installed. CI runs both suites on Windows, Linux and macOS, with
the E2E suite driving a real Edge on each OS. Releases are automated, see
[`docs/release.md`](docs/release.md).

---

## Support

Built by Shanewas Ahmed. If it saves you time, sponsorship funds keeping the CDP handlers current
with Chromium releases:

- [GitHub Sponsors](https://github.com/sponsors/shanewas)

---

## License

MIT. See [LICENSE](LICENSE).
