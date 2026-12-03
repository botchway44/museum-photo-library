# Deploying the review web app (one small VPS, Docker + Caddy)

Status: these files are written and tested locally only. Nothing has been deployed, no cloud account was used and no credentials exist in this repository. You perform the steps below with your own account, your own domain and your own cost approval. Day-to-day operation (backups, restore, key rotation, disabling users, exports, retention) is in `docs/reference/SERVER_OPERATIONS.md`; the museum administrator's guide is `docs/ADMIN_GUIDE.md`.

## What gets deployed

```
internet --443/80--> Caddy (automatic HTTPS, gzip, body limits, cookie-free access log)
                        |  internal Docker network only
                        v
                     app (uvicorn, non-root, read-only root filesystem)
                        |
              volume review_data  (/data: SQLite + thumbnails + face crops)
              volume review_backups (/backups)
```

Only thumbnails (<= 800 px), 160 px face crops and the <= 1600 px display copies of the pilot images (face labelling) are uploaded; original scans never are. The Docker image contains code only (verified; see "Image contents" below).

Files: `deploy/Dockerfile`, `deploy/docker-compose.yml`, `deploy/Caddyfile`, `deploy/.env.example`, `deploy/docker-compose.local.yml` (test on your own computer), `.dockerignore` (repo root), `scripts/owner/backup_server.sh`, `scripts/owner/restore_server.sh`.

## Choosing where to run it (provider-neutral)

The app is one process with SQLite and a local media folder, so it needs one machine with a persistent disk.

| Option | Fit | Notes |
|---|---|---|
| Small VPS (Hetzner, DigitalOcean, Linode, Vultr, etc.), 1-2 vCPU, 2 GB RAM, 20-40 GB disk | Recommended | Simple, cheap, Docker volume holds data; you own backups. Hetzner is usually cheapest (EU/US regions); DigitalOcean has the friendliest console and optional snapshot backups. Pick a region you are comfortable telling the museum about. |
| Cloud Run / similar serverless containers | Not recommended as is | Container filesystems are ephemeral and instances scale to zero or to several copies; SQLite needs one writer on a persistent disk. You would have to move to an external database (Cloud SQL/Postgres) and object storage for media, which means rewriting the backend. |
| Managed PaaS with a persistent disk (Fly.io volumes, Render disks) | Possible | Works with one instance; fewer server chores but less control and the compose/Caddy files here do not apply directly. |

Cost estimate (an estimate, check current prices): a 2 GB VPS is roughly 5 to 12 USD/month; add 0 to 3 USD for provider snapshots or an object-storage bucket for encrypted off-server backups; domain about 10 to 20 USD/year (or use a sub-domain you already own). Expect roughly 6 to 16 USD/month in total. Bandwidth for a small team is far below included quotas.

## One-time setup checklist

1. **Create the server.** Ubuntu 24.04 LTS (or Debian 12), 2 GB RAM, add your SSH public key at creation. Do not enable password SSH.
2. **DNS.** Create an A record for e.g. `review.yourdomain.org` pointing at the server's IP. Do NOT add an AAAA record unless you have configured Docker IPv6 (see "Client addresses, IPv6 and the userland proxy" below): without it, IPv6 clients are either unreachable or all appear to come from one Docker address, which would make the per-address lockout hit everyone at once. Wait until `dig +short review.yourdomain.org` shows it. Caddy cannot get a certificate before this works.
3. **Firewall.** Allow only SSH, 80 and 443 (and 443/udp for HTTP/3):
   ```
   sudo ufw default deny incoming && sudo ufw default allow outgoing
   sudo ufw allow OpenSSH && sudo ufw allow 80/tcp && sudo ufw allow 443
   sudo ufw enable
   ```
   Also use the provider's cloud firewall if it has one. Note: Docker publishes ports by editing iptables and can bypass ufw; the compose file publishes only 80/443 and the app container has no published port at all. Do not add `ports:` to the app service.
