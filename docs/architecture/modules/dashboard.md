# Terminal dashboard

The dashboard is the screen a person opens with `streamrag tui`. It holds no graph: it asks the project's daemon for
its state once a second and draws four tabs (Map, Hotspots, Risks, Live). Three things depend on this module today:
the daemon imports its summary function, `streamrag status` and `streamrag doctor` print from the same summary, and
`doctor` asks it whether Sculta is installed.

Terms used on this page:

- **Summary**: one JSON-ready dictionary that describes the whole graph for a person: files, links between files,
  the most-called symbols, cycles and unused code.
- **Feed**: the list of recent events (tool calls and edits) that the Live tab shows.
- **Revision**: the daemon's counter of graph changes. The dashboard sends the last revision it drew, and the daemon
  sends the summary again only when the number differs.
- **Sculta**: an external 3D modelling program. Today the map uses it when it is installed.

| File | Lines | What it holds today |
|---|---|---|
| `streamrag/tui/__init__.py` | 1 | A docstring only |
| `streamrag/tui/data.py` | 87 | `summarize`: builds the summary. Runs inside the daemon |
| `streamrag/tui/layout.py` | 82 | Places files in 3D with a force layout; palette and group colours |
| `streamrag/tui/scene.py` | 137 | Draws the map: through a Sculta subprocess, or with a built-in renderer |
| `streamrag/tui/png.py` | 59 | Reads the PNG that Sculta writes; defines the `Image` and `Pixel` types |
| `streamrag/tui/picture.py` | 72 | Turns an image into terminal characters, 2×2 pixels per cell |
| `streamrag/tui/views.py` | 156 | Pure functions from state to what each tab shows |
| `streamrag/tui/app.py` | 233 | Threads, polling, keys and the screen loop |
| `streamrag/daemon.py:724-759` | 36 | The daemon side: the feed and the `dashboard` command |
| `streamrag/cli.py:32-85,114-142` | | `tui`, `split`, `status` and `doctor`, which call into this module |

The figure shows the target design, which is not built. Today's code is described under [Today](#today).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/m-dashboard-dark.webp">
  <img alt="The target design. The daemon owns the graph and feeds two things on its own side: overview.py, which builds the summary with schema 1 and at most 160 files, and a feed of numbered events. On the client side a poll thread only fetches them with a cursor, a painter thread does layout and the one renderer, and the dashboard screen shows the result. A crossed-out box marks what is removed: the Sculta path and png.py." src="../figures/m-dashboard-light.webp">
</picture>

## Today

### Starting

1. `streamrag tui [path]` calls `tui.app.run` (`streamrag/cli.py:32-35`). `streamrag` with no command does the same
   (`streamrag/cli.py:161-162`). `streamrag split` opens that command in a tmux pane, or prints it when not inside
   tmux (`streamrag/cli.py:38-47`).
2. `run` refuses to start without a terminal on both stdin and stdout: it prints one line and returns 2
   (`streamrag/tui/app.py:226-229`).
3. `Dashboard.__init__` starts the map thread, `MapPainter` (`streamrag/tui/app.py:81-82`). `Dashboard.run` starts
   the poll thread, puts the terminal in cbreak mode and opens a `rich` live display on the alternate screen
   (`streamrag/tui/app.py:195-200`).

### Polling the daemon

4. The poll thread sends `{"cmd": "dashboard", "revision": <last revision drawn or null>}` with a 20 s timeout, then
   waits 1.0 s (`streamrag/tui/app.py:25,91-92,101`). The request goes through `daemon_client.send_request`, one JSON
   line each way over the project's Unix socket (`streamrag/daemon_client.py:107-151`).
5. Every request, a poll included, updates the daemon's `_last_request` time (`streamrag/daemon.py:1794`). The idle
   exit compares that time with a limit of 3,600 s (`streamrag/daemon.py:75,672-678`). An open dashboard therefore
   keeps its daemon alive.
6. The daemon runs `handle_dashboard` directly on its event loop: `_handle_client` calls `dispatch`, which calls the
   handler with no thread in between (`streamrag/daemon.py:1780,1797`).
