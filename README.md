# Museum Photo Library

A private tool for a local history museum. It helps staff and volunteers look through about 2,100 historical photographs, see which
faces might be the same person, and record what they know. It has three parts: a **data pipeline** that prepares the photographs, a **review
web app** (React front end plus a small Python server) where people answer questions, and **exports** of those answers.

**The one rule: only answers that people confirm count as truth.** Everything the computer produces is a proposal: face detections, "looks
like" suggestions, names read from captions, and name clean-ups judged by an AI. None of it is ground truth, and this project makes no claim
about how accurately it identifies anyone. A photograph set aside as "blind" is shown without any computer help.

How it fits together: [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md). Setting up step by step: [docs/SETUP.md](docs/SETUP.md).

## Start here (one command)

**Try it, no museum photos needed** (made-up faces and names, nothing to download):

```sh
docker compose -f deploy/docker-compose.demo.yml up --build     # needs only Docker
```

or, without Docker (needs [just](https://github.com/casey/just), uv and Node 20.19+):

```sh
just demo
```

Open http://127.0.0.1:8770/app/ and sign in with a login the command prints (reviewer `review1`, admin `boss`). Ctrl-C stops it and deletes
the demo data.

**The real collection** (needs the museum photos and the team's private bundle, both obtained privately, see "What is never shared" and
[docs/SHARING.md](docs/SHARING.md)): put the museum archive (the `.zip`, or its unpacked folder) in the repository root, then

```sh
just full path/to/private-bundle.zip
```

That unpacks the archive if needed (after checking its checksum), installs everything, imports the cleaned names and decisions, and runs every data step in order (steps already done are skipped; it
stops at the first problem and says what to do). The individual steps are in `scripts/run_pipeline.py --list`. With a private **starter kit** instead of the plain bundle (`just full path/to/starter-kit.zip`, from the project owner, named teammates only), detection and the other slow steps are skipped; see [docs/SHARING.md](docs/SHARING.md).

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
