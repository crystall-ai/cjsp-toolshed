#!/usr/bin/env python3
"""Read-only ZIP and audio package reporting, using Python and optional ffprobe."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import tempfile
import time
import zipfile
import zlib

AUDIO = {".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".aif", ".aiff", ".wma"}
DEMUXERS = "wav,mp3,flac,mov,aac,ogg,aiff,asf"
CHUNK = 1024 * 1024
MAX_MEMBERS = 10000
MAX_MEMBER = 512 * 1024**2
MAX_TOTAL = 2 * 1024**3
MAX_ARCHIVE = 2 * 1024**3
MAX_SECONDS = 180
PROBE_SECONDS = 15

class InspectionError(Exception):
    pass

def unsafe_stat(st):
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)

def fingerprint(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)

def check_ancestors(path):
    for p in (path, *path.parents):
        if unsafe_stat(p.lstat()):
            raise InspectionError("source path crosses a symlink/reparse point")

def safe_path(name):
    if (any(c in name for c in '\\:<>"|?*') or name.startswith("/") or
            any(ord(c) < 32 or ord(c) == 127 for c in name)):
        raise InspectionError("unsafe ZIP path")
    parts = name.rstrip("/").split("/")
    if any(not p or p in {".", ".."} or p.endswith((" ", ".")) for p in parts):
        raise InspectionError("unsafe ZIP path")
    if any(re.fullmatch(r"(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", p, re.I) for p in parts):
        raise InspectionError("unsafe ZIP path (device name)")
    return parts

def local_path(root, parts):
    p = root
    for i, component in enumerate(parts):
        p = p / component
        try:
            st = p.lstat()
        except FileNotFoundError:
            return None
        if unsafe_stat(st):
            raise InspectionError("local symlink/reparse point")
        if i < len(parts) - 1 and not stat.S_ISDIR(st.st_mode):
            raise InspectionError("local path parent is not a directory")
        if i == len(parts) - 1 and not stat.S_ISREG(st.st_mode):
            raise InspectionError("local comparison is not a regular file")
    return p

def stream_hash(src, expected, deadline, dst=None):
    digest = hashlib.sha256()
    count = 0
    while True:
        if time.monotonic() >= deadline:
            raise InspectionError("time limit reached")
        block = src.read(min(CHUNK, expected - count + 1))
        if not block:
            break
        count += len(block)
        if count > expected:
            raise InspectionError("stream exceeded declared size")
        digest.update(block)
        if dst is not None:
            dst.write(block)
    if count != expected:
        raise InspectionError("stream size differs from declared size")
    return digest.hexdigest()

def probe_audio(path, ffprobe, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise InspectionError("time limit reached")
    args = [
        ffprobe, "-v", "error", "-protocol_whitelist", "file,pipe",
        "-format_whitelist", DEMUXERS, "-probesize", "5000000", "-analyzeduration", "5000000",
        "-select_streams", "a", "-show_entries",
        "format=duration:stream=codec_type,codec_name,sample_rate,channels,duration",
        "-of", "json", str(path),
    ]
    try:
        proc = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, check=False,
                              timeout=min(PROBE_SECONDS, remaining))
    except subprocess.TimeoutExpired:
        return {"status": "timeout"}
    except OSError:
        return {"status": "unavailable"}
    if proc.returncode or len(proc.stdout) > 1024 * 1024:
        return {"status": "failed"}
    try:
        body = json.loads(proc.stdout)
        streams = []
        for s in body.get("streams", []):
            streams.append({k: s[k] for k in ("codec_name", "sample_rate", "channels", "duration") if k in s})
        if not streams:
            return {"status": "no_audio_stream"}
        return {"status": "ok", "duration_seconds": body.get("format", {}).get("duration"),
                "streams": streams}
    except (ValueError, TypeError, AttributeError, KeyError):
        return {"status": "invalid_probe_output"}

def inspect(zip_path, folder=None, no_probe=False, max_members=MAX_MEMBERS,
            max_member=MAX_MEMBER, max_total=MAX_TOTAL, max_seconds=MAX_SECONDS):
    deadline = time.monotonic() + max_seconds
    zip_path = Path(zip_path).absolute()
    check_ancestors(zip_path)
    zst = zip_path.lstat()
    if unsafe_stat(zst) or not stat.S_ISREG(zst.st_mode):
        raise InspectionError("ZIP source must be a regular, non-symlink file")
    if zst.st_size > MAX_ARCHIVE:
        raise InspectionError("ZIP archive exceeds compressed size limit")
    if folder:
        folder = Path(folder).absolute()
        check_ancestors(folder)
        if not folder.is_dir():
            raise InspectionError("comparison root must be a directory")
    ffprobe = None if no_probe else shutil.which("ffprobe")
    temp_base = Path(os.environ.get("TMPDIR") or os.environ.get("TEMP") or os.environ.get("TMP") or (r"C:\Windows\Temp" if os.name == "nt" else "/tmp")).resolve()
    if ffprobe and folder and (temp_base == folder.resolve() or folder.resolve() in temp_base.parents):
        raise InspectionError("temporary storage would be within comparison source")
    report = {"schema": 1, "archive_bytes": zst.st_size, "members": [],
              "audio_probe": "disabled" if no_probe else "available" if ffprobe else "unavailable",
              "source_writes": 0, "findings": 0, "comparison_requested": bool(folder)}
    with zip_path.open("rb") as raw_zip:
        end = zipfile._EndRecData(raw_zip)
        if not end:
            raise InspectionError("ZIP end record missing")
        if end[zipfile._ECD_SIZE] > 64 * 1024**2 or end[zipfile._ECD_ENTRIES_TOTAL] > max_members:
            raise InspectionError("ZIP directory exceeds metadata/count limit")
    with zipfile.ZipFile(zip_path, "r") as archive:
        infos = archive.infolist()
        if len(infos) > max_members:
            raise InspectionError("member count exceeds limit")
        if sum(i.file_size for i in infos) > max_total:
            raise InspectionError("declared total uncompressed size exceeds limit")
        # Preflight every member before we read anything.
        seen = set()
        validated = []
        for info in infos:
            if time.monotonic() >= deadline:
                raise InspectionError("time limit reached")
            if info.orig_filename != info.filename:
                raise InspectionError("ZIP member name was altered by parser")
            parts = safe_path(info.filename)
            key = "/".join(parts).casefold()
            if key in seen:
                raise InspectionError("duplicate or case-colliding ZIP member")
            seen.add(key)
            mode = info.external_attr >> 16
            kind = stat.S_IFMT(mode)
            if kind not in (0, stat.S_IFDIR, stat.S_IFREG) or info.external_attr & 0x400:
                raise InspectionError("ZIP contains symlink/reparse or non-regular member")
            if info.is_dir() != (kind == stat.S_IFDIR) and kind != 0:
                raise InspectionError("ZIP member type inconsistent with path")
            if info.flag_bits & 1:
                raise InspectionError("encrypted ZIP member unsupported")
            if info.file_size > max_member:
                raise InspectionError("declared member size exceeds limit")
            if info.is_dir() and info.file_size != 0:
                raise InspectionError("directory entry has data")
            validated.append((info, parts))
        files = {"/".join(parts).casefold() for info, parts in validated if not info.is_dir()}
        for _, parts in validated:
            if any("/".join(parts[:i]).casefold() in files for i in range(1, len(parts))):
                raise InspectionError("file/directory prefix collision")
        for info, parts in validated:
            row = {"path": info.filename, "bytes": info.file_size,
                   "compressed_bytes": info.compress_size, "crc32": f"{info.CRC:08x}"}
            report["members"].append(row)
            if info.is_dir():
                row["type"] = "directory"
                continue
            row["type"] = "file"
            audio = PurePosixPath(info.filename).suffix.lower() in AUDIO
            try:
                with archive.open(info, "r") as src:
                    if audio and ffprobe:
                        with tempfile.TemporaryDirectory(prefix="audio-inspect-", dir=temp_base) as tmp:
                            # Never extract a member pathname; use our own generated filename.
                            p = Path(tmp) / ("probe" + PurePosixPath(info.filename).suffix.lower())
                            with p.open("wb") as dst:
                                row["sha256"] = stream_hash(src, info.file_size, deadline, dst)
                            row["crc_status"] = "ok"
                            row["audio"] = probe_audio(p, ffprobe, deadline)
                    else:
                        row["sha256"] = stream_hash(src, info.file_size, deadline)
                        row["crc_status"] = "ok"
                        if audio:
                            row["audio"] = {"status": "disabled" if no_probe else "unavailable"}
                if audio and row["audio"]["status"] != "ok" and not no_probe:
                    report["findings"] += 1
                if folder:
                    p = local_path(folder, parts)
                    if p is None:
                        row["comparison"] = "missing"
                    else:
                        before = p.lstat()
                        if unsafe_stat(before) or not stat.S_ISREG(before.st_mode):
                            raise InspectionError("local file changed type")
                        if before.st_size != info.file_size:
                            row["comparison"] = "size_mismatch"
                        else:
                            with p.open("rb") as source:
                                if fingerprint(os.fstat(source.fileno())) != fingerprint(before):
                                    raise InspectionError("local file changed before opening")
                                h = stream_hash(source, info.file_size, deadline)
                                if fingerprint(os.fstat(source.fileno())) != fingerprint(before):
                                    raise InspectionError("local file changed during reading")
                            if fingerprint(p.lstat()) != fingerprint(before):
                                raise InspectionError("local file changed after reading")
                            row["comparison"] = "match" if h == row["sha256"] else "hash_mismatch"
                    if row["comparison"] != "match":
                        report["findings"] += 1
            except (OSError, RuntimeError, ValueError, zipfile.BadZipFile, NotImplementedError, EOFError, zlib.error, InspectionError):
                if row.get("crc_status") != "ok":
                    row["crc_status"] = "failed"
                else:
                    row["comparison"] = "blocked_or_failed"
                report["findings"] += 1
                if time.monotonic() >= deadline:
                    raise InspectionError("time limit reached")
    if fingerprint(zip_path.lstat()) != fingerprint(zst):
        raise InspectionError("ZIP source changed during inspection")
    report["files"] = sum(r["type"] == "file" for r in report["members"])
    report["directories"] = len(report["members"]) - report["files"]
    return report

def positive(s):
    i = int(s)
    if i < 1:
        raise argparse.ArgumentTypeError("must be positive")
    return i

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip", help="ZIP file to inspect")
    parser.add_argument("--compare", metavar="FOLDER", help="compare member files against existing folder")
    parser.add_argument("--no-probe", action="store_true", help="only check ZIP and file hashes")
    parser.add_argument("--max-members", type=positive, default=MAX_MEMBERS)
    parser.add_argument("--max-member-mib", type=positive, default=MAX_MEMBER // 1024**2)
    parser.add_argument("--max-total-mib", type=positive, default=MAX_TOTAL // 1024**2)
    parser.add_argument("--max-seconds", type=positive, default=MAX_SECONDS)
    args = parser.parse_args(argv)
    try:
        report = inspect(args.zip, args.compare, args.no_probe,
                         min(args.max_members, MAX_MEMBERS),
                         min(args.max_member_mib * 1024**2, MAX_MEMBER),
                         min(args.max_total_mib * 1024**2, MAX_TOTAL),
                         min(args.max_seconds, MAX_SECONDS))
    except (OSError, zipfile.BadZipFile, InspectionError, ValueError, RuntimeError) as exc:
        # Errors may contain private local paths: never print those.
        message = str(exc) if isinstance(exc, InspectionError) else type(exc).__name__
        print(json.dumps({"status": "blocked", "error": message}))
        return 2
    print(json.dumps(report, indent=2, ensure_ascii=True))
    return 1 if report["findings"] else 0

if __name__ == "__main__":
    raise SystemExit(main())
