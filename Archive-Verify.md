# CJSP Archive Verify

**Public preview (v0.1.0).** Read-only verification of an existing ZIP file against an already-extracted directory. It compares every regular file using SHA-256, checks missing/extra paths (including empty directories), and detects a set of unsafe path and archive conditions. It never extracts, repairs, deletes, or rewrites either input.

## Use

Requires Python 3.10 or newer; standard library only. No administrator access or third-party packages are needed. The interface is intended for Windows, macOS, and Linux; this preview has been exercised on Linux. Use trusted local storage and stop any process writing to the two inputs first.

```text
python archive_verify.py example.zip extracted
python archive_verify.py example.zip extracted --json
python archive_verify.py example.zip extracted --json > verification.json
```

If redirecting the report, save it **outside** the extracted folder and never to the ZIP file. The program itself writes only to stdout. Its report can contain filenames and hashes; review before sharing.

A reported **match** means all ordinary file contents and the expected path tree matched the ZIP at the time of the scan. A **different** result identifies missing, extra, or mismatched paths and returns different SHA-256 hashes for content mismatches. A type mismatch is also reported. An **error** means verification was incomplete, an input could not be interpreted safely, or stability checks failed; partial counts must not be treated as proof.

Exit codes: `0` match, `1` different, `2` unsafe input, unsupported archive, or verification error (also invalid CLI usage).

By default, the verifier allows up to 100,000 paths and 100 GiB of uncompressed bytes per input, and 64 MiB of ZIP central-directory metadata. Adjust the first two limits with `--max-entries` and `--max-bytes`. ZIP-declared size, decompressed byte count, and ZIP CRC are checked, and SHA-256 is computed in chunks. This still takes time proportional to the input.

## Safety and limitations

- Archive paths must be relative and portable. Parent traversal, absolute paths, backslashes, duplicate entries, case-fold collisions, control characters, reserved Windows names, and file/directory collisions are rejected. Archive symlinks/special files are rejected. Local symbolic links, Windows reparse points, and special files are rejected, including ancestors of the chosen input paths. If a path uses a legitimate alias, choose the actual non-link path instead.
- Files are opened read-only; the program compares file identity, size, timestamps and directory snapshots before and after reading. On Windows, creation/change timestamp values can differ between path and descriptor APIs; those timestamps are compared within the same API across the read, while identity, mode, size and modification time must also agree across APIs. These checks detect many concurrent changes but are **not** an atomic snapshot, defense against hostile races, or a guarantee against same-timestamp tampering. Use quiescent, trusted inputs. Filesystem access-time behavior remains controlled by the operating system.
- This is **not** a backup, archive authenticator, filesystem consistency check, extraction tool, permissions/ownership/ACL/timestamp/xattr verifier, or certification of safe deletion. SHA-256 only compares contents against the supplied ZIP; it does not establish the ZIP's independent provenance.
- Regular files and directory paths only; hard-link relationships, sparse allocation and filesystem metadata are not compared. Paths are compared by exact spelling and case-fold collisions are rejected; Unicode normalization equivalence is not analyzed.
- Encrypted, multipart and malformed ZIPs are unsupported, as are archive trailing bytes and unsupported compression methods. ZIP64 standard end records are recognized; unusual ZIP64 layouts may be rejected. Unsupported inputs fail closed.
- Extra files and directories are discrepancies, not deletion candidates. Verify your independent backups before deleting any originals.

## Run synthetic tests

```text
python -B -m unittest -v test_archive_verify
```

Tests invoke the CLI with temporary synthetic ZIPs and trees. They cover equality, zero-length files, empty directories, same-size corruption, missing/extra paths, unsafe paths, duplicate and colliding paths, symbolic links, resource limits, CRC corruption, and wrong object types. Local symlink tests may be skipped on systems where creating symlinks is unavailable.

No personal records or production systems are used in the test suite.
