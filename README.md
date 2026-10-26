# Museum Photo Library

A local desktop application for reviewing historical photographs and curator-confirmed identities. CV experiments first; Electron + React + TypeScript is the eventual desktop interface.

## Current priority

Validate face detection and recognition on verified museum photographs before expanding the application. Follow [the experiment protocol](docs/EXPERIMENTS.md). The catalog below is supporting code; API, job queue and desktop work are deferred until feasibility is assessed.

## Implemented

- Python library and command-line interface.
- SQLite schema version 1 with stable photo IDs and source provenance.
- SHA-256 duplicate detection, managed byte-preserving originals, and paginated listing.
- JPG, JPEG, PNG, BMP, TIFF, and WebP import; full frame decoding for validation.
- Repeatable imports, per-file failure reporting, and original recovery by reimport.

No face recognition, identity labeling, HTTP service, Electron application, or model downloads are implemented yet. Imports are synchronous; rerunning an interrupted import skips previously cataloged content through deduplication. Detection and recognition experiments are the next work.

## Run from this folder

Python 3.10+ is required (the system `python3` on macOS is 3.9; use 3.11 via uv). For an isolated environment with the CV dependencies:

```sh
uv venv --python 3.11 .venv
source .venv/bin/activate
uv pip install -e ".[cv,notebook]"
python -m cv_experiments.env_check --download   # fetches buffalo_l into var/models, verifies checksums
python -m museum_backend.cli --library var/library import "Brick Store Museum--Experiential Project Fall _26"
python -m museum_backend.cli --library var/library stats
python -m museum_backend.cli --library var/library list --limit 10
python -m unittest discover -s tests -v
```

Import copies originals and therefore needs additional disk space. The input collection is never edited. The library directory contains the database and managed originals; back it up together while the application is closed. Image content is private project data and excluded from source control.

See [the build plan](docs/BUILD_PLAN.md) for the task breakdown, [the plan](docs/PLAN.md), [desktop contract](docs/DESKTOP_CONTRACT.md), and [Claude handoff](docs/HANDOFF.md).
