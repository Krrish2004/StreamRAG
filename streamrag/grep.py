"""`#define grep streamrag`: group grep's own matches by the definition they use.

The hook defines a shell function named grep that pipes matches through here.
No match is dropped: what the graph cannot place is listed after what it can.
Standard library only, because it runs under whichever python3 is on PATH.
"""

import os
import re
import sys
import time
from typing import Dict, List, NamedTuple, Optional

MIN_MATCHES = 12  # Below this plain grep is already short
SHOW_UNPLACED = 10  # More than this and only their line numbers are listed
INDEX_WAIT_SECONDS = 5.0  # On the first search of a session
PLAIN_LONG = ("--include", "--exclude", "--exclude-dir", "--color", "--recursive", "--line-number", "--extended-regexp")
DECORATION = re.compile(r"^(?:\\b|\\<|\^|\\s\*|\s+|\\?\.|(?:async )?def |class |function |await |self\\?\.)+"
                        r"|(?:\\s\*|\\?\(|\\b|\\>|\s+)+$")


class Match(NamedTuple):
    file: str  # As grep printed it, so that a following `grep -v ^./tests` still works
    line: int
    text: str


def symbols(arguments: List[str]) -> Optional[List[str]]:
    """The names a recursive grep is looking for, or None if it is another kind of search."""
    recursive, rest = False, []
    for index, word in enumerate(arguments):
        if word == "--":
            rest += arguments[index + 1:]
            break
        if word.startswith("--"):
            if word.split("=")[0] not in PLAIN_LONG:
                return None
            recursive |= word == "--recursive"
        elif word.startswith("-") and len(word) > 1:
            if set(word[1:]) - set("rRnHIEwsF"):
                return None
            recursive |= bool(set(word) & set("rR"))
        else:
            rest.append(word)
    if not recursive or not rest:
        return None
    names = [DECORATION.sub("", part) for part in re.split(r"\\?\|", rest[0])]
    # Agents add patterns for imports and strings to the name; those matches are listed as not placed
    return [name for name in names if re.fullmatch(r"[A-Za-z_]\w{2,}", name)] or None


def parse(lines: List[str]) -> List[Match]:
    found = []
    for line in lines:
        parts = line.split(":", 2)
        if len(parts) == 3 and parts[1].isdigit():
            found.append(Match(parts[0], int(parts[1]), parts[2]))
    return found


def by_file(matches: List[Match]) -> List[str]:
    lines: Dict[str, List[int]] = {}
    for m in matches:
        lines.setdefault(m.file, []).append(m.line)
    return [f"{file}: {', '.join(map(str, numbers))}" for file, numbers in lines.items()]


def render(matches: List[Match], places: List[dict]) -> str:
    """Matches grouped by definition. `places` has one entry per match.

    The graph links functions, not lines, so a function is listed once per
    definition it uses, with every line where the name appears in it.
    """
    placed = list(zip(matches, places))
    uses: Dict[str, Dict[str, List[int]]] = {}
    for match, place in placed:
        for definition in place["uses"]:
            uses.setdefault(definition, {}).setdefault(f"{match.file} {place['inside']}", []).append(match.line)
    out = [f"[StreamRAG] All {len(matches)} grep matches, grouped by the definition they use "
           "(imports and types followed)."]
    definitions = [f"{m.file}:{m.line}:{m.text}" for m, p in placed if p["kind"] == "definition"]
    if definitions:
        out += ["", f"## Definitions ({len(definitions)})", *definitions]
    for definition, functions in uses.items():
        out += ["", f"## {definition} is used by {len(functions)}"]
        out += [f"{function}: {', '.join(map(str, lines))}" for function, lines in functions.items()]
    imports = [m for m, p in placed if p["kind"] == "import"]
    if imports:
        out += ["", f"## Imports ({len(imports)})", *by_file(imports)]
    unplaced = [m for m, p in placed if p["kind"] == "other" and not p["uses"]]
    if unplaced:
        out += ["", f"## Not placed ({len(unplaced)}): comments, strings, or the same name on an object "
                    "whose type is unknown"]
        out += [f"{m.file}:{m.line}:{m.text}" for m in unplaced] if len(unplaced) <= SHOW_UNPLACED \
            else by_file(unplaced)
    return "\n".join(out)


def main() -> int:
    if sys.argv[1] == "check":
        return 0 if symbols(sys.argv[2:]) else 1
    raw = sys.stdin.read()
    try:
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from streamrag.daemon_client import ensure_daemon, send_request
        project = os.path.realpath(os.environ.get("STREAMRAG_PROJECT") or os.getcwd())
        lines = raw.splitlines()
        matches = parse(lines)
        if len(matches) >= MIN_MATCHES and len(matches) == len(lines) and ensure_daemon(project):
            request = {"cmd": "place_matches", "names": symbols(sys.argv[2:]),
                       "matches": [[os.path.relpath(os.path.realpath(m.file), project), m.line] for m in matches]}
            reply = send_request(project, request, timeout=10.0)
            deadline = time.monotonic() + INDEX_WAIT_SECONDS
            while reply and reply.get("indexing") and time.monotonic() < deadline:
                time.sleep(0.2)
                reply = send_request(project, request, timeout=10.0)
            if reply and reply.get("places"):
                raw = render(matches, reply["places"]) + "\n"
    except Exception as exc:  # Searching must keep working whatever happens here
        print(f"[streamrag] plain grep output: {exc}", file=sys.stderr)
    try:
        sys.stdout.write(raw)
        sys.stdout.flush()
    except BrokenPipeError:  # `| head` has seen enough
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
    return 0 if raw else 1


if __name__ == "__main__":
    sys.exit(main())