7. `handle_dashboard` builds the reply `{"status": <ping fields>, "activity": <the whole feed>}`
   (`streamrag/daemon.py:751-752`). The ping fields are `alive`, `nodes`, `edges`, `revision`, `instance`,
   `indexing`, `indexed`, `total`, `skipped_by_cap` and `too_broad` (`streamrag/daemon.py:711-722`).
8. It adds `summary` only when the client's revision differs from the daemon's and no index is running
   (`streamrag/daemon.py:753`). The summary is cached as `(revision, dict)` and rebuilt only when the cached revision
   differs (`streamrag/daemon.py:261,754-757`). The import of `streamrag.tui.data` happens inside the handler
   (`streamrag/daemon.py:755`).
9. When the reply is missing or has no `status` key, the poll thread clears its state and calls `ensure_daemon`
   (`streamrag/tui/app.py:93-95`). Otherwise it stores status and feed, and when a summary came it stores the
   summary, remembers `status["revision"]`, and calls `painter.show` (`streamrag/tui/app.py:97-100`).

### Building the summary (inside the daemon)

10. `summarize` walks all nodes once and counts functions and classes per file (`streamrag/tui/data.py:19-23`). It
    walks all links once: a link between two files adds the target file to the source file's set, and a `calls` link
    records the caller of its target (`streamrag/tui/data.py:24-31`).
11. A file's `dependents` is the number of files that link to it (`streamrag/tui/data.py:33`). Files with at least
    one link in either direction are ranked, cut to `MAX_FILES = 400`, then sorted by dependents
    (`streamrag/tui/data.py:10,34-36`).
12. Each shown file gets a group: its first two folder levels, or, when one folder holds more than 60% of the files,
    "near" one of the 7 most depended-on files that it is linked with. A file linked with none of the 7 keeps its
    folder (`streamrag/tui/data.py:55-77`).
13. The result has eight keys: `project`, `files`, `links`, `hubs`, `cycles`, `unused`, `counts` and `languages`
    (`streamrag/tui/data.py:39-52`). `hubs`, `cycles` and `unused` are each cut to `MAX_ROWS = 60`
    (`streamrag/tui/data.py:11,46-48,82`). `cycles` and `unused` call `graph.find_cycles()` and
    `graph.find_dead_code()` on every build (`streamrag/tui/data.py:46-48`).

### Recording the feed (inside the daemon)

14. The feed is a ring of 100 events in memory (`streamrag/daemon.py:260`). `_record` stamps each event with the
    current time (`streamrag/daemon.py:738-740`).
15. A tool call adds `{kind: "query", tool, about, ms}`. `about` is every non-empty string argument joined with
    commas, with no length limit. `ms` is measured around the tool call only (`streamrag/daemon.py:729-735`); the
    catch-up with disk runs before `dispatch` and is not counted (`streamrag/daemon.py:1796-1797`).
16. A request that carries `source: "dashboard"` adds no event (`streamrag/daemon.py:732`).
17. An edit adds `{kind: "edit", about: <path>, added, removed, changed}`, counted from the operation types. It adds
    nothing while the index is running, and nothing when the change produced no operation other than `propagation`
    ones (`streamrag/daemon.py:742-747`). The two callers are
    `streamrag/daemon.py:546` and `streamrag/daemon.py:927`. The two places that remove a deleted file record no event
    (`streamrag/daemon.py:611-613,1663-1665`).

### Drawing the map

18. `painter.show` runs the force layout on the poll thread, because the poll thread calls it
    (`streamrag/tui/app.py:42-45,100`). The layout is 60 steps of all-pairs repulsion in plain Python over every
    file in the summary (`streamrag/tui/layout.py:29-59`).
19. The map thread wakes every 0.12 s (`streamrag/tui/app.py:26,50`). It does nothing while the Map tab is hidden
    or the map area is under 8 cells on a side (`streamrag/tui/app.py:52,183`). Otherwise it renders one frame per wake-up, 72 frames
    per full turn, and caches the text of each frame for the current revision and screen area
    (`streamrag/tui/app.py:24,54-65`). A new revision or a resize empties the cache (`streamrag/tui/app.py:54-55`).
