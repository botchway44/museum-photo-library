# Museum Photo Library

![The Home screen of the review app](docs/img/real/home.png)
*The app's Home screen with the real collection. These screenshots show real museum photographs; keep this repository private.*

A private tool for a local history museum. It helps staff and volunteers look through about 2,100 historical photographs, see which
faces might be the same person, and record what they know. It has three parts: a **data pipeline** that prepares the photographs, a **review
web app** (React front end plus a small Python server) where people answer questions, and **exports** of those answers.

**The one rule: only answers that people confirm count as truth.** Everything the computer produces is a proposal: face detections, "looks
like" suggestions, names read from captions, and name clean-ups judged by an AI. None of it is ground truth, and this project makes no claim
about how accurately it identifies anyone. A photograph set aside as "blind" is shown without any computer help.

How it fits together: [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md). Setting up step by step: [docs/SETUP.md](docs/SETUP.md).

## What you will see

These screenshots show real museum photographs; keep this repository private. They come from the running app (reviewer `demo`); nothing was answered or saved to take them.

| | |
|---|---|
| ![Sign-in](docs/img/real/sign_in.png) | **Sign-in.** Use the login your project lead gave you. The first time you choose your own password. |
| ![Tasks](docs/img/real/tasks.png) | **Tasks.** One tile per task with your own progress. |
| ![Same person?](docs/img/real/pair.png) | **Same person?** Two faces: answer Same person, Different people, Not sure or Skip. Your answer is what counts, never the computer's guess. |
| ![Browse](docs/img/real/browse.png) | **Browse.** Look through photographs, and search. |
| ![Browse names](docs/img/real/browse_names.png) | **Browse, Names.** The cleaned-up names, one tile each. |
| ![Browse albums](docs/img/real/browse_albums.png) | **Browse, Albums.** The museum's albums; the year or folder code is part of the album name. |
| ![Photograph](docs/img/real/photo.png) | **Photograph.** One photo with its faces and "This face looks closer to" suggestions (suggestions only). |
| ![Look-alike map](docs/img/real/graph.png) | **Look-alike map.** Lines join faces the computer finds alike. They are not confirmed. |
| ![Family](docs/img/real/family.png) | **Family.** The collection by album, plus "Looks closer to" and a family tree that only holds what reviewers entered. |

The Home screen (top of this page) is where you start: **Tasks** are the questions to answer, the other tiles are for exploring.

## Try it first (no private files)

```sh
just demo          # needs just, uv and Node 20.19+; or:  docker compose -f deploy/docker-compose.demo.yml up --build
```

Open http://127.0.0.1:8770/app/ and sign in with a login the command prints (reviewer `review1`, admin `boss`). Ctrl-C stops it and deletes the demo data.

The demo shows drawn pictures and invented names (nothing from the museum):

| | | |
|---|---|---|
| ![Demo sign-in](docs/img/01-sign-in.png) | ![Demo home](docs/img/02-home.png) | ![Demo same person](docs/img/03-same-person.png) |
| ![Demo name from photo](docs/img/04-face-labelling.png) | ![Demo browse](docs/img/05-browse.png) | ![Demo photograph](docs/img/06-photograph.png) |
| ![Demo look-alike map](docs/img/07-look-alike-map.png) | ![Demo family](docs/img/08-family.png) | |

## Using the starter kit

The **starter kit** is a private zip (about 88 MB) with the cleaned names, the decisions people made, and the slow computer steps already done, so you do not wait for face detection. It contains museum data. It comes **from the team's drive, never from GitHub**, and only named teammates get it. Do not upload it anywhere or paste it into an AI chat.

1. **Get the kit.** The team will send you the download link directly. Save `starter-kit-20261202.zip` into the repository root (the folder with this README). Check it downloaded whole:
   ```sh
   shasum -a 256 starter-kit-20261202.zip
   ```
   It must print `818d26cdffc9f380c96ad02dabee4c989a12527c4297353073575274f5026042`. If not, download again.
2. **Get the museum originals zip separately** ("Brick Store Museum--Experiential Project Fall _26.zip", about 835 MB) from the museum or the course project owner, and put it in the repository root too. Do not unzip it; the pipeline checks it and unpacks it for you. Never share it. (A kit that includes the finished package makes the photos unnecessary for most steps; ask the project owner if unsure.)
3. **Install the tools once** (macOS): `brew install just uv node`. Node must be 20.19 or newer (`node -v`).
4. **Run one command** from the repository root:
   ```sh
   just full starter-kit-20261202.zip
   ```
   No `just`? Run these instead (the same thing):
   ```sh
   uv venv --python 3.11 .venv && source .venv/bin/activate
   uv pip install -e ".[cv,web]"
   (cd webapp && npm ci && npm run build)
   python scripts/import_private_bundle.py starter-kit-20261202.zip
   python scripts/run_pipeline.py
   ```
5. **What you will see while it runs.** It prints each step as `[3/17] name: what it does`, then `done.` or `skip: output already exists`. Steps the kit already covers are skipped. The first run installs packages and builds the front end (a few minutes). It stops at the first problem and says what to do. Run the same command again and finished steps are skipped. At the end it prints `Pipeline finished.` and a `next (local, one computer):` hint.
6. **Create your own login and open the app.** In the same terminal (venv active), run these three commands:
   ```sh
   export REVIEW_ENV=dev REVIEW_INSECURE_COOKIES=1 REVIEW_SECRET_KEY="$(python -c 'import secrets;print(secrets.token_urlsafe(40))')"
   python -m review_server --data-dir var/review_data create-admin boss     # asks you to choose a password (12+ characters)
   python -m review_server --data-dir var/review_data serve --port 8000
   ```
   Open **http://127.0.0.1:8000/app/** and sign in as `boss`. On the Admin page you can add more reviewers, or run `python -m review_server --data-dir var/review_data create-user alice` for a one-time password. Keep the same `REVIEW_SECRET_KEY` next time, or everyone has to sign in again. Ctrl-C stops the server; your answers stay in `var/review_data`.
7. **If something fails**, the three most likely causes:
   - *Python or Node too old* (`Python 3.10 or newer is needed`, or Vite complains): use `uv venv --python 3.11 .venv`, `source .venv/bin/activate`, and Node 20.19+.
   - *`Missing private file` or `The museum photo folder is missing`*: the kit or the originals zip is not in the repository root, or its name was changed. Put both there with their original names.
   - *Checksum mismatch or `Address already in use`*: the download is damaged (get it again), or port 8000 is taken (use `--port 8001`).

   More fixes: [docs/SETUP.md](docs/SETUP.md#troubleshooting). Never run `docker compose down -v` on a stack that holds anyone's answers.

Ways to share data, and what must never be shared: [docs/SHARING.md](docs/SHARING.md).

## Other ways to start

With the plain private bundle instead of the kit: `just full path/to/private-bundle.zip` (it also runs the slow steps itself). The individual steps are listed by `python scripts/run_pipeline.py --list`.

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
