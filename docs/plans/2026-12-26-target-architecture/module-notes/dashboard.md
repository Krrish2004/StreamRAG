# Module notes: Terminal dashboard (id: dashboard)

Scope: streamrag/tui/{__init__,data,layout,scene,png,picture,views,app}.py (827 lines), the daemon handler
(daemon.py:724-759), and callers in cli.py, commands/streamrag-dashboard.md, tests/test_tui.py, tests/test_cli.py.
Read only. Measurements below were taken with an in-memory snippet (no daemon, no ~/.claude access).

## 1. How it works today

### Processes and ownership
- The TUI holds no graph (app.py:1). It is a client of the per-project daemon over the Unix socket, through
  daemon_client.send_request / ensure_daemon (app.py:18, daemon_client.py:99-151).
- tui/data.py is the one file of the package that runs inside the daemon (data.py:1); daemon imports it lazily
  (daemon.py:755). tui/__init__.py is a docstring only (1 line), so importing tui.data or tui.scene does not import rich.
- rich is a hard dependency (pyproject.toml:24); picture.py:5-6, views.py:6-11, app.py:13-16 import it.

### Daemon side
- State: `_graph_revision` int (daemon.py:258), `_activity` deque(maxlen=100) (daemon.py:260),
  `_summary` Optional[(revision, dict)] cache (daemon.py:261).
- Revision bumps: `_mark_changed` (daemon.py:549-551), called at 501 (end of index), 926 (process_change),
  1650 (changed file scan), 1714 (debounce flush); direct `+= 1` at 613 and 1665 (deleted files) and 1542
  (propagation queue tick).
- `handle_dashboard` (daemon.py:749-759): status = handle_ping({}) (daemon.py:710-722: alive, nodes, edges, revision,
  instance pid, indexing, indexed, total, skipped_by_cap, too_broad); reply = {status, activity: list(deque)};
  `summary` is added only if the client's `revision` differs from the current one AND the daemon is not indexing;
  summary is recomputed only when the cached revision differs.
- It runs synchronously on the event loop: `_handle_client` calls `self.dispatch(request)` directly
  (daemon.py:1797); dispatch catches all exceptions and returns {"error": str} (daemon.py:1779-1783).
- Every request, including dashboard polls, sets `_last_request` (daemon.py:1794), which the idle shutdown reads
  (daemon.py:672-678, IDLE_SHUTDOWN_SECONDS 3600 at daemon.py:75).
- Activity feed: `_record` adds {"time": time.time(), ...} (daemon.py:738-740).
  - query event from handle_call_tool: {kind:"query", tool, about: joined string argument values, ms}
    (daemon.py:729-735); skipped when req["source"] == "dashboard" (daemon.py:732).
    ms is measured around `_tool_host.call` only (daemon.py:729-735); the disk catch-up before it
    (daemon.py:1796) is not included.
  - edit event from `_record_edit`: {kind:"edit", about: path, added, removed, changed}, counting op types
    add_node/remove_node/update_node, ignoring node_type "propagation", and nothing while indexing
    (daemon.py:742-747). Callers: daemon.py:546 (_apply_content path) and 927 (_process_file_change).
    File deletions (bridge.remove_file at daemon.py:611 and 1663) record nothing.
- HANDLERS maps "dashboard" -> handle_dashboard (daemon.py:1740).

### data.summarize (data.py:14-52)
- One pass over nodes: `symbols[file]` counts function and class nodes; other node types only register the file
  with 0 (data.py:19-23).
- One pass over edges: cross-file edge of any type adds target file to `links[source file]`; "calls" edges fill
  `callers[target id]` (data.py:24-31).
- dependents[file] = number of files linking to it (data.py:33). Ranked by -(dependents + imports/4)
  (data.py:34); only files with at least one link are shown, capped at MAX_FILES=400 (data.py:10, 35), then
  re-sorted by dependents (data.py:36).