4. **SSH hardening.** In `/etc/ssh/sshd_config.d/10-hardening.conf`: `PasswordAuthentication no`, `PermitRootLogin no` (after creating a sudo user), `KbdInteractiveAuthentication no`; `sudo systemctl reload ssh`. Test a second SSH session before closing the first.
5. **Automatic security updates.** `sudo apt install unattended-upgrades && sudo dpkg-reconfigure -plow unattended-upgrades`. Reboot occasionally for kernel updates.
6. **fail2ban (optional).** `sudo apt install fail2ban` (the default sshd jail is enough once password login is off).
7. **Install Docker.** Follow the official Docker Engine instructions for your distribution (apt repository), then `sudo usermod -aG docker $USER` and log in again. Compose v2 is included (`docker compose version`).
8. **Get the code onto the server** (code only, no photographs): `git clone` the repository, or `rsync -a --exclude var --exclude data --exclude 'Brick*' --exclude .venv ./ server:museum/`. The photographs never go to the server except as the review package below.
9. **Configure.**
   ```
   cd museum/deploy
   cp .env.example .env && chmod 600 .env
   python3 -c "import secrets; print(secrets.token_urlsafe(48))"   # paste as REVIEW_SECRET_KEY
   nano .env   # set DOMAIN, ACME_EMAIL, REVIEW_SECRET_KEY; keep REVIEW_ENV=prod
   ```
   `.env` is ignored by git; never commit it, paste it into chat or email it.
10. **Start.** `mkdir -p incoming && docker compose up -d --build`, then `docker compose ps` (both services should become healthy/running) and `docker compose logs caddy | tail` (look for "certificate obtained"). Open `https://<DOMAIN>/healthz`; it should return `{"ok":true}`.
11. **Create the first administrator** (password is typed at the prompt or generated by the command, never stored in a file):
    ```
    docker compose exec -it app python -m review_server create-admin <admin-name>
    ```
    The password must be at least 12 characters. The FIRST administrator must change the password at first login in both cases: whether it comes from `REVIEW_ADMIN_PASSWORD` or is typed at the prompt (a password typed or exported on a server shell can end up in shell history or a terminal log). For later administrators and reviewers created from the command line, a password typed at the prompt is final (`must_change` is cleared), while one from `REVIEW_ADMIN_PASSWORD` / `REVIEW_USER_PASSWORD` or generated by the command must be changed at first login. Then create reviewers from the web admin page (see `docs/ADMIN_GUIDE.md`).
12. **Upload the review package.** (Day-to-day commands such as `purge`, `delete-user`, `argon2-bench` and `export --excel-safe` are listed in `docs/reference/SERVER_OPERATIONS.md`, "Command reference".) On your own computer build it (`scripts/pipeline/build_review_package.py`, see `docs/reference/REVIEW_WORKFLOW.md`), then:
    ```
    scp var/outputs/museum-review-<date>.zip <user>@<server>:museum/deploy/incoming/
    ssh <user>@<server> 'cd museum/deploy && docker compose exec app python -m review_server import-package /incoming/museum-review-<date>.zip'
    ssh <user>@<server> 'rm museum/deploy/incoming/museum-review-<date>.zip'
    ```
    The import refuses to replace a package that already has decisions unless forced. Do not rebuild a package with different data or seed after reviewers started; item ids change. The administrator can also upload the zip on the Admin page ("Import review package"); both routes use the same checks and limits (see "Package import limits" below). A package built with the face-labelling section holds the model's boxes for the blind photographs: never hand that zip to offline reviewers.
13. **Schedule backups** and test one restore before real reviewing starts (`docs/reference/SERVER_OPERATIONS.md`).
14. **Tell reviewers** the URL, give each their username and initial password through a different channel from the URL (for example the password by phone or a password manager share), and have them change it at first login.

## Testing the stack on your own computer first

