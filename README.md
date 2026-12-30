# CJSP Toolshed | Practical Utilities

**Public preview v0.1.0-rc1 — December 29, 2026.**

Small tools we made to solve real problems at CJSP Creative, then adapted for anyone to use. Free and MIT-licensed. No installation or subscriptions required for these Python scripts; two use separately installed FFmpeg/ffprobe.

## Tools

### Archive Verify
Compare a ZIP with its extracted tree using SHA-256; report missing, extra, mismatched or unstable files without changing them.
Usage: [Archive-Verify.md](Archive-Verify.md) | [Source](archive_verify.py) | [Tests](test_archive_verify.py)
Release asset: `CJSP_Archive_Verify_v0.1.0-rc1.zip`

### Audio Inventory
Locate audio-file candidates; summarize formats, counts, bytes and bounded inventory results without opening the audio.
Usage: [Audio-Inventory.md](Audio-Inventory.md) | [Source](audio_inventory.py) | [Tests](test_audio_inventory.py)
Release asset: `CJSP_Audio_Inventory_v0.1.0-rc1.zip`

### WAV to Radio MP3
Batch convert WAV to MP3 with FFmpeg; preserve source files and relative structure, skip existing results, validate output.
Usage: [WAV-to-Radio-MP3.md](WAV-to-Radio-MP3.md) | [Source](wav_to_radio_mp3.py) | [Tests](test_wav_to_radio_mp3.py)
Release asset: `CJSP_WAV_to_Radio_MP3_v0.1.0-rc1.zip`

### Download Declutter Planner
Preview safe folder organization proposals; mixed, uncertain or conflicting content stays put; never moves anything.
Usage: [Declutter-Planner.md](Declutter-Planner.md) | [Source](planner.py) | [Tests](test_planner.py)
Release asset: `CJSP_Download_Declutter_Planner_v0.1.0-rc1.zip`

### Audio Package Inspector
Inspect ZIP CRC and hashes plus optional FFprobe audio stream metadata; no source edits or extraction by member pathname.
Usage: [Audio-Package-Inspector.md](Audio-Package-Inspector.md) | [Source](audio_package_inspector.py) | [Tests](test_audio_package_inspector.py)
Release asset: `CJSP_Audio_Package_Inspector_v0.1.0-rc1.zip`

## First Toolshed release: Disk Signature Inspector
The separately maintained [CJSP Disk Signature Inspector](https://github.com/crystall-ai/cjsp-disk-signature-inspector/releases/tag/v0.1.0-rc1) is not duplicated here. It identifies USB filesystem signatures; it is not a repair or recovery tool.

## Qualification
40 synthetic tests passed on Linux (Python 3.12): Archive Verify 11; Audio Inventory 6; WAV converter 8; Declutter Planner 4; Audio Package Inspector 11. No production media used. Windows and macOS are intended targets, not yet independently qualified for every tool.

## Use with care
Read each README and try with disposable files first. These are public previews, not certified forensic, archival, mastering, or safety tools. Reports may contain local file names or paths: keep them private. The planner never moves files. The converter writes a separate output tree only. For file comparison, a hash match confirms bytes, not ownership, authorship, backup completeness, or filesystem health. Do not run on a live changing or hostile directory tree.

## License
MIT — see [LICENSE](LICENSE). The Python scripts and docs are distributed free; FFmpeg is not bundled and has its own licensing.