20. `scene.render` looks for Sculta on every frame it renders. `find_sculta` reads `STREAMRAG_SCULTA`, takes `sculta` as the
    default, and treats the value `off` as "do not use it" (`streamrag/tui/scene.py:25-28,131`).
21. With Sculta, one frame is one subprocess: a script is written to a temporary folder, `sculta eval` renders a PNG
    with a 10 s timeout, `png.decode` reads it, and `_without_background` blanks the backdrop and a fixed 40×24
    pixel label area (`streamrag/tui/scene.py:22,64-86`). On `OSError`, `ValueError` or `SubprocessError` the frame
    falls back to the built-in renderer with no message (`streamrag/tui/scene.py:133-137`).
22. The built-in renderer draws the same scene as shaded discs and lines, with the camera angle copied by hand into
    two constants (`streamrag/tui/scene.py:21,89-125`).
23. Both renderers draw at most `MAX_BALLS = 160` files and `MAX_TUBES = 260` links
    (`streamrag/tui/scene.py:18-19,38,52,92,107`).
24. `picture.to_text` turns the image into quadrant characters (`streamrag/tui/picture.py:55-72`).

### Screen and keys

25. The UI thread waits up to 0.12 s for a key, handles it, then redraws the whole screen
    (`streamrag/tui/app.py:201-205`).
26. Keys: `q` or Ctrl-C quits, `1` to `4` and Tab change tab, `/` opens the search box, space stops or starts the
    spin, the up and down arrows or `j`/`k` scroll, Esc closes an answer or the search box
    (`streamrag/tui/app.py:115-149,206-207`).
27. Enter in the search box calls `search` on the UI thread. It sends `call_tool` for `get_callers` with
    `source: "dashboard"` and a 20 s timeout (`streamrag/tui/app.py:103-111,140-142`).
28. The header shows `connecting`, `indexing n/total` or `live`, then the counts of files, symbols and links
    (`streamrag/tui/views.py:25-39`).
29. On exit the saved terminal settings are restored in a `finally` block (`streamrag/tui/app.py:206-210`). When
    `find_sculta` returns `None` (Sculta is not installed, or the setting is `off`), a tip to install it is printed
    after every session (`streamrag/tui/app.py:231-232`).

### `status` and `doctor`

30. `_dashboard_data` starts the daemon, then sends `{"cmd": "dashboard"}` with a 20 s timeout, waiting 0.1 s
    between tries, until a reply contains `summary` or 120 s have passed (`streamrag/cli.py:17,50-60`).
31. `status` prints a text digest of the summary; `status --json` prints the summary dictionary as it is
    (`streamrag/cli.py:63-85`).
32. `doctor` uses the same call for its "Index" line and `find_sculta` for its "3D map" line
    (`streamrag/cli.py:116,130-132,140-141`).

## Contracts

What other code relies on today.

| Contract | Detail | Where |
|---|---|---|
| The `dashboard` command | Request `{"cmd": "dashboard", "revision": int or null}`. Reply `{"status", "activity"}` plus `summary` when the revision differs and no index is running | `streamrag/daemon.py:749-759,1740` |
| The summary dictionary | Keys `project`, `files[{path, symbols, dependents, imports, test, group}]`, `links[(source index, target index)]`, `hubs[{name, file, line, callers, files}]`, `cycles`, `unused[{name, file, line}]`, `counts{files, symbols, links}`, `languages`. It has no version field. `status --json` prints it unchanged, so it is already a public format | `streamrag/tui/data.py:39-52,85-86`; `streamrag/cli.py:71` |
| Feed events | `query` events carry `tool`, `about`, `ms`; every other kind is read as an edit with `added`, `removed`, `changed`. All carry `time` | `streamrag/daemon.py:733-735,740,745-747`; `streamrag/tui/views.py:128-135` |
| `source: "dashboard"` | A `call_tool` request with this field leaves no event in the feed | `streamrag/daemon.py:732`; `streamrag/tui/app.py:108` |
| `status["revision"]` | The change token the client echoes back | `streamrag/tui/app.py:91,99`; `streamrag/daemon.py:715,753` |
| `tui.app.run(project_path) -> int` | Called by the CLI; returns the exit code | `streamrag/cli.py:34-35`; `streamrag/tui/app.py:223-233` |
| `scene.find_sculta()` | Called by `doctor` | `streamrag/cli.py:116,140` |
| `STREAMRAG_SCULTA` | Program name or path; `off` disables Sculta | `streamrag/tui/scene.py:27-28` |
| Sculta's command line and output | `eval --no-strict --scene --render <png> --view iso --size <n>`; an 8-bit RGB PNG whose backdrop is constant along each row | `streamrag/tui/scene.py:64-72,82-83`; `streamrag/tui/png.py:48-49` |
| Graph methods used | `get_all_nodes`, `get_all_edges`, `get_node`, `find_cycles`, `find_dead_code`, `edge_count`, and `models._is_test_file` | `streamrag/tui/data.py:8,19,24-25,42,46-50` |
| `rich` | A base dependency; `picture.py`, `views.py` and `app.py` import it. `data.py`, `layout.py`, `scene.py` and `png.py` do not | `pyproject.toml:24`; `streamrag/tui/picture.py:5-6`; `streamrag/tui/views.py:6-11`; `streamrag/tui/app.py:13-16` |

