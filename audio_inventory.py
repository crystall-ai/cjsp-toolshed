#!/usr/bin/env python3
"""Inventory audio-looking files by filename and filesystem metadata only."""
import argparse
import collections
import json
import math
import os
from pathlib import Path
import stat
import sys
import time

VERSION = "0.1.0"
FORMATS = frozenset(".aac .aif .aiff .alac .amr .ape .au .caf .flac .m4a .m4b .mp2 .mp3 .oga .ogg .opus .wav .wave .wma .wv".split())
REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def linklike(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & REPARSE)


def checked_directory(value):
    """Validate each existing component without following an explicit link."""
    path = Path(os.path.abspath(os.fspath(value)))
    for component in [*reversed(path.parents), path]:
        info = component.lstat()
        if linklike(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"not a plain directory: {component}")
    return path


def under(path, root):
    try:
        return os.path.commonpath((os.path.normcase(str(path)), os.path.normcase(str(root)))) == os.path.normcase(str(root))
    except ValueError:
        return False


def positive_int(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return number


def nonnegative_int(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must not be negative")
    return number


def positive_seconds(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("must be positive and finite")
    return number


def inventory(roots, max_depth, max_items, max_directories, max_seconds):
    started = time.monotonic()
    rows = []
    reasons = collections.Counter()
    formats = collections.defaultdict(lambda: {"files": 0, "bytes": 0})
    skip_count = 0
    items = directories = 0
    queue = collections.deque((root, root, 0) for root in roots)
    stop = False

    def expired():
        return time.monotonic() - started >= max_seconds

    while queue and not stop:
        if expired():
            reasons["time_limit"] += 1
            break
        if directories >= max_directories:
            reasons["directory_limit"] += 1
            break
        root, directory, depth = queue.popleft()
        try:
            checked_directory(directory)
            with os.scandir(directory) as listing:
                directories += 1
                for entry in listing:
                    if expired():
                        reasons["time_limit"] += 1
                        stop = True
                        break
                    if items >= max_items:
                        reasons["item_limit"] += 1
                        stop = True
                        break
                    items += 1
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        reasons["entry_metadata_error"] += 1
                        continue
                    if linklike(info):
                        skip_count += 1
                        reasons["link_or_reparse_skipped"] += 1
                    elif stat.S_ISDIR(info.st_mode):
                        if depth >= max_depth:
                            reasons["depth_limit"] += 1
                        elif len(queue) + directories >= max_directories:
                            reasons["directory_limit"] += 1
                        else:
                            queue.append((root, Path(entry.path), depth + 1))
                    elif stat.S_ISREG(info.st_mode):
                        suffix = Path(entry.name).suffix.lower()
                        if suffix in FORMATS:
                            size = info.st_size
                            rows.append({"root": str(root), "path": Path(entry.path).relative_to(root).as_posix(), "format": suffix[1:], "bytes": size})
                            formats[suffix[1:]]["files"] += 1
                            formats[suffix[1:]]["bytes"] += size
        except (OSError, ValueError):
            reasons["directory_access_error"] += 1
    rows.sort(key=lambda row: (row["root"], row["path"]))
    return {
        "schema_version": 1,
        "tool_version": VERSION,
        "status": "partial" if reasons else "complete",
        "partial_reasons": dict(sorted(reasons.items())),
        "roots": [str(root) for root in roots],
        "limits": {"max_depth": max_depth, "max_items": max_items, "max_directories": max_directories, "max_seconds": max_seconds},
        "summary": {"audio_candidates": len(rows), "total_bytes": sum(row["bytes"] for row in rows),
                    "entries_examined": items, "directories_opened": directories, "link_or_reparse_skipped": skip_count,
                    "formats": dict(sorted(formats.items())), "elapsed_seconds": round(time.monotonic() - started, 3)},
        "files": rows,
        "note": "Extension-based inventory only; not media validation, deduplication, backup, or recovery."
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roots", nargs="+", metavar="ROOT", help="explicit plain directories to inventory; no overlap")
    parser.add_argument("--max-depth", type=nonnegative_int, default=8, help="root depth is zero (default 8)")
    parser.add_argument("--max-items", type=positive_int, default=100000, help="maximum entries examined (default 100000)")
    parser.add_argument("--max-directories", type=positive_int, default=10000, help="maximum directories opened (default 10000)")
    parser.add_argument("--max-seconds", type=positive_seconds, default=30.0, help="soft traversal time limit (default 30)")
    parser.add_argument("--report", type=Path, help="create a new JSON report outside all source roots; existing parent required")
    parser.add_argument("--version", action="version", version=VERSION)
    args = parser.parse_args(argv)
    try:
        roots = [checked_directory(root) for root in args.roots]
        if len(roots) > args.max_directories:
            raise ValueError("root count exceeds directory limit")
        for i, root in enumerate(roots):
            if any(under(root, other) or under(other, root) for other in roots[:i]):
                raise ValueError("source roots must not overlap or repeat")
        report = None
        if args.report is not None:
            parent = checked_directory(args.report.parent)
            report = parent / args.report.name
            if not report.name or any(under(report, root) for root in roots):
                raise ValueError("report must be outside all source roots")
            if os.path.lexists(report):
                raise ValueError("report already exists; refusing overwrite")
        if report is not None:
            # Reserve the destination before scanning; exclusive creation also rejects links.
            # A permitted destination is the only explicit write this tool makes.
            with report.open("x", encoding="utf-8", newline="\n") as output:
                result = inventory(roots, args.max_depth, args.max_items, args.max_directories, args.max_seconds)
                json.dump(result, output, indent=2, ensure_ascii=True)
                output.write("\n")
            print(f"Report created: {report}", file=sys.stderr)
        else:
            result = inventory(roots, args.max_depth, args.max_items, args.max_directories, args.max_seconds)
            print(json.dumps(result, indent=2, ensure_ascii=True))
        return 2 if result["status"] == "partial" else 0
    except (OSError, ValueError) as error:
        print(f"Inventory stopped: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
