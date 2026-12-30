# CJSP Audio Package Inspector

Free, read-only preview utility for checking a ZIP audio delivery before sending, archiving, or unpacking it. The tool lists ZIP members and sizes, verifies member CRCs by reading all file data, calculates SHA-256 hashes, and optionally reports audio duration and stream properties or checks an existing local folder against the ZIP's files.

## Requirements and use

Python 3.10+ (standard library only). Install a current FFmpeg distribution with `ffprobe` available on your PATH for audio inspection. No network, accounts, or Python dependencies are required.

```sh
python audio_package_inspector.py delivery.zip
python audio_package_inspector.py delivery.zip --compare existing-folder
python audio_package_inspector.py delivery.zip --no-probe
python audio_package_inspector.py delivery.zip --max-member-mib 100 --max-seconds 60
python -m unittest -v
```

On Windows, `py -3` can substitute for `python`. JSON output is sent to standard output. Review filenames before sharing the report: they may themselves contain personal or proprietary information. Audio tags, artist names embedded in tags, and cover artwork are not included. Missing `ffprobe` is reported as a finding for eligible audio files; use `--no-probe` explicitly for a checksum-only check.

### Exit codes
- 0: No findings among the checks performed.
- 1: One or more CRC, audio-probe or folder comparison findings.
- 2: Input rejected, invalid archive, or overall inspection failed.

### Limits and safety

This preview never extracts member paths and opens source files in read mode. Audio probes operate on a temporary, independently named copy, deleted on normal completion; FFprobe formats and protocols are restricted. Temporary files are written outside the comparison source folder (if specified); OS access timestamps or caches may still change. CRC confirms ZIP integrity, not authenticity; SHA-256 compares bytes; duration comes from FFprobe and may be estimated. Local comparison checks only ZIP-listed files, not extra local files or empty directories.

Absolute paths, traversal components, Windows device/unsafe names, duplicate and case-colliding entries, file/directory prefix collisions, encrypted entries, and ZIP symlinks/special files are rejected. Local source symlinks/reparse points are rejected. Hard caps: compressed archive 2 GiB, 10,000 members, 64 MiB ZIP directory, 512 MiB per member, 2 GiB total uncompressed, 180 seconds cooperative inspection budget, 15 seconds per FFprobe call. CLI limits may lower, not raise these caps. Available disk space should exceed the largest audio member. Time checks are cooperative; slow OS I/O can exceed the budget. ZIP-directory parsing and external probe resource usage are not sandboxed. Use only trusted packages in a trusted, stable local directory, and do not inspect actively changing files. Before/after filesystem stats detect common changes but cannot establish a consistent snapshot or defend against adversarial concurrent path replacement. This is not a malware scanner, formal forensic tool, rights clearance, mastering validator, or release approval.

Supported audio extensions: WAV, MP3, FLAC, M4A, AAC, OGG, OPUS, AIFF, AIF, WMA. An extension does not guarantee a readable audio stream. FFprobe may fail on unsupported variants. Python ZIP support determines supported compression methods.

Tests use synthetic silence and text only. Preview qualified on Linux/Python 3.12 with FFprobe; Windows/macOS functionality is designed but not independently tested.

MIT License. CJSP Creative.