Invariants:

- The dashboard never reads the graph or the state file; everything arrives over the socket
  (`streamrag/tui/app.py:1,18`).
- Every sort in `summarize` and in the layout has a tie-break on path, id or group name
  (`streamrag/tui/data.py:34,36,68,82`; `streamrag/tui/layout.py:18,33`). The layout uses no random numbers
  (`streamrag/tui/layout.py:22-59`), and a test holds two runs equal (`tests/test_tui.py:66-68`). The order of
  `cycles` and `unused` is the order the graph returns them in (`streamrag/tui/data.py:46-48`).

## Failure behaviour

| Situation | Today | Target |
|---|---|---|
| No daemon is reachable | `send_request` returns `None`; the header shows `connecting`; the poll thread calls `ensure_daemon` every second (`streamrag/daemon_client.py:118-119,148-149`; `streamrag/tui/app.py:93-95`; `streamrag/tui/views.py:30-31`) | `streamrag/ipc.py` returns the typed outcome `Unreachable`, and `ipc.ensure_daemon` starts the daemon under the one version rule (D-06) |
| The daemon answers with an error | `dispatch` returns `{"error": ...}`; the reply has no `status`, so the screen stays on `connecting` with no message and `ensure_daemon` runs again each second (`streamrag/daemon.py:1776-1783`; `streamrag/tui/app.py:93-95`) | The dashboard prints the error reply as it is (D-06); an `{ok: false}` reply is drawn as text (D-40) |
| The daemon is busy and does not answer in time | After 20 s `send_request` returns `None`, which the screen shows as `connecting` (`streamrag/daemon_client.py:135,148-149`; `streamrag/tui/app.py:91-95`; `streamrag/tui/views.py:30-31`) | The client reports `timeout` with "daemon busy", never "not running" (D-10) |
| The first index is running | The summary is withheld; the header shows `indexing n/total` and the Map, Hotspots and Risks tabs show "Reading the project…" (`streamrag/daemon.py:753`; `streamrag/tui/views.py:32-33`; `streamrag/tui/app.py:160-161`) | The summary stays withheld while indexing; clients read `state` from ping (D-05) |
| `status` or `doctor` during an index longer than 120 s | `status` prints "The StreamRAG daemon did not start"; `doctor` prints "daemon did not answer" (`streamrag/cli.py:17,54-60,67-68,131-132`) | They print `indexing n of m`, polling once per second with no failure deadline; `status --json` returns at once with a null summary. "Not running" appears only when starting the daemon fails (D-05) |
| Sculta writes a PNG that `png.decode` cannot read | A short header raises `struct.error`, bad or missing compressed data raises `zlib.error`, and too few pixel bytes raise `IndexError` (each tested by calling `png.decode`). None of the three is an `OSError`, `ValueError` or `SubprocessError`, which are all that `render` catches. `MapPainter.run` has no handler, so the map thread ends (`streamrag/tui/png.py:47,53,57`; `streamrag/tui/scene.py:135`; `streamrag/tui/app.py:47-65`) | The Sculta path and `png.py` are deleted (D-40) |
| Sculta fails or hangs | Each frame tries Sculta again, waits up to 10 s, then falls back silently (`streamrag/tui/scene.py:22,84,131-137`) | The built-in renderer is the only renderer (D-40) |
| Any other exception while drawing a frame | The map thread ends; the screen keeps the last frame or "Drawing the map…" (`streamrag/tui/app.py:47-65,176`) | The painter loop catches every exception, publishes one error line in the header and keeps running (D-40) |
| An exception in the poll loop | The poll thread has no handler and ends; status and feed stop changing (`streamrag/tui/app.py:87-101`) | The poll loop catches every exception and publishes one error line in the header (D-40) |
| A feed event of an unknown kind | `activity_line` reads `event["added"]` for any kind that is not `query` and raises `KeyError` (tested with a `delete` event). It is called when the Live tab draws that row; the exception then leaves the screen loop and the dashboard exits (`streamrag/tui/views.py:133-134,146-147`; `streamrag/tui/app.py:158-160,205-210`) | An unknown kind is drawn generically (D-40) |
| A search while the daemon is slow | The UI thread blocks for up to 20 s; no key is read and nothing is redrawn (`streamrag/tui/app.py:107-109,142,203`) | Search runs on a worker thread with an "asking" state (D-40) |
| The project is the home folder, or the file cap was hit | The daemon sends `too_broad` and `skipped_by_cap`; the header ignores both. For the home folder no file is indexed, so the body says "No linked source files here yet."; after the cap the map is drawn from the files that were indexed, with no sign that others were left out (`streamrag/daemon.py:444-451,479-482,720-721`; `streamrag/tui/views.py:25-39`; `streamrag/tui/app.py:162-163`) | Both are shown as header warnings (D-06) |
| The daemon is an older or newer version than the dashboard | Ping carries no version, so nothing is checked (`streamrag/daemon.py:711-722`) | `ipc.ensure_daemon` applies the version rule; a mismatch is reported as `version_mismatch` (D-06) |
| SIGTERM or SIGHUP reaches the dashboard | No handler is installed; only an exception or Ctrl-C reaches the `finally` block that restores the terminal (`streamrag/tui/app.py:206-210`) | SIGTERM and SIGHUP restore the terminal (D-40) |
| The dashboard stays open for hours | Each poll resets the idle timer, so the daemon never exits (`streamrag/daemon.py:676,1794`) | The same, and the guide says so (D-40) |

