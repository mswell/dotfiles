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


FZF = shutil.which("fzf", path=os.environ.get("PATH", "") + ":/opt/homebrew/bin:/usr/local/bin")


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("rex"), "requires Rex for Mac")
class RexCase(unittest.TestCase):
    isolated_path = False
    include_fzf = False

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        profile = home / ".config/rex/init.lua"
        socket = str(home / "rex.sock")
        env = dict(HOME=str(home), PATH=os.environ["PATH"], DOTFILES=os.getcwd())
        (home / ".tmux.conf").write_text("set -g prefix C-a\n")
        subprocess.run(["bash", "install.sh", "--rex", "install"], env=env, check=True)
        if self.isolated_path:
            env["PATH"] = "/usr/bin:/bin"
        if self.include_fzf:
            (home / "fzf").symlink_to(FZF)
            env["PATH"] = f"{home.resolve()}:{env['PATH']}"
        server = subprocess.Popen([
            shutil.which("rex"), "server", "run", "--listen", socket, "--restore=false",
            "--state-dir", str(home / "state"), "--config", str(profile), "--log-level", "error",
        ], env=env)
        self.addCleanup(server.wait)
        self.addCleanup(server.terminate)
        for _ in range(100):
            if Path(socket).is_socket() or server.poll() is not None:
                break
            time.sleep(.03)
        self.home = home.resolve()
        self.env = env
        self.cli = [shutil.which("rex"), "-S", socket, "--autostart=false"]
        self.profile = profile
        result = json.loads(subprocess.check_output(
            [shutil.which("rex"), "-S", socket, "--autostart=false", "keymap", "--json"], env=env))
        self.assertEqual(result["diagnostics"], [])
        self.bindings = {}
        for binding in result["bindings"]:
            key = (binding.get("mode"), ">".join(binding["keys"]))
            self.assertNotIn(key, self.bindings)
            self.bindings[key] = (binding["action"], binding.get("args", {}))

    def rx(self, *args, script=None):
        return subprocess.check_output(self.cli + list(args), env=self.env, input=script, text=True)


