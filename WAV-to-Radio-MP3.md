# WAV to Radio MP3

A local, standalone Python command-line utility for converting an existing WAV directory tree into a separate MP3 directory tree. Original WAV files are not modified. Relative folders are preserved, case-insensitive WAV extensions are accepted, and a JSON receipt records outcomes.

## Requirements

- Python 3.9 or newer
- FFmpeg with the libmp3lame encoder, and ffprobe, both on PATH
- Destination filesystem that supports hard links (e.g. NTFS or common Linux filesystems). Unsupported filesystems fail safely; the tool does not fall back to overwriting.
- Source and output must be in separate, non-overlapping plain directory trees.

## Usage

```sh
python wav_to_radio_mp3.py "/path/to/wav" "/path/to/mp3" --bitrate 320
```

On Windows, substitute your explicit paths:

```powershell
python wav_to_radio_mp3.py "C:\Audio\WAV" "D:\Radio\MP3" --bitrate 192
```

Run with `--help` for accepted bitrate settings. The input is explicitly parsed as WAV, while verification explicitly parses MP3; media subprocesses permit only local file and pipe protocols. No credentials or network services are required. Each media subprocess has a 1,800-second timeout by default; set `--timeout SECONDS` (1–86,400) for longer or shorter individual commands. A timeout is reported as a failure and its temporary output is removed. The bitrate is a requested encoder setting, not a measurement or certification of the output's bitrate.

An existing output file is skipped, not replaced or certified. Links and junctions are not traversed; ambiguous case-insensitive output filenames are skipped. Each new MP3 is written into a unique temporary file in its destination directory, checked with ffprobe and fully decoded for errors before an atomic no-overwrite hard link publishes it. The temporary file is then removed. A malformed WAV or unsuccessful conversion is reported with no final MP3. Each run writes a new JSON receipt under the output root; it may contain local filenames and error details, so review it before sharing.

Exit codes: 0 = no conversion failures (skips may still occur); 1 = conversion, scan, or receipt failure; 2 = invalid configuration.

## Scope and safeguards

This is **format conversion**, not mastering, loudness normalization, broadcast compliance certification, a rights check, or backup verification. Only the first audio stream is encoded. Source metadata is not deliberately copied. MP3 is lossy; preserve the WAV masters separately.

Use trusted local directories; do not concurrently move, replace or rename source or destination trees during a run. Link/junction checks and atomic final-name creation are not a security boundary against adversarial concurrent filesystem changes. Sudden process termination can leave temporary files; examine any such files before removal. No originals are deleted or overwritten.

## Tests

```sh
python -m unittest -v test_wav_to_radio_mp3
```

Tests use generated technical WAV fixtures (silence/impulse, not music) and temporary directories.
