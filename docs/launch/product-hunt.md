# Product Hunt launch kit

## Listing

**Name:** StreamRAG

**Tagline** (60 characters at most):

- A live map of your code for Claude Code and Codex (49)
- Your coding agent finally knows who calls what (46)

**Description** (500 at most):

> Coding agents find callers by searching for text, and drown in matches with the same name. StreamRAG gives
> Claude Code and Codex a live graph of your code: who calls this, what breaks if I change it, what is unused.
> It checks your files before every answer, so it is never behind your edits. Comes with a terminal dashboard
> that maps your project in 3D. Free, open source, runs on your machine, no API key.

**Topics:** Developer Tools, Artificial Intelligence, Open Source, GitHub

**Links:** https://github.com/Krrish2004/StreamRAG

## Media

| Order | File |
|---|---|
| Thumbnail, 480×480 | `assets/thumbnail.png` |
| Video, 45 s, 1080p | `assets/demo.mp4` (Product Hunt takes a YouTube link, so upload it there first) |
| 1 to 8, 1270×760 | `assets/gallery/1-hero.png` … `8-install.png` |

## First comment

> Hi Product Hunt! I'm Krrish.
>
> Ask a coding agent to change a function and it greps for the name. For `parse_options` that is fine. For
> `get`, most hits are some other `get`: on aiohttp, only about 1 in 4 of grep's matches were real callers.
>
> StreamRAG keeps a graph of your code and hands it to the agent over MCP. On eight open-source projects I
> never tuned it on, its callers matched a real type checker with an F1 of .93 to 1.00. The benchmark is in the
> repo, so you can check me.
>
> What it does not do: it can't see calls made through reflection or dependency injection, and I have only
> measured Python and TypeScript. I also don't claim it saves tokens. My two early runs disagreed.
>
> Two lines to install, and `streamrag tui` shows you your own project as a spinning map. I'd love to hear which
> language to measure next, and where it gets a caller wrong.

## Likely questions

**How is this different from a language server?** It answers questions about the whole project (impact, paths,
cycles, scope of a task) in one call, covers several languages in one graph, and needs no project setup. A
language server is more exact about types.

**Does my code leave my machine?** Not through StreamRAG. The agent you use still sends its model whatever it reads.

**Does it work with Cursor or other agents?** Any MCP client can run `streamrag mcp`. Only Claude Code and Codex
have been tested.

**What does it cost?** Nothing. MIT licence.

## Before launch day

- [ ] Merge to `main`: both install commands read from it
- [ ] Run both install commands on a machine that has never seen StreamRAG, ideally including a Mac
- [ ] Upload the video to YouTube and add the link to the listing
- [ ] Create a GitHub release `v3.0.0`, set the repository description, topics and social preview (`1-hero.png`)
- [ ] Turn on GitHub issues, and be around to answer on the day
