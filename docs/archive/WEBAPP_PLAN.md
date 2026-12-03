# Review web app and Electron shell — plan and API contract

Decisions (user, 2026-10-26): hosted on a private cloud server; accounts created by an admin (no public sign-up); the museum has approved storing and showing the photographs through a web application. Electron wraps the same web app.

This supersedes the offline-zip workflow for the museum team; the offline package (`scripts/pipeline/build_review_package.py`) stays as a fallback and must keep working. The server's export is byte-compatible with what `scripts/analysis/merge_reviews.py` already reads, so merge/eval do not change.

## Architecture

- `review_server/` — FastAPI app, SQLite (WAL) via stdlib `sqlite3` and a thin repository layer, argon2 password hashing (`argon2-cffi`), opaque server-side sessions. One process, one volume. Install extra: `pip install -e ".[web]"`.
- Frontend — the existing review UI (`cv_experiments/js/reviewlogic.js`, `review_app.js`, `review_template.html`) reused, with the storage layer replaced by an API client, plus a login page and an admin page, and the face-labelling page `annotate.html` (the local annotation tool's box maths `cv_experiments/js/annmath.js` copied verbatim to `static/js/annmath.js`, drift-tested). Static files served by the same FastAPI app. No build step, no CDN, no third-party scripts.
- Electron shell (`desktop/`) — a locked-down window that loads the hosted app URL. It adds no features of its own in v1.
- Deploy — Docker + Caddy (automatic HTTPS) on one VPS; documented, **not performed by us** (needs the user's cloud account, cost approval and domain).

What is uploaded: review thumbnails (<= 800 px) and 160 px face crops from the review package, plus the item data, and (task W5a, face labelling) the <= 1600 px display copies of the 80 pilot images with their model boxes. **Original scans are never uploaded.** Media is served only to authenticated users, never at guessable public URLs, with `Cache-Control: private, max-age=3600` (a decision of the museum project; `REVIEW_MEDIA_MAX_AGE_S`, `0` = `private, no-store`; API responses are `no-store`).

## Security requirements (reviewed by Opus before release)

- Passwords: argon2id, minimum length 12, no hint of whether the username exists on failure; per-username + per-IP attempt limiting with lockout/backoff; constant-time compare; initial passwords force a change at first login.
- Sessions: random 256-bit token, stored hashed server-side, cookie `HttpOnly; Secure; SameSite=Strict`, 12 h absolute / 2 h idle expiry, rotated on login, revoked on logout and when a user is disabled or their password reset.
- CSRF: all state-changing requests require the `X-CSRF-Token` header (value returned by `/api/me`, bound to the session); reject cross-origin via Origin check.
- Authorization: roles `reviewer` and `admin`; every API route and every media route requires a session; reviewers can only read/write their own decisions; admin routes reject reviewers. Test each route for 401/403.
- Input validation on every body (pydantic), size limits, decision values from a fixed set per task, notes length-capped; SQL parameterised everywhere; no path built from user input (media ids looked up in a table, not joined to paths).
- Headers: CSP (self only, no inline script — move the page script to files or use nonces), `X-Content-Type-Options`, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, HSTS when behind TLS.
- Secrets only via environment variables or files outside git (`SECRET_KEY`, admin bootstrap); `data/`, `*.sqlite3`, media and `.env` ignored by git; no secrets in logs; audit log of logins, failures, admin actions and exports.
- Backups: `scripts/owner/backup_server.sh` (sqlite `.backup` + media tar) and a documented restore.
- Privacy banner stays on every page: "Private museum collection - do not share outside the team."

## Data model (SQLite)

`users(id, username unique, display_name, role, password_hash, must_change, disabled, created_at, last_login_at)`
`sessions(id, token_hash unique, user_id, csrf, created_at, last_seen_at, expires_at, ip, user_agent)`
`login_attempts(id, username, ip, at, ok)`
`packages(id, package_id, imported_at, imported_by, item_counts_json)` — one active package; items are immutable per package.
`items(package_id, task, item_id, payload_json)` — payload is the existing item objects from `data.json` (pairs, labels, dups, aliases; images metadata).
`media(id, package_id, kind, key, path, content_type)` — kind thumb|crop|display; `key` is the image id/crop id used by the payload (display = the <= 1600 px face-labelling copy).
`decisions(user_id, package_id, task, item_id, decision, note, details_used, face_id, corrected_name, client_ts, updated_at)` primary key (user, package, task, item) — latest record.
`decision_log(id, user_id, package_id, task, item_id, decision, note, details_used, face_id, corrected_name, client_ts, at, action)` append-only history including undo.
`audit_log(id, at, actor, action, detail_json, ip)`.

Face labelling (migration v2; details in `docs/reference/SERVER_API_NOTES.md`):
`annotate_meta(package_id, page_id, policy_text, policy_sha256, policy_line, policy_html, detections_fingerprint, blind_fingerprint, names_json)`; `annotate_images(package_id, image_id, position, blind, meta_json, model_json)` — `model_json` (model boxes in ORIGINAL EXIF-oriented pixels) is read only through `annotate_store`'s blind rule;
`annotations(user_id, package_id, image_id, mode blind|assisted, image_decision, skip_reason, updated_at)` + `annotation_faces(…, idx, face_id, source, model_face_id, status, x, y, w, h, person_name, certainty, evidence, edited)` — the per-user, per-mode state, latest version;
`annotate_unlocks(user_id, package_id, image_id, at)` — the user may see model boxes of a blind image and the blind pass is frozen; `annotation_log(…, action save|unlock, state_json, at)` — append-only (triggers refuse UPDATE/DELETE).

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
| GET | `/api/annotate/images` | face labelling: this user's image list, blind-subset images first, with per-mode status, `unlocked`, progress, name suggestions, policy line + sha256. Never contains boxes |
| GET | `/api/annotate/images/{id}?mode=blind\|assisted` | one image: display info + scale factors, this user's saved record for that mode (and the frozen blind record). `faces` (model boxes, original px) only for `mode=assisted` AND (image not blind OR this user unlocked it); otherwise 403 `blind_locked` with no box data |
| PUT | `/api/annotate/images/{id}` | save the image's FULL state `{mode, base_updated_at, image_decision, skip_reason, faces[]}`; CSRF; strict validation; server recomputes `edited`/reviewer and stamps a strictly increasing `updated_at`; **409** `{error:{code:'conflict'}, current:<newer record or null>}` when `base_updated_at` is stale (identical content is accepted as a retry); 409 `blind_frozen`; 403 `blind_locked` |
| POST | `/api/annotate/images/{id}/unlock` | CSRF; allowed only when this user's BLIND record is `done` (skip does not count); creates the unlock row, freezes the blind pass. Undo is client-side (50 steps), the restored state is saved like any edit |
| GET | `/api/annotate/policy` | the policy page rendered at import from the package's policy text (escaped HTML, no script), signed-in users only |
| GET | `/media/caption/{image_id}_cap{N}` | task A6: crop of the caption block of a captioned face (JPEG, <= 700 px wide, <= 1 MiB), signed-in users only, same private cache rules; **404 for the crop of a locked blind image** (derived from the detection boxes) exactly like an unknown key |
| GET | `/media/display/{image_id}` | display copy (<= 1600 px) of a pilot image, signed-in users only, same private cache rules as thumbs |
| Admin | `GET /api/admin/annotate/progress`, `GET /api/admin/annotate/export.csv?user=&mode=blind\|assisted[&safe=1]`, `GET /api/admin/annotate/export-combined.csv[?safe=1]` | per-user progress; the exact CSV the local annotation tool exports (header lines `# annotation_csv_version/mode/page_id/box_set_sha256/policy_sha256/reviewer/exported_at`, same 17 columns) so `scripts/analysis/score_annotations.py` runs on it unchanged; combined file = all users and both modes (`# kind=combined`, extra last column `mode`; not for the scorer) |
| Admin | `GET/POST /api/admin/users`, `POST /api/admin/users/{id}/reset-password`, `POST /api/admin/users/{id}/disable`, `GET /api/admin/progress`, `GET /api/admin/agreement`, `GET /api/admin/export.csv`, `POST /api/admin/package` | role admin only; export columns identical to the offline page's export CSV so `scripts/analysis/merge_reviews.py` consumes it unchanged; the package import accepts the zip/folder from `build_review_package.py` (including its `annotate/annotate.json` + `annotate/images/*.jpg`, strictly validated, see `docs/reference/SERVER_API_NOTES.md`) and refuses to replace a package that already has decisions unless `?force=1`. |

'Looks like' suggestions and the groups set (migration v3, task A5; contract in `docs/reference/SERVER_API_NOTES.md`):
`annotate_images.set_name` (`pilot`|`groups`); `annotate_meta.groups_fingerprint`, `annotate_meta.suggest_json` (score bands, control fraction, seed); `annotate_suggest(package_id, image_id, face_id, payload_json, control, top_score)` — candidates, filename and caption hook per model face, the CONTROL FLAG and the score, read by reviewers only through `annotate_store.reviewer_suggestions` (blind rule applied, score and flag stripped); `annotation_suggest(user_id, package_id, image_id, face_id, shown_json, filename_key, caption_name, accepted_key, accepted_source, typed_name, action, control, top_score, updated_at)` — one row per answered face: what was shown (ordered keys, filled by the server), what the reviewer did, the control flag copied from the server's own store.

Caption crops (migration v4, task A6): `media.kind` gains `caption` (table rebuilt); `annotation_suggest` gains `caption_crop`, `caption_link`, `caption_class`; the package's `suggest.faces[face]` gains `cap` / `cap_link` / `cap_cls` (a name is only allowed with a `typed_label` crop whose link is linked/group); reviewers get `suggestions[face].caption = {url, link}` through `annotate_store.reviewer_suggestions` only (same blind rule as the boxes), admins the new columns in the suggestion log and the combined export.

API additions: `GET /api/annotate/images?set=pilot|groups` (one set per list, own progress, `sets` summary), `image.suggestions` in `GET /api/annotate/images/{id}?mode=assisted` (empty in blind mode, never for a locked blind image), optional `suggest` per model face in the `PUT` body, admin `GET /api/admin/annotate/suggestions.csv`, `?set=groups` on the per-user export, extra columns in the combined export.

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
| W5a | Face labelling (annotation) as a fifth task: server tables/endpoints, blind-mode enforcement, package annotate section, `annotate.html`, admin progress and exports, tests (incl. real-server headless Chrome and the unchanged scorer on the exports) | Sonnet builder |
| W5c | Caption names and caption crops (task A6): OCR over all images, `cv_experiments/caption_pkg.py`, `scripts/pipeline/build_caption_names.py`, groups rule with captions, media kind `caption`, "Caption on the photo" panel, blind rule for crops/names/links, log columns, tests incl. real-server Chrome and `var/outputs/verify/caption_real.py` | Sonnet builder |
| W5b | 'Looks like' suggestions with seeded controls (rubber-stamp measurement), second annotate set `groups`, policy v2 (task A5): builder (`cv_experiments/suggest_pkg.py`, `scripts/pipeline/build_groups_set.py`), server tables/endpoints, page UI, `scripts/analysis/score_suggestions.py`, groups handling in `scripts/analysis/score_annotations.py`, tests incl. real-server Chrome | Sonnet builder |

## Not in scope now

SSO, password self-service by email, per-museum branding, real-time collaboration, uploading original scans, mobile app. Face labelling is now part of the web app (W5a); the local annotation tool (`scripts/pipeline/build_annotation_page.py`) stays as the offline fallback and as the reference for the CSV format and the box maths.
