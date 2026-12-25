"""`#define grep streamrag`: grouping grep's matches, and leaving every other command alone."""

import json
import os
import subprocess
import sys

import pytest

from streamrag.daemon import StreamRAGDaemon
from streamrag.grep import Match, render, symbols

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(ROOT, "hooks", "scripts", "define_grep.py")


def hook(command, cwd):
    done = subprocess.run([sys.executable, HOOK], input=json.dumps({"tool_input": {"command": command}, "cwd": cwd}),
                          capture_output=True, text=True, check=True)
    return json.loads(done.stdout)["hookSpecificOutput"]["updatedInput"]["command"] if done.stdout else None


@pytest.mark.parametrize("arguments, expected", [
    (["-rn", "close", "."], ["close"]),
    (["-rnE", r"\bdrain\b", "--include=*.py", "."], ["drain"]),
    (["-rn", r"\.close(", "src"], ["close"]),
    (["-rn", r"def fetch\|fetch(", "."], ["fetch", "fetch"]),
    (["-rnE", r"_find\b|import .*_compat", "."], ["_find"]),  # A name among other patterns
    (["-n", "close", "a.py"], None),  # One file
    (["-rl", "close", "."], None),  # File names only
    (["-rni", "close", "."], None),
    (["-rn", "TODO: fix", "."], None),
    (["-rn", "a.*b", "."], None),
])
def test_only_searches_for_names_are_grouped(arguments, expected):
    assert symbols(arguments) == expected


@pytest.mark.parametrize("command, changed", [
    ("grep -rn close .", True),
    ("grep -rn close . | head -20", True),
    ("cd src && grep -rnE 'close' . | grep -v '^./tests'; echo done", True),
    ("grep -rn close . | wc -l", False),
    ("grep -rn close . | xargs sed -i s/a/b/", False),
    ("grep -rn close . > out.txt", False),
    ("x=$(grep -rn close .)", False),
    ("grep -n close a.py", False),
    ("git log", False),
])
def test_hook_leaves_commands_that_process_the_output(tmp_path, command, changed):
    assert (hook(command, str(tmp_path)) is not None) is changed


def test_matches_go_to_the_definition_their_function_uses(tmp_path):
    (tmp_path / "a.py").write_text("class A:\n    def close(self): pass\n\ndef use_a(a: A):\n    a.close()\n")
    (tmp_path / "b.py").write_text("class B:\n    def close(self): pass\n    def stop(self):\n        self.close()\n"
                                   "# close\n")
    daemon = StreamRAGDaemon(str(tmp_path))
    daemon._maybe_auto_init()
    places = daemon.handle_place_matches({"names": ["close"], "matches": [
        ["a.py", 2], ["a.py", 5], ["b.py", 4], ["b.py", 5]]})["places"]
    assert [p["kind"] for p in places] == ["definition", "other", "other", "other"]
    assert [p["uses"] for p in places] == [[], ["A.close (a.py:2)"], ["B.close (b.py:2)"], []]


def test_no_match_is_dropped():
    matches = [Match("a.py", n, "x") for n in range(1, 31)]
    kinds = ["definition", "import", "other"] * 10
    places = [{"kind": k, "uses": ["f (a.py:1)"] if n % 2 else [], "inside": "g"} for n, k in enumerate(kinds)]
    places = [{**p, "uses": []} if p["kind"] != "other" else p for p in places]
    text = render(matches, places)
    assert all(str(m.line) in text for m in matches)


def test_defined_grep_still_behaves_like_grep(tmp_path):
    (tmp_path / "a.txt").write_text("hello\n")
    env = {**os.environ, "STREAMRAG_DISABLE_DAEMON": "1"}

    def run(command):
        return subprocess.run(["bash", "-c", hook(command, str(tmp_path))], cwd=tmp_path, env=env,
                              capture_output=True, text=True)

    assert run("grep -rn hello .").stdout == "./a.txt:1:hello\n"
    assert run("grep -rn missing .").returncode == 1
    assert run("grep -rl hello .").stdout == "./a.txt\n"
