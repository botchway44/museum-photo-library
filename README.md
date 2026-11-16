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

## React front end (webapp/)

The review web app is ONE app: the React 19 + Astryx design system front end (TypeScript, Vite) in `webapp/`, served by the FastAPI server at `/app/`. The site root `/` and every address of the old plain-HTML pages (`home.html`, `review.html?task=...`, `annotate.html`, `team.html`, `admin.html`, ...) redirect to the matching `/app/...` screen (`review_server/legacy.py`); the old pages themselves are gone. `/api`, `/media` and `/healthz` are unchanged, and the offline review package and annotation page (`cv_experiments`) are untouched. The app has ONE colour theme (a warm off-white page with near-black text, white cards, the museum photographs carry the colour, and one blue accent for the primary action, the focus ring and the active tab; no light / dark switch). The whole palette is the `--mp-*` block at the top of `webapp/src/theme/skin.css`; `npm test` checks contrast from it (7:1 for body text). Accessibility: [docs/ACCESSIBILITY.md](docs/ACCESSIBILITY.md) (axe-core and scripted checks of every screen; what is and is not verified). Details: the "React front end" and "One colour theme" sections of [docs/HANDOFF.md](docs/HANDOFF.md).

```sh
cd webapp
npm ci                 # Node 20.19+ (the Docker build uses Node 22)
npm test               # Vitest unit tests
npm run build          # type-check + build into webapp/dist (served at /app/ when it exists)
# Dev server with hot reload, proxying /api, /media and the old page addresses (they redirect) to a running review server:
.venv/bin/python -m review_server serve --port 8000        # in another terminal, from the repo root (REVIEW_INSECURE_COOKIES=1 for http)
npm run dev                                                 # http://localhost:5173/app/  (REVIEW_DEV_SERVER=http://host:port to point elsewhere)
```

Browser end-to-end tests (need a built `webapp/dist` and Chrome): `.venv/bin/python -W ignore -m unittest discover -s tests -p "test_webapp_*_e2e.py"` (shell and Home, review tasks, Browse / Photo / map / Family, Face labelling, Team and Admin, Find faces).