No domain needed; plain HTTP on http://localhost:18080, `REVIEW_ENV=dev`. Never use this on a server.

```
cd deploy
printf 'REVIEW_ENV=dev\nDOMAIN=localhost\nACME_EMAIL=local@example.test\nREVIEW_SECRET_KEY=%s\n' "$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')" > .env.local
mkdir -p incoming
docker compose -f docker-compose.yml -f docker-compose.local.yml --env-file .env.local up -d --build
curl -s http://localhost:18080/healthz
docker compose -f docker-compose.yml -f docker-compose.local.yml --env-file .env.local down -v   # tear down and delete test volumes
```

## One app, old addresses redirect

The site is only the React app under `/app/`. `/` and every old page address (`/index.html`, `/home.html`, `/review.html?task=&item=`, `/browse.html`, `/photo.html?id=`, `/graph.html`, `/hierarchy.html`, `/picturetree.html`, `/family.html`, `/team.html`, `/admin.html`, `/help.html`, `/annotate.html`, `/photosearch.html`, `/login.html`, `/password.html`) answer a 307 redirect to the matching `/app/...` screen, so bookmarks and links in old e-mails keep working; the old scripts and style sheets (`/js/...`, `/css/...`) are gone (404). Caddy needs no change. If the front end was not built into the image (no `webapp/dist/index.html`), `/` shows a one-line notice and `/app/` does not exist: check `docker run --rm museum-review:latest ls /app/webapp/dist`. The Electron shell opens `<server>/app/`.

## Image contents

The image has two builders: a Node 22 stage runs `npm ci && npm run build` in `webapp/` (needs the npm registry at build time only) and the built static files are copied to `/app/webapp/dist`, where the server serves them at `/app/` (`REVIEW_WEBAPP_DIR` overrides the folder; without an `index.html` there the route does not exist). The final image has no Node, no `node_modules` and no front-end sources; the front end loads no script, style or font from anywhere but the app's own origin, so the strict CSP is unchanged. Rebuild after any change in `webapp/`: `docker compose ... up -d --build`.

`.dockerignore` excludes `var/`, `data/`, the museum image folder, `.venv`, `node_modules`, `.env*`, archives, sqlite files and every image/CSV extension. After building, check it yourself:
```
docker run --rm --entrypoint sh museum-review:latest -c 'find /app /data /backups -type f \( -iname "*.jpg" -o -iname "*.jpeg" -o -iname "*.png" -o -iname "*.tif*" -o -iname "*.csv" -o -iname "*.zip" -o -iname "*.sqlite3" -o -iname "*.onnx" -o -name ".env*" \)'
```
(no output expected; Python libraries elsewhere in the image ship their own test CSVs and icons, which are not museum data).

## Security notes specific to deployment

