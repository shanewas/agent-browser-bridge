# Agent Browser Bridge

<!-- mcp-name: io.github.shanewas/agent-browser-bridge -->

[![PyPI - Version](https://img.shields.io/pypi/v/agent-browser-bridge?color=0078D4&logo=pypi&logoColor=white&label=PyPI)](https://pypi.org/project/agent-browser-bridge/)
[![Edge Add-ons](https://img.shields.io/badge/Edge%20Add--ons-store-0078D4?logo=microsoftedge&logoColor=white)](https://microsoftedge.microsoft.com/addons/detail/agent-browser-bridge/dfkieodkfepoidihjapiggpjmfapanpd)
[![Chrome Web Store](https://img.shields.io/badge/Chrome%20Web%20Store-store-4285F4?logo=googlechrome&logoColor=white&label=Chrome%20Web%20Store)](https://chromewebstore.google.com/detail/lknjdleggnheadkkjfngphdbcglalmmg)
[![GitHub Release](https://img.shields.io/github/v/release/shanewas/agent-browser-bridge?color=2ea44f&logo=github&label=Release)](https://github.com/shanewas/agent-browser-bridge/releases/latest)
[![shanewas/agent-browser-bridge MCP server](https://glama.ai/mcp/servers/shanewas/agent-browser-bridge/badges/score.svg)](https://glama.ai/mcp/servers/shanewas/agent-browser-bridge)
[![PyPI - Python Version](https://img.shields.io/pypi/pyversions/agent-browser-bridge?color=3776AB&logo=python&logoColor=white)](https://pypi.org/project/agent-browser-bridge/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](https://github.com/shanewas/agent-browser-bridge/blob/main/LICENSE)
[![Plus](https://img.shields.io/badge/Plus-early--access%20builds-FF7A00)](https://bridge.shanewas.com)

Agent Browser Bridge lets an AI assistant use the browser you already have open. It works in your real tabs, with your logins already in place, instead of opening a fresh browser that starts signed out of everything.

It has two parts: a browser extension, and a Python package that runs a small background program (the daemon) on your computer. Your AI tool talks to the daemon, the daemon talks to the extension, and the extension works in your tabs. Nothing runs in the cloud, and nothing leaves your machine.

Tested on Microsoft Edge. The extension is standard MV3 and is also published on the Chrome Web Store; other Chromium browsers may work but are not tested.

## Start here

1. **Install the extension** from the [Microsoft Edge Add-ons store](https://microsoftedge.microsoft.com/addons/detail/agent-browser-bridge/dfkieodkfepoidihjapiggpjmfapanpd) or the [Chrome Web Store](https://chromewebstore.google.com/detail/lknjdleggnheadkkjfngphdbcglalmmg).
2. **Install the package:**

   ```bash
   pip install agent-browser-bridge
   ```

   You need Python 3.10 or newer, and there are no other packages to install.
3. **Connect your AI tool:**

   ```bash
   agent-bridge setup
   ```

   This registers the built-in MCP server with the AI tools it finds on your machine. MCP is the standard plug that AI tools use to reach outside tools. Your config files are backed up before anything changes.
4. **Check that it works:**

   ```bash
   agent-bridge doctor
   ```

   One line per part: daemon, extension, pairing. If something is missing, the line says what and how to fix it. If the extension popup asks for a pairing token, paste the one `doctor` shows.

On Windows, if `agent-bridge` is not recognised after install, run the same commands as `py -m agent_browser_bridge doctor` (and so on), or run `py -m agent_browser_bridge setup --fix-path` once and reopen the terminal.

## How a session runs

Your assistant reads the page as a snapshot: a plain list of the buttons, fields and text on the page, each item carrying a short label such as `e5`. It acts on those labels, so `click e5` presses the button it named in the list rather than guessing from the screen. If the page has changed since the snapshot, the action fails with a clear error instead of clicking the wrong thing.

You watch the work in the tab itself. A small pill at the top of the page names the agent and says what it is doing ("Deploying the cache rule", or a plain verb: Clicking, Typing, Reading), and the tab title shows the same line.

## You stay in control

- Click the pill, press **Alt+Shift+B**, or start typing in the page yourself: the agent pauses on that tab.
- Only you can resume it, from the pill or the extension popup. Nothing in the API can resume over you.
- Passwords are masked in snapshots. The agent can never point at or label password, one-time-code or payment fields, and pointing is off by default on banking, payment, password-manager and webmail sites.

## Three ways to drive it

**Ask your AI tool.** After `agent-bridge setup`, the tools are simply there in your AI client, and you ask in plain words ("book the usual train for Friday"). The full tool list is in the Tools section at the bottom.

**Command line.** The same actions, from a terminal:

```bash
agent-bridge snapshot          # the page as a list, with labels
agent-bridge click e5          # press the labelled item
agent-bridge fill e1 "spec"    # type into a labelled field
agent-bridge wait --text Done  # wait until the page shows a word
agent-bridge doctor            # check every part
```

**Python.** The same actions again, as a library:

```python
from agent_browser_bridge import Edge

with Edge() as browser:
    snap = browser.snapshot()
    print(snap["text"])

    browser.fill("e1", "spec")
    browser.click("e5")
    browser.wait(text="Opened")
```

The daemon starts by itself the first time a command or a tool call needs it. [`docs/agent-guide.md`](docs/agent-guide.md) is the longer guide, written for the agent rather than for you.

## Desktop control (Windows, optional)

```bash
pip install "agent-browser-bridge[desktop]"
```

With the extra installed, the same daemon can also work outside the browser: screenshots, mouse and keyboard for native apps, installers and system dialogs that an extension cannot reach. It can also record you doing a task, one screenshot per click, and write the steps into a file that an agent can follow later. Anything you type while recording is saved in that file, passwords included, so delete the recording folder when it has served its purpose.

## Private by design

- The daemon listens on 127.0.0.1 only, which means this computer and nothing else. A pairing token, pasted into the extension popup once, keeps other local programs from impersonating the extension.
- No accounts, no tracking, no telemetry, and no browsing-history collection.
- One tool (`eval`) runs JavaScript in the page with your session. It is there on purpose. Hand the bridge only to agents you trust.

## Upgrading from Edge Agent Bridge

`pip install -U edge-agent-bridge` moves an existing install over to `agent-browser-bridge` and keeps the old command names working, on the same port, the same data folder and the same settings. After that, upgrade the new name directly: `pip install -U agent-browser-bridge`.

## Development

```bash
python -m pytest -q -m "not e2e"   # hermetic, no browser needed
python -m pytest -q -m e2e         # drives a real Edge
python scripts/build_extension.py  # syncs the manifest version, zips to dist/
```

Measured on one machine against live Edge tabs: 9 ms median call latency, 100 of 100 clicks landed as trusted input, and a 50-step batch ran 7.9 times faster than the same steps one by one. The full table is in `tests/e2e/test_benchmark.py`.

## Plus

agent-browser-bridge Plus is the early-access edition: versioned builds of the Python package and the browser extension, delivered before each public release, with priority response on GitHub issues and an optional listing in [SUPPORTERS.md](SUPPORTERS.md). One-time purchase, $3/$5/$10: https://bridge.shanewas.com

## Need this for your own API?

agent-browser-bridge is free and stays free. If you want the same idea pointed at your own system, I build read-only MCP servers as fixed-price packages: Claude or Cursor gets typed tools to look things up in your API, and nothing in the package can create, change, or delete your data.

Starter is $100 for one API and up to five tools. Your keys stay in your own config, and I don't keep copies of your keys or your data.

Details and ordering: https://www.upwork.com/services/product/development-it-i-will-build-a-custom-mcp-server-for-your-ai-tools-and-data-2131639464576461890

Not sure it fits? Open an issue here with your API docs link and five questions your team asks often, and I'll tell you plainly.

## License

MIT. See [LICENSE](LICENSE).

---

## Tools

The MCP server exposes 55 tools. Browser tools carry the `edge_` prefix; desktop tools carry the `desktop_` prefix and are Windows only. The command line covers the same ground: run `agent-bridge <command> --help` for any command, and `--json` on any call prints the raw result and sets the exit code (0 success, 1 the action failed, 2 the daemon is unreachable, 3 a usage error).

### Browser tools (`edge_*`) — 38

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
| `edge_group_ungroup` | Remove tabs from their group(s). |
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
| `edge_set_doing` | Set the activity label the tab title shows while the agent works. |
| `edge_snapshot` | Take a semantic accessibility snapshot with element roles, names and reference IDs. |
| `edge_spotlight` | Point at one element in the page, with a ring and a short label, so the user sees what the agent means. |
| `edge_spotlight_clear` | Clear the Spotlight highlight on the tab. |
| `edge_spotlight_status` | Whether a Spotlight highlight is showing on the tab, and if it ended, why. |
| `edge_status` | Get status of the daemon, extension connection, and open tabs. |
| `edge_tab_close` | Close a specific tab. |
| `edge_tab_new` | Open a new tab with the given URL and re-pin session to it. |
| `edge_tab_switch` | Switch active tab and re-pin the session to it. |
| `edge_tabs` | List all open tabs across all Edge windows. |
| `edge_text` | Read text content of an element. |
| `edge_type` | Type text character-by-character with realistic key events. |
| `edge_upload` | Upload file(s) to a file input. |
| `edge_wait` | Wait for a condition: text, selector, ref, url regex, load, or network idle. |

### Desktop tools (`desktop_*`) — 17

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
| `desktop_notify` | Show a short notice on the on-screen overlay for the person at the keyboard. |
| `desktop_record` | Record the person's own clicks and keys (a screenshot per click) into a recordings folder. |
| `desktop_screen` | List the displays (numbered from 1, left to right) and the current coordinate space without capturing. |
| `desktop_scroll` | Scroll the surface under the pointer, or under 'at'. |
| `desktop_shot` | Capture a display and return the image plus its coordinate space (view, display, scale, monitor). |
| `desktop_type` | Type literal text at the keyboard focus, as Unicode, independent of the keyboard layout. |
| `desktop_window` | The foreground window (title, pid, process) without capturing. |
| `desktop_windows` | List the open windows with their title, pid, process, rect, minimized and foreground state. |
