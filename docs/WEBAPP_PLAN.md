# Review web app and Electron shell — plan and API contract

Decisions (user, 2026-10-26): hosted on a private cloud server; accounts created by an admin (no public sign-up); the museum has approved storing and showing the photographs through a web application. Electron wraps the same web app.

This supersedes the offline-zip workflow for the museum team; the offline package (`scripts/build_review_package.py`) stays as a fallback and must keep working. The server's export is byte-compatible with what `scripts/merge_reviews.py` already reads, so merge/eval do not change.

## Architecture

- `review_server/` — FastAPI app, SQLite (WAL) via stdlib `sqlite3` and a thin repository layer, argon2 password hashing (`argon2-cffi`), opaque server-side sessions. One process, one volume. Install extra: `pip install -e ".[web]"`.
- Frontend — the existing review UI (`cv_experiments/js/reviewlogic.js`, `review_app.js`, `review_template.html`) reused, with the storage layer replaced by an API client, plus a login page and an admin page. Static files served by the same FastAPI app. No build step, no CDN, no third-party scripts.
- Electron shell (`desktop/`) — a locked-down window that loads the hosted app URL. It adds no features of its own in v1.
- Deploy — Docker + Caddy (automatic HTTPS) on one VPS; documented, **not performed by us** (needs the user's cloud account, cost approval and domain).

What is uploaded: review thumbnails (<= 800 px) and 160 px face crops from the review package, plus the item data. **Original scans are never uploaded.** Media is served only to authenticated users, never at guessable public URLs, with `Cache-Control: private, no-store`-class headers.

## Security requirements (reviewed by Opus before release)

- Passwords: argon2id, minimum length 12, no hint of whether the username exists on failure; per-username + per-IP attempt limiting with lockout/backoff; constant-time compare; initial passwords force a change at first login.
- Sessions: random 256-bit token, stored hashed server-side, cookie `HttpOnly; Secure; SameSite=Strict`, 12 h absolute / 2 h idle expiry, rotated on login, revoked on logout and when a user is disabled or their password reset.
- CSRF: all state-changing requests require the `X-CSRF-Token` header (value returned by `/api/me`, bound to the session); reject cross-origin via Origin check.
- Authorization: roles `reviewer` and `admin`; every API route and every media route requires a session; reviewers can only read/write their own decisions; admin routes reject reviewers. Test each route for 401/403.
- Input validation on every body (pydantic), size limits, decision values from a fixed set per task, notes length-capped; SQL parameterised everywhere; no path built from user input (media ids looked up in a table, not joined to paths).
- Headers: CSP (self only, no inline script — move the page script to files or use nonces), `X-Content-Type-Options`, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, HSTS when behind TLS.
- Secrets only via environment variables or files outside git (`SECRET_KEY`, admin bootstrap); `data/`, `*.sqlite3`, media and `.env` ignored by git; no secrets in logs; audit log of logins, failures, admin actions and exports.
- Backups: `scripts/backup_server.sh` (sqlite `.backup` + media tar) and a documented restore.
- Privacy banner stays on every page: "Private museum collection - do not share outside the team."

## Data model (SQLite)

`users(id, username unique, display_name, role, password_hash, must_change, disabled, created_at, last_login_at)`
`sessions(id, token_hash unique, user_id, csrf, created_at, last_seen_at, expires_at, ip, user_agent)`
`login_attempts(id, username, ip, at, ok)`
`packages(id, package_id, imported_at, imported_by, item_counts_json)` — one active package; items are immutable per package.
`items(package_id, task, item_id, payload_json)` — payload is the existing item objects from `data.json` (pairs, labels, dups, aliases; images metadata).
`media(id, package_id, kind, key, path, content_type)` — kind thumb|crop; `key` is the image id/crop id used by the payload.
`decisions(user_id, package_id, task, item_id, decision, note, details_used, face_id, corrected_name, client_ts, updated_at)` primary key (user, package, task, item) — latest record.
`decision_log(id, user_id, package_id, task, item_id, decision, note, details_used, face_id, corrected_name, client_ts, at, action)` append-only history including undo.
`audit_log(id, at, actor, action, detail_json, ip)`.

## HTTP API v1 (JSON; all under `/api`; all except login/health require a session)

| Method | Path | Notes |
|---|---|---|
| GET | `/healthz` | `{ok:true}`, no auth, no data |
| POST | `/api/login` | `{username,password}` -> sets cookie, `{user, csrf, must_change}`; 401 generic message; 429 on lockout |
| POST | `/api/logout` | revokes session |
| GET | `/api/me` | `{user:{id,username,display_name,role}, csrf, must_change, package_id}` |
| POST | `/api/me/password` | `{old,new}`; min length 12; revokes other sessions |
| GET | `/api/package` | package id, task item counts, params (no items) |
| GET | `/api/tasks/{task}/queue` | ordered `item_ids` for this reviewer (same shuffle + doubly-reviewed rule as `reviewlogic.js`/`review_build.py`, seeded by the username), plus this user's decisions `{item_id: {decision,note,...}}` |
| GET | `/api/tasks/{task}/items/{item_id}` | one item payload; the `details` fields (score, provenance) are returned only when `?details=1` and that request is logged as `details_used` |
| PUT | `/api/decisions/{task}/{item_id}` | upsert `{decision,note?,details_used?,face_id?,corrected_name?,client_ts}`; requires CSRF; 422 on invalid decision for task; returns saved record |
| DELETE | `/api/decisions/{task}/{item_id}` | undo; log row with action `undo` |
| GET | `/api/progress` | per task: total, done, skipped, for this user |
| GET | `/api/comments` / PUT `/api/comments/{image_id}` | free-text comment and flag per photo (the Browse tab) |
| GET | `/media/{kind}/{key}` | thumb or crop bytes; session required; 404 for unknown keys |
| GET | `/api/browse/images` | list/search of photos for the Browse tab (names/filenames as in the package) |
| Admin | `GET/POST /api/admin/users`, `POST /api/admin/users/{id}/reset-password`, `POST /api/admin/users/{id}/disable`, `GET /api/admin/progress`, `GET /api/admin/agreement`, `GET /api/admin/export.csv`, `POST /api/admin/package` | role admin only; export columns identical to the offline page's export CSV so `scripts/merge_reviews.py` consumes it unchanged; the package import accepts the zip/folder from `build_review_package.py` and refuses to replace a package that already has decisions unless `?force=1`. |

Errors: JSON `{error:{code,message}}`; never stack traces or filesystem paths. Decision values per task: same_person: same|different|cant_tell|skip; label: correct|wrong|unsure (+corrected_name, face_id); dups: same_exposure|different_exposure_same_sitting|different_photo|unsure; aliases: same|different|unsure — take the exact sets from `cv_experiments/js/reviewlogic.js`.

## Phases and owners

| Phase | Work | Owner |
|---|---|---|
| W1 | `review_server` backend, auth, API, media, admin, package import, export, tests | Sonnet builder |
| W2 | Frontend: API client replacing storage, login page, change-password, admin page, saving/offline-retry UX, CSP-compatible assets, node + Chrome tests against the real server | Sonnet builder (after W1 API exists; may start against a stub) |
| W3 | Docker + Caddy, backup/restore scripts, `docs/DEPLOY.md`, `docs/ADMIN_GUIDE.md` | Sonnet builder |
| W4 | Electron shell `desktop/` (contextIsolation, sandbox, navigation lock, server-URL setting, electron-builder config for macOS and Windows), tests, packaging verified on this Mac | Sonnet builder |
| W5 | Security and correctness review: auth, CSRF, authz matrix, headers, path/SQL injection, session handling, rate limiting, media access, export parity with merge_reviews.py | Opus reviewer |
| W6 | Fix findings; re-review; user deploys | Sonnet + Opus |

## Not in scope now

SSO, password self-service by email, per-museum branding, real-time collaboration, uploading original scans, mobile app. Annotation of faces (the face-box tool) stays a separate local tool until the review app is deployed and tested.