## Problems

Severity: high stops the feature for the session or delays agents; medium gives a wrong message or a long wait;
low is a wrong detail.

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| A PNG that fails to decode ends the map thread for the session | `streamrag/tui/png.py:47,53,57`; `streamrag/tui/scene.py:135`; `streamrag/tui/app.py:47-65` | High | D-40 |
| The summary is built on the daemon's event loop after every revision change while a dashboard is open, and tool calls wait behind it | `streamrag/daemon.py:753-757,1780,1797` | High | D-10 |
| `status` and `doctor` report a dead daemon when the first index takes longer than 120 s | `streamrag/cli.py:17,54-60,67-68,131-132`; `streamrag/daemon.py:753` | Medium | D-05 |
| Search blocks the UI thread for up to 20 s | `streamrag/tui/app.py:107-109,142,203` | Medium | D-40 |
| The layout runs over up to 400 files although 160 are drawn, on the poll thread, so status and feed stop while it runs | `streamrag/tui/data.py:10`; `streamrag/tui/scene.py:18`; `streamrag/tui/layout.py:37-48`; `streamrag/tui/app.py:44,100` | Medium | D-40 |
| Sculta costs one subprocess per frame, 72 frames per revision and per resize; a broken Sculta is tried again for every frame; the fallback leaves no trace | `streamrag/tui/app.py:24,54-63`; `streamrag/tui/scene.py:22,81-84,131-137` | Medium | D-40 |
| An unknown feed kind raises `KeyError` and closes the dashboard when the Live tab draws it | `streamrag/tui/views.py:133-134,146-147`; `streamrag/tui/app.py:158-160,205` | Medium | D-40 |
| No test covers `handle_dashboard`, the feed, the poll loop or the painter loop; the test file replaces `MapPainter.start` with a no-op and its docstring claims the daemon feed | `tests/test_tui.py:1,41`; `tests/test_cli.py:19,27` | Medium | D-40 |
| The Sculta test runs only when Sculta is installed: its second parameter is `find_sculta()`, which is `None` otherwise | `tests/test_tui.py:56-58` | Medium | D-40 |
| An error reply leaves the screen on `connecting` with no message | `streamrag/daemon.py:1776-1783`; `streamrag/tui/app.py:93-95` | Low | D-06 |
| `too_broad` and `skipped_by_cap` are sent and never shown | `streamrag/daemon.py:720-721`; `streamrag/tui/views.py:25-39` | Low | D-06 |
| The links that get drawn are the first 260 in index order, both directions of a pair included, so a pair uses two tubes and low-ranked files get none | `streamrag/tui/data.py:44`; `streamrag/tui/scene.py:52,107` | Low | D-40 |
| The legend counts groups over all files sent, not over the 160 drawn | `streamrag/tui/views.py:72-79`; `streamrag/tui/scene.py:38,40` | Low | D-40 |
| `files[].symbols`, `files[].imports` and `files[].test` are sent and read by no code in `streamrag/tui` or `streamrag/cli.py` | `streamrag/tui/data.py:41-43` | Low | D-40 |
| `ms` in a `query` event leaves out the catch-up with disk | `streamrag/daemon.py:729-735,1796-1797` | Low | D-40 |
| Removing a deleted file adds no event to the feed | `streamrag/daemon.py:611-613,1663-1665,742-747` | Low | D-40 |
| The whole feed, up to 100 events, is sent on every poll, and `about` has no length limit | `streamrag/daemon.py:260,734,752` | Low | D-40 |
| SIGTERM and SIGHUP leave the terminal in cbreak mode on the alternate screen | `streamrag/tui/app.py:196-210` | Low | D-40 |
| `_without_background` depends on Sculta's backdrop and label geometry, and the built-in camera is two hand-copied constants | `streamrag/tui/scene.py:21,64-72,97-102` | Low | D-40 |
| The daemon imports from the UI package, and that code also feeds `status`, `status --json` and `doctor` | `streamrag/tui/data.py:1`; `streamrag/daemon.py:755`; `streamrag/cli.py:50-60` | Low | D-40 |
| Nothing says that an open dashboard keeps the daemon alive; the guide says "an hour after the last request" | `streamrag/daemon.py:676,1794`; `docs/architecture/README.md:24` | Low | D-40 |
| The Sculta setting is documented as a path only, and the code names a GitHub repository where the README names an npm package | `SETUP.md:23`; `streamrag/tui/scene.py:3,26-28`; `README.md:79-80` | Low | D-40 |
| `cycles` and `unused` are computed again from nothing for each summary | `streamrag/tui/data.py:46-48` | Low | D-35 |

