# CJSP Download Declutter Planner

A conservative, read-only Python 3.10+ command-line preview for organizing folders. It suggests destinations; it has no move, delete, rename, repair, or archive-extraction functionality. No external dependencies.

```sh
python planner.py /path/to/Downloads
python planner.py /path/to/Downloads --json-report /path/outside/Downloads/plan.json
python -m unittest -v
```

On Windows, use a quoted full path such as `"C:\Users\Example\Downloads"`. Reports are printed as JSON; optional report creation is exclusive and must be outside the source. Review manually before taking any action.

The planner examines immediate child folders and their descendants. A tree containing only recognized audio, image, document, or video extensions is proposed under the corresponding numbered category. Mixed formats, empty trees or nested empty folders, unknown extensions, hidden entries, special files, symlinks/reparse points, archive/extraction name matches, and destination name conflicts are held. Existing category folders are not themselves reorganized. Unrecognized top-level files are left untouched. Classification uses extensions, not file content or provenance. Archive matches are heuristic, not proof. No project/system data should be run through this planner without separate review; use on an ordinary Downloads directory.

Defaults: 100,000 examined entries, 32 folder levels, 30 seconds (cooperative deadline; an individual OS filesystem operation may block longer). Adjust using the limits shown in `--help`. If the entry or time bound stops a scan, all proposals in that report are suppressed; depth-limited trees are held. Exit codes: 0 completed enumeration (individual held folders possible), 1 unsafe source or output/error, 2 incomplete enumeration. Reports are a point-in-time estimate, not a snapshot or a guarantee of safety against concurrent filesystem changes. They contain source folder names; handle them as private data.

Public preview. No source mutations are performed. Operating systems may update access times automatically. Run tests with disposable synthetic data before directing the tool at valuable files.