- Output keys (data.py:39-52): project (basename), files[{path, symbols, dependents, imports, test, group}],
  links (sorted (source index, target index) pairs among shown files, directed, both directions kept),
  hubs (top MAX_ROWS=60 by caller count: name, file, line, callers, files; data.py:80-87),
  cycles (graph.find_cycles()[:60], file-path lists with the first repeated at the end, verified by run),
  unused (graph.find_dead_code()[:60]: name, file, line), counts {files, symbols, links=graph.edge_count},
  languages (top 5 extensions).
- Groups (data.py:55-77): first two folder levels; if one folder holds more than 60% of files, files are grouped
  "near <basename>" around the 7 most depended-on files.
- Measured (snippet, this repo's 85 Python files, 2,080 nodes, 2,075 edges): summarize 0.027 s, JSON 23.8 kB,
  74 files shown, 216 links, 6 link entries that are reverse pairs. No measurement exists for large projects.

### layout.py
- PALETTE of 8 colours (layout.py:9-12); group_slots: biggest groups first, groups past the 7th share the last
  slot (layout.py:15-19).
- positions (layout.py:29-59): deterministic force layout, 60 steps, all-pairs repulsion in pure Python
  (layout.py:40-48), link attraction, cooling; `_fit` scales into RADIUS 3.0 using the 85th percentile
  (layout.py:62-69). Measured: n=160 0.82 s, n=400 4.79 s on this machine.
- node_radius (layout.py:72-76), spin about the vertical axis (layout.py:79-82).

### scene.py
- MAX_BALLS=160, MAX_TUBES=260, RENDER_TIMEOUT_SECONDS=10 (scene.py:18-22).
- find_sculta: env STREAMRAG_SCULTA, default "sculta", "off" disables, resolved with shutil.which (scene.py:25-28).
  SETUP.md:23 documents the variable as a path only; "off" is documented only in the docstring.
- to_sculta writes a Sculta-Pipe script: instanced icospheres per palette slot, a tube per link, six invisible
  specks to pin the camera (scene.py:35-61).
- render_with_sculta: temp dir, `sculta eval --no-strict --scene --render <png> --view iso --size N <src>`,
  10 s timeout, decode PNG, `_without_background` (scene.py:75-86).
- `_without_background` treats the last pixel of each row as the backdrop and blanks a fixed 40x24 px label area
  (scene.py:64-72).
- render_builtin: same camera by hand-copied constants CAMERA_SIN/COS 0.486/0.874 and 0.548 offset
  (scene.py:21, 89-125).
- render: Sculta if found, on OSError/ValueError/SubprocessError silently falls back to builtin (scene.py:128-137).

### png.py
- Decoder for non-interlaced 8-bit RGB only (png.py:38-59); raises ValueError for other formats (png.py:40-49).
  Verified by run: missing/corrupt IDAT raises zlib.error and a short IHDR raises struct.error; neither is a
  ValueError (issubclass checks False).

### picture.py
- image_size = max(64, min(cols*2, lines*4) * 1.2) (picture.py:15-21); to_text maps 2x2 quadrant characters,
  two image rows per quarter, centre-cropped; assumes a square image (uses image.width for both bounds,
  picture.py:57-61).

### views.py
- Pure functions to rich renderables: header, tab_bar, footer, side_panel, hotspots, risks, live, answer
  (views.py:25-156). TABS = Map, Hotspots, Risks, Live (views.py:16).
- header reads status["indexing"], ["indexed"], ["total"] and counts (views.py:25-39); it ignores
  status["too_broad"] and status["skipped_by_cap"].
- activity_line: kind "query" reads tool/about/ms; any other kind is treated as an edit and reads
  added/removed/changed (views.py:128-135).
- risks uses one offset for both panels (views.py:101-109) and shows only cycle basenames (views.py:105).

### app.py
- Constants: 72 frames per turn, poll 1.0 s, frame 0.12 s, side panel 44 columns (app.py:24-28).
- MapPainter thread (app.py:31-65): `show()` computes the layout on the caller's (poll) thread (app.py:42-45);
  `run` renders one frame per 0.12 s tick and caches the rich Text per frame for the current (revision, area);
  cache dropped on new revision or resize (app.py:54-55). No exception handling in the loop.
- Dashboard.poll thread (app.py:87-101): sends {"cmd":"dashboard","revision":rev} with 20 s timeout; a missing or
  status-less reply clears status, resets revision and calls ensure_daemon; otherwise stores status, activity and,
  if present, the summary. No exception handling.
- search (app.py:103-111): call_tool get_callers with source "dashboard", 20 s timeout, called from the key
  handler on the UI thread (app.py:140-142, 203).
- Keys (app.py:115-149): q/Ctrl-C quit, 1-4 and Tab tabs, / search, space spin, arrows or j/k scroll, Esc close.
- screen (app.py:180-191); run (app.py:193-210): cbreak mode, rich Live on the alternate screen, select with
  0.12 s timeout, full redraw every tick, termios restored in finally.
- split_keys keeps only 3-character escape sequences whole (app.py:213-220).
- run() refuses without a TTY (exit 2) and prints a Sculta tip on exit when Sculta is missing (app.py:223-233).

### CLI and command
- `streamrag tui [path]`, and no command at all, open the dashboard (cli.py:32-35, 161-162).
- `streamrag split` opens it in a tmux pane or prints the command (cli.py:38-47);
  commands/streamrag-dashboard.md runs that.
- `_dashboard_data` (cli.py:50-60): ensure_daemon, then poll {"cmd":"dashboard"} every 0.1 s for up to 120 s
  (cli.py:17) until a reply has "summary".
- `status` prints from the summary; `status --json` dumps the summary dict (cli.py:63-85).
- `doctor` uses _dashboard_data for the Index check and scene.find_sculta for the 3D map line (cli.py:114-142).

### Tests
- tests/test_tui.py (113 lines): summarize, render both paths, layout determinism, keys, search, split_keys,
  sizes, markup, no-TTY.
- Sculta path: parametrised with [None, scene.find_sculta()] (test_tui.py:56); without Sculta installed both
  parameters are None, so the Sculta path is not exercised.
- MapPainter.start is replaced by a no-op (test_tui.py:41); MapPainter.run, Dashboard.poll and Dashboard.run have
  no test.
- No test references handle_dashboard, the "dashboard" command, _record or _record_edit
  (grep over tests/: only test_cli.py:19,27 which stub _dashboard_data). The module docstring of test_tui.py:1
  says it covers "the daemon feed behind it"; it does not.

## 2. Contracts others rely on
1. Socket request {"cmd":"dashboard","revision": int|None} -> {"status":{...ping fields}, "activity":[events],
   "summary"?:{...}} (daemon.py:749-759). summary absent while indexing or when revision matches.
2. Summary dict shape (data.py:39-52) consumed by views, scene, layout, cli status/doctor, and emitted verbatim by
   `status --json` (cli.py:71): a public, unversioned format.
3. Activity event shapes (daemon.py:733-735, 745-747) consumed by views.activity_line (views.py:128-135).
4. {"cmd":"call_tool","source":"dashboard"} suppresses the feed entry (daemon.py:732).
5. status["revision"] as the change token; status indexing/indexed/total for the header.
6. scene.find_sculta() used by cli doctor (cli.py:116, 140) and app.run.
7. tui.app.run(project_path) -> exit code (cli.py:34-35).
8. Sculta CLI: `eval --no-strict --scene --render --view iso --size`, Sculta-Pipe functions icosphere, mat, inst,
   tube, and 8-bit RGB PNG output with a row-constant backdrop and a 40x24 label (scene.py:41-86).
9. graph API used: get_all_nodes, get_all_edges, get_node, find_cycles, find_dead_code, edge_count
   (data.py:19-50); models._is_test_file (data.py:8).
10. Env: STREAMRAG_SCULTA (scene.py:27).

## 3. Problems (evidence)
P1 high. Map thread dies on a bad PNG. scene.render catches only OSError, ValueError, SubprocessError
   (scene.py:135); png.decode can raise zlib.error and struct.error (png.py:47, 53), verified not ValueError;
   MapPainter.run has no handler (app.py:47-65). Result: map frozen or stuck on "Drawing the map…" for the session.
   Same for an IndexError from a non-square image (picture.py:57-61).
P2 high. Summary is built on the daemon's event loop (daemon.py:757 inside dispatch at 1797). While a dashboard
   is open it is rebuilt after every revision bump (at most once per poll second). Agent tool calls wait behind
   it. Cost is unmeasured on large graphs (27 ms at 2,080 nodes).
P3 medium. `status`/`doctor` misreport a long first index. Summary is withheld while indexing (daemon.py:753);
   _dashboard_data gives up after 120 s (cli.py:17, 54-60); status then prints "The StreamRAG daemon did not
   start" (cli.py:68) and doctor "daemon did not answer" (cli.py:131-132).
P4 medium. Search blocks the UI thread up to 20 s (app.py:107-109 called from 142/203); the daemon may also
   spend up to its catch-up window first (daemon.py:1796).
P5 medium. Layout cost: positions is O(n^2 * 60) pure Python over all shown files, up to 400 (data.py:10,
   layout.py:37-48) although only 160 are drawn (scene.py:18, 38, 92). Measured 4.79 s for 400, rerun on every
   revision (app.py:44, 100), on the poll thread, so status and feed freeze meanwhile.
P6 medium. Sculta cost and failure handling: one subprocess per frame, 72 frames per revision and per resize
   (app.py:24, 54-63, scene.py:81-84); a failing Sculta is retried for every frame with up to 10 s each
   (scene.py:22, 131-136); the fallback is silent, no log, no indicator; doctor reports presence only
   (cli.py:140-141).
P7 medium. Daemon handler and feed are untested; painter/poll loops untested; Sculta path untested unless
   installed (see Tests).
P8 medium. Unknown activity kind crashes the dashboard: views.activity_line indexes event["added"] for any
   non-query kind (views.py:133-135); the exception propagates out of Live in app.run (app.py:205).
P9 low. No protocol/version check. A daemon that answers {"error": "Unknown command: dashboard"} (dispatch,
   daemon.py:1776-1777) leaves the dashboard on "connecting" forever (app.py:93-95) with no message; errors from
   summarize are equally invisible.
P10 low. Status flags too_broad and skipped_by_cap are sent (daemon.py:720-721) and ignored (views.py:25-39;
   app.py:162-163 shows "No linked source files here yet." in the home folder).
P11 low. Tube selection is arbitrary: links are sorted by source index and both directions kept (data.py:44);
   the first 260 are drawn (scene.py:52, 107), so with many links only the outgoing links of the top files
   appear, and reverse pairs use two tubes.
P12 low. Legend can list groups with no ball: group_slots runs over all files (scene.py:40, views.py:73) while
   only the first 160 are drawn.
P13 low. Unused fields in the summary: files[].symbols, imports, test and top-level project are read by no TUI
   code (grep; only cli.py:75 reads project). The TUI recomputes the project name (app.py:185).
P14 low. counts.links is graph.edge_count, all edges (data.py:49-50), shown as "links" beside file counts
   (views.py:37-38) while the map's links are file pairs.
P15 low. Query latency in the feed excludes catch-up time (daemon.py:729-735 vs 1796).
P16 low. File deletions never reach the Live feed (daemon.py:611, 1663 vs 742-747).
P17 low. Activity list (up to 100 events) is resent in full every second with no cursor (daemon.py:752);
   `about` has no length limit (daemon.py:734).
P18 low. split_keys handles only 3-character escape sequences (app.py:217): PageUp/Delete ("\x1b[5~",
   "\x1b[3~") leave a "~" that is typed into the search box (app.py:147-148).
P19 low. Terminal restore only covers exceptions (app.py:206-210); SIGTERM/SIGHUP are not handled.
P20 low. Full screen redraw every 0.12 s even when nothing changed (app.py:202-205).
P21 low. `_without_background` depends on Sculta's backdrop and label geometry (scene.py:64-72); any pixel equal
   to the row's last pixel becomes transparent. The camera constants are duplicated by hand (scene.py:21, 97-102).
P22 low. Ownership: tui/data.py runs in the daemon and feeds `status`, `status --json` and `doctor`, yet lives in
   the TUI package (data.py:1, daemon.py:755, cli.py:50-60).
P23 low. An open dashboard keeps the daemon alive indefinitely (daemon.py:1794, 676); docs say "an hour after the
   last request" without saying polls count.
P24 low. Docs: scene.py:3 names a GitHub repo for Sculta, README.md:79 and app.py:232 name the npm package
   sculta-3d; SETUP.md:23 omits "off".
P25 low. Cycles show basenames only (views.py:105): `__init__.py -> __init__.py` is ambiguous.
P26 low. Risks tab scrolls both panels with one offset (views.py:104, 108; app.py:166-168).

## 4. Ambiguities and recommendations
A1 Where does summarize live? (tui/data.py in daemon vs a daemon-side module). Recommend: move to
   streamrag/overview.py (or daemon package), TUI and CLI are both clients.
A2 Is the summary a public format (status --json)? Recommend: yes, versioned: add "schema": 1, document fields,
   drop or keep unused fields deliberately.
A3 Summary during indexing: withheld (today) vs partial. Recommend: reply always carries status; clients treat
   indexing as a state; status/doctor print progress and wait without a false failure; no partial summary.
A4 Where is summary computed: event loop vs executor vs incremental. Recommend: build off the loop in an executor
   from a consistent snapshot, at most one build in flight, min interval, cache by revision.
A5 Does a dashboard poll count as activity for idle shutdown? Recommend: yes while a dashboard is open, and say so.
A6 Poll vs push. Recommend: keep polling (one-line protocol), add activity cursor (`since` sequence number).
A7 Sculta: required, optional, or removed? Recommend: optional accelerator; builtin is the reference; after one
   failure disable Sculta for the session and show the reason; doctor runs a real one-frame render.
A8 Per-frame subprocess vs one render. Recommend: keep per-frame only behind a persistent failure latch and a
   lower frame count, or render once and spin the builtin; decide by measurement.
A9 MAX_FILES 400 vs MAX_BALLS 160. Recommend: one limit owned by the data side (send what is drawn), state
   "showing N of M files" in the side panel.
A10 Which links get tubes? Recommend: undirected unique pairs, ranked by the dependents of their endpoints.
A11 Search: only get_callers, blocking. Recommend: run on a worker thread with a "asking…" state; keep
   get_callers as the single question for now.
A12 Should dashboard searches appear in the Live feed? Today hidden by a client-set field. Recommend: keep hidden,
   name the field in the protocol.
A13 Unknown activity kinds. Recommend: views render unknown kinds generically; event schema documented.
A14 Feed content: deletions and catch-up time. Recommend: record deletions as edit events; ms measures the whole
   request.
A15 too_broad / skipped_by_cap in the dashboard. Recommend: header warning.
A16 Version mismatch between TUI and daemon. Recommend: status carries version and protocol number; the TUI shows
   a clear message on error replies.
A17 Thread ownership of layout. Recommend: painter thread owns layout and render; poll thread only fetches.
A18 Failure of painter/poll threads. Recommend: catch, show the message in the UI, keep running.
A19 Signals. Recommend: handle SIGTERM/SIGHUP by leaving the Live context cleanly.
A20 Platform. termios/tty imported at module top (app.py:5-10); the daemon is Unix-socket only. Recommend: state
   Unix only.
A21 Default command: `streamrag` with no arguments opens the TUI (cli.py:161-162). Recommend: keep, but when not
   a TTY print the status text instead of exit 2.
A22 Tip after exit about Sculta every time (app.py:231-232). Recommend: move to doctor only.

## 5. Upgrades
U1 small: catch all exceptions in render fallback and thread loops; latch Sculta off after a failure.
U2 medium: build the summary off the event loop with single-flight and a minimum interval.
U3 small: status/doctor understand indexing; correct messages.
U4 small: search on a worker thread.
U5 small: cap layout to drawn nodes; move layout to painter thread. Medium: grid-based repulsion.
U6 small: protocol and schema version, error surface, too_broad/cap warnings.
U7 medium: tests for handle_dashboard, feed, poll and painter with a fake daemon and a stub sculta script.
U8 small: activity cursor and unknown-kind rendering, deletions in feed.