## Target design

Nothing in this section is built. Every file marked "new" does not exist today.

### Files

| File | Target | Decision |
|---|---|---|
| `streamrag/overview.py` | New, on the daemon side. Holds the summary code moved from `tui/data.py` and owns the one file limit | D-40 |
| `streamrag/tui/data.py` | Gone: its code moves to `streamrag/overview.py` | D-40 |
| `streamrag/tui/png.py` | Deleted | D-40 |
| `streamrag/tui/scene.py` | Keeps the built-in renderer, which is the only renderer. The Sculta subprocess path and `_without_background` are deleted | D-40 |
| `streamrag/tui/` as a whole | Client code only | D-40 |
| `streamrag/daemon/journal.py` | New, in the new package `streamrag/daemon/` that replaces `streamrag/daemon.py`. Holds the dashboard feed, next to the journal | D-21 |
| `streamrag/ipc.py` | New. The only client code for the socket; replaces `streamrag/daemon_client.py` | D-06 |
| `streamrag/paths.py` | New. The dashboard imports it to resolve the project and the socket name | D-02 |

### Public surface

- **The `dashboard` command stays.** It is one of exactly five daemon commands: `ping`, `shutdown`, `call_tool`,
  `dashboard`, `notify_change` (D-22).
- **Wire protocol 1.** The request carries `protocol: 1`. The reply is `{ok: true, result, notices, revision}` or
  `{ok: false, error: {code, message}}` (D-06).
