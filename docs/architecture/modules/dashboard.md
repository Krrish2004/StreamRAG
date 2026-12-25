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
  <img alt="The target design. The daemon owns the graph and feeds two things on its own side: overview.py, which builds the summary with at most 160 files and 260 links, and a feed of numbered events. On the client side a poll thread only fetches them with a cursor, a painter thread does layout and the one renderer, and the dashboard screen shows the result. A crossed-out box marks what is removed: the Sculta path and png.py." src="../figures/m-dashboard-light.webp">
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
| No daemon is reachable | `send_request` returns `None`; the header shows `connecting`; the poll thread calls `ensure_daemon` every second (`streamrag/daemon_client.py:118-119,148-149`; `streamrag/tui/app.py:93-95`; `streamrag/tui/views.py:30-31`) | `ipc.request` returns the typed outcome `Unreachable`. `ipc.ensure_daemon` starts the daemon within a deadline of 15 s (existing value, `streamrag/daemon_client.py:30`) and applies the one version rule (D-06) |
| The daemon answers with an error | `dispatch` returns `{"error": ...}`; the reply has no `status`, so the screen stays on `connecting` with no message and `ensure_daemon` runs again each second (`streamrag/daemon.py:1776-1783`; `streamrag/tui/app.py:93-95`) | The reply is `{ok: false, error: {code, message}, notices, revision, epoch}`. The dashboard prints it as it is (D-06); an `{ok: false}` reply is drawn as text (D-40) |
| The daemon is busy and does not answer in time | After 20 s `send_request` returns `None`, which the screen shows as `connecting` (`streamrag/daemon_client.py:135,148-149`; `streamrag/tui/app.py:91-95`; `streamrag/tui/views.py:30-31`) | `ipc.request` returns the outcome `Timeout` (D-06). The client reports `timeout` with "daemon busy", never "not running" (D-10) |
| The first index is running | The summary is withheld; the header shows `indexing n/total` and the Map, Hotspots and Risks tabs show "Reading the project…" (`streamrag/daemon.py:753`; `streamrag/tui/views.py:32-33`; `streamrag/tui/app.py:160-161`) | The summary stays withheld while the state is `loading` or `indexing`; clients read `state` from ping (D-05). In `loading` the daemon answers `dashboard` at once with no summary (D-20) |
| `status` or `doctor` during an index longer than 120 s | `status` prints "The StreamRAG daemon did not start"; `doctor` prints "daemon did not answer" (`streamrag/cli.py:17,54-60,67-68,131-132`) | `status` prints `loading saved index` or `indexing n of m`, polling once per second with no failure deadline. `status --json` returns at once with `{schema: 1, state, reasons, indexed, total, summary}` and a null summary. "Not running" appears only when starting the daemon fails (D-05) |
| Sculta writes a PNG that `png.decode` cannot read | A short header raises `struct.error`, bad or missing compressed data raises `zlib.error`, and too few pixel bytes raise `IndexError` (each tested by calling `png.decode`). None of the three is an `OSError`, `ValueError` or `SubprocessError`, which are all that `render` catches. `MapPainter.run` has no handler, so the map thread ends (`streamrag/tui/png.py:47,53,57`; `streamrag/tui/scene.py:135`; `streamrag/tui/app.py:47-65`) | The Sculta path and `streamrag/tui/png.py` are deleted (D-40) |
| Sculta fails or hangs | Each frame tries Sculta again, waits up to 10 s, then falls back silently (`streamrag/tui/scene.py:22,84,131-137`) | The built-in renderer is the only renderer (D-40) |
| Any other exception while drawing a frame | The map thread ends; the screen keeps the last frame or "Drawing the map…" (`streamrag/tui/app.py:47-65,176`) | The painter loop catches every exception, publishes one error line in the header and keeps running (D-40) |
| An exception in the poll loop | The poll thread has no handler and ends; status and feed stop changing (`streamrag/tui/app.py:87-101`) | The poll loop catches every exception and publishes one error line in the header (D-40) |
| A feed event of an unknown kind | `activity_line` reads `event["added"]` for any kind that is not `query` and raises `KeyError` (tested with a `delete` event). It is called when the Live tab draws that row; the exception then leaves the screen loop and the dashboard exits (`streamrag/tui/views.py:133-134,146-147`; `streamrag/tui/app.py:158-160,205-210`) | An unknown kind is drawn generically (D-40) |
| A search while the daemon is slow | The UI thread blocks for up to 20 s; no key is read and nothing is redrawn (`streamrag/tui/app.py:107-109,142,203`) | Search runs on a worker thread with an "asking" state (D-40) |
| The project is the home folder, or the file cap was hit | The daemon sends `too_broad` and `skipped_by_cap`; the header ignores both. For the home folder no file is indexed, so the body says "No linked source files here yet."; after the cap the map is drawn from the files that were indexed, with no sign that others were left out (`streamrag/daemon.py:444-451,479-482,720-721`; `streamrag/tui/views.py:25-39`; `streamrag/tui/app.py:162-163`) | Both are shown as header warnings (D-06) |
| The daemon is an older or newer version than the dashboard | Ping carries no version, so nothing is checked (`streamrag/daemon.py:711-722`) | Every request carries `protocol` and `version`, and ping returns both. `ipc.ensure_daemon` applies the version rule: a newer client stops the daemon and starts its own once, and an older client with a different protocol gets `version_mismatch` with "update StreamRAG" (D-06) |
| SIGTERM or SIGHUP reaches the dashboard | No handler is installed; only an exception or Ctrl-C reaches the `finally` block that restores the terminal (`streamrag/tui/app.py:206-210`) | SIGTERM and SIGHUP restore the terminal (D-40) |
| The dashboard stays open for hours | Each poll resets the idle timer, so the daemon never exits (`streamrag/daemon.py:676,1794`) | The same, and the guide says so (D-40). The idle interval is measured with `time.monotonic()` (D-47) |
| The daemon restarts while the dashboard is open | The whole feed is sent on every poll and the summary is sent when the client's revision differs. Ping's `instance` is the process id, and no file in `streamrag/tui` reads it (`streamrag/daemon.py:716,752-753`; `streamrag/tui/app.py:91,97-99`) | The result's `instance` differs from the one the client holds. The client drops its events, sets `since` to 0 and `summary_revision` to null, and asks again (D-40) |
| The summary rebuild is held back | The summary is rebuilt in the request whenever the cached revision differs, so none is served late (`streamrag/daemon.py:754-757`) | The cached summary is served with its `summary_revision`, which trails the reply's `revision`. The client stores `summary_revision` and keeps asking until the rebuild (D-10, D-40) |
| The daemon is `degraded` | Ping has no state and no reasons (`streamrag/daemon.py:711-722`) | The summary is served; `status` prints one header line per reason from `index_failed`, `listing_failed` and `save_failing` (D-05, D-20) |
| The TypeScript parser is off | Ping has no parser field (`streamrag/daemon.py:711-722`) | The header shows `parsers.typescript` as `fallback(<reason>)`. The state stays `ready` (D-37) |
| PageUp or Delete is pressed in the search box | `split_keys` keeps only 3-character sequences whole, so the trailing `~` is typed into the box (`streamrag/tui/app.py:147-148,217`) | `split_keys` keeps the whole escape sequence together, and a sequence no binding names is dropped (D-40) |
| Started without a terminal | `run` prints one line that names `streamrag status` and returns 2 (`streamrag/tui/app.py:226-229`; `streamrag/cli.py:161-162`) | The same line and exit code 2 (D-40) |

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
| The whole screen is redrawn every 0.12 s even when nothing changed | `streamrag/tui/app.py:26,202-205` | Low | D-40 |
| `counts.links` is every link in the graph, and the header prints it as "links" beside the file count, while the map's links are file pairs | `streamrag/tui/data.py:49-50`; `streamrag/tui/views.py:37-38` | Low | D-40 |
| `split_keys` keeps only 3-character escape sequences whole, so PageUp or Delete leaves a `~` that is typed into the search box | `streamrag/tui/app.py:147-148,217` | Low | D-40 |
| The Risks tab prints each file of a cycle by its base name only, so two files named `__init__.py` read as one | `streamrag/tui/views.py:105` | Low | D-35, D-40 |
| The Risks tab scrolls both panels with one offset, clamped to the longer list, so the shorter panel scrolls to empty | `streamrag/tui/views.py:104,108`; `streamrag/tui/app.py:166-168` | Low | D-40 |
| `picture.to_text` uses `image.width` for both bounds, so it assumes a square image although `Image` has a separate `height` | `streamrag/tui/picture.py:57-61`; `streamrag/tui/png.py:10-15` | Low | D-40 |
| The root `README.md` and the guide say the map is drawn with Sculta, and `SETUP.md` lists `STREAMRAG_SCULTA` | `README.md:79-80`; `SETUP.md:23`; `docs/architecture/README.md`, "Dashboard" | Low | D-40 |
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
| An open dashboard keeps the daemon alive: every poll counts as a request, so the idle hour never starts while a dashboard is open | `streamrag/daemon.py:676,1794`; `streamrag/tui/app.py:25,87-101`; `docs/architecture/README.md`, "The life of a daemon" | Low | D-40, D-47 |
| The Sculta setting is documented as a path only, and the code names a GitHub repository where the README names an npm package | `SETUP.md:23`; `streamrag/tui/scene.py:3,26-28`; `README.md:79-80` | Low | D-40 |
| `cycles` and `unused` are computed again from nothing for each summary | `streamrag/tui/data.py:46-48` | Low | D-10, D-35 |

