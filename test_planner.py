import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from planner import plan


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "Downloads"
        self.root.mkdir()

    def add(self, name):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"synthetic")

    def rows(self, **kwargs):
        return {row["name"]: row for row in plan(self.root, **kwargs)["results"]}

    def test_categories_and_holds(self):
        self.add("Music/one.WAV")
        self.add("Picture/one.png")
        self.add("Docs/one.pdf")
        self.add("Films/one.mp4")
        self.add("Mixed/one.pdf")
        self.add("Mixed/one.wav")
        self.add("Unknown/one.bin")
        self.add("Bundle (2)/one.pdf")
        self.add("Bundle.zip")
        self.add("Collision/one.png")
        self.add("02 Images/collision/old.jpg")
        self.add("Nested/one.wav")
        (self.root / "Nested/empty").mkdir()
        (self.root / "Empty").mkdir()
        rows = self.rows()
        for source, cat in [("Music", "01 Audio"), ("Picture", "02 Images"),
                            ("Docs", "03 Documents"), ("Films", "04 Video")]:
            self.assertEqual(rows[source]["destination"], f"{cat}/{source}")
        for name in ["Mixed", "Unknown", "Bundle (2)", "Bundle.zip", "Collision", "Nested", "Empty"]:
            self.assertEqual(rows[name]["decision"], "leave")

    def test_symlink(self):
        self.add("Folder/one.wav")
        try:
            (self.root / "Folder/link").symlink_to(self.root / "Folder/one.wav")
        except OSError:
            self.skipTest("symlinks unavailable")
        self.assertEqual(self.rows()["Folder"]["decision"], "leave")

    def test_limits(self):
        self.add("A/one.wav")
        self.add("B/one.wav")
        result = plan(self.root, max_entries=3)
        self.assertFalse(result["complete"])
        self.assertFalse(any(row["destination"] for row in result["results"]))
        self.add("Deep/a/b/c.wav")
        self.assertEqual(self.rows(max_depth=1)["Deep"]["decision"], "leave")

    def test_cli_report(self):
        self.add("Music/one.wav")
        exe = Path(__file__).with_name("planner.py")
        out = self.root.parent / "report.json"
        cmd = [sys.executable, str(exe), str(self.root), "--json-report"]
        good = subprocess.run(cmd + [str(out)], capture_output=True)
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual(json.loads(out.read_text())["source_mutations"], 0)
        self.assertEqual(subprocess.run(cmd + [str(out)], capture_output=True).returncode, 1)
        self.assertEqual(subprocess.run(cmd + [str(self.root / "report.json")], capture_output=True).returncode, 1)
        self.assertFalse((self.root / "report.json").exists())
        self.assertEqual((self.root / "Music/one.wav").read_bytes(), b"synthetic")


if __name__ == "__main__":
    unittest.main()