- **The summary is a public, versioned format** with `schema: 1`. It is documented field by field in the
  architecture guide and printed by `status --json` (D-40).
- **`status --json`** returns `{schema: 1, state, indexed, total, summary}`, where `summary` is null until the state
  is `ready` (D-05).
- **Deleted fields:** `files[].symbols`, `files[].imports` and `files[].test` (D-40).
- **Totals:** the summary carries totals, so the panel prints "showing N of M files" (D-40).
- **Links** are unique undirected pairs, ranked by the dependents of their endpoints (D-40).
- **Legend:** counts drawn files only (D-40).
- **Cycles** in the summary are the strongly connected components of the file graph, each with its member files and
  one shortest example cycle, in a fixed order (D-35).
- **Feed contract** (D-40):
  - Events carry a sequence number, and the client polls with `since`.
  - Kinds are `query`, `edit` and `delete`.
  - `ms` covers the whole request, including the catch-up with disk.
  - `about` is capped at 200 characters by the daemon.
  - An unknown kind is drawn generically.
  - `source: "dashboard"` is a named protocol field that keeps the viewer's own searches out of the feed.
- **Feed sources:** the feed is fed by tool calls and by each journal append (D-18).
- **Header:** the dashboard prints an error reply as it is, and shows `too_broad` and `skipped_by_cap` as header
  warnings (D-06). It shows the parser state from ping, `parsers: {typescript: running | fallback(reason)}` (D-37).
- **Other reader of the summary:** the `get_architecture` tool is built from the daemon's cached summary (D-14).

### State and who owns it

| State | Owner | Decision |
|---|---|---|
| The cached summary, keyed by revision | Daemon | D-10 |
| The feed: a ring of 100 events in memory (existing value) | Daemon, `streamrag/daemon/journal.py` (new) | D-18, D-21 |
| The revision | The bridge; `daemon._graph_revision` is deleted | D-18 |
| Layout and rendered frames | The painter thread of the dashboard | D-40 |
| Status, feed and summary as last fetched | The poll thread of the dashboard, which only fetches | D-40 |
| One error line shown in the header | Published by the painter loop and the poll loop | D-40 |

### Limits

| Limit | Value | Kind | Decision |
|---|---|---|---|
| Files in the summary, `MAX_FILES` in `streamrag/overview.py` (new) | 160 | The number drawn today (`streamrag/tui/scene.py:18`) | D-40 |
| Shortest time between two summary builds | 5 s | Design constant | D-10 |
| Feed length | 100 events | Existing value (`streamrag/daemon.py:260`) | D-18 |
| Length of `about` | 200 characters | Set by D-40 | D-40 |
| Summary build time on the 1,002-file project | under 100 ms | Target, recorded as `summary_ms` in `benchmarks/results/scale.json` (new file) | D-10 |

### Where things run

- The summary is built on the daemon's event loop, which stays the single reader and writer of the graph. It is
  cached by revision and rebuilt at most once per 5 s; the previous summary with its revision is served meanwhile
  (D-10).
- The summary reuses the cycle and unused-code results, which are memoised by revision in `streamrag/analysis.py` (new)
  (D-10, D-35).
- The summary stays withheld while indexing (D-05).
- The painter thread owns layout and render; the poll thread only fetches (D-40).
- Search runs on a worker thread with an "asking" state (D-40).
- Every client request, polls included, counts as activity, so an open dashboard keeps its daemon alive, and the
  guide says so (D-40).
- SIGTERM and SIGHUP restore the terminal (D-40).
- Supported platforms are macOS, Linux and WSL (D-05).

### Deleted