## Target design

Nothing in this section is built. Every file marked "new" does not exist today.

### Files

| File | Target | Decision |
|---|---|---|
| `streamrag/overview.py` | New, on the daemon side. Holds the summary code moved from `streamrag/tui/data.py` and the three limits `MAX_FILES`, `MAX_LINKS` and `MAX_ROWS` | D-40 |
| `streamrag/tui/data.py` | Gone: its code moves to `streamrag/overview.py` | D-40 |
| `streamrag/tui/png.py` | Deleted. The types `Pixel` and `Image` move to `streamrag/tui/picture.py` | D-40 |
| `streamrag/tui/picture.py` | Holds `Pixel` and `Image`. `Image` becomes `Image(size, rows)`, square by construction, and `to_text` reads `size` | D-40 |
| `streamrag/tui/scene.py` | Keeps the built-in renderer, which is the only renderer. Callers use `render_builtin`. It holds no limit | D-40 |
| `streamrag/tui/` as a whole | Client code only, with no `MAX_` constant | D-40 |
| `streamrag/daemon/journal.py` | New, in the new package `streamrag/daemon/` that replaces `streamrag/daemon.py`. Holds the dashboard feed, next to the journal | D-21 |
| `streamrag/daemon/server.py` | New. Holds the table of commands, the `dashboard` command among them, and the idle exit | D-21, D-47 |
| `streamrag/analysis.py` | New. Holds `find_cycles` and `find_dead_code`, whose results the summary reuses | D-35 |
| `streamrag/ipc.py` | New. The only client code for the socket; replaces `streamrag/daemon_client.py` | D-06 |
| `streamrag/paths.py` | New. The dashboard imports it to resolve the project and the socket name | D-02 |

