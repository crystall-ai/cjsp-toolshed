#!/usr/bin/env python3
"""Read-only, bounded ZIP-to-directory verification."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import sys
import zipfile
import zlib

CHUNK = 1024 * 1024
REPARSE = 0x400
RESERVED = re.compile(r"^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)", re.I)
BAD = re.compile(r'[<>:"|?*\x00-\x1f]')


class Unsafe(ValueError):
    pass


def path_parts(name: str) -> tuple[str, ...]:
    if not name or "\\" in name or name.startswith("/") or "\0" in name:
        raise Unsafe(f"invalid path: {name!r}")
    name = name[:-1] if name.endswith("/") else name
    parts = tuple(name.split("/"))
    if len(parts) > 128:
        raise Unsafe("path depth exceeds 128")
    for p in parts:
        if not p or p in (".", "..") or BAD.search(p) or p.endswith((" ", ".")) or RESERVED.match(p):
            raise Unsafe(f"nonportable or unsafe path: {name!r}")
    return parts


def key(parts):
    return "/".join(parts)


def reject_link(info, name):
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & REPARSE:
        raise Unsafe(f"link/reparse point: {name!r}")
    if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
        raise Unsafe(f"special filesystem object: {name!r}")


def fingerprint(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def check_path(p: Path, directory: bool):
    p = Path(os.path.abspath(p))
    for ancestor in [*reversed(p.parents), p]:
        info = ancestor.lstat()
        reject_link(info, str(ancestor))
        if ancestor != p and not stat.S_ISDIR(info.st_mode):
            raise Unsafe(f"non-directory ancestor: {str(ancestor)!r}")
    if directory != stat.S_ISDIR(info.st_mode):
        raise Unsafe(f"unexpected object type: {str(p)!r}")
    return p, info


def cross_api_fingerprint(info):
    # File type, identity, byte size and last-write timestamp have the
    # relevant cross-API meanings. Windows ctime can depend on stat API.
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns)


@contextmanager
def checked_open(path, expected):
    path, current = check_path(path, False)
    if fingerprint(current) != fingerprint(expected):
        raise Unsafe(f"file changed before opening: {str(path)!r}")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as f:
        descriptor_info = os.fstat(f.fileno())
        reject_link(descriptor_info, str(path))
        _, current = check_path(path, False)
        full_path_unchanged = fingerprint(current) == fingerprint(expected)
        same_identity = cross_api_fingerprint(descriptor_info) == cross_api_fingerprint(expected)
        if not full_path_unchanged or not same_identity or not descriptor_info.st_ino:
            raise Unsafe(f"file identity or metadata changed while opening: {str(path)!r}")
        if os.name != "nt" and fingerprint(descriptor_info) != fingerprint(expected):
            raise Unsafe(f"file changed while opening: {str(path)!r}")
        yield f, descriptor_info


def stable(path, f, expected, descriptor_expected):
    _, current = check_path(path, False)
    if (fingerprint(current) != fingerprint(expected)
            or fingerprint(os.fstat(f.fileno())) != fingerprint(descriptor_expected)):
        raise Unsafe(f"file changed during verification: {str(path)!r}")


def digest(f, expected_size):
    h = hashlib.sha256()
    n = 0
    while True:
        b = f.read(CHUNK)
        if not b:
            break
        n += len(b)
        if n > expected_size:
            raise Unsafe("stream exceeds declared size")
        h.update(b)
    if n != expected_size:
        raise Unsafe("stream size differs from declared size")
    return h.hexdigest()


def add_path(table, folded, parts, kind, value, explicit):
    for i in range(1, len(parts) + 1):
        k = key(parts[:i])
        folded_key = k.casefold()
        if folded_key in folded and folded[folded_key] != k:
            raise Unsafe(f"case-fold collision: {k!r}")
        folded[folded_key] = k
        wanted = kind if i == len(parts) else "dir"
        existing = table.get(k)
        if existing:
            if existing[0] != wanted:
                raise Unsafe(f"file/directory collision: {k!r}")
            if i == len(parts) and explicit and existing[2]:
                raise Unsafe(f"duplicate path: {k!r}")
        if existing is None or i == len(parts) and explicit:
            table[k] = (wanted, value if i == len(parts) else None, explicit and i == len(parts))


def preflight_zip(f, max_entries):
    """Bound central-directory memory before ZipFile loads its metadata."""
    size = f.seek(0, os.SEEK_END)
    tail_start = max(0, size - 65557)
    f.seek(tail_start)
    tail = f.read()
    pos = tail.rfind(b"PK\x05\x06")
    if pos < 0 or len(tail) - pos < 22:
        raise Unsafe("ZIP end record not found")
    _, disk, cd_disk, n_disk, count, central_size, offset, comment_len = struct.unpack_from("<4s4H2IH", tail, pos)
    if pos + 22 + comment_len != len(tail):
        raise Unsafe("invalid ZIP end record or trailing data")
    if disk or cd_disk or n_disk != count:
        raise Unsafe("multipart ZIP is unsupported")
    locator_position = tail_start + pos - 20
    locator = b""
    if locator_position >= 0:
        f.seek(locator_position)
        locator = f.read(20)
    if locator.startswith(b"PK\x06\x07"):
        sig, disk, record_pos, disks = struct.unpack("<4sIQI", locator)
        if sig != b"PK\x06\x07" or disk or disks != 1 or record_pos + 56 > locator_position:
            raise Unsafe("invalid or multipart ZIP64 locator")
        f.seek(record_pos)
        sig, length, _, _, disk, cd_disk, n_disk, count, central_size, _ = struct.unpack("<4sQ2H2I4Q", f.read(56))
        if sig != b"PK\x06\x06" or length != 44 or record_pos + length + 12 != locator_position or disk or cd_disk or n_disk != count:
            raise Unsafe("invalid or multipart ZIP64 end record")
    elif central_size == 0xFFFFFFFF or offset == 0xFFFFFFFF:
        raise Unsafe("missing ZIP64 locator")
    if count > max_entries or central_size > 64 * 1024**2:
        raise Unsafe("ZIP central-directory limit exceeded")
    if central_size > size:
        raise Unsafe("invalid central-directory size")
    f.seek(0)


def open_zip(f, max_entries):
    preflight_zip(f, max_entries)
    return zipfile.ZipFile(f)


def archive_index(z, max_entries, max_bytes):
    table, folded = {}, {}
    total = 0
    if len(z.infolist()) > max_entries:
        raise Unsafe("ZIP member limit exceeded")
    for item in z.infolist():
        if item.orig_filename != item.filename:
            raise Unsafe("truncated ZIP name")
        parts = path_parts(item.filename)
        kind = "dir" if item.is_dir() else "file"
        mode = (item.external_attr >> 16) & 0xFFFF
        unix_type = stat.S_IFMT(mode)
        if unix_type not in (0, stat.S_IFREG, stat.S_IFDIR):
            raise Unsafe(f"ZIP member is link/special: {item.filename!r}")
        if unix_type == stat.S_IFDIR and kind != "dir" or unix_type == stat.S_IFREG and kind != "file":
            raise Unsafe(f"inconsistent ZIP member type: {item.filename!r}")
        if item.external_attr & REPARSE:
            raise Unsafe(f"ZIP member has reparse flag: {item.filename!r}")
        if item.flag_bits & 1:
            raise Unsafe("encrypted ZIP members are unsupported")
        if kind == "dir" and item.file_size != 0:
            raise Unsafe("nonempty ZIP directory member")
        total += item.file_size
        if total > max_bytes:
            raise Unsafe("ZIP uncompressed byte limit exceeded")
        add_path(table, folded, parts, kind, item, True)
        if len(table) > max_entries:
            raise Unsafe("ZIP path limit exceeded")
    return table


def local_index(root, max_entries, max_bytes):
    table, folded = {}, {}
    root, root_info = check_path(root, True)
    dirs = {"": fingerprint(root_info)}
    total = 0
    pending = [(root, ())]
    while pending:
        directory, prefix = pending.pop()
        _, original = check_path(directory, True)
        if fingerprint(original) != dirs[key(prefix)]:
            raise Unsafe(f"directory changed: {str(directory)!r}")
        with os.scandir(directory) as scan:
            for entry in scan:
                parts = prefix + (entry.name,)
                if path_parts(key(parts)) != parts:
                    raise Unsafe(f"unsafe extracted name: {entry.name!r}")
                # Windows DirEntry.stat may omit device and inode.
                # Use the same full-stat API for every path snapshot.
                info = Path(entry.path).lstat()
                reject_link(info, entry.name)
                is_dir = stat.S_ISDIR(info.st_mode)
                add_path(table, folded, parts, "dir" if is_dir else "file", info, True)
                if len(table) > max_entries:
                    raise Unsafe("extracted path limit exceeded")
                if is_dir:
                    dirs[key(parts)] = fingerprint(info)
                    pending.append((Path(entry.path), parts))
                else:
                    total += info.st_size
                    if total > max_bytes:
                        raise Unsafe("extracted byte limit exceeded")
        _, current = check_path(directory, True)
        if fingerprint(current) != fingerprint(original):
            raise Unsafe(f"directory changed while scanning: {str(directory)!r}")
    return table, dirs


def verify(archive, root, max_entries, max_bytes):
    report = {"status": "error", "missing": [], "extra": [], "mismatch": [], "matched_files": 0}
    try:
        archive, archive_info = check_path(archive, False)
        root, _ = check_path(root, True)
        with checked_open(archive, archive_info) as (af, archive_descriptor), open_zip(af, max_entries) as z:
            expected = archive_index(z, max_entries, max_bytes)
            actual, dirs = local_index(root, max_entries, max_bytes)
            report["missing"] = sorted(expected.keys() - actual.keys())
            report["extra"] = sorted(actual.keys() - expected.keys())
            for name, (kind, member, _) in sorted(expected.items()):
                if kind == "file":
                    with z.open(member) as stream:
                        zdigest = digest(stream, member.file_size)
                if name not in actual:
                    continue
                actual_kind, info, _ = actual[name]
                if kind != actual_kind:
                    report["mismatch"].append({"path": name, "reason": "type"})
                    continue
                if kind == "dir":
                    continue
                path = root.joinpath(*name.split("/"))
                with checked_open(path, info) as (f, descriptor):
                    local_digest = digest(f, info.st_size)
                    stable(path, f, info, descriptor)
                if zdigest != local_digest:
                    report["mismatch"].append({"path": name, "reason": "sha256", "zip_sha256": zdigest, "extracted_sha256": local_digest})
                else:
                    report["matched_files"] += 1
            final, final_dirs = local_index(root, max_entries, max_bytes)
            before = {k: (v[0], fingerprint(v[1])) for k, v in actual.items()}
            after = {k: (v[0], fingerprint(v[1])) for k, v in final.items()}
            if before != after or dirs != final_dirs:
                raise Unsafe("extracted tree changed during verification")
            stable(archive, af, archive_info, archive_descriptor)
        report["status"] = "different" if any(report[k] for k in ("missing", "extra", "mismatch")) else "match"
    except (OSError, ValueError, RuntimeError, NotImplementedError, zipfile.BadZipFile, EOFError, zlib.error, struct.error) as exc:
        report["status"] = "error"
        report["error"] = str(exc)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--max-entries", type=int, default=100000)
    parser.add_argument("--max-bytes", type=int, default=100 * 1024**3)
    parser.add_argument("--json", action="store_true", help="emit JSON report to stdout")
    args = parser.parse_args()
    if args.max_entries < 1 or args.max_bytes < 1:
        parser.error("limits must be positive")
    report = verify(args.zip, args.directory, args.max_entries, args.max_bytes)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=True))
    else:
        print(f"Status: {report['status']}; matched files: {report['matched_files']}")
        for label in ("missing", "extra", "mismatch"):
            for item in report[label]:
                print(f"{label}: {json.dumps(item, ensure_ascii=True)}")
        if "error" in report:
            print(f"error: {json.dumps(report['error'], ensure_ascii=True)}")
    return {"match": 0, "different": 1, "error": 2}[report["status"]]


if __name__ == "__main__":
    sys.exit(main())