- HTTPS is automatic (Let's Encrypt via Caddy), HTTP is redirected to HTTPS. HSTS and the other security headers are emitted by the app and passed through unchanged by Caddy.
- The access log is JSON on stdout with `Cookie`, `Set-Cookie`, `Authorization` and `X-Csrf-Token` removed. Docker keeps 5 files of 10 MB per service (about 50 MB), which is the log retention. Application audit entries (logins, failures, admin actions, exports) live in the database and are included in backups.
- Request bodies are limited to 2 MB at Caddy (64 KiB in the app), except `POST /api/admin/package`: 1 GB at Caddy and `REVIEW_MAX_PACKAGE_MB` (default 600) in the app.
- Client addresses: Caddy is configured with no `trusted_proxies`, so it discards any `X-Forwarded-For` a client sends and sets it to the address it actually saw. The app trusts that header only from Caddy's fixed address on the internal network (`10.77.88.10`, set in `docker-compose.yml` as the network's `ipv4_address` and in `REVIEW_FORWARDED_ALLOW_IPS`; never `*`). If `10.77.88.0/24` collides with a network you use, change the subnet and both addresses together. Do not put another proxy or CDN in front without revisiting this. Checked on a local stack: a request carrying `X-Forwarded-For: 6.6.6.6` was recorded with the real peer address; with the previous configuration (private ranges trusted, `*` allowed) it was recorded as 6.6.6.6, which let an attacker pick a fresh address per guess.
- Password hashing: argon2id, default m = 46 MiB (47104 KiB), t = 3, p = 1 (`REVIEW_ARGON2_MEMORY_KIB`, `REVIEW_ARGON2_TIME_COST`, `REVIEW_ARGON2_PARALLELISM`). That is above both OWASP argon2id minimum profiles (46 MiB/t=1/p=1 and 19 MiB/t=2/p=1); p=1 because a 1 vCPU VPS gains nothing from extra lanes. At most `REVIEW_ARGON2_CONCURRENCY` (default 2) hashes run at once, so peak hashing memory is about 2 x 46 MiB whatever a burst of logins does; logins that cannot get a slot within 2 s get `503` with `Retry-After`, and one address may have 3 logins in flight (`429`). A verification took about 50 ms in a 1-CPU-limited container on an Apple M-series laptop; the target on the production machine is 100 to 300 ms, which a typical 1 vCPU cloud server should land in (assumption, not measured on a VPS). Measure on your server and raise `REVIEW_ARGON2_TIME_COST` if it is under ~100 ms: `docker compose exec app python -m review_server argon2-bench`. Existing hashes are upgraded silently at the user's next login.
- Backups and restores stage on the backup volume and the data volume respectively, never in `/tmp` (a 64 MB tmpfs in the compose file): keep free space on those volumes of about the size of the media folder (backup) or of the archive contents (restore).
- Rate limit on saving: each signed-in user may send at most `REVIEW_WRITE_LIMIT_PER_MIN` (default 240) answer-saving requests per minute and 4000 per hour (and about 48 MiB of declared request bodies per hour); beyond that the API answers `429` with `Retry-After` and the page waits and retries. This keeps the append-only decision and annotation logs from growing without bound when one account misbehaves. The counters are in memory (one process), so a restart resets them.
- Browser caching of photographs (decision of the museum project): `GET /media/...` answers `Cache-Control: private, max-age=3600` with `Vary: Cookie` and an `ETag`. `private` keeps photographs out of shared caches (Caddy does not cache; no CDN may be put in front). `max-age=3600` controls how long the browser may REUSE a copy without asking the server; it is not a deletion time. After that hour the copy is stale but stays on the reviewer's disk until the browser evicts it or a `Clear-Site-Data: "cache"` header arrives (sent when the person signs out; logout always sends it, even with an expired session). `Vary: Cookie` makes a different session (or none) revalidate with the server, which answers 401 to an anonymous or disabled user. A person whose account is disabled can therefore still see photographs already cached on their own computer for up to an hour without any request reaching the server, and their browser may keep the stale files on disk until it evicts them or they sign out. `REVIEW_MEDIA_MAX_AGE_S` changes the lifetime (`0` = `private, no-store`, nothing is kept). All `/api/...` responses are `no-store`.

### Package import limits

Applies to the Admin-page upload, `POST /api/admin/package` and `python -m review_server import-package`.