### The `dashboard` command

- **The command stays.** The daemon's command table is exactly `ping`, `shutdown`, `call_tool`, `dashboard`,
  `notify_change`. When the ship gate of D-23 fails, `notify_change` is deleted and the table has four names (D-22).
- **Request.** `{cmd: "dashboard", protocol: 1, version, since, summary_revision}`. `version` is the sender's
  `streamrag.__version__` (D-06, D-40).
- **Reply.** `{ok: true, result, notices, revision, epoch}` or
  `{ok: false, error: {code, message}, notices, revision, epoch}`. `revision` and `epoch` are `null` while the state
  is `loading` (D-06).
- **Result.** `{instance, status, events, next, summary_revision, summary}` (D-40).
  - `instance` is 8 random hexadecimal characters (design constant) that the daemon makes at process start. It is in
    this result only and is not a ping field.
  - `status` holds the fifteen ping fields of D-06: `version`, `protocol`, `code_root`, `state`, `reasons`, `nodes`,
    `edges`, `indexed`, `total`, `skipped_by_cap`, `too_broad`, `parsers`, `failed_files`, `last_save_error`,
    `dropped_links`. Today's `alive`, `indexing`, `instance` and `revision` are not among them.
  - `events` holds the feed events with a sequence number above `since`. `next` is the value to send as the next
    `since`.
  - `summary_revision` is the revision the served summary was built at. It trails the reply's `revision` while D-10
    holds a rebuild back.
  - `summary` is present when the state is `ready` or `degraded` and the request's `summary_revision` differs from
    the result's.
