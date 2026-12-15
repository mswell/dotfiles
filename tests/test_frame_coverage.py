import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CHECK = Path(__file__).resolve().parents[1] / ".agents/skills/deliver-spec/scripts/check_frames.py"


class FrameCoverageTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.frames = [{"id": "a", "name": "List"}, {"id": "b", "name": "Detail"}]
        self.rows = [dict(frame, path=frame["id"] + ".png") for frame in self.frames]
        for row in self.rows:
            (self.root / row["path"]).write_bytes(b"fixture")

    def check(self, status, *messages):
        for name, data in [("frames", self.frames), ("evidence", self.rows)]:
            (self.root / name).write_text(json.dumps(data), encoding="utf-8")
        result = subprocess.run(
            [sys.executable, str(CHECK), "frames", "evidence"],
            cwd=self.root, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, status, result.stderr)
        for message in messages:
            self.assertIn(message, result.stdout + result.stderr)

    def test_order_does_not_matter(self):
        self.rows.reverse()
        self.check(0, "2/2")

    def test_equal_totals_can_hide_missing_or_unexpected_ids(self):
        self.rows[1]["id"] = "c"
        self.check(1, "missing: b", "unexpected: c")

    def test_duplicates_and_renames(self):
        self.frames.append(self.frames[0])
        self.rows.append(self.rows[0])
        self.rows[1]["name"] = "Old detail"
        self.check(1, "duplicate frame: a", "duplicate evidence: a", "name mismatch: b")

    def test_missing_and_empty_files(self):
        (self.root / "a.png").unlink()
        (self.root / "b.png").write_bytes(b"")
        self.check(1, "unavailable: a", "unavailable: b")

    def test_shared_paths_require_review(self):
        self.rows[1]["path"] = "./a.png"
        self.check(0, "review shared capture: a, b")

    def test_row_without_path_is_invalid(self):
        del self.rows[0]["path"]
        self.check(1, "invalid row 1")

    def test_empty_inputs_cannot_pass(self):
        self.frames = self.rows = []
        self.check(1, "empty")


if __name__ == "__main__":
    unittest.main()