| Limit | Default | Setting |
|---|---|---|
| Upload (zip) size, checked while the body is streamed | 600 MB | `REVIEW_MAX_PACKAGE_MB` (keep it at or below Caddy's 1 GB) |
| Total size once unpacked (bytes actually written, not the sizes the zip claims) | 1.5 x the upload limit (900 MB) | `REVIEW_MAX_UNPACKED_MB` |
| One photograph | 8 MiB | fixed (`MAX_MEDIA_FILE`) |
| `data.json` / `annotate.json` | 32 MiB / 8 MiB | fixed |
| Entries in the zip | 20 000 | fixed |
| Compression ratio of any entry of 256 KiB or more | 200:1 | fixed; a higher ratio refuses the archive as a decompression bomb |

How it behaves: the upload is streamed straight to a temporary folder `/data/pkg-<random>/` on the data volume (never `/tmp`, which is a 64 MB tmpfs; no multipart spool file is created), an over-limit upload is refused as soon as the limit is crossed (also without a `Content-Length`), and the folder is removed afterwards. The import then reads the zip member by member: only `data.json`, `annotate/annotate.json` and the photographs that those files refer to are extracted, one at a time in 1 MiB chunks, into `/data/media/.staging-<random>/`, so memory stays flat (measured: RSS 75 to 123 MB for a 95 MB package through the running server; a 460 MB bomb of 457 KB is refused in milliseconds with no growth). Unreferenced or oddly named entries are never read. Names with `..`, absolute paths, backslashes, drive letters, duplicate names and encrypted entries are refused. Symlinks (inside a zip or a folder) are skipped: never opened, followed or extracted, and not counted in `unreferenced_media_ignored`; if `data.json` refers to a photograph that exists only as a symlink, the import fails with "referenced photos/crops are missing". The database change is one transaction and the staged folder is renamed into place; any failure removes the staging folder. Only one import runs at a time (a second one gets `409 import_busy`). A server killed in the middle leaves a `pkg-*` or `.staging-*` folder that the next start deletes.

Free space needed on the data volume during an import: the zip (up to 600 MB) plus the unpacked photographs (about the zip size for JPEG) plus, when replacing a package, the old media until the swap; plan for roughly 2.5 x the zip size. Check with `df -h` before importing a large package. `import-package` from the command line skips the upload step (no copy of the zip) and needs about 1 x the zip size.

### Client addresses, IPv6 and the userland proxy

Lockout and the audit log use the address Caddy sees. Docker's default userland proxy and its IPv6 handling can replace the real client address with the Docker bridge/gateway address (for example when IPv6 is not enabled, or when traffic is proxied by `docker-proxy`). Symptoms: every login failure and every audit row shows the same `172.x`/`10.x` address. After deployment, sign in once and run `docker compose exec app python -c "import sqlite3;print(sqlite3.connect('/data/review.sqlite3').execute('select ip from audit_log order by id desc limit 3').fetchall())"` from a phone on mobile data: you should see its public address. If you see a private gateway address, either configure Docker properly (`"ip6tables": true` and `"ipv6": true` in `/etc/docker/daemon.json`, or `"userland-proxy": false`) or leave IPv6 unconfigured and publish only an A record. Until the real address is visible, lockout works per gateway address, i.e. for everyone at once.
- Keep Docker images current: `docker compose pull caddy && docker compose build --pull app && docker compose up -d` monthly.

## First-hour checks on the real VPS

None of these has been run on a real server (nothing has been deployed). Do them in this order right after step 12, before reviewers get accounts. Replace `<DOMAIN>` with your host name; run the `docker compose` commands in `museum/deploy`.

1. **The audit log shows public client addresses.** From a phone on mobile data (not your home or office network), open `https://<DOMAIN>`, sign in as the administrator and sign out. Then on the server:
   ```
   docker compose exec app python -c "import sqlite3;[print(r) for r in sqlite3.connect('/data/review.sqlite3').execute('select at, actor, action, ip from audit_log order by id desc limit 5')]"
   ```
   The `login` / `logout` rows must show the phone's public address (check it at any "what is my IP" page on the phone). If they show `172.x` or `10.x`, stop: lockout would hit everyone at once; read "Client addresses, IPv6 and the userland proxy" above.
2. **Certificate, HSTS, cookie flags.**
   ```
   curl -sI https://<DOMAIN>/healthz | grep -i -E '^(HTTP|strict-transport-security|content-security-policy|x-content-type-options|server)'
   curl -sI http://<DOMAIN>/ | head -3                       # expect a 301/308 redirect to https
   curl -si -X POST https://<DOMAIN>/api/login -H 'Content-Type: application/json' -H 'Origin: https://<DOMAIN>' \
        -d '{"username":"first-hour-check","password":"not a real password"}' | grep -i -E '^(HTTP|set-cookie)'   # 401 and NO cookie
   echo | openssl s_client -connect <DOMAIN>:443 -servername <DOMAIN> 2>/dev/null | openssl x509 -noout -issuer -dates
   ```
   Expect HTTP/2 200, `strict-transport-security: max-age=31536000; includeSubDomains`, no `Server` header, and a certificate that is valid and issued by Let's Encrypt. Then sign in once in a browser and look in the developer tools (Application > Cookies): `__Host-session` must be `Secure`, `HttpOnly`, `SameSite=Strict`, path `/`, with no Domain.
3. **Burst probe at a LOW rate.** Use a user name that does not exist, never a real account (failures count against it). Ten wrong logins, one per second:
   ```
   for i in $(seq 1 10); do curl -s -o /dev/null -w '%{http_code} ' -X POST https://<DOMAIN>/api/login -H 'Content-Type: application/json' -H 'Origin: https://<DOMAIN>' -d '{"username":"burst-probe","password":"wrong password here"}'; sleep 1; done; echo
   ```
   Expect `401` for the first few, then `429` (lockout) with a `Retry-After` header. A `503` means the argon2 slots were busy. Do not raise the rate: the point is to confirm lockout and that the server stays up (`curl -s https://<DOMAIN>/healthz` afterwards). Your own address is locked out for the unknown name only, not for real accounts; the lockout expires by itself.
4. **Backup and restore dry-run** (the restore goes into a scratch folder, not over live data):
   ```
   docker compose exec app /app/scripts/backup_server.sh
   docker compose run --rm --no-deps app sh -c 'mkdir -p /data/restore-test && /app/scripts/restore_server.sh --data-dir /data/restore-test --yes "/backups/$(ls -t /backups | head -1)" && ls -la /data/restore-test && rm -rf /data/restore-test'
   ```
   Expect "database ok (N tables)" and "restored". (`restore_server.sh` refuses to touch a data directory whose database is open; to restore over the live data stop the app first, see `docs/reference/SERVER_OPERATIONS.md`.)
5. **Memory.** `docker stats --no-stream`. The app container has `mem_limit: 768m`; idle it should be well under 200 MB. Repeat after importing the package and after step 3.
6. **Port 8000 is not reachable from outside.** From your own computer (not the server): `curl -m 5 -sS http://<server-ip>:8000/healthz` must fail (timeout or connection refused), and `nmap -Pn -p 22,80,443,8000 <server-ip>` should list only 22, 80, 443 open. On the server, `docker compose ps` must show no host port for `app`, and `sudo ss -ltnp | grep 8000` must print nothing.

## Data-handling statement (DRAFT for the museum; not legal advice)

> The review website stores the following on a private server that only the project team administers: reduced-size copies of selected photographs (longest side 800 pixels) and small face crops, the names that were read from the photograph file names, the review answers and comments typed by team members, and team members' usernames, display names and sign-in records. Original scan files are not stored on the server. The site is available only to people who were given an account by the administrator, over an encrypted connection; there is no public access and no sign-up. The server is located with <provider> in <region> and is backed up daily; encrypted backups are kept for <N> days in <location>. No data is shared with third parties, advertisers or analytics services, and the site loads no third-party scripts. At the end of the project (planned: <date>), the review answers will be exported to the museum and the project team, and the server, its backups and all copies of the photographs will be permanently deleted within <N> days; the team will confirm deletion in writing. Contact for questions or removal requests: <name, email>.

Adapt the angle-bracket items, and have the museum (and, if your institution requires it, its counsel or your IRB/privacy office) approve the final wording.