- **What the client stores.** The client stores the result's `summary_revision`, never the reply's `revision`, and
  sends it back, so a client that holds an old summary keeps asking until the rebuild (D-10, D-40).
- **A new `instance`.** When the result's `instance` differs from the one the client holds, the client drops its
  events, sets `since` to 0 and `summary_revision` to null, and asks again (D-40).
- **While `loading`.** The daemon answers `dashboard` at once, and the reply has no summary (D-20).
- **The dashboard's own search.** It sends `call_tool` with `source: "dashboard"`, a named protocol field that keeps
  the viewer's own searches out of the feed (D-06, D-40).
- **Starting.** The dashboard calls `ipc.ensure_daemon` with a deadline of 15 s, the existing value of
  `START_WAIT_SECONDS` (`streamrag/daemon_client.py:30`). That call applies the one version rule (D-06).
- **Project.** The dashboard passes its path argument to `resolve_project` as `explicit`. The start directory is that
  argument, else `CLAUDE_PROJECT_DIR`, else the working directory, and the project is its nearest ancestor that
  contains `.git` (D-02).

### The summary

- **A public format.** The summary is documented field by field in the architecture guide. `status --json` prints
  it inside the envelope `{schema: 1, state, reasons, indexed, total, summary}`. `schema: 1` sits on that envelope
  and nowhere else. The summary object has no `schema` field, and the `dashboard` reply has none, because the wire
  is versioned by `protocol` (D-05, D-40).
- **Fields** (D-40):

  | Field | Holds |
  |---|---|
  | `project` | As today (`streamrag/tui/data.py:40`) |
  | `files[]` | `{path, dependents, group}` |
  | `links[]` | Index pairs into `files` |
  | `hubs[]` | `{name, file, line, callers, files}` |
  | `cycles[]` | `{files, example}`, one entry per component of D-35. `files` is the sorted member list and `example` is the one shortest cycle, both as project-relative paths |
  | `unused[]` | `{name, file, line, reason}` |
  | `counts` | `{files, symbols, symbol_links}` for the whole project. `symbol_links` is every link in the graph |
  | `totals` | `{files, links, hubs, cycles, unused}`: the size of each list before its limit. `links` counts unique undirected file pairs |
  | `languages` | As today (`streamrag/tui/data.py:51`) |

- **Deleted fields.** `files[].symbols`, `files[].imports` and `files[].test` (D-40).
- **Renamed field.** `counts.links` becomes `counts.symbol_links`. The header and `status` print `totals.links` as
  "file links"; `status` also prints `symbol_links` as "links between symbols" (D-40).
- **Links.** Links are unique undirected pairs between shown files. They are ordered by the sum of the dependents of
  the two endpoints, largest first, then by the two paths. The first 260 are sent (D-40).
- **Legend and table.** The legend and the "Most depended on" table read the shown files only, so they match the
  map. The panel prints "showing N of M files" from `totals` (D-40).
- **Cycles.** The Risks tab prints a cycle as the full relative paths of `example`, followed by the number of files
  in the component (D-35, D-40).
- **Other reader.** The `get_architecture` tool prints fields of the same summary, reached through `ctx.overview()`
  (D-11, D-14).

### The feed

- Events carry a sequence number that starts at 1 in each daemon process. The client polls with `since` and compares
  `instance` (D-18, D-40).
- Kinds are `query`, `edit` and `delete`. An unknown kind is drawn generically (D-40).
- `ms` covers the whole request, including the catch-up with disk (D-40).
- `about` is capped at 200 characters by the daemon (D-40).
- The feed is fed by tool calls and by each journal append. It is not saved (D-18).
- While the graph is built from nothing (first index, discarded state, `reindex`), nothing is added to the feed
  (D-18).

