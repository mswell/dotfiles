import json
import os
import shutil
import subprocess
import time
import unittest

from test_rex_keys import RexCase


requires_fzf = unittest.skipUnless(
    shutil.which("fzf", path=os.environ.get("PATH", "") + ":/opt/homebrew/bin:/usr/local/bin"),
    "requires fzf",
)


class Utilities(RexCase):
    def setUp(self):
        super().setUp()
        s = json.loads(self.rx("new", "source", "--json", "--shell=none", "--", "/bin/cat"))
        self.session = s["session_id"]
        self.block = s["initial_windows"][0]["block_ids"][0]
        self.target = ["-s", self.session, "-b", self.block]

    def focus(self):
        windows = json.loads(self.rx("session", "inspect", self.session, "--json"))["windows"]
        self.assertEqual(len(windows), 1)
        return windows[0]["focused_block_id"]

    def launch(self, key, **args):
        action, _ = self.bindings[None, "ctrl+a>" + key]
        script = """
rex.ui.pick = function(opts)
  for _, item in ipairs(opts.items) do
    if item.title == rex.args.choice then return item.id end
  end
  return nil, "cancelled"
end

"""
        return subprocess.check_output(
            self.cli + ["do", *self.target, "-", "--action", action, "--args", json.dumps(args)],
            env=self.env, text=True, stderr=subprocess.PIPE,
            input=script + self.profile.read_text()
            .replace("/usr/bin/curl", str(self.home / "bin/curl"))
            .replace("/usr/bin/open", str(self.home / "bin/open")))

    def dismiss(self, key):
        block = self.focus()
        self.assertNotEqual(block, self.block)
        self.rx("send-key", "-s", self.session, "-b", block, key)
        for _ in range(100):
            if self.focus() == self.block:
                return
            time.sleep(.03)
        self.fail("Focus did not return")

    def test_float(self):
        self.rx("split", *self.target, "--shell=none", "--", "/bin/cat")
        self.block = self.focus()
        self.assertNotEqual(self.block, self.target[-1])
        self.target[-1] = self.block
        self.launch("space")
        self.dismiss("ctrl+d")

    def stub(self, name, response):
        path = self.home / "bin" / name
        path.parent.mkdir(exist_ok=True)
        path.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$HOME/args"\n' + response)
        path.chmod(0o700)

    def wait_screen(self, expected):
        block = self.focus()
        self.assertNotEqual(block, self.block)
        for _ in range(100):
            screen = self.rx("capture", "-s", self.session, "-b", block, "--trim", "--unwrap")
            if expected in screen:
                return
            time.sleep(.03)
        self.fail(screen)

    @requires_fzf
    def test_cht(self):
        for choice, route, response, expected in [
            ("", "golang/", "echo synthetic", "synthetic"),
            ("git", "git~", "exit 22", "Falha"),
        ]:
            self.stub("curl", response)
            self.launch("i")
            self.wait_screen("golang")
            target = ["-s", self.session, "-b", self.focus()]
            if choice:
                self.rx("send", *target, choice)
            self.rx("send-key", *target, "enter")
            self.wait_screen("Consulta")
            self.rx("send", *target, "a &/$(touch surprise)")
            self.rx("send-key", *target, "enter")
            self.wait_screen(expected)
            self.assertIn("https://cht.sh/" + route + "a%20%26%2F%24%28touch%20surprise%29",
                          (self.home / "args").read_text().splitlines())
            self.rx("send", *target, "z")
            self.dismiss("enter")
        self.assertFalse(list(self.home.rglob("surprise")))

    @requires_fzf
    def test_cht_cancel(self):
        for query in (False, True):
            self.launch("i")
            self.wait_screen("golang")
            if query:
                self.rx("send-key", "-s", self.session, "-b", self.focus(), "enter")
                self.wait_screen("Consulta")
            self.dismiss("escape")
        self.assertFalse((self.home / "args").exists())

    def test_links(self):
        self.stub("open", "exit 0")
        url = "https://example.test/O'Reilly/a(b)?x=1&y=$HOME#section,"
        history = ("ftp://bad https:///bad http://first.test URL=" + url +
                   " 'http://quoted.test' `http://code.test` " +
                   '"https://example.test/a)" [site](https://example.test).\n' + "line\n" * 100)
        self.rx("send", *self.target, "--", history)
        for _ in range(80):
            if "line" in self.rx("capture", *self.target, "--trim"):
                break
            time.sleep(.03)
        args = self.home / "args"
        self.launch("u")
        self.launch("u", choice="ftp://bad")
        self.assertFalse(args.exists())
        self.launch("u", choice=url)
        self.assertEqual(args.read_text().splitlines(), [url])
        for link in ["http://quoted.test", "http://code.test", "https://example.test/a)", "https://example.test"]:
            self.launch("u", choice=link)
            self.assertEqual(args.read_text().splitlines(), [link])
        self.stub("open", "exit 1")
        with self.assertRaises(subprocess.CalledProcessError) as error:
            self.launch("u", choice=url)
        self.assertIn("Falha ao abrir URL", error.exception.stderr)
        self.assertEqual(self.focus(), self.block)

    def test_empty(self):
        with self.assertRaises(subprocess.CalledProcessError) as error:
            self.launch("u")
        self.assertIn("Nenhuma URL HTTP ou HTTPS", error.exception.stderr)
        self.assertEqual(self.focus(), self.block)


if __name__ == "__main__":
    unittest.main()
