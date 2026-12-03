# Museum Photo Library

![The Home screen of the review app](docs/img/real/home.png)
*The app's Home screen with the real collection. These screenshots show real museum photographs.*

A private tool for a local history museum. It helps staff and volunteers look through about 2,100 historical photographs, see which
faces might be the same person, and record what they know. It has three parts: a **data pipeline** that prepares the photographs, a **review
web app** (React front end plus a small Python server) where people answer questions, and **exports** of those answers.

**The one rule: only answers that people confirm count as truth.** Everything the computer produces is a proposal: face detections, "looks
like" suggestions, names read from captions, and name clean-ups judged by an AI. None of it is ground truth, and this project makes no claim
about how accurately it identifies anyone. A photograph set aside as "blind" is shown without any computer help.

How it fits together: [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md). Setting up step by step: [docs/SETUP.md](docs/SETUP.md).

## What you will see

These screenshots show real museum photographs. They come from the running app (reviewer `demo`); nothing was answered or saved to take them.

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

## Using the starter kit

The **starter kit** is a private zip (about 88 MB) with the cleaned names, the decisions people made, and the slow computer steps already done, so you do not wait for face detection. It contains museum data. It comes **from the team's drive (link in step 1), never from GitHub**, and only named teammates get it. Do not upload it anywhere or paste it into an AI chat.

1. **Install the tools once** (macOS): `brew install just uv node`. Node must be 20.19 or newer (`node -v`).
2. **Run one command** from the repository root:
   ```sh
   just start
   ```
   It installs everything, **opens the kit's download page in your browser** (https://drive.google.com/file/d/17sU7Nk4tDCEGEZXviB_8fIHgaXJgF1-7/view?usp=sharing, sign in with the account the team shared it with), waits while you click **Download**, finds the file in your Downloads folder by itself, checks it downloaded whole (`starter-kit-20261202.zip`, SHA-256 `818d26cdffc9f380c96ad02dabee4c989a12527c4297353073575274f5026042`), imports it and runs the pipeline. You only sign in and click Download.
3. **Open the app**: `just app`. It asks once for a password for the admin login `boss` (12+ characters), starts the server and opens http://127.0.0.1:8000/app/.
4. **The museum originals zip is not needed for this.** The kit already carries the finished package. Only if you want to rebuild everything from the photos, get "Brick Store Museum--Experiential Project Fall _26.zip" (about 835 MB) from the project owner, put it in the repository root (do not unzip it; the pipeline checks and unpacks it) and run `just full starter-kit-20261202.zip`. Never share it.

No `just`? The long version of steps 2 and 3:
```sh
uv venv --python 3.11 .venv && source .venv/bin/activate
uv pip install -e ".[cv,web]"
(cd webapp && npm ci && npm run build)
python scripts/get_starter_kit.py                      # opens the download page, waits, checks, imports, runs the pipeline
export REVIEW_ENV=dev REVIEW_INSECURE_COOKIES=1 REVIEW_SECRET_KEY="$(python -c 'import secrets;print(secrets.token_urlsafe(40))')"
python -m review_server --data-dir var/review_data create-admin boss
python -m review_server --data-dir var/review_data serve --port 8000
```

**What you will see while it runs.** It prints each step as `[3/17] name: what it does`, then `done.` or `skip: output already exists`. Steps the kit already covers are skipped. The first run installs packages and builds the front end (a few minutes). It stops at the first problem and says what to do. Run the same command again and finished steps are skipped. At the end it prints `Pipeline finished.` and a `next (local, one computer):` hint.
5. **If something fails**, the three most likely causes:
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
| `scripts/` | command-line steps. `run_pipeline.py` runs them all; `pipeline/` (the steps), `analysis/` (after reviewers answer), `owner/` (private bundle, server backup), `experiments/`; `demo_server.py`, `get_starter_kit.py` |
| `cv_experiments/` | the library behind the scripts (manifest, duplicates, detection, linking, name clean-up, package builder) |
| `review_server/` | the FastAPI server, database, API and login; `data/album_display_names.json` (committed) |
| `webapp/` | the React front end, built into `webapp/dist` and served at `/app/` |
| `museum_backend/` | the first catalogue library and `museum-library` command (SQLite, import of originals) |
| `deploy/` | Dockerfile, compose files, Caddy for a small server |
| `docs/` | start at `docs/README.md`: setup, how it works, sharing, admin guide, deploy; `reference/` (details), `archive/` (old plans) |
| `tests/` | unit, server and browser tests (synthetic data only) |
| `data/private/`, `var/` | YOUR private working data and outputs: git-ignored, never committed |

## What is never shared

Museum photographs, the photo archive and its `.sha256`, `data/private/` (manifests, names, decisions), `var/` (models, detections, packages,
databases), `.env` files, `deploy/incoming/`. They are git-ignored. Nothing is sent to a cloud service: face detection and caption reading run on
your computer. The review package has only small thumbnails; the originals never leave the machine.

A teammate gets the photos from the museum or the course (we do not redistribute images) and the cleaned-up work from the project owner as
a private bundle over a private channel (`scripts/owner/export_private_bundle.py`, never GitHub). See [docs/SHARING.md](docs/SHARING.md).

## More documents

[All docs](docs/README.md) · [SETUP](docs/SETUP.md) · [SHARING](docs/SHARING.md) · [HOW_IT_WORKS](docs/HOW_IT_WORKS.md) · [ADMIN_GUIDE](docs/ADMIN_GUIDE.md) · [NAME_CLEANUP](docs/reference/NAME_CLEANUP.md) ·
[ALBUM_NAMES](docs/reference/ALBUM_NAMES.md) · [REVIEW_WORKFLOW](docs/reference/REVIEW_WORKFLOW.md) · [DEPLOY](docs/DEPLOY.md) · [SERVER_OPERATIONS](docs/reference/SERVER_OPERATIONS.md) ·
[ACCESSIBILITY](docs/reference/ACCESSIBILITY.md) · [HANDOFF](docs/HANDOFF.md) (dated log of what was done and decided)