### Screen and keys

- **Header.** The header reads `state` from ping: `loading`, `indexing`, `ready` or `degraded` (D-05, D-20). It
  prints an error reply as it is, and shows `too_broad` and `skipped_by_cap` as warnings (D-06). It shows the parser
  state from ping, `parsers.typescript`: `not_started`, `running`, `restarting` or `fallback(<reason>)` (D-37).
- **Redraw.** The screen is redrawn only after a key, new poll data, a new map frame, a resize, or a tick of 1 s on
  the Live tab. With the spin paused and nothing arriving, nothing is drawn (D-40).
- **Keys.** `split_keys` keeps a whole escape sequence together: `ESC [` followed by bytes `0x30` to `0x3F`, then
  `0x20` to `0x2F`, then one final byte `0x40` to `0x7E`, and `ESC O` plus one byte. A sequence no binding names is
  dropped (D-40).
- **Risks tab.** Each panel clamps the shared offset to its own length, so the shorter list stops at its last page
  while the longer one scrolls (D-40).
- **No terminal.** Started without a terminal, `streamrag tui`, and `streamrag` with no command, print the one
  existing line that names `streamrag status` and exit 2 (D-40).

### State and who owns it

| State | Owner | Decision |
|---|---|---|
| The cached summary, with the revision it was built from | Daemon | D-10 |
| The feed: a ring of 100 events in memory (existing value), and its sequence counter | Daemon, `streamrag/daemon/journal.py` (new) | D-18, D-21 |
| `instance` | Daemon, made at process start | D-40 |
| The revision and the epoch | The bridge; `daemon._graph_revision` is deleted | D-18 |
| The last results of `find_cycles` and `find_dead_code`, kept per graph generation | `streamrag/analysis.py` (new) | D-35 |
| Layout and rendered frames | The painter thread of the dashboard | D-40 |
| Status, events, `since`, `summary_revision`, `instance` and the summary as last fetched | The poll thread of the dashboard, which only fetches | D-40 |
| One error line shown in the header | Published by the painter loop and the poll loop | D-40 |

### Limits

The daemon owns the limits; the client has none (D-40).

| Limit | Value | Kind | Decision |
|---|---|---|---|
| Files in the summary, `MAX_FILES` in `streamrag/overview.py` (new) | 160 | Existing value: the balls drawn today (`streamrag/tui/scene.py:18`) | D-40 |
| Links in the summary, `MAX_LINKS` in `streamrag/overview.py` (new) | 260 | Existing value: the tubes drawn today (`streamrag/tui/scene.py:19`) | D-40 |
| Rows of `hubs`, `cycles` and `unused`, `MAX_ROWS` in `streamrag/overview.py` (new) | 60 | Existing value (`streamrag/tui/data.py:11`) | D-40 |
| Shortest time between two summary builds | 5 s | Design constant | D-10 |
| Feed length | 100 events | Existing value (`streamrag/daemon.py:260`) | D-18 |
| Length of `about` | 200 characters | Set by D-40 | D-40 |
| Length of `instance` | 8 hexadecimal characters | Design constant | D-40 |
| Deadline of `ipc.ensure_daemon` for the dashboard | 15 s | Existing value (`streamrag/daemon_client.py:30`) | D-06 |
| Largest reply the client accepts | 16 MiB | Design constant | D-06 |
| Idle exit of the daemon | 3,600 s | Existing value (`streamrag/daemon.py:75`) | D-47 |
| Summary build time for the pinned SciPy case of D-41 | under 100 ms | Target, recorded as `summary_ms` in `benchmarks/results/scale.json` (new file) | D-10 |

### Where things run

- The summary is built on the daemon's event loop, which stays the single reader and writer of the graph. It is
  cached with the revision it was built from. The first one is built on the first request after `ready`. A rebuild
  starts at most once per 5 s (design constant); the cached one is served meanwhile (D-10).
- The summary reuses the cycle and unused-code results that `streamrag/analysis.py` (new) keeps per graph generation
  (D-10, D-35).
