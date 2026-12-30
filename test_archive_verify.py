import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
import warnings
import zipfile

SCRIPT = Path(__file__).resolve().with_name("archive_verify.py")


class TestCLI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name).resolve()
        self.zip = self.home / "example.zip"
        self.root = self.home / "extracted"
        self.root.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, expected_code, *args):
        proc = subprocess.run([sys.executable, str(SCRIPT), str(self.zip), str(self.root), "--json", *args],
                              capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, expected_code, proc.stderr + proc.stdout)
        return json.loads(proc.stdout)

    def write_zip(self, entries):
        with zipfile.ZipFile(self.zip, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for name, data in entries:
                z.writestr(name, data)

    def test_match(self):
        self.write_zip([("a/b.txt", b"hello"), ("empty/", b""), ("zero", b"")])
        (self.root / "a").mkdir()
        (self.root / "a/b.txt").write_bytes(b"hello")
        (self.root / "empty").mkdir()
        (self.root / "zero").touch()
        before = self.zip.read_bytes()
        r = self.run_cli(0)
        self.assertEqual(r["matched_files"], 2)
        self.assertEqual(self.zip.read_bytes(), before)
        self.assertEqual((self.root / "a/b.txt").read_bytes(), b"hello")

    def test_same_size_corruption_missing_extra(self):
        self.write_zip([("sample", b"1234"), ("missing", b"gone")])
        (self.root / "sample").write_bytes(b"1235")
        (self.root / "extra").write_text("unlisted")
        r = self.run_cli(1)
        self.assertEqual(r["missing"], ["missing"])
        self.assertEqual(r["extra"], ["extra"])
        self.assertEqual(r["mismatch"][0]["reason"], "sha256")

    def test_traversal(self):
        for name in ("../escape", "/absolute", "C:/drive", "a\\..\\escape", "a/../escape", "file:stream"):
            with self.subTest(name=name):
                self.write_zip([(name, b"x")])
                self.assertEqual(self.run_cli(2)["status"], "error")
                self.assertFalse((self.home / "escape").exists())

    def test_duplicate(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.write_zip([("same", b"a"), ("same", b"b")])
        self.assertIn("duplicate", self.run_cli(2)["error"])

    def test_case_collision(self):
        self.write_zip([("Hello", b"a"), ("hello", b"b")])
        self.assertIn("collision", self.run_cli(2)["error"])

    def test_prefix_collision(self):
        self.write_zip([("a", b"a"), ("a/b", b"b")])
        self.assertIn("collision", self.run_cli(2)["error"])

    def test_zip_symlink(self):
        link = zipfile.ZipInfo("link")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        self.write_zip([(link, b"target")])
        self.assertIn("link", self.run_cli(2)["error"])

    def test_local_symlink(self):
        self.write_zip([("link", b"ordinary")])
        target = self.home / "target"
        target.write_bytes(b"ordinary")
        try:
            os.symlink(target, self.root / "link")
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation unavailable")
        self.assertIn("link", self.run_cli(2)["error"])

    def test_limits(self):
        self.write_zip([("one", b"hello"), ("two", b"there")])
        self.assertIn("limit", self.run_cli(2, "--max-bytes", "3")["error"])
        self.assertIn("limit", self.run_cli(2, "--max-entries", "1")["error"])

    def test_readable_crc_corruption(self):
        payload = b"unique-stored-payload"
        with zipfile.ZipFile(self.zip, "w", compression=zipfile.ZIP_STORED) as z:
            z.writestr("sample", payload)
        raw = self.zip.read_bytes()
        self.zip.write_bytes(raw.replace(payload, b"X" + payload[1:], 1))
        self.assertEqual(self.run_cli(2)["status"], "error")

    def test_wrong_object_type(self):
        self.write_zip([("file", b"example")])
        (self.root / "file").mkdir()
        self.assertEqual(self.run_cli(1)["mismatch"], [{"path": "file", "reason": "type"}])


if __name__ == "__main__":
    unittest.main()
