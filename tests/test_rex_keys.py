"""Check the installed profile through an isolated Rex server on macOS."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("rex"), "requires Rex for Mac")
class RexKeys(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        profile = home / ".config/rex/init.lua"
        socket = str(home / "rex.sock")
        env = dict(HOME=str(home), PATH=os.environ["PATH"], DOTFILES=os.getcwd())
        subprocess.run(["bash", "install.sh", "--rex", "install"], env=env, check=True)
        server = subprocess.Popen([
            "rex", "server", "run", "--listen", socket, "--restore=false",
            "--state-dir", str(home / "state"), "--config", str(profile), "--log-level", "error",
        ], env=env)
        self.addCleanup(server.wait)
        self.addCleanup(server.terminate)
        for _ in range(100):
            if Path(socket).is_socket() or server.poll() is not None:
                break
            time.sleep(.03)
        result = json.loads(subprocess.check_output(
            ["rex", "-S", socket, "--autostart=false", "keymap", "--json"], env=env))
        self.assertEqual(result["diagnostics"], [])
        self.bindings = {}
        for binding in result["bindings"]:
            key = (binding.get("mode"), ">".join(binding["keys"]))
            self.bindings.setdefault(key, (binding["action"], binding.get("args", {})))

    def check(self, shortcut, action, mode=None, **args):
        sequence = shortcut if mode else "ctrl+a>" + shortcut
        with self.subTest(sequence=sequence, mode=mode):
            self.assertEqual(self.bindings.get((mode, sequence)), (action, args))

    def test_shortcuts(self):
        self.check("ctrl+a", "pane.send_key", key="ctrl+a")
        self.check("r", "client.config.reload")
        self.check("shift+\\", "pane.split", direction="right")
        self.check("-", "pane.split", direction="down")
        for letter, direction in zip("hjkl", ("left", "down", "up", "right")):
            self.check(letter, "pane.focus", direction=direction)
            self.check("shift+" + letter, "pane.resize", direction=direction, amount=5)
            self.check(letter, "pane.resize", mode="resize", direction=direction, amount=5)
            self.check("shift+" + letter, "pane.resize", mode="resize", direction=direction, amount=5)
        self.check("ctrl+r", "client.mode.enter", name="resize")
        for key in ("esc", "enter"):
            self.check(key, "client.mode.exit", mode="resize")
        for index in range(1, 10):
            self.check(str(index), "client.tab.goto", index=index)
        self.check("c", "client.tab.new")
        self.check("n", "client.tab.next")
        self.check(",", "client.tab.rename")
        self.check("z", "pane.zoom")
        self.check("s", "session.switch")


if __name__ == "__main__":
    unittest.main()
