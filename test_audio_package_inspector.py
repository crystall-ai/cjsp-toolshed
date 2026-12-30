import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import wave
import zipfile

SCRIPT = Path(__file__).with_name("audio_package_inspector.py")

def silence_wave():
    b = io.BytesIO()
    with wave.open(b, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(8000)
        f.writeframes(bytes(16000))
    return b.getvalue()

class CLI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.z = self.root / "test.zip"

    def create(self, files):
        with zipfile.ZipFile(self.z, "w") as z:
            for name, data in files:
                z.writestr(name, data)

    def run_cli(self, *args):
        p = subprocess.run([sys.executable, str(SCRIPT), str(self.z), *args],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.stderr, "")
        return p.returncode, json.loads(p.stdout)

    def test_crc_and_no_probe(self):
        self.create([("album/", b""), ("album/silence.wav", silence_wave()), ("readme.txt", b"x")])
        before = self.z.read_bytes()
        code, r = self.run_cli("--no-probe")
        self.assertEqual(code, 0)
        self.assertEqual(r["files"], 2)
        self.assertEqual(r["directories"], 1)
        self.assertEqual(r["source_writes"], 0)
        self.assertEqual(r["members"][1]["crc_status"], "ok")
        self.assertEqual(self.z.read_bytes(), before)

    @unittest.skipUnless(shutil.which("ffprobe"), "ffprobe not installed")
    def test_audio_probe_silence(self):
        self.create([("silence.wav", silence_wave())])
        code, r = self.run_cli()
        self.assertEqual(code, 0, r)
        audio = r["members"][0]["audio"]
        self.assertEqual(float(audio["duration_seconds"]), 1.0)
        self.assertEqual(audio["streams"][0]["codec_name"], "pcm_s16le")
        self.assertEqual(audio["streams"][0]["sample_rate"], "8000")
        self.assertEqual(audio["streams"][0]["channels"], 1)
        self.assertNotIn("tags", str(r))

    def test_compare(self):
        self.create([("same.txt", b"ok"), ("different.txt", b"ab"), ("missing.txt", b"x")])
        d = self.root / "folder"
        d.mkdir()
        (d / "same.txt").write_bytes(b"ok")
        (d / "different.txt").write_bytes(b"ba")
        code, r = self.run_cli("--no-probe", "--compare", str(d))
        self.assertEqual(code, 1)
        self.assertEqual([x["comparison"] for x in r["members"]], ["match", "hash_mismatch", "missing"])
        self.assertEqual((d / "different.txt").read_bytes(), b"ba")

    def test_unsafe_paths(self):
        for n in ("../escape", "/absolute", "C:/device", "folder\\file", "NUL.txt", "bad<name", "bad>name", 'bad"name', "bad|name", "bad?name", "bad*name"):
            with self.subTest(n=n):
                # On Windows ZipInfo normalizes backslashes when writing.
                # Patch both the local and central entry names without changing
                # their byte lengths to test a literal archive backslash.
                if "\\" in n:
                    normalized = n.replace("\\", "/")
                    self.create([(normalized, b"x")])
                    raw = self.z.read_bytes()
                    self.assertEqual(raw.count(normalized.encode()), 2)
                    self.z.write_bytes(raw.replace(normalized.encode(), n.encode()))
                else:
                    self.create([(n, b"x")])
                self.assertEqual(self.run_cli("--no-probe")[0], 2)

    def test_symlink_and_case_collision(self):
        link = zipfile.ZipInfo("link")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        self.create([(link, b"../outside")])
        self.assertEqual(self.run_cli("--no-probe")[0], 2)
        self.create([("X", b"1"), ("x", b"2")])
        self.assertEqual(self.run_cli("--no-probe")[0], 2)

    def test_prefix_collision(self):
        self.create([("parent", b"x"), ("parent/child", b"y")])
        self.assertEqual(self.run_cli("--no-probe")[0], 2)

    def test_zip_source_symlink_ancestor(self):
        d = self.root / "actual"
        d.mkdir()
        link = self.root / "alias"
        try:
            link.symlink_to(d, target_is_directory=True)
        except OSError:
            self.skipTest("symlinks unavailable")
        self.z = d / "data.zip"
        self.create([("a", b"a")])
        self.z = link / "data.zip"
        self.assertEqual(self.run_cli("--no-probe")[0], 2)

    def test_local_symlink(self):
        d = self.root / "folder"
        d.mkdir()
        outside = self.root / "outside"
        outside.write_bytes(b"secret")
        try:
            (d / "link").symlink_to(outside)
        except OSError:
            self.skipTest("symlinks unavailable")
        self.create([("link", b"secret")])
        code, r = self.run_cli("--no-probe", "--compare", str(d))
        self.assertEqual(code, 1)
        self.assertEqual(r["members"][0]["comparison"], "blocked_or_failed")

    def test_size_and_count_limits(self):
        self.create([("large", bytes(1024**2 + 1))])
        self.assertEqual(self.run_cli("--no-probe", "--max-member-mib", "1")[0], 2)
        self.assertEqual(self.run_cli("--no-probe", "--max-total-mib", "1")[0], 2)
        self.create([("a", b"a"), ("b", b"b")])
        self.assertEqual(self.run_cli("--no-probe", "--max-members", "1")[0], 2)

    def test_corrupt_crc(self):
        self.create([("data", b"uniquefixture")])
        raw = self.z.read_bytes().replace(b"uniquefixture", b"uniquefixturE")
        self.z.write_bytes(raw)
        code, r = self.run_cli("--no-probe")
        self.assertEqual(code, 1)
        self.assertEqual(r["members"][0]["crc_status"], "failed")

    @unittest.skipUnless(shutil.which("ffprobe"), "ffprobe not installed")
    def test_fake_audio(self):
        self.create([("not.wav", b"not audio")])
        code, r = self.run_cli()
        self.assertEqual(code, 1)
        self.assertEqual(r["members"][0]["crc_status"], "ok")
        self.assertEqual(r["members"][0]["audio"]["status"], "failed")

if __name__ == "__main__":
    unittest.main()
