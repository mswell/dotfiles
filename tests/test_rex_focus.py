"""Regression cases for the live client's event checker."""

import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from verify_rex_focus import CODEX, PROFILE, SOURCE, check, prepare, run, watch


class Focus(unittest.TestCase):
    def setUp(self):
        self.events = [
            "key 1", "query https://cht.sh/golang/map", "key 2",
            "agent pi", "open " + SOURCE, "agent pi", "open " + SOURCE,
            "agent codex", "open " + SOURCE, "open " + CODEX,
        ]

    def test_only_explicit_selection_changes_history(self):
        self.assertTrue(check(self.events))
        for i in (4, 6, 8):
            with self.subTest(index=i), self.assertRaisesRegex(ValueError, "open"):
                check(self.events[:i] + ["open " + CODEX] + self.events[i+1:])

    def test_selector_stayed_in_zsh(self):
        self.assertFalse(check([]))
        with self.assertRaisesRegex(ValueError, "key 1"):
            check(self.events[1:])

    def test_enter_leaked_to_source_or_result_never_closed(self):
        with self.assertRaisesRegex(ValueError, "key 2"):
            check(self.events[:2] + ["key "] + self.events[2:])
        self.assertFalse(check(self.events[:2]))

    def test_extra_open(self):
        with self.assertRaises(ValueError):
            check(self.events + ["open " + CODEX])

    def test_prepare_is_private_and_refuses_profile_drift(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(ValueError):
                prepare(root, "unexpected")
            self.assertFalse((root / "init.lua").exists())
            prepare(root, PROFILE.read_text())
            profile = (root / "init.lua").read_text()
            self.assertNotIn("$HOME/.local/bin:$PATH", profile)
            for name in ("curl", "open"):
                self.assertIn(str(root / name), profile)
                self.assertNotIn("/usr/bin/" + name, profile)
            for name in ("pi", "codex", "curl", "open"):
                self.assertEqual((root / name).stat().st_mode & 0o777, 0o700)

    def test_reject_modified_fixture_before_reload(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("init.lua", "pi", "curl", "origin"):
                with self.subTest(name=name):
                    prepare(root, PROFILE.read_text())
                    (root / name).write_text("changed")
                    with self.assertRaisesRegex(ValueError, name):
                        with patch("verify_rex_focus.rex", side_effect=AssertionError):
                            run(root)

    def test_timeout_reports_missing_key(self):
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "events"
            log.write_text("key 1\nquery https://cht.sh/golang/map\n")
            with patch("builtins.print"), self.assertRaisesRegex(TimeoutError, "key 2"):
                watch(log, timeout=0)

    def test_cleanup_on_interrupt(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            prepare(root, PROFILE.read_text())
            replies = [
                {"path": str(root / "init.lua"), "diagnostics": []},
                {}, {"diagnostics": []}, {"session_id": "one"}, {"session_id": "two"},
            ]
            with patch("verify_rex_focus.rex", side_effect=replies), patch("builtins.print"), \
                    patch("verify_rex_focus.watch", side_effect=KeyboardInterrupt), \
                    patch("subprocess.run") as close, self.assertRaises(KeyboardInterrupt):
                run(root)
            self.assertEqual([call.args[0][-2:] for call in close.call_args_list],
                             [["kill", "two"], ["kill", "one"]])

    def test_local_stubs_emit_the_expected_sequence(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            prepare(root, PROFILE.read_text())

            def emit(cmd, *args, keys=""):
                subprocess.run([root / cmd, *args], text=True, input=keys,
                               stdout=subprocess.PIPE, check=True)

            emit("origin", keys="1\n")
            emit("curl", "-q", "https://cht.sh/golang/map")
            emit("origin", keys="2\n")
            for agent in ("pi", "pi", "codex"):
                emit(agent)
                emit("open", SOURCE)
            emit("open", CODEX)
            self.assertTrue(check((root / "events").read_text().splitlines()))