class RexAgents(RexCase):
    isolated_path = True

    def setUp(self):
        super().setUp()
        self.project = self.home / "work ' $(touch surprise); $USER"
        self.project.mkdir()
        initial = json.loads(self.rx("new", "source", "-c", str(self.project),
                                     "--json", "--shell=none", "--", "/bin/cat"))
        self.session = initial["session_id"]
        self.block = initial["initial_windows"][0]["block_ids"][0]
        self.target = ["-s", self.session, "-b", self.block]
        self.rx("split", *self.target, "-c", "/", "--shell=none", "--", "/bin/cat")
        self.bin = self.home / ".local/bin"
        self.bin.mkdir(parents=True)

    def stub(self, name, url=None):
        path = self.bin / name
        output = f"echo {url}" if url else 'echo "${0##*/} $# $REX_BLOCK"\npwd -P'
        path.write_text(f"#!/bin/sh\n{output}\nexec /bin/cat\n")
        path.chmod(0o700)

    def windows(self):
        return json.loads(self.rx("session", "inspect", self.session, "--json"))["windows"]

    def launch(self, key, name=None):
        action, args = self.bindings[None, "ctrl+a>shift+" + key]
        self.assertEqual(args, {})
        if key != "p":
            return self.rx("do", *self.target, action)
        # Simulate only the native dialog in the installed profile.
        script = 'rex.ui.input = function() return rex.args.name, "cancelled" end\n'
        return self.rx("do", *self.target, "-", "--action", action, "--args",
                       json.dumps({"name": name} if name else {}), script=script + self.profile.read_text())

    def test_abort(self):
        before = self.windows()
        self.launch("p")
        self.assertEqual(self.windows(), before)
        for reason in ("pi", "Diretório"):
            with self.subTest(reason=reason):
                if reason == "pi":
                    (self.bin / "pi").touch()  # present but not executable
                else:
                    self.stub("pi")
                    self.project.rmdir()
                action, _ = self.bindings[None, "ctrl+a>shift+a"]
                result = subprocess.run(self.cli + ["do", *self.target, action],
                                        env=self.env, text=True, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(reason, result.stderr)
                self.assertEqual(self.windows(), before)

    def test_links_after_launch(self):
        source = "https://source.invalid/"
        self.rx("send", *self.target, source)
        self.rx("send-key", *self.target, "enter")
        opener = self.bin / "open"
        opened = self.home / "opened"
        opener.write_text(f'#!/bin/sh\necho "$@" >> "{opened}"\n')
        opener.chmod(0o700)
        script = """
rex.ui.pick = function(opts)
  assert(#opts.items == 1 and opts.items[1].title == rex.args.url, rex.json.encode(opts.items))
  if rex.args.cancel then return nil, "cancelled" end
  return opts.items[1].id
end
""" + self.profile.read_text().replace("/usr/bin/open", str(opener))

        def links(url, cancel=False):
            # Follow the server's active pane without restoring the original focus.
            state = json.loads(self.rx("session", "inspect", self.session, "--json"))
            active = next(w for w in state["windows"] if w["window_id"] == state["active_window_id"])
            self.rx("do", "-s", self.session, "-b", active["focused_block_id"], "-",
                    "--action", self.bindings[None, "ctrl+a>u"][0],
                    "--args", json.dumps(dict(url=url, cancel=cancel)), script=script)

        other = json.loads(self.rx("new", "other", "--json", "--shell=none", "--", "/bin/cat"))
        before = json.loads(self.rx("session", "inspect", other["session_id"], "--json"))
        for key, program, label in [("a", "pi", "Pi"), ("p", "pi", "Named"), ("c", "codex", "Codex")]:
            with self.subTest(key=key):
                self.rx("focus", self.block)
                agent = f"https://{program}.invalid/{key}"
                self.stub(program, agent)
                self.launch(key, label)
                window = self.windows()[-1]
                self.assertEqual(window["label"], label)
                block = window["focused_block_id"]
                for _ in range(100):
                    if agent in self.rx("capture", "-s", self.session, "-b", block, "--trim"):
                        break
                    time.sleep(.03)
                else:
                    self.fail("Missing agent URL")
                links(source, cancel=True)
                self.assertFalse(opened.exists())
                links(source)
                self.assertEqual(opened.read_text().splitlines(), [source])
                self.rx("focus", block)
                links(agent)
                self.assertEqual(opened.read_text().splitlines(), [source, agent])
                opened.unlink()
        after = json.loads(self.rx("session", "inspect", other["session_id"], "--json"))
        for field in ("active_window_id", "windows"):
            self.assertEqual(after[field], before[field])

    def test_launch(self):
        self.stub("pi")
        self.stub("codex")
        for key, program, name in [("a", "pi", None), ("p", "pi", "a ' $(touch surprise); $USER"),
                                   ("c", "codex", None)]:
            with self.subTest(key=key):
                count = len(self.windows())
                self.launch(key, name)
                windows = self.windows()
                self.assertEqual(len(windows), count + 1)
                window = windows[-1]
                if name:
                    self.assertEqual(window["label"], name)
                block = window["focused_block_id"]
                for _ in range(100):
                    lines = self.rx("capture", "-s", self.session, "-b", block, "--trim", "--unwrap").splitlines()
                    if len(lines) >= 2:
                        break
                    time.sleep(.03)
                self.assertEqual(lines, [f"{program} 0 {block}", str(self.project)])
                self.assertFalse(list(self.home.rglob("surprise")))


class ProjectPicker:
    def choose(self, query, path="", cancel=False, client="client:test", remote=False):
        # Drive the installed action in Rex's Lua VM with a simulated Mac UI.
        # All session calls still use the disposable server.
        script = """
local run
rex.action = function(a) if a.name == "sessionizer" then run = a.run end end
""" + self.profile.read_text() + """
local result = {}
rex.ui.input = function() return rex.args.query, "cancelled" end
rex.ui.pick = function(opts)
  result.items = opts.items
  for _, item in ipairs(opts.items) do
    if not rex.args.cancel and item.subtitle == rex.args.path then return item.id end
  end
  return nil, "cancelled"
end
rex.client.queue = function(name, args)
  assert(name == "session.select")
  result.selected = args.session_id
end
local ok, err = pcall(run, {client_id = rex.args.client, server = rex.args.server})
if not ok then result.error = tostring(err) end
return result
"""
        args = dict(query=query, path=str(path), cancel=cancel)
        if remote:
            args["server"] = "remote"
        if client:
            args["client"] = client
        return json.loads(self.rx("do", "-", "--args", json.dumps(args), script=script))


@unittest.skipUnless(FZF and shutil.which("git") and shutil.which("tmux"), "requires git, fzf and tmux")
class Migration(ProjectPicker, RexCase):
    isolated_path = True
    include_fzf = True

    def test_migration(self):
        def run(*args, **env):
            return subprocess.check_output(args, env={**self.env, **env}, text=True)

        project = self.home / "Projects/example"
        tree = self.home / "outside/nested/tree one"
        project.mkdir(parents=True)
        git = ["git", "-C", project]
        run(*git, "init", "-q")
        run(*git, "-c", "user.email=test@example.invalid", "-c", "user.name=test",
            "commit", "--allow-empty", "-qm", "fixture")
        run(*git, "worktree", "add", "--quiet", "--detach", tree)
        session = self.choose("tree", tree)["selected"]

        def inspect():
            return json.loads(self.rx("session", "inspect", session, "--json"))

        origin, = inspect()["windows"]
        source = origin["focused_block_id"]
        target = ["-s", session, "-b", source]
        marker = self.home / "ready"
        self.rx("send", *target, f"pwd -P > {marker}")
        self.rx("send-key", *target, "Enter")
        for _ in range(100):
            if marker.exists() and marker.stat().st_size:
                break
            time.sleep(.03)
        self.assertEqual(marker.read_text().strip(), str(tree))
        stub = self.home / ".local/bin/pi"
        stub.parent.mkdir(parents=True)
        stub.write_text('#!/bin/sh\necho "fixture $$"\npwd -P\nexec /bin/cat\n')
        stub.chmod(0o700)
        action, _ = self.bindings[None, "ctrl+a>shift+a"]
        self.rx("do", *target, action)
        state = inspect()
        self.assertEqual(state["active_window_id"], origin["window_id"])
        current, agent = state["windows"]
        self.assertEqual(current["window_id"], origin["window_id"])
        self.assertEqual(current["focused_block_id"], source)
        block = agent["focused_block_id"]
        for _ in range(100):
            output = self.rx("capture", "-s", session, "-b", block, "--trim", "--unwrap")
            if str(tree) in output:
                break
            time.sleep(.03)
        self.assertEqual(output.splitlines()[1:], [str(tree)])
        self.assertRegex(output.splitlines()[0], r"^fixture [0-9]+$")

        # Each CLI call reconnects to the same server without a Mac client.
        def process():
            return json.loads(self.rx("block", "call", "-s", session, "-b", block, "process"))["foreground"]

        before = process()
        self.assertEqual(before["cwd"], str(tree))
        self.assertEqual(before["pid"], int(output.split()[1]))
        self.assertEqual(self.choose("tree", tree)["selected"], session)
        self.assertEqual([w["window_id"] for w in inspect()["windows"]], [origin["window_id"], agent["window_id"]])
        after = process()
        self.assertEqual(after["pid"], before["pid"])
        self.assertEqual(after["cwd"], before["cwd"])

        # Expose only the commands required by the theme switcher.
        tools = self.home / "tools"
        tools.mkdir()
        for name in ("bash", "cat", "dirname", "ln", "mkdir", "readlink", "sleep", "uname", "zsh"):
            (tools / name).symlink_to(shutil.which(name))
        (tools / "pkill").symlink_to("/usr/bin/true")
        for variant, color in (("wellpunk-light", "e1e2e7"), ("wellpunk-dark", "1a1b26")):
            run("bash", "config/hypr/scripts/theme-switch.sh", variant, PATH=str(tools))
            osc = run("zsh", "-f", "-c", "source config/zsh/runtime.zsh; rex_terminal_theme", REX_BLOCK=source)
            self.assertIn(f"\033]11;#{color}\a", osc)

        conf = self.home / ".tmux.conf"
        self.assertEqual(conf.read_text(), "set -g prefix C-a\n")
        tmux = [shutil.which("tmux"), "-S", self.home / "tmux.sock", "-f", conf]
        run(*tmux, "new-session", "-d", "-s", "fixture", "-c", tree, "/bin/cat")
        self.addCleanup(subprocess.run, tmux + ["kill-server"], env=self.env)
        run("bash", "install.sh", "--rex", "rollback")
        self.assertFalse(self.profile.exists())
        self.assertEqual(conf.read_text(), "set -g prefix C-a\n")
        self.assertEqual(run(*tmux, "show-options", "-gv", "prefix").strip(), "C-a")
        run(*tmux, "send-keys", "-t", "fixture", "back-in-tmux", "Enter")
        for _ in range(100):
            screen = run(*tmux, "capture-pane", "-pt", "fixture")
            if "back-in-tmux" in screen:
                break
            time.sleep(.03)
        self.assertIn("back-in-tmux", screen)


class RexKeys(ProjectPicker, RexCase):
    @unittest.skipUnless(shutil.which("fzf"), "requires fzf")
    def test_projects(self):
        project = self.home / "Projects/company/demo one"
        other = self.home / "Work/demo one"
        for path in (project, other):
            path.mkdir(parents=True)
        (self.home / "alias").symlink_to(project)
        result = self.choose("'demo one", project)
        self.assertNotIn("error", result)
        self.assertCountEqual([row["subtitle"] for row in result["items"]], [str(project), str(other)])
        session = result["selected"]
        self.rx("send", "-s", session, "pwd > initial-directory; cd /")
        self.rx("send-key", "-s", session, "Enter")
        marker = project / "initial-directory"
        for _ in range(100):
            if marker.exists() and marker.stat().st_size:
                break
            time.sleep(.03)
        self.assertEqual(marker.read_text().strip(), str(project))
        self.assertEqual(self.choose("'demo one", project)["selected"], session)
        self.assertNotEqual(self.choose("'demo one", other)["selected"], session)
        self.assertEqual(len(json.loads(self.rx("ls", "--json"))["sessions"]), 2)

    @unittest.skipUnless(shutil.which("fzf"), "requires fzf")
    def test_open_session_and_control_characters(self):
        unusual = self.home / "other\rthing"
        unusual.mkdir()
        session = json.loads(self.rx("new", "manual", "--json", "--shell=none", "--", "cat"))["session_id"]
        result = self.choose("", session)
        self.assertNotIn("error", result)
        self.assertEqual(result["selected"], session)
        self.assertIn(str(unusual), [item["subtitle"] for item in result["items"]])

    def test_sources_and_cancel(self):
        project = self.home / "Projects/sample"
        recent = self.home / "deep/nested/recent"
        tree = recent.parent / "tree one"
        for path in (project, recent, tree):
            path.mkdir(parents=True)
        (project / ".git").mkdir()
        for name, command in {
            "zoxide": 'echo "$HOME/deep/nested/recent"',
            "git": """printf 'worktree %s\\0' "$HOME/deep/nested/tree one" """,
            "fzf": "cat",
        }.items():
            tool = self.home / name
            tool.write_text("#!/bin/sh\n" + command + "\n")
            tool.chmod(0o700)
        self.env["PATH"] = str(self.home) + ":" + self.env["PATH"]
        before = self.rx("ls", "--json")
        result = self.choose("", tree, cancel=True)
        self.assertNotIn("error", result)
        paths = [item["subtitle"] for item in result["items"]]
        for expected in (project, recent, tree):
            self.assertIn(str(expected), paths)
        self.assertNotIn("selected", result)
        self.assertEqual(self.rx("ls", "--json"), before)
        self.assertIn("cliente", self.choose("", tree, client=None)["error"])
        self.assertIn("cliente", self.choose("", tree, remote=True)["error"])
        self.assertNotIn("selected", self.choose(None, tree))
        self.assertEqual(self.rx("ls", "--json"), before)


    def test_missing_fzf(self):
        # Simulate a machine with no fzf, including in Homebrew's fallback paths.
        (self.home / "sitecustomize.py").write_text("import shutil\nshutil.which = lambda name: None\n")
        self.env["PYTHONPATH"] = str(self.home)
        self.assertIn("brew install fzf", self.choose("")["error"])

    def check(self, shortcut, action, mode=None, **args):
        sequence = shortcut if mode else "ctrl+a>" + shortcut
        with self.subTest(sequence=sequence, mode=mode):
            self.assertEqual(self.bindings.get((mode, sequence)), (action, args))

    def test_ctrl_f(self):
        self.assertEqual(self.bindings.get((None, "ctrl+f")), ("zsh_sessionizer", {}))
        script = """
local run
rex.action = function(a) if a.name == "zsh_sessionizer" then run = a.run end end
""" + self.profile.read_text() + """
local actions = {}
rex.ui.input = function() table.insert(actions, "search"); return nil, "cancelled" end
rex.client.queue = function(name, args)
  assert(name == "pane.send_key" and args.key == "ctrl+f")
  table.insert(actions, "forward")
end
rex.block.call = function(_, method)
  if method == "process" then return {foreground = {name = rex.args.program}} end
  assert(method == "input_mode")
  return {canonical = rex.args.canonical, echo = false}
end
run({client_id = "client:test", server = rex.args.server})
return actions
"""
        for program, canonical, server, expected in [
            ("zsh", False, None, "search"), ("zsh", True, None, "forward"),
            ("zsh", False, "remote", "forward"), ("tmux", False, None, "forward"),
            ("vim", False, None, "forward"), ("cat", True, None, "forward"),
        ]:
            args = dict(program=program, canonical=canonical)
            if server:
                args["server"] = server
            with self.subTest(args=args):
                self.assertEqual(json.loads(self.rx("do", "-", "--args", json.dumps(args),
                                                    script=script)), [expected])

    def test_copy_mode(self):
        self.check("esc", "pane.copy_mode.enter")
        self.check("p", "pane.paste")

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
        self.check("f", "sessionizer")


if __name__ == "__main__":
    unittest.main()
