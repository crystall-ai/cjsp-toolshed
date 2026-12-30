import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave

from wav_to_radio_mp3 import run_checked

HERE = Path(__file__).resolve().parent
CLI = HERE / "wav_to_radio_mp3.py"


def fixture(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(44100)
        f.writeframes(struct.pack("<h", 1000) + bytes(2 * 4409))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),
                     "Requires FFmpeg and ffprobe")
class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.output = self.root / "output"
        self.source.mkdir()

    def invoke(self, *args, output=None):
        return subprocess.run([sys.executable, str(CLI), str(self.source),
                               str(output if output is not None else self.output),
                               *args], capture_output=True, text=True)

    def receipts(self):
        return [json.loads(p.read_text()) for p in self.output.glob("conversion-receipt-*.json")]

    def test_conversion_and_collision(self):
        source = self.source / "nested" / "test.WAV"
        fixture(source)
        before = digest(source)
        (self.source / "ignored.txt").write_text("not audio")
        result = self.invoke("--bitrate", "192")
        self.assertEqual(result.returncode, 0, result.stderr)
        dest = self.output / "nested" / "test.mp3"
        self.assertTrue(dest.is_file())
        self.assertEqual(digest(source), before)
        self.assertFalse((self.output / "ignored.txt").exists())
        self.assertEqual(self.receipts()[0]["summary"]["converted"], 1)
        dest.write_bytes(b"existing output")
        result = self.invoke()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(dest.read_bytes(), b"existing output")
        self.assertEqual(len(self.receipts()), 2)
        self.assertIn("skipped:", result.stdout)

    def test_subprocess_timeout(self):
        with self.assertRaisesRegex(RuntimeError, "exceeded"):
            run_checked([sys.executable, "-c", "import time; time.sleep(5)"], 0.1)

    def test_bad_wav(self):
        (self.source / "broken.wav").write_bytes(b"not WAV")
        result = self.invoke()
        self.assertEqual(result.returncode, 1)
        self.assertFalse((self.output / "broken.mp3").exists())
        self.assertFalse(list(self.output.glob(".wav-to-mp3-*")))
        self.assertEqual(self.receipts()[0]["summary"]["failed"], 1)

    def test_disguised_playlist(self):
        (self.source / "playlist.wav").write_text(
            "ffconcat version 1.0\nfile 'https://example.invalid/remote.wav'\n")
        result = self.invoke()
        self.assertEqual(result.returncode, 1)
        self.assertFalse((self.output / "playlist.mp3").exists())
        self.assertFalse(list(self.output.glob(".wav-to-mp3-*")))
        self.assertEqual(self.receipts()[0]["summary"]["failed"], 1)

    def test_bitrate_and_overlap(self):
        self.assertEqual(self.invoke("--bitrate", "99").returncode, 2)
        self.assertEqual(self.invoke("--timeout", "0").returncode, 2)
        self.assertEqual(self.invoke(output=self.source / "new").returncode, 2)
        self.assertFalse((self.source / "new").exists())
        self.assertEqual(self.invoke(output=self.root).returncode, 2)
        self.assertFalse(self.output.exists())

    def test_link_skipped(self):
        source = self.source / "original.wav"
        fixture(source)
        try:
            (self.source / "alias.wav").symlink_to(source)
        except OSError:
            self.skipTest("Symlink creation not supported")
        result = self.invoke()
        self.assertEqual(result.returncode, 0)
        self.assertFalse((self.output / "alias.mp3").exists())
        self.assertEqual(self.receipts()[0]["summary"]["skipped"], 1)

    def test_output_link_refused(self):
        self.output.mkdir()
        target = self.root / "outside"
        target.mkdir()
        try:
            (self.output / "nested").symlink_to(target, target_is_directory=True)
        except OSError:
            self.skipTest("Symlink creation not supported")
        fixture(self.source / "nested" / "tone.wav")
        result = self.invoke()
        self.assertEqual(result.returncode, 1)
        self.assertFalse(list(target.iterdir()))

    def test_case_collision(self):
        fixture(self.source / "test.wav")
        if (self.source / "test.WAV").exists():
            self.skipTest("Case-insensitive source filesystem")
        fixture(self.source / "test.WAV")
        result = self.invoke()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.receipts()[0]["summary"]["skipped"], 2)
        self.assertFalse((self.output / "test.mp3").exists())


if __name__ == "__main__":
    unittest.main()
