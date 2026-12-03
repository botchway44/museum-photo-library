# Setting up (for a teammate who just cloned the repository)

**Got a starter kit?** Follow the numbered steps with pictures in the README: [Using the starter kit](../README.md#using-the-starter-kit). They are not repeated here so they cannot drift apart.

**Shortest way:** `docker compose -f deploy/docker-compose.demo.yml up --build` (demo, only Docker needed) or `just demo` / `just full <bundle.zip>`. The steps below are the long version of the same thing.

Two paths. A needs nothing private and takes about 5 minutes. B reproduces the real data work and needs two private things (the photos
and, ideally, the private bundle). Commands are run from the repository root.

## 0. Install once

```sh
brew install uv node            # macOS; elsewhere see https://docs.astral.sh/uv/ and https://nodejs.org (Node 20.19 or newer)
uv venv --python 3.11 .venv
source .venv/bin/activate       # run this in every new terminal
```

## Path A: demo with made-up data

```sh
uv pip install -e ".[web]"
(cd webapp && npm ci && npm run build)
python scripts/demo_server.py --port 8770
```

Open http://127.0.0.1:8770/app/ . The script prints a reviewer login (`review1`) and an admin login (`boss`) with their passwords. Check it
is alive: `curl http://127.0.0.1:8770/healthz`. Ctrl-C stops it and deletes the demo database. The demo never touches `var/`,
`data/private/` or Docker. `--port` picks another port, `--seconds` makes it stop by itself.

## Path B: the real collection

### What you must get privately

1. **The museum photographs.** Ask the museum or the course project owner for "Brick Store Museum--Experiential Project Fall _26.zip"
   (about 835 MB). We do not redistribute images, they are not in git and must never be uploaded anywhere. Check it, then unpack it into
   the repository root so the folder `Brick Store Museum--Experiential Project Fall _26/` sits next to `README.md`:
   ```sh
   echo "48400894539088b2dfa55cdb22f697e9f80a1aa189bf73979167354fe9fe5b84  Brick Store Museum--Experiential Project Fall _26.zip" | shasum -a 256 -c
   unzip "Brick Store Museum--Experiential Project Fall _26.zip"
   ```
   The pipeline only reads this folder.
2. **The private bundle** (cleaned names and the decisions people made), from the project owner over a private channel, never GitHub:
   ```sh
   python scripts/owner/import_private_bundle.py path/to/private-bundle-....zip --verify-only   # checks every hash
   python scripts/owner/import_private_bundle.py path/to/private-bundle-....zip                 # unpacks into data/private/
   ```
   It refuses to overwrite files you already have (`--force` moves the old ones aside). Without it, steps that need the judged names or the
   frozen pilot list stop with a message that says what is missing; the AI judging of names cannot be re-made by a script.

**Shortcut: the starter kit** (step by step with screenshots: [README](../README.md#using-the-starter-kit)). If the project owner sends a *starter kit* (a bundle with the derived data, see docs/SHARING.md; named teammates only,
private channel), run `just full path/to/starter-kit-....zip`. It imports the kit, then the pipeline skips detection and every other step
the kit covers and does not ask for the face model. With a kit that includes the package (`--with-package`) nothing needs the photos any more;
without it only `pilot_pages` and `package` do. Check first with `python scripts/run_pipeline.py --dry-run`. Project owner: `just kit` makes it.

### Run

```sh
uv pip install -e ".[cv,web]"
python scripts/run_pipeline.py --list        # steps in order, and what each makes
python scripts/run_pipeline.py --dry-run     # prints the commands, runs nothing, marks steps that would be skipped or blocked
python scripts/run_pipeline.py               # all steps
python scripts/run_pipeline.py --from detect # start at a step (--to STEP stops after one; --only A B runs just those)
python scripts/run_pipeline.py --only name_cleanup --redo   # run a step again although its output exists
```

Steps, in order: `check`, `webapp`, `model`, `manifest`, `duplicates`, `detect`, `aliases`, `leads`, `links`, `captions`, `name_cleanup`,
`leads_clean`, `albums`, `pilot_pages`, `groups_set`, `package`, `import`. A step whose output already exists is skipped, a failed step stops
everything, and the run says exactly what to fetch when something is missing. `detect` is the slow one (10 to 30 minutes on a laptop).
`captions` needs a Mac (Apple Vision) unless the bundle already has `caption_leads.csv` and `caption_names.csv`.

The `package` step runs exactly the build of the current package (id `e53d3c35be32`): `build_review_package.py --small-first-ask
--neighbors --date 20261116d --leads data/private/name_cleanup/people_leads_clean.csv --name-cleanup data/private/name_cleanup/mapping.json`.
It writes new files in `var/outputs/` and never overwrites. The `import` step loads it into a local database `var/review_data`, never into
Docker and never with `--force`.

What was checked by running (2026-12-02): the name clean-up steps, run on a copy of the private folder, reproduce `mapping.json`,
`applied.csv`, `structured_names.json` and the rest byte for byte. The order of the earlier steps (duplicates, detect, aliases, links,
captions) was assembled from the docs and has not been re-run end to end on a clean machine.

### Serve it on your computer

```sh
export REVIEW_ENV=dev REVIEW_INSECURE_COOKIES=1 REVIEW_SECRET_KEY="$(python -c 'import secrets;print(secrets.token_urlsafe(40))')"
python -m review_server --data-dir var/review_data create-admin boss          # asks for a password (12+ characters)
python -m review_server --data-dir var/review_data create-user alice          # prints a one-time password
python -m review_server --data-dir var/review_data serve --port 8000          # http://127.0.0.1:8000/app/
```

Keep the same `REVIEW_SECRET_KEY` next time, or people have to sign in again.

### Or with Docker (local test, http://localhost:18080)

```sh
cd deploy
printf 'REVIEW_ENV=dev\nACME_EMAIL=local@example.test\nDOMAIN=localhost\nREVIEW_SECRET_KEY=%s\n' "$(python3 -c 'import secrets;print(secrets.token_urlsafe(40))')" > .env.local
docker compose -p museum-review-local -f docker-compose.yml -f docker-compose.local.yml --env-file .env.local up -d --build
```

Then sign in as admin and use **Import review package** on the Admin page (see docs/ADMIN_GUIDE.md). Never run `down -v` on a stack that holds
anybody's answers: `-v` deletes the database volume. Hosted server: docs/DEPLOY.md.

## Front end development

```sh
cd webapp && npm ci && npm test && npm run build
npm run dev          # hot reload at http://localhost:5173/app/, proxies to a review server on :8000 (REVIEW_DEV_SERVER=http://host:port to change)
```
Browser tests (need Chrome and a built `webapp/dist`): `python -W ignore -m unittest discover -s tests -p "test_webapp_*_e2e.py"`.

## Troubleshooting

| Problem | Fix |
|---|---|
| `Python 3.10 or newer is needed` / syntax errors | macOS system `python3` is 3.9. Use `uv venv --python 3.11 .venv` and `source .venv/bin/activate`; check with `python --version`. |
| `npm ci` fails or Vite complains about the Node version | Node 20.19 or newer is required (`node -v`). `brew upgrade node`, or use nvm (`nvm install 22`). |
| `Port 8770 is already in use` / `Address already in use` | Pick another: `--port 8771`. See who holds it: `lsof -nP -iTCP:8770 -sTCP:LISTEN`. Port 18080 is the Docker stack. |
| `The web front end is not built yet` | `cd webapp && npm ci && npm run build`. `webapp/dist` is git-ignored, so every clone builds it. |
| `A Python package is missing` | `uv pip install -e ".[web]"` (demo) or `".[cv,web]"` (pipeline), with the venv active. |
| Model download is slow, fails, or says checksum mismatch | It is about 280 MB, once: `python -m cv_experiments.env_check --download`. Delete `var/models/` and retry on a better connection. Photos are never sent anywhere. |
| `Missing private file ...` | You need the private bundle (see above and docs/SHARING.md). |
| `The museum photo folder is missing` | See "What you must get privately", item 1. The folder name must match exactly. |
| Docker: the app restarts or is killed | Give Docker Desktop at least 4 GB of memory (Settings, Resources). Password hashing uses about 47 MB per sign-in. |
| Signing in at http://localhost fails with cookies | Dev mode needs `REVIEW_INSECURE_COOKIES=1` (plain http only; never on a real server). |
| `refusing to overwrite` from the bundle import | The file already exists. Compare, then `--force` if you really want the bundle's version (old ones are moved aside). |
