# CJSP Audio Inventory — public preview v0.1.0

A zero-dependency, metadata-only filesystem inventory for identifying audio-file candidates in directories you select. It uses filename extensions and file sizes; it **does not open media**, validate audio, hash contents, delete files, or move files.

## Run

Requires Python 3.9 or later; use a regular, non-administrator shell.

```sh
python audio_inventory.py "/path/to/audio"
python audio_inventory.py "/path/to/audio" --max-depth 4 --max-items 10000 --max-directories 1000 --max-seconds 15
python audio_inventory.py "/path/to/audio" --report "/path/outside/source/inventory.json"
```

On Windows, substitute paths such as `C:\Music` and `C:\Reports\inventory.json` and use `py -3` if appropriate. Multiple explicit non-overlapping roots may be supplied. Root depth is zero; its immediate files are inspected even with `--max-depth 0`. All limits are aggregate across roots. Defaults: depth 8, 100,000 entries, 10,000 directories, 30 seconds.

By default the report is JSON on stdout. With `--report`, it creates a new file only in an existing plain directory outside all source roots, refusing existing paths and overwrites. Reports include absolute root paths and relative candidate paths; **review them before sharing**. The schema includes status, reasons, limits, counts, bytes, format totals and candidate rows. Extensions are case-insensitive. Sizes are logical file lengths, not allocated storage; hard-linked paths can be counted separately.

Exit codes: 0 complete within selected scope; 2 partial (limit reached, access error, link/reparse point skipped); 1 invalid input or fatal error. Command-line syntax errors also use exit 2; there is no inventory report for syntax errors. Partial reports may omit files and must not be interpreted as complete.

The tool refuses root paths through symlinks/reparse points and skips such entries during traversal. It is intended for ordinary, stable local directory trees, not a hostile or actively changing filesystem. Filesystem calls can block beyond the soft timeout; no guarantee is made about a concurrent link swap, permissions change, or filesystem consistency. Avoid live mounts, system directories and sensitive trees. An interrupted report is not a valid completed inventory. No changes to source files are requested.

## Tests

```sh
python -m unittest -v test_audio_inventory
```

Tests create short, fake byte files in a temporary directory, not audio recordings. No external dependencies or network access.
