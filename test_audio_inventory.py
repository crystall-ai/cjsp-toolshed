import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("audio_inventory.py")


class InventoryCLI(unittest.TestCase):
    def setUp(self):
        self.sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(self.sandbox.cleanup)
        self.home = Path(self.sandbox.name).resolve()
        self.root = self.home / "source"
        self.root.mkdir()
        (self.root / "sub").mkdir()
        (self.root / "sample.WAV").write_bytes(b"123")
        (self.root / "sub" / "sample.flac").write_bytes(b"12345")
        (self.root / "not-audio.txt").write_bytes(b"abc")

    def run_cli(self, *args, root=None):
        return subprocess.run([sys.executable, str(SCRIPT), str(self.root if root is None else root), *map(str, args)], capture_output=True, text=True, check=False)

    def test_complete(self):
        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["status"], "complete")
        self.assertEqual(data["summary"]["audio_candidates"], 2)
        self.assertEqual(data["summary"]["total_bytes"], 8)
        self.assertEqual(data["summary"]["formats"], {"flac": {"files": 1, "bytes": 5}, "wav": {"files": 1, "bytes": 3}})
        self.assertEqual([i["path"] for i in data["files"]], ["sample.WAV", "sub/sample.flac"])

    def test_limits(self):
        for flag, value, reason in [("--max-depth", 0, "depth_limit"), ("--max-items", 1, "item_limit"), ("--max-directories", 1, "directory_limit"), ("--max-seconds", 0.000000001, "time_limit")]:
            with self.subTest(flag=flag):
                proc = self.run_cli(flag, value)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                data = json.loads(proc.stdout)
                self.assertEqual(data["status"], "partial")
                self.assertIn(reason, data["partial_reasons"])

    def test_report(self):
        report = self.home / "report.json"
        proc = self.run_cli("--report", report)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(report.read_text())["summary"]["total_bytes"], 8)
        original = report.read_bytes()
        self.assertEqual(self.run_cli("--report", report).returncode, 1)
        self.assertEqual(report.read_bytes(), original)
        inside = self.root / "report.json"
        self.assertEqual(self.run_cli("--report", inside).returncode, 1)
        self.assertFalse(inside.exists())

    def test_link_skip_and_root_reject(self):
        outside = self.home / "outside"
        outside.mkdir()
        (outside / "third.wav").write_bytes(b"not counted")
        link = self.root / "link"
        try:
            link.symlink_to(outside, target_is_directory=True)
            (self.root / "linked.wav").symlink_to(outside / "third.wav")
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation unavailable")
        proc = self.run_cli()
        self.assertEqual(proc.returncode, 2, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["summary"]["total_bytes"], 8)
        self.assertEqual(data["summary"]["link_or_reparse_skipped"], 2)
        self.assertEqual(self.run_cli(root=link).returncode, 1)

    def test_overlapping_roots(self):
        self.assertEqual(self.run_cli(self.root / "sub").returncode, 1)

    def test_invalid_limit_or_root(self):
        self.assertNotEqual(self.run_cli("--max-seconds", "nan").returncode, 0)
        self.assertEqual(self.run_cli(root=self.home / "missing").returncode, 1)


if __name__ == "__main__":
    unittest.main()
