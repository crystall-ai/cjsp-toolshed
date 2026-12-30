#!/usr/bin/env python3
"""Copy-encode WAV audio to a new MP3 tree, without changing source files."""
import argparse
import datetime
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile


BITRATES = (32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)
REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def is_link(st):
    return stat.S_ISLNK(st.st_mode) or bool(
        getattr(st, "st_file_attributes", 0) & REPARSE)


def safe_path(path, create=False):
    """Reject links/junctions in existing ancestors; optionally create dirs."""
    path = Path(os.path.abspath(path))
    for component in reversed([path, *path.parents]):
        try:
            st = component.lstat()
        except FileNotFoundError:
            if not create:
                continue
            try:
                component.mkdir()
            except FileExistsError:
                pass
            st = component.lstat()
        if is_link(st) or not stat.S_ISDIR(st.st_mode):
            raise ValueError(f"Not a plain directory: {component}")
    return path


def overlaps(a, b):
    aa = os.path.normcase(str(a.resolve()))
    bb = os.path.normcase(str(b.resolve()))
    try:
        common = os.path.commonpath((aa, bb))
    except ValueError:
        return False
    return common in (aa, bb)


def scan(root, events):
    """Enumerate plain directories/files without following links."""
    pending = [root]
    files = []
    while pending:
        directory = pending.pop()
        try:
            safe_path(directory)
            with os.scandir(directory) as it:
                for entry in sorted(it, key=lambda e: e.name):
                    path = Path(entry.path)
                    rel = path.relative_to(root).as_posix()
                    try:
                        st = entry.stat(follow_symlinks=False)
                        if is_link(st):
                            events.append({"source": rel, "status": "skipped",
                                           "reason": "link or reparse point"})
                        elif stat.S_ISDIR(st.st_mode):
                            pending.append(path)
                        elif stat.S_ISREG(st.st_mode) and path.suffix.lower() == ".wav":
                            files.append(path)
                    except OSError as exc:
                        events.append({"source": rel, "status": "failed",
                                       "reason": str(exc)})
        except (OSError, ValueError) as exc:
            events.append({"source": directory.relative_to(root).as_posix(),
                           "status": "failed", "reason": str(exc)})
    return sorted(files)


def source_stamp(path):
    safe_path(path.parent)
    st = path.lstat()
    if is_link(st) or not stat.S_ISREG(st.st_mode):
        raise ValueError("Source is not a plain regular file")
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


def run_checked(command, timeout):
    try:
        p = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Media command exceeded {timeout:g} seconds") from exc
    if p.returncode:
        message = p.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(message[-1500:] or f"Command exited {p.returncode}")
    return p.stdout


def encode(source, dest, bitrate, ffmpeg, ffprobe, timeout):
    original = source_stamp(source)
    safe_path(dest.parent, create=True)
    # lexists detects dangling links, as well as existing regular files.
    if os.path.lexists(dest):
        return "skipped", "destination already exists", None
    fd, tmp_name = tempfile.mkstemp(prefix=".wav-to-mp3-", suffix=".mp3",
                                    dir=dest.parent)
    os.close(fd)
    temp = Path(tmp_name)
    try:
        # -y is restricted to the unique, tool-owned temporary file.
        run_checked([ffmpeg, "-hide_banner", "-nostdin", "-v", "error",
                     "-xerror", "-y", "-protocol_whitelist", "file,pipe",
                     "-f", "wav", "-i", str(source), "-map", "0:a:0",
                     "-vn", "-map_metadata", "-1", "-c:a", "libmp3lame",
                     "-b:a", f"{bitrate}k", "-f", "mp3", str(temp)], timeout)
        info = json.loads(run_checked([ffprobe, "-v", "error", "-show_streams",
                                      "-of", "json", "-protocol_whitelist", "file,pipe",
                                      "-f", "mp3", str(temp)], timeout))
        streams = info.get("streams", [])
        if len(streams) != 1 or streams[0].get("codec_name") != "mp3" or \
                streams[0].get("codec_type") != "audio" or temp.stat().st_size == 0:
            raise RuntimeError("Output is not a nonempty single-stream MP3")
        run_checked([ffmpeg, "-hide_banner", "-nostdin", "-v", "error",
                     "-xerror", "-protocol_whitelist", "file,pipe",
                     "-f", "mp3", "-i", str(temp), "-map", "0:a:0",
                     "-f", "null", "-"], timeout)
        if source_stamp(source) != original:
            raise RuntimeError("Source changed during conversion")
        safe_path(dest.parent)
        # Link creation is atomic and fails if the final name exists.
        try:
            os.link(temp, dest)
        except FileExistsError:
            return "skipped", "destination appeared during conversion", None
        return "converted", "encoded, probed and fully decoded", dest.stat().st_size
    finally:
        temp.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="existing WAV root")
    parser.add_argument("output", type=Path, help="separate output root")
    parser.add_argument("--bitrate", type=int, default=320, choices=BITRATES,
                        help="target MP3 kbps (default: 320)")
    parser.add_argument("--timeout", type=int, default=1800,
                        help="seconds allowed for each media subprocess (default: 1800)")
    args = parser.parse_args(argv)
    if not 1 <= args.timeout <= 86400:
        parser.error("--timeout must be between 1 and 86400 seconds")
    try:
        source = safe_path(args.source)
        output = safe_path(args.output)
        if not source.is_dir():
            raise ValueError("Source directory does not exist")
        if overlaps(source, output):
            raise ValueError("Source and output roots must not overlap")
        ffmpeg = shutil.which("ffmpeg")
        ffprobe = shutil.which("ffprobe")
        if not ffmpeg or not ffprobe:
            raise ValueError("FFmpeg and ffprobe must both be on PATH")
        safe_path(output, create=True)
    except (OSError, ValueError) as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    events = []
    files = scan(source, events)
    mappings = {}
    for path in files:
        rel = path.relative_to(source).with_suffix(".mp3")
        mappings.setdefault(rel.as_posix().casefold(), []).append(path)
    for path in files:
        relative = path.relative_to(source)
        target = relative.with_suffix(".mp3")
        row = {"source": relative.as_posix(), "output": target.as_posix()}
        if len(mappings[target.as_posix().casefold()]) > 1:
            row.update(status="skipped", reason="ambiguous case-insensitive target")
        else:
            try:
                status, reason, size = encode(path, output / target, args.bitrate,
                                              ffmpeg, ffprobe, args.timeout)
                row.update(status=status, reason=reason)
                if size is not None:
                    row["output_bytes"] = size
            except (OSError, ValueError, RuntimeError) as exc:
                row.update(status="failed", reason=str(exc))
        events.append(row)
        print(f"{row['status']}: {row['source']} ({row['reason']})")

    summary = {s: sum(e["status"] == s for e in events)
               for s in ("converted", "skipped", "failed")}
    receipt = {"tool": "wav-to-radio-mp3", "utc": datetime.datetime.now(
        datetime.timezone.utc).isoformat(), "target_kbps": args.bitrate,
        "command_timeout_seconds": args.timeout,
        "summary": summary, "files": events}
    try:
        safe_path(output)
        fd, name = tempfile.mkstemp(prefix="conversion-receipt-", suffix=".json",
                                    dir=output)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(receipt, f, indent=2, ensure_ascii=False)
            f.write("\n")
        print("Summary:", json.dumps(summary), "\nReceipt:", name)
    except (OSError, ValueError) as exc:
        print(f"Receipt failed: {exc}", file=sys.stderr)
        return 1
    return int(bool(summary["failed"]))


if __name__ == "__main__":
    sys.exit(main())
