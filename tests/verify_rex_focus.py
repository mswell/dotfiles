"""Guided Mac client check. Only the operator supplies keyboard input."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import subprocess
import tempfile
import time


PROFILE = Path(__file__).resolve().parents[1] / "config/rex/init.lua"
SOURCE = "https://origin.invalid/focus"
CODEX = "https://codex.invalid/focus"
STEPS = [
    ("key 1", "After Ctrl+f selects the destination, type 1 and Enter."),
    ("query https://cht.sh/golang/map", "Ctrl+a i, golang Enter, map Enter."),
    ("key 2", "On the result press Enter, then type 2 and Enter."),
    ("agent pi", "Ctrl+a A."),
    ("open " + SOURCE, "Ctrl+a u, Enter on the only URL."),
    ("agent pi", "Ctrl+a P, named Enter."),
    ("open " + SOURCE, "Ctrl+a u, Enter on the only URL."),
    ("agent codex", "Ctrl+a C."),
    ("open " + SOURCE, "Ctrl+a u, Enter on the only URL."),
    ("open " + CODEX, "Only now select the new Codex tab, Ctrl+a u, Enter."),
]


def check(events):
    for i, event in enumerate(events):
        expected = STEPS[i][0] if i < len(STEPS) else "end of test"
        if event != expected:
            raise ValueError(f"step {i + 1}: expected {expected!r}, got {event!r}")
    return len(events) == len(STEPS)


def fixture(root, profile):
    for old, new in (
        ('PATH="$HOME/.local/bin:$PATH"', f'PATH="{root}"'),
        ('"/usr/bin/curl"', f'"{root}/curl"'),
        ('"/usr/bin/open"', f'"{root}/open"'),
    ):
        if profile.count(old) != 1:
            raise ValueError(f"Review the fixture before testing: expected one {old}")
        profile = profile.replace(old, new)
    scripts = {
        "origin": f'echo "{SOURCE}"\nwhile IFS= read -r line; do log "key $line"; done',
        "curl": 'for last do :; done\nlog "query $last"\necho RESULT',
        "open": 'log "open $*"',
    }
    for agent in ("pi", "codex"):
        scripts[agent] = f'echo "https://{agent}.invalid/focus"\nlog "agent {agent}"\nexec /bin/cat'
    for name, script in scripts.items():
        yield name, f"""#!/bin/sh
log() {{ printf '%s\\n' "$1" >> "{root}/events"; }}
{script}
"""
    yield "init.lua", profile


def prepare(root, profile):
    for name, text in fixture(root, profile):
        path = root / name
        path.write_text(text)
        path.chmod(0o600 if name == "init.lua" else 0o700)


def rex(*args):
    return json.loads(subprocess.check_output(
        ["rex", "--autostart=false", *args], timeout=15))


def watch(log, timeout=120):
    seen = -1
    while True:
        data = log.read_text()
        events = data.split("\n")[:-1]
        if check(events):
            return
        if len(events) != seen:
            seen = len(events)
            deadline = time.monotonic() + timeout
            print(STEPS[seen][1], flush=True)
        if time.monotonic() >= deadline:
            raise TimeoutError(f"No confirmation for {STEPS[seen][0]!r}")
        time.sleep(.15)


def run(root):
    for name, text in fixture(root, PROFILE.read_text()):
        path = root / name
        if path.is_symlink() or not path.is_file() or path.read_bytes() != text.encode():
            raise ValueError(f"Missing or changed fixture: {name}")
    config = rex("config", "check", "--json")
    installed = Path(config["path"])
    if config["diagnostics"] or installed.read_bytes() != (root / "init.lua").read_bytes():
        raise ValueError("Install this fixture in a disposable account first")
    rex("config", "reload", "--json")
    if rex("keymap", "--json")["diagnostics"]:
        raise ValueError("Rex rejected the test profile")
    log = root / "events"
    log.touch(exist_ok=False)
    suffix = root.name.split(".")[-1]
    with ExitStack() as sessions:
        for label, cmd in [
            ("from" + suffix, ["/bin/zsh", "-fi"]),
            ("to" + suffix, [str(root / "origin")]),
        ]:
            session = rex("new", "--json", "--window", label, "--shell=none", "-c", str(root),
                          "--env", f"HOME={root}", label, "--", *cmd)
            sessions.callback(subprocess.run, ["rex", "--autostart=false", "session",
                                               "kill", session["session_id"]], check=True)
        print(f"Select from{suffix}. Ctrl+f, search to{suffix}, Enter twice. No refocusing.")
        watch(log)
    print("PASS: selector, lookup, A/P/C history and explicit Codex selection")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path, nargs="?", help="prepared folder (omit to create)")
    args = parser.parse_args()
    if args.fixture is None:
        folder = Path(tempfile.mkdtemp(prefix="rexfocus.", dir="/tmp")).resolve()
        prepare(folder, PROFILE.read_text())
        print(folder)
    else:
        run(args.fixture.resolve())
