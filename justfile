# Install just once:  brew install just     Then:  just        (shows this list)
default:
    @just --list

# Try the app with made-up data. No museum photos, nothing else to set up. Needs uv and Node.
demo:
    uv venv --python 3.11 .venv -q
    uv pip install -q -e ".[web]"
    cd webapp && npm ci --no-audit --no-fund && npm run build
    .venv/bin/python scripts/demo_server.py --port 8770

# Same demo with Docker only (no Python or Node needed)
demo-docker:
    docker compose -f deploy/docker-compose.demo.yml up --build

# EASIEST: installs everything, opens the download page for the starter kit, waits for the file in Downloads, checks it, imports it and runs the pipeline.
start kit="":
    uv venv --python 3.11 .venv -q
    uv pip install -q -e ".[cv,web]"
    cd webapp && npm ci --no-audit --no-fund && npm run build
    .venv/bin/python scripts/get_starter_kit.py {{kit}}

# The real thing: needs the museum photos (zip or folder) and the private bundle or the starter kit (see docs/SHARING.md). Pass the bundle once:  just full ~/Downloads/bundle.zip
full bundle="":
    uv venv --python 3.11 .venv -q
    uv pip install -q -e ".[cv,web]"
    cd webapp && npm ci --no-audit --no-fund && npm run build
    {{ if bundle != "" { ".venv/bin/python scripts/owner/import_private_bundle.py " + bundle } else { "true" } }}
    .venv/bin/python scripts/run_pipeline.py

# Project owner only: pack the starter kit (derived data + the finished package) so a teammate can skip the slow steps. PRIVATE, see docs/SHARING.md
kit *args:
    .venv/bin/python scripts/owner/export_private_bundle.py --starter-kit --with-package {{args}}

# Run the checks
test:
    .venv/bin/python -m unittest discover -s tests -v

# Open the app on this computer after `just start` (asks once for the admin password, then serves http://127.0.0.1:8000/app/)
app:
    #!/usr/bin/env bash
    set -e
    mkdir -p var
    [ -f var/.secret_key ] || .venv/bin/python -c 'import secrets;print(secrets.token_urlsafe(40))' > var/.secret_key
    export REVIEW_ENV=dev REVIEW_INSECURE_COOKIES=1 REVIEW_SECRET_KEY="$(cat var/.secret_key)"
    if ! .venv/bin/python -m review_server --data-dir var/review_data create-admin boss 2>/dev/null </dev/null; then
      echo "Creating the admin login 'boss' (choose a password of 12+ characters):"
      .venv/bin/python -m review_server --data-dir var/review_data create-admin boss || echo "(boss already exists, continuing)"
    fi
    echo "Open http://127.0.0.1:8000/app/  and sign in as boss. Ctrl-C stops it."
    (sleep 2; open http://127.0.0.1:8000/app/ 2>/dev/null || xdg-open http://127.0.0.1:8000/app/ 2>/dev/null || true) &
    exec .venv/bin/python -m review_server --data-dir var/review_data serve --port 8000