- The summary stays withheld while the state is `loading` or `indexing`. It is served while `degraded` (D-05, D-40).
- The painter thread owns layout and render; the poll thread only fetches. Both loops catch every exception and
  publish one error line shown in the header (D-40).
- Search runs on a worker thread with an "asking" state (D-40).
- Every client request, polls included, counts as activity, so an open dashboard keeps its daemon alive, and the
  guide says so (D-40). The daemon measures the idle interval with `time.monotonic()` (D-47).
- SIGTERM and SIGHUP restore the terminal (D-40).
- Supported platforms are macOS, Linux and WSL (D-05).

### Deleted

| Deleted | Decision |
|---|---|
| `find_sculta`, `to_sculta`, `render_with_sculta`, `_without_background` and `render` in `streamrag/tui/scene.py` | D-40 |
| `streamrag/tui/png.py` | D-40 |
| The setting `STREAMRAG_SCULTA` and its row in `SETUP.md` | D-02, D-40 |
| The Sculta check in `doctor` | D-40 |
| The Sculta tip printed after a session | D-40 |
| The sentence in the root `README.md`, and the sentence and figure text in the guide, that say the map uses Sculta | D-40 |
| `MAX_BALLS`, `MAX_TUBES` and the 400 of `streamrag/tui/data.py:10` | D-40 |
| `files[].symbols`, `files[].imports`, `files[].test` | D-40 |
| The name `counts.links` | D-40 |
| `streamrag/tui/data.py` as a file of the UI package | D-40 |
| `streamrag/daemon_client.py`, which the dashboard imports today | D-06 |
| The ping fields `alive`, `indexing` and `instance`; ping's `revision` moves to the reply envelope | D-06 |
| The request field `revision` of the `dashboard` command, replaced by `summary_revision` | D-10 |
| The 120 s wait in `status` and `doctor` that ends in a "did not start" message | D-05 |

The figures of this guide stay modelled in Sculta. That is a documentation tool, not a run-time dependency (D-40).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| dashboard-A1 | Who owns the summary code? | The daemon side: it moves from `streamrag/tui/data.py` to `streamrag/overview.py`, and `streamrag/tui/` holds client code only. | D-40 |
| dashboard-A2 | Is the summary a public format? | Yes: it is documented field by field and printed by `status --json` inside an envelope whose `schema: 1` versions the envelope and the summary together. The summary object has no `schema` field. | D-40 |
| dashboard-A3 | What do clients do while the index is being built? | They read `state` from ping and print `loading saved index` or `indexing n of m` with no failure deadline; the summary stays withheld while `loading` or `indexing`. | D-05 |
| dashboard-A4 | Where is the summary computed? | On the daemon's event loop, cached with the revision it was built from and rebuilt at most once per 5 s (design constant). The client sends back `summary_revision`. | D-10 |
| dashboard-A5 | Does an open dashboard keep the daemon alive? | Yes: every client request, polls included, counts as activity, and the guide says so. | D-40 |
| dashboard-A6 | Is Sculta used at run time? | No: the built-in renderer is the only renderer, and Sculta remains only as the tool that draws this guide's figures. | D-40 |
| dashboard-A7 | How many files are sent, against how many are drawn? | The daemon owns three limits in `streamrag/overview.py`: `MAX_FILES = 160`, `MAX_LINKS = 260` and `MAX_ROWS = 60`. The client has none, and the panel prints "showing N of M files" from `totals`. | D-40 |
| dashboard-A8 | Which thread owns what, and what happens when one fails? | The painter thread owns layout and render, the poll thread only fetches, and both catch every exception and publish one error line in the header. | D-40 |
| dashboard-A9 | What is the feed contract? | Events carry a sequence number that starts at 1 in each daemon process and are fetched with `since`; the client compares `instance`; kinds are `query`, `edit` and `delete`; `about` is capped at 200 characters; an unknown kind is drawn generically. | D-40 |
| dashboard-A10 | What does the dashboard do on a version mismatch, and where do warnings go? | `ipc.ensure_daemon` applies the one version rule, an error reply is printed as it is, and `too_broad` and `skipped_by_cap` are header warnings. | D-06 |

## How to check

From D-40:

