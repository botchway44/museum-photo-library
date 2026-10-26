# Deploying the review web app (one small VPS, Docker + Caddy)

Status: these files are written and tested locally only. Nothing has been deployed, no cloud account was used and no credentials exist in this repository. You perform the steps below with your own account, your own domain and your own cost approval. Day-to-day operation (backups, restore, key rotation, disabling users, exports, retention) is in `docs/SERVER_OPERATIONS.md`; the museum administrator's guide is `docs/ADMIN_GUIDE.md`.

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

Only thumbnails (<= 800 px) and 160 px face crops are uploaded; original scans never are. The Docker image contains code only (verified; see "Image contents" below).

Files: `deploy/Dockerfile`, `deploy/docker-compose.yml`, `deploy/Caddyfile`, `deploy/.env.example`, `deploy/docker-compose.local.yml` (test on your own computer), `.dockerignore` (repo root), `scripts/backup_server.sh`, `scripts/restore_server.sh`.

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
    The password must be at least 12 characters and is forced to change at first login. Then create reviewers from the web admin page (see `docs/ADMIN_GUIDE.md`).
12. **Upload the review package.** On your own computer build it (`scripts/build_review_package.py`, see `docs/REVIEW_WORKFLOW.md`), then:
    ```
    scp var/outputs/museum-review-<date>.zip <user>@<server>:museum/deploy/incoming/
    ssh <user>@<server> 'cd museum/deploy && docker compose exec app python -m review_server import-package /incoming/museum-review-<date>.zip'
    ssh <user>@<server> 'rm museum/deploy/incoming/museum-review-<date>.zip'
    ```
    The import refuses to replace a package that already has decisions unless forced. Do not rebuild a package with different data or seed after reviewers started; item ids change.
13. **Schedule backups** and test one restore before real reviewing starts (`docs/SERVER_OPERATIONS.md`).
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

## Image contents

`.dockerignore` excludes `var/`, `data/`, the museum image folder, `.venv`, `node_modules`, `.env*`, archives, sqlite files and every image/CSV extension. After building, check it yourself:
```
docker run --rm --entrypoint sh museum-review:latest -c 'find /app /data /backups -type f \( -iname "*.jpg" -o -iname "*.jpeg" -o -iname "*.png" -o -iname "*.tif*" -o -iname "*.csv" -o -iname "*.zip" -o -iname "*.sqlite3" -o -iname "*.onnx" -o -name ".env*" \)'
```
(no output expected; Python libraries elsewhere in the image ship their own test CSVs and icons, which are not museum data).

## Security notes specific to deployment

- HTTPS is automatic (Let's Encrypt via Caddy), HTTP is redirected to HTTPS. HSTS and the other security headers are emitted by the app and passed through unchanged by Caddy.
- The access log is JSON on stdout with `Cookie`, `Set-Cookie`, `Authorization` and `X-Csrf-Token` removed. Docker keeps 5 files of 10 MB per service (about 50 MB), which is the log retention. Application audit entries (logins, failures, admin actions, exports) live in the database and are included in backups.
- Request bodies are limited to 2 MB, except `POST /api/admin/package` (1 GB).
- Client addresses: Caddy is configured with no `trusted_proxies`, so it discards any `X-Forwarded-For` a client sends and sets it to the address it actually saw. The app trusts that header only from Caddy's fixed address on the internal network (`10.77.88.10`, set in `docker-compose.yml` as the network's `ipv4_address` and in `REVIEW_FORWARDED_ALLOW_IPS`; never `*`). If `10.77.88.0/24` collides with a network you use, change the subnet and both addresses together. Do not put another proxy or CDN in front without revisiting this. Checked on a local stack: a request carrying `X-Forwarded-For: 6.6.6.6` was recorded with the real peer address; with the previous configuration (private ranges trusted, `*` allowed) it was recorded as 6.6.6.6, which let an attacker pick a fresh address per guess.
- Password hashing: argon2id, default m = 46 MiB (47104 KiB), t = 3, p = 1 (`REVIEW_ARGON2_MEMORY_KIB`, `REVIEW_ARGON2_TIME_COST`, `REVIEW_ARGON2_PARALLELISM`). That is above both OWASP argon2id minimum profiles (46 MiB/t=1/p=1 and 19 MiB/t=2/p=1); p=1 because a 1 vCPU VPS gains nothing from extra lanes. At most `REVIEW_ARGON2_CONCURRENCY` (default 2) hashes run at once, so peak hashing memory is about 2 x 46 MiB whatever a burst of logins does; logins that cannot get a slot within 2 s get `503` with `Retry-After`, and one address may have 3 logins in flight (`429`). A verification took about 50 ms in a 1-CPU-limited container on an Apple M-series laptop; the target on the production machine is 100 to 300 ms, which a typical 1 vCPU cloud server should land in (assumption, not measured on a VPS). Measure on your server and raise `REVIEW_ARGON2_TIME_COST` if it is under ~100 ms: `docker compose exec app python -m review_server argon2-bench`. Existing hashes are upgraded silently at the user's next login.
- Backups and restores stage on the backup volume and the data volume respectively, never in `/tmp` (a 64 MB tmpfs in the compose file): keep free space on those volumes of about the size of the media folder (backup) or of the archive contents (restore).

### Client addresses, IPv6 and the userland proxy

Lockout and the audit log use the address Caddy sees. Docker's default userland proxy and its IPv6 handling can replace the real client address with the Docker bridge/gateway address (for example when IPv6 is not enabled, or when traffic is proxied by `docker-proxy`). Symptoms: every login failure and every audit row shows the same `172.x`/`10.x` address. After deployment, sign in once and run `docker compose exec app python -c "import sqlite3;print(sqlite3.connect('/data/review.sqlite3').execute('select ip from audit_log order by id desc limit 3').fetchall())"` from a phone on mobile data: you should see its public address. If you see a private gateway address, either configure Docker properly (`"ip6tables": true` and `"ipv6": true` in `/etc/docker/daemon.json`, or `"userland-proxy": false`) or leave IPv6 unconfigured and publish only an A record. Until the real address is visible, lockout works per gateway address, i.e. for everyone at once.
- Keep Docker images current: `docker compose pull caddy && docker compose build --pull app && docker compose up -d` monthly.

## Data-handling statement (DRAFT for the museum; not legal advice)

> The review website stores the following on a private server that only the project team administers: reduced-size copies of selected photographs (longest side 800 pixels) and small face crops, the names that were read from the photograph file names, the review answers and comments typed by team members, and team members' usernames, display names and sign-in records. Original scan files are not stored on the server. The site is available only to people who were given an account by the administrator, over an encrypted connection; there is no public access and no sign-up. The server is located with <provider> in <region> and is backed up daily; encrypted backups are kept for <N> days in <location>. No data is shared with third parties, advertisers or analytics services, and the site loads no third-party scripts. At the end of the project (planned: <date>), the review answers will be exported to the museum and the project team, and the server, its backups and all copies of the photographs will be permanently deleted within <N> days; the team will confirm deletion in writing. Contact for questions or removal requests: <name, email>.

Adapt the angle-bracket items, and have the museum (and, if your institution requires it, its counsel or your IRB/privacy office) approve the final wording.
