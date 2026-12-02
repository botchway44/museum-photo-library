# Museum Photo Library

A private tool for a local history museum. It helps staff and volunteers look through about 2,100 historical photographs, see which
faces might be the same person, and record what they know. It has three parts: a **data pipeline** that prepares the photographs, a **review
web app** (React front end plus a small Python server) where people answer questions, and **exports** of those answers.

**The one rule: only answers that people confirm count as truth.** Everything the computer produces is a proposal: face detections, "looks
like" suggestions, names read from captions, and name clean-ups judged by an AI. None of it is ground truth, and this project makes no claim
about how accurately it identifies anyone. A photograph set aside as "blind" is shown without any computer help.

How it fits together: [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md). Setting up step by step: [docs/SETUP.md](docs/SETUP.md).

## Start here: pick A or B

### A. Try it in 5 minutes (no museum photos needed)

Uses made-up faces and invented names. No model download, no internet after the install.

```sh
git clone <this repository> && cd <folder>
uv venv --python 3.11 .venv && source .venv/bin/activate     # uv: https://docs.astral.sh/uv/
uv pip install -e ".[web]"
(cd webapp && npm ci && npm run build)                          # Node 20.19 or newer
python scripts/demo_server.py --port 8770
```

Open http://127.0.0.1:8770/app/ and sign in with a user and password the script prints (reviewer `review1`, admin `boss`). Ctrl-C stops
it and deletes the demo data.

### B. The full pipeline on the real collection

You need the museum photos and (for the exact same results as the team) the private bundle. Both are obtained privately, see
"What is never shared" below and [docs/SHARING.md](docs/SHARING.md).

```sh
uv venv --python 3.11 .venv && source .venv/bin/activate
uv pip install -e ".[cv,web]"
# 1. put the photo folder "Brick Store Museum--Experiential Project Fall _26/" in the repository root (read only; never edited)
# 2. optional but recommended: unpack the team's private bundle (cleaned names and decisions)
python scripts/import_private_bundle.py path/to/private-bundle.zip
python scripts/run_pipeline.py --list          # the steps in order
python scripts/run_pipeline.py --dry-run       # the exact commands, nothing executed
python scripts/run_pipeline.py                 # runs everything; a step whose output exists is skipped; stops at the first failure
```

The last steps build the review package and import it into a local database (`var/review_data`). Then create a user and serve it, as
printed at the end of the run (details in docs/SETUP.md). With Docker instead: [docs/DEPLOY.md](docs/DEPLOY.md).

## Requirements

- Python 3.10 or newer. The system `python3` on macOS is 3.9, so use [uv](https://docs.astral.sh/uv/) with Python 3.11.
- Node 20.19 or newer (only to build `webapp/`).
- Docker (optional, for the local or hosted stack in `deploy/`).
- Google Chrome (only for the browser tests).
- Path B: about 3 GB free disk, and a Mac if you want to redo the caption reading yourself (Apple Vision OCR; otherwise take
  `caption_leads.csv` from the private bundle).

## Tests

```sh
python -m unittest discover -s tests                         # the whole suite (long; includes browser tests that need Chrome and webapp/dist)
python -m unittest tests.test_private_bundle tests.test_run_pipeline tests.test_manifest tests.test_name_cleanup    # quick check
(cd webapp && npm test)                                      # front-end unit tests
```

## Folder map

| Folder | What is in it |
|---|---|
| `scripts/` | command-line steps: `run_pipeline.py` (runs them all), `demo_server.py`, `build_*`, `export/import_private_bundle.py` |
| `cv_experiments/` | the library behind the scripts (manifest, duplicates, detection, linking, name clean-up, package builder) |
| `review_server/` | the FastAPI server, database, API and login; `data/album_display_names.json` (committed) |
| `webapp/` | the React front end, built into `webapp/dist` and served at `/app/` |
| `museum_backend/` | the first catalogue library and `museum-library` command (SQLite, import of originals) |
| `deploy/` | Dockerfile, compose files, Caddy for a small server |
| `docs/` | how it works, setup, sharing, admin guide, name clean-up, API notes, history (`HANDOFF.md`) |
| `tests/` | unit, server and browser tests (synthetic data only) |
| `data/private/`, `var/` | YOUR private working data and outputs: git-ignored, never committed |

## What is never shared

Museum photographs, the photo archive and its `.sha256`, `data/private/` (manifests, names, decisions), `var/` (models, detections, packages,
databases), `.env` files, `deploy/incoming/`. They are git-ignored. Nothing is sent to a cloud service: face detection and caption reading run on
your computer. The review package has only small thumbnails; the originals never leave the machine.

A teammate gets the photos from the museum or the course (we do not redistribute images) and the cleaned-up work from the project owner as
a private bundle over a private channel (`scripts/export_private_bundle.py`, never GitHub). See [docs/SHARING.md](docs/SHARING.md).

## More documents

[SETUP](docs/SETUP.md) · [SHARING](docs/SHARING.md) · [HOW_IT_WORKS](docs/HOW_IT_WORKS.md) · [ADMIN_GUIDE](docs/ADMIN_GUIDE.md) · [NAME_CLEANUP](docs/NAME_CLEANUP.md) ·
[ALBUM_NAMES](docs/ALBUM_NAMES.md) · [REVIEW_WORKFLOW](docs/REVIEW_WORKFLOW.md) · [DEPLOY](docs/DEPLOY.md) · [SERVER_OPERATIONS](docs/SERVER_OPERATIONS.md) ·
[ACCESSIBILITY](docs/ACCESSIBILITY.md) · [HANDOFF](docs/HANDOFF.md) (dated log of what was done and decided)
