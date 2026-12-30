#!/usr/bin/env python3
"""A read-only folder classification planner. It never moves files."""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import sys
import time

TYPES = {
    "01 Audio": {".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".aif", ".aiff"},
    "02 Images": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".svg", ".avif"},
    "03 Documents": {".pdf", ".doc", ".docx", ".txt", ".rtf", ".odt", ".xls", ".xlsx", ".csv", ".ppt", ".pptx"},
    "04 Video": {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"},
}
ARCHIVES = (".tar.gz", ".tar.bz2", ".tar.xz", ".zip", ".7z", ".rar", ".tar", ".tgz", ".gz", ".bz2", ".xz")
CATEGORY = {ext: cat for cat, extensions in TYPES.items() for ext in extensions}
REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
HIDDEN_SYSTEM = getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0x2) | getattr(stat, "FILE_ATTRIBUTE_SYSTEM", 0x4)


class LimitReached(Exception):
    pass


def flagged(st):
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & REPARSE)


def norm(name):
    name = re.sub(r"\s*\(\d+\)\s*$", "", name)
    return re.sub(r"[^\w]", "", name.casefold()).replace("_", "")


def archive_stem(name):
    for ext in ARCHIVES:
        if name.casefold().endswith(ext):
            return norm(name[:-len(ext)])
    return None


def entry_kind(st):
    if flagged(st):
        return "link or reparse point"
    if getattr(st, "st_file_attributes", 0) & HIDDEN_SYSTEM:
        return "hidden or system entry"
    if stat.S_ISDIR(st.st_mode):
        return "directory"
    if stat.S_ISREG(st.st_mode):
        return "file"
    return "special entry"


class Budget:
    def __init__(self, entries, depth, seconds):
        self.maximum = entries
        self.depth = depth
        self.deadline = time.monotonic() + seconds
        self.count = 0

    def check(self):
        if time.monotonic() >= self.deadline:
            raise LimitReached("time limit")

    def consume(self):
        self.check()
        if self.count >= self.maximum:
            raise LimitReached("entry limit")
        self.count += 1


def collect(path, budget):
    rows = []
    with os.scandir(path) as entries:
        for entry in entries:
            budget.consume()
            try:
                kind = entry_kind(entry.stat(follow_symlinks=False))
            except OSError:
                kind = "unreadable entry"
            rows.append((entry.name, kind))
    return sorted(rows, key=lambda row: (row[0].casefold(), row[0]))


def scan_folder(path, budget, depth):
    budget.check()
    if depth > budget.depth:
        return set(), 0, {"depth limit"}
    categories, files, reasons = set(), 0, set()
    try:
        if entry_kind(path.lstat()) != "directory":
            return set(), 0, {"link, special or changed entry"}
        children = collect(path, budget)
    except OSError:
        return set(), 0, {"unreadable folder"}
    if not children:
        return set(), 0, {"empty folder"}
    archive_names = {archive_stem(n) for n, k in children if k == "file"}
    archive_names.discard(None)
    for name, kind in children:
        budget.check()
        if name.startswith("."):
            reasons.add("hidden entry")
        if kind == "directory":
            if norm(name) in archive_names:
                reasons.add("archive/extracted pair")
            cats, count, why = scan_folder(path / name, budget, depth + 1)
            categories.update(cats)
            files += count
            reasons.update(why)
        elif kind == "file":
            files += 1
            ext = Path(name).suffix.casefold()
            cat = CATEGORY.get(ext)
            if cat:
                categories.add(cat)
            else:
                reasons.add("unknown file type")
        else:
            reasons.add(kind)
    return categories, files, reasons


def plan(root, max_entries=100000, max_depth=32, seconds=30):
    root = Path(os.path.abspath(root))
    if any(flagged(p.lstat()) for p in [root, *root.parents]):
        raise ValueError("Source or ancestor is a symlink/reparse point.")
    if not root.is_dir():
        raise ValueError("Source must be a directory.")
    if not 1 <= max_entries <= 1000000 or not 1 <= max_depth <= 64 or not 1 <= seconds <= 600:
        raise ValueError("Limits must be positive and within supported bounds.")
    budget = Budget(max_entries, max_depth, seconds)
    results, complete, stop_reason = [], True, None
    try:
        top = collect(root, budget)
        aliases = {}
        for name, kind in top:
            aliases.setdefault(name.casefold(), []).append((name, kind))
        archive_names = {archive_stem(n) for n, k in top if k == "file"}
        archive_names.discard(None)
        dest_children = {}
        invalid_dest = set()
        for cat in TYPES:
            matches = aliases.get(cat.casefold(), [])
            if matches and (len(matches) != 1 or matches[0] != (cat, "directory")):
                invalid_dest.add(cat)
            elif matches:
                try:
                    if entry_kind((root / cat).lstat()) != "directory":
                        invalid_dest.add(cat)
                    else:
                        dest_children[cat] = {n.casefold() for n, _ in collect(root / cat, budget)}
                except OSError:
                    invalid_dest.add(cat)
        for name, kind in top:
            budget.check()
            reasons = set()
            count = 0
            cats = set()
            if name.casefold() in {c.casefold() for c in TYPES}:
                reasons.add("category destination")
            elif kind != "directory":
                reasons.add("top-level " + kind)
            elif len(aliases[name.casefold()]) != 1:
                reasons.add("case-insensitive name collision")
            elif name.startswith("."):
                reasons.add("hidden folder")
            elif norm(name) in archive_names:
                reasons.add("archive/extracted pair")
            else:
                cats, count, reasons = scan_folder(root / name, budget, 1)
                if len(cats) > 1:
                    reasons.add("mixed file categories")
                if not count:
                    reasons.add("no regular files")
            dest = None
            if len(cats) == 1 and not reasons:
                cat = next(iter(cats))
                if cat in invalid_dest or name.casefold() in dest_children.get(cat, set()):
                    reasons.add("destination collision or unsafe destination")
                else:
                    dest = f"{cat}/{name}"
            results.append({"name": name, "decision": "propose" if dest else "leave",
                            "destination": dest, "files": count, "reasons": sorted(reasons)})
    except LimitReached as exc:
        complete, stop_reason = False, str(exc)
        # Never emit actionable proposals from a partial scan.
        for row in results:
            row.update(decision="leave", destination=None)
            row["reasons"] = sorted(set(row["reasons"]) | {"incomplete scan"})
    return {"schema_version": 1, "complete": complete, "stop_reason": stop_reason,
            "entries_examined": budget.count, "source_mutations": 0, "results": results}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--json-report", type=Path, help="write a new report outside the source")
    parser.add_argument("--max-entries", type=int, default=100000)
    parser.add_argument("--max-depth", type=int, default=32)
    parser.add_argument("--seconds", type=int, default=30)
    args = parser.parse_args(argv)
    try:
        report = plan(args.source, args.max_entries, args.max_depth, args.seconds)
        data = json.dumps(report, indent=2, ensure_ascii=True) + "\n"
        if args.json_report:
            source = args.source.resolve(strict=True)
            target = args.json_report.absolute()
            parent = target.parent.resolve(strict=True)
            if parent == source or source in parent.parents:
                raise ValueError("Report path must be outside the source.")
            # Exclusive creation prevents overwriting existing files and links.
            with (parent / target.name).open("x", encoding="utf-8") as file:
                file.write(data)
        sys.stdout.write(data)
        return 0 if report["complete"] else 2
    except (OSError, ValueError) as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
