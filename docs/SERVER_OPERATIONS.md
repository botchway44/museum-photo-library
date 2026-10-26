# Server operations (day 2)

All commands run on the server in `museum/deploy/` unless noted. Replace `docker compose` with `docker compose -f docker-compose.yml -f docker-compose.local.yml --env-file .env.local` when testing locally. First-time setup is in `docs/DEPLOY.md`.

## Backups

`scripts/backup_server.sh` makes one `review-backup-<UTC timestamp>.tar.gz` per run: an SQLite online backup of the database (taken with SQLite's backup API through python, so it is consistent while the app is running; the live file is never copied), a copy of the media folder, and a SHA-256 manifest. It checks the backup copy with `PRAGMA integrity_check`, writes files with mode 600 and keeps the newest N archives (default 14, `--keep N` or `BACKUP_KEEP`). It stages in a hidden directory on the backup volume (needs free space of about the media size plus the archive), not in `/tmp`, which is a 64 MB tmpfs in the container. The script is inside the app image and writes to the `review_backups` volume (`/backups`).

Run once:
```
docker compose exec app /app/scripts/backup_server.sh --keep 14
docker compose exec app ls -l /backups
```

### Schedule it (choose one)

Cron on the host (`crontab -e`, as the user in the docker group), daily at 02:30:
```
30 2 * * * cd /home/<user>/museum/deploy && /usr/bin/docker compose exec -T app /app/scripts/backup_server.sh --keep 14 >> /home/<user>/backup.log 2>&1
```
systemd timer alternative: `/etc/systemd/system/museum-backup.service`
```
[Service]
Type=oneshot
User=<user>
WorkingDirectory=/home/<user>/museum/deploy
ExecStart=/usr/bin/docker compose exec -T app /app/scripts/backup_server.sh --keep 14
```
and `/etc/systemd/system/museum-backup.timer`
```
[Timer]
OnCalendar=*-*-* 02:30:00
Persistent=true
[Install]
WantedBy=timers.target
```
then `sudo systemctl enable --now museum-backup.timer`.

### Copy backups off the server (encrypted)

A backup on the same disk is not a backup. Encrypt before it leaves the server, with a key whose private half is NOT on the server. With `age` (`sudo apt install age`; create a key pair on your own computer with `age-keygen -o museum-backup.key` and keep that file in your password manager; put only the public key, which starts with `age1`, on the server):
```
# on the server: export the newest archive from the volume and encrypt it
docker run --rm -v museum-review_review_backups:/b:ro alpine sh -c 'cat /b/$(ls -t /b | head -1)' \
  | age -r age1<your-public-key> > /home/<user>/offsite/review-backup-latest.tar.gz.age
# from your own computer: pull it (or have the server push to a bucket / second machine)
scp <user>@<server>:offsite/review-backup-latest.tar.gz.age ./
age -d -i museum-backup.key review-backup-latest.tar.gz.age > review-backup.tar.gz
```
`gpg --encrypt --recipient <you>` works the same way. Put the encrypted file in storage you control (an encrypted external disk, or a private bucket); do not put unencrypted backups in shared drives. The archives contain photographs, names and reviewer data, so treat them like the collection.

### Restore

1. Copy the archive back into the volume if it is not there (`docker cp` through a temporary container, or decrypt then `docker run --rm -v museum-review_review_backups:/b -v "$PWD":/in alpine cp /in/review-backup.tar.gz /b/`).
2. Stop the app and run the restore in a one-off container (the script asks you to type `RESTORE`, verifies checksums and the SQLite integrity check first, and moves current data into `/data/pre-restore-<timestamp>/` rather than deleting it):
```
docker compose stop app
docker compose run --rm --no-deps -it app /app/scripts/restore_server.sh /backups/review-backup-<timestamp>.tar.gz
docker compose start app
```
3. Check `https://<DOMAIN>/healthz` and sign in. When satisfied, remove the `pre-restore-*` folder to free space (and because it is still personal data).

Practice a restore once on your computer (local stack) before reviewers start.

## Create, disable and reset users

Normally the museum administrator does this in the web app (`docs/ADMIN_GUIDE.md`). From the server shell:
```
docker compose exec -it app python -m review_server create-admin <name>      # another admin
```
Disabling a user (web admin page: Disable) revokes their sessions at once and keeps their decisions. Resetting a password revokes their sessions and forces a change at next login. If no admin can sign in, run `create-admin` again with a new name.

## Rotate the secret key

`REVIEW_SECRET_KEY` protects server-side signing. To rotate (do this if it may have leaked, when someone with access leaves, and at least yearly):
1. `python3 -c "import secrets; print(secrets.token_urlsafe(48))"` and put the new value in `deploy/.env` (keep a copy of the old line until the check below passes).
2. `docker compose up -d app` (recreates the container with the new value). Everyone is signed out and signs in again; stored passwords (argon2 hashes) are not affected.
3. Check `https://<DOMAIN>/healthz` and sign in. If anything else in `.env` leaked (for example you pasted it somewhere), also reset admin passwords.

## Export decisions and merge

1. Admin page, Export (or `GET /api/admin/export.csv` while signed in as admin) downloads a CSV with the same columns as the offline page's export.
2. On your computer put it in a folder with any older exports and run, from the project root:
```
.venv/bin/python scripts/merge_reviews.py --in-dir var/outputs/review_exports
.venv/bin/python scripts/eval_reviews.py
```
See `docs/REVIEW_WORKFLOW.md` sections 4 and 5. Exports contain reviewer names and typed corrections: store them under `data/private/` or `var/` only. Exporting is recorded in the audit log.

## Retention, purging and removing a person

What is stored about people: username, display name, password hash, sign-in times, sessions, sign-in attempts (address of failures; successes keep only a keyed hash of the address), the audit log (actor names, addresses), and their decisions and comments. Typed usernames that do not match an account are never stored as typed (people paste passwords there): the log keeps a hash prefix and the length.

Purge operational data regularly (daily or weekly cron; safe to run any time, it never touches decisions or comments):
```
docker compose exec app python -m review_server purge --audit-days 365 --sessions     # add --dry-run to preview
```
This deletes expired and idle sessions, failed sign-in attempts older than a day, remembered successful sign-in addresses older than `REVIEW_TRUSTED_IP_DAYS` (30), and audit rows older than `--audit-days` (default `REVIEW_AUDIT_RETENTION_DAYS`, 365).

Leaving team members: choose between
- Disable (web admin page): sessions end, sign-in is refused, the name stays in exports and the audit log. Use while the person's work is still being analysed.
- Remove: `docker compose exec -it app python -m review_server delete-user <name>` (or `--yes`). The account is anonymised, not erased: decisions and comments are kept (so agreement statistics stay valid) but the username becomes `deleted-<id>` everywhere, including exports and audit actor fields; the display name, sessions, sign-in attempts and the audit addresses of that person are removed, the password is made unusable, and an audit entry `user_deleted` (id and label only) is recorded. The command refuses to remove the last active admin. Backups taken earlier still contain the old name until they are rotated out; delete them if the person asks for full removal. If decisions themselves must also go, that is a manual database operation and should be agreed with the museum first.

## Monitoring

- Uptime: a free external monitor (UptimeRobot, Healthchecks.io, or your provider's) hitting `https://<DOMAIN>/healthz` every 5 minutes with email alerts. `/healthz` returns only `{"ok":true}`.
- On the server: `docker compose ps` (health column), `docker stats --no-stream`, `df -h` (disk), `docker compose logs --since 1h app | tail`.
- Watch for repeated failed logins in the app logs/audit log (lockouts are expected after repeated failures) and for the nightly backup log lines.
- Certificates renew automatically; if the site shows a certificate error, check `docker compose logs caddy` and that DNS and ports 80/443 are still open.

## Log retention

Container logs rotate at 5 x 10 MB per service (set in `docker-compose.yml`); older lines are discarded automatically. Caddy access logs contain IP addresses, paths and status codes but no cookies or request bodies. The audit log in the database (logins, failures, admin actions, exports) is kept for `REVIEW_AUDIT_RETENTION_DAYS` (365) when you run `purge`, otherwise for the life of the project, and is deleted with it. Repeated lockouts and anonymous failures are throttled so one address cannot fill it (one `login_locked` row per account per 5 minutes; at most 30 `login_failed` rows per address per 10 minutes). Change retention by editing `max-size`/`max-file`, then `docker compose up -d`.

## Updates

```
git pull    # or copy new code
docker compose build --pull app && docker compose pull caddy && docker compose up -d
```
Take a backup first. `unattended-upgrades` handles OS security patches.

## Data retention and deletion at project end

1. Export the final decisions (above) and give copies to the museum and team as agreed.
2. Take a last backup, decrypt-check it, and store it where the museum agreed, or skip this if the agreement is to keep nothing.
3. Tell reviewers their accounts are closing; disable all users.
4. Destroy the data: `docker compose down -v` (deletes the `review_data`, `review_backups`, Caddy volumes), delete `deploy/.env`, delete `deploy/incoming/*`, delete encrypted off-server backups and the age key, and remove the review zip files from your own and reviewers' computers.
5. Delete the server (the provider's "destroy" action also wipes the disk) and any snapshots, remove the DNS record, and cancel any monitor.
6. Send the museum a short written confirmation of what was deleted and when.