- `grep -rn "streamrag.tui" streamrag/daemon streamrag/overview.py` is empty (both paths are new).
- `ls streamrag/tui/png.py` fails.
- `grep -rni sculta streamrag README.md SETUP.md` is empty.
- `grep -n "MAX_" streamrag/tui/*.py` is empty.
- `status --json` has `schema == 1`, and its summary has no `schema` key, at most 160 files, at most 260 links, and
  `totals`.
- A fixture with one cycle of three files gives one `cycles` entry with three `files` and an `example`, and the
  Risks tab prints full relative paths.
- A request with `since=n` returns only later events, and a file removal produces a `delete` event.
- A fake daemon serves revision 5 with `summary_revision` 4, then 5: the client sends 4, then receives the new
  summary.
- A fake daemon whose `instance` changes: the client's next request has `since == 0` and a null `summary_revision`.
- An event of an unknown kind and an `{ok: false}` reply are drawn as text.
- A painter loop whose render raises publishes an error line and keeps running.
- `split_keys(b"\x1b[5~a")` returns `["\x1b[5~", "a"]`, and typing PageUp into the search box leaves it unchanged.
- With the spin paused and no new data, the screen is drawn 0 times in 1 s.
- With 3 cycles and 60 unused rows at offset 40, the cycles panel still shows its 3 rows.
- `streamrag tui` with stdin not a terminal exits 2.

From D-10:

- Two dashboard requests 1 s apart after two revision bumps call the summary builder once. The second result carries
  a `summary_revision` below the envelope `revision`. A request that sends that `summary_revision` back receives no
  `summary`.
- A fake daemon that accepts and never answers gives outcome `Timeout`.
- `benchmarks/results/scale.json` (new file) contains `summary_ms` for the pinned SciPy case of D-41 (target: under
  100 ms).

From D-05:

- With a fake daemon in state `indexing` (3 of 10), `status` prints `indexing 3 of 10`, and `status --json` returns
  within 1 s with `schema == 1`, `state == "indexing"` and a null summary.
- With a fake daemon in state `loading`, `status` prints `loading saved index` and `status --json` has a null
  summary.
- With a fake daemon in state `degraded` and reason `index_failed`, `status` prints a header line that contains
  `index_failed` and then the summary. `status --json` has `state == "degraded"`, `reasons == ["index_failed"]` and
  a summary object with no `schema` key.
- The not-running message appears only when the start fails.

From D-06:

- `grep -rn "socket\." streamrag/mcp_server.py streamrag/tui streamrag/cli.py` is empty.
- `grep -rn "daemon_client" streamrag hooks scripts benchmarks tests` is empty.
- A fake daemon with a newer version and `protocol: 2` gives `version_mismatch` and receives no `shutdown`.
- `ping` returns exactly the fifteen field names listed under [The `dashboard` command](#the-dashboard-command).

From D-35:

- Three files linked pairwise both ways return one `Cycle` whose `files` has three entries and whose `example` has
  three entries, first equal to last.
- Two calls of `find_cycles` with no graph change between them run the algorithm once, and a call after one
  `add_edge` runs it again.

From D-18:

- A file removal raises the revision by 1 and writes one journal entry.
- The first index of a six-file fixture leaves the journal and the feed empty.
- `grep -rnE "_apply_content|_process_file_change|_graph_revision|\._session_changes|get_session_changes|DebounceTier|_debounce_" streamrag`
  is empty.

From D-02:

- A test builds `repo/` with a `.git` folder, `repo/sub` and a symbolic link `link -> repo`. `resolve_project()` from
  `repo` and from `repo/sub`, `resolve_project(explicit="link")` and `resolve_project(explicit="repo/sub")` give one
  id, so the dashboard and the agents reach one daemon.
- A test collects `STREAMRAG_[A-Z_]+` from `streamrag`, `hooks`, `scripts`, `bin` and `install.sh` and asserts the
  set equals the names in SETUP.md's settings table, so `STREAMRAG_SCULTA` is in neither.

From D-47:

- A test patches `time.time` to jump forward 2 hours and the daemon keeps running; with `STREAMRAG_IDLE_SECONDS=1`
  and no request it exits within 3 s.