| Deleted | Decision |
|---|---|
| The Sculta subprocess path in `scene.py` | D-40 |
| `streamrag/tui/png.py` | D-40 |
| `_without_background` | D-40 |
| The setting `STREAMRAG_SCULTA` | D-40 |
| The Sculta check in `doctor` | D-40 |
| `files[].symbols`, `files[].imports`, `files[].test` | D-40 |
| `tui/data.py` as a file of the UI package | D-40 |
| `streamrag/daemon_client.py`, which the dashboard imports today | D-06 |
| The 120 s wait in `status` and `doctor` that ends in a "did not start" message | D-05 |

The figures of this guide stay modelled in Sculta. That is a documentation tool, not a run-time dependency (D-40).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| dashboard-A1 | Who owns the summary code? | The daemon side: it moves from `tui/data.py` to `streamrag/overview.py`, and `streamrag/tui/` holds client code only. | D-40 |
| dashboard-A2 | Is the summary a public format? | Yes: it is versioned with `schema: 1`, documented field by field, and printed by `status --json`. | D-40 |
| dashboard-A3 | What do clients do while the index is being built? | They read `state` from ping and print `indexing n of m` with no failure deadline; the summary stays withheld. | D-05 |
| dashboard-A4 | Where is the summary computed? | On the daemon's event loop, cached by revision and rebuilt at most once per 5 s (design constant). | D-10 |
| dashboard-A5 | Does an open dashboard keep the daemon alive? | Yes: every client request, polls included, counts as activity, and the guide says so. | D-40 |
| dashboard-A6 | Is Sculta used at run time? | No: the built-in renderer is the only renderer, and Sculta remains only as the tool that draws this guide's figures. | D-40 |
| dashboard-A7 | How many files are sent, against how many are drawn? | One limit, `MAX_FILES = 160` in `overview.py`, with totals so the panel prints "showing N of M files". | D-40 |
| dashboard-A8 | Which thread owns what, and what happens when one fails? | The painter thread owns layout and render, the poll thread only fetches, and both catch every exception and publish one error line in the header. | D-40 |
| dashboard-A9 | What is the feed contract? | Events carry a sequence number and are fetched with `since`; kinds are `query`, `edit` and `delete`; `about` is capped at 200 characters; an unknown kind is drawn generically. | D-40 |
| dashboard-A10 | What does the dashboard do on a version mismatch, and where do warnings go? | `ipc.ensure_daemon` applies the one version rule, an error reply is printed as it is, and `too_broad` and `skipped_by_cap` are header warnings. | D-06 |

## How to check

From D-40:

- `grep -rn "streamrag.tui" streamrag/daemon streamrag/overview.py` prints nothing (both paths are new).
- `ls streamrag/tui/png.py` fails.
- `grep -rni sculta streamrag` prints nothing.
- A test asserts the dashboard reply has `schema == 1`, at most 160 files, and totals.
- A test sends a request with `since=n` and gets only later events.
- A test removes a file and finds a `delete` event in the feed.
- A test draws an event of an unknown kind and an `{ok: false}` reply, and both appear as text.
- A test makes the painter's render raise; the loop publishes an error line and keeps running.

From D-10:

- Two dashboard requests 1 s apart after two revision bumps call the summary builder once.
- `benchmarks/results/scale.json` (new file) contains `summary_ms` for the 1,002-file project (target: under 100 ms).

From D-05:

- With a fake daemon in state `indexing` (3 of 10), `status` prints `indexing 3 of 10`.
- With the same fake daemon, `status --json` returns within 1 s with `state == "indexing"` and a null summary.
- The not-running message appears only when the start fails.

From D-06:

- `grep -n "socket\." streamrag/mcp_server.py streamrag/tui streamrag/cli.py` prints nothing.
- A fake daemon with a newer protocol produces `version_mismatch` and receives no shutdown.

From D-35:

- Three files linked pairwise both ways return one component of three files.
- Two calls at one revision run the cycle algorithm once.

From D-18:

- A file removal bumps the revision.
- `grep -rn "_graph_revision" streamrag` prints nothing.

From D-02:

- `resolve_project` called from `repo/`, `repo/sub` and a symlink to `repo` gives one id, so the dashboard and the
  agents reach one daemon.
