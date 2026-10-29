# Handoff — current state (updated 2026-10-26)

Read first: README.md, docs/EXPERIMENTS.md, docs/BUILD_PLAN.md, docs/WEBAPP_PLAN.md, docs/SERVER_API_NOTES.md, docs/REVIEW_WORKFLOW.md, docs/VERIFIED_LABELS.md, docs/ALIASES.md, docs/DEPLOY.md. Results live in docs/results/ (aggregate numbers only). Everything private (manifests, names, annotations, splits) is in data/private/ and var/outputs/, both git-ignored. Never commit images, names-bearing data, model weights, zips or .env files.

## What the project is

Museum photo library (Brick Store Museum, ~2,140 distinct scans) + face detection/recognition experiments + a hosted review web app so museum staff can verify the model's suggestions and label faces. Goal: predict who is in the unlabelled photos, with a trustworthy answer key from reviewers to measure it. Model: insightface buffalo_l (pretrained, CPU), SCRFD detector + ArcFace embeddings. No fine-tuning has been done.

## Done and committed (private GitHub repo botchway44/museum-photo-library, branch main)

- Environment (Python 3.11 .venv, requirements-lock.txt), manifest (2,140 images), detection + embeddings (4,050 faces, 0 failures), near-duplicate candidates and same-photograph detection, person linking and suggestions, frozen 80-image pilot (data/private/pilot_v1_frozen.csv, sha256 290d5fb6...), blind subset (20 images).
- Annotation tooling (local page + scorer), policy v2 (docs/results/annotation_policy.md; mounted prints on album pages are normal faces; user has NOT yet initialled it).
- Detection variants (tiling, det_size, threshold) as candidate counts only; nothing promoted.
- Team review package (offline zip) and the hosted web app: FastAPI + SQLite review_server/, static frontend, Docker/Caddy deploy/, Electron shell desktop/. Two independent Opus security reviews; second verdict GO for a small team after the blind-image browse leak was fixed (verified on the real package: 0 leaks).
- Face-labelling task in the web app with server-enforced blind mode, 'looks like' suggestions with ~15% weak controls (rubber-stamp measurement), groups set (59 images), media cache private max-age=3600 (user decision).
- Caption reading proof of concept (local Apple Vision OCR via tools/ocr/ocr.swift): typed captions read reliably but are rare; handwriting NOT reliable (21% correct) and never used as a text suggestion.
- Automatic provisional name aliases (no LLM): 22 auto, 13 review, 18 reject; reversible with --no-aliases-auto.
- Original collection archived: "Brick Store Museum--Experiential Project Fall _26.zip" (835 MB, sha256 48400894...fe5b84, git-ignored). Original folder untouched.

## Finished since (committed; nothing is in flight)

- A6 caption pipeline: OCR over all 2,140 images (131 captioned images, 67 captioned faces). Typed-name suggestions are rare: 5 faces in 4 images; 15 faces get a caption crop for reviewers to read; groups set is now 66 images. Caption names are never merged into the gallery without reviewer confirmation. Package id b632ffa37971, 115.7 MB zip (var/outputs/, git-ignored).
- A7 verified labels (cv_experiments/verified.py, scripts/build_verified_labels.py, scripts/eval_verified.py): ran on real data with no reviewer exports yet, so it reports 'no data' and 'recognition unsupported'. Always include the suggestion log when collecting exports.
- A8 aliases: see above.

Latest verification (2026-10-28, after Browse/Photo/Graph): 752 Python tests, 131 JS tests, 28 desktop tests pass; var/outputs/verify/caption_real.py, suggest_real.py, blind_real.py and explore_real.py report no failures on the real packages (explore_real.py on museum-review-small-nb-20261028.zip in a scratch data dir: 6507 responses, 0 blind leaks, with a negative control that proves the scan sees a known leak).

## Web app: one app, not separate pages (2026-10-28, uncommitted until reviewed)

Sign-in now lands on `home.html`: a card per task with the person's own progress (GET /api/overview, counts and the id of the next unanswered item only), one Continue button, shared top navigation (static/js/nav.js, built from applogic.navItems), Help page (help.html), quick tour (pref `intro_done` in new table `user_prefs`, migration v5, PUT /api/me/prefs), photo zoom (viewer.js), '?' cheat sheet, Saved/Undo toast, done state, dark mode, and the admin Team page (team.html, GET /api/admin/team: per-reviewer counts, agreement, control-item results). Pure logic is in static/js/applogic.js (tests/js/applogic.test.js). review.html takes `?task=&item=`; plain review.html reopens the last task. Optional env `REVIEW_HELP_CONTACT` fills the Help page's contact line. Time estimates on the cards are assumed seconds per item, not measured. Task-name mapping used on cards: pair = Same person?, label = Is the name right? (name check), dup = Same photograph?, alias = Same name? (spelling check). Tests: tests/test_server_home.py, tests/test_web_home_e2e.py (+ web_cdp_home.py). Not tried on a real touch tablet or in Electron.

## One-screen tasks, why lines, own-pace estimates, small package, reviewer shares (2026-10-28, uncommitted until reviewed)

Feedback acted on: no page scrolling on task pages (tests/web_cdp_layout.py + test_web_layout_e2e.py: 5 window sizes x light/dark, buttons, progress line and pictures inside the window, 0 CSP violations; Home fits 1366x768 and 1440x900 only, scrolls a little at 1280x720 and 1024x768); one control bar at the bottom of every task page (answers centred, Back/Next/Undo, progress, extras, '?'; notes and comments in popups; alignment and overlap test); 'why' line on every Home card and a closable banner per task (stored per person on the server, not in the browser); time estimates from the person's median seconds per answer (server `pace` in /api/overview; default 25 s, labelled 'typical pace'; none for face labelling until measured); `--small-first-ask` package option (docs/REVIEW_WORKFLOW.md section 0; one small package built into var/outputs/, not imported); reviewer shares (shared core of 20, then own order, unanswered items first) with a coverage table on the Team page. Not tried on a real touch tablet or in Electron.

## Browse, photo page, more like this and the graph (2026-10-28, uncommitted until reviewed)

Request: staff browse by name, one-screen photo page with real names and thumbnails, popups before leaving, a similarity graph; everything a proposal, no family tree, no upload-a-photo search. Built: `neighbors.json` in the package (`--neighbors`, `cv_experiments/review_build.build_neighbors`, blind subset excluded as source and target, same-photograph groups excluded), importer + migration v6 (`neighbors` table), `review_server/routes_explore.py` (`/api/browse`, `/api/browse/people`, `/api/browse/albums`, `/api/photo/{id}`, `/api/photo/{id}/similar`, `/api/graph`; contract in docs/SERVER_API_NOTES.md), pages `browse.html`, `photo.html`, `graph.html` (`browse.js`, `photo.js`, `graph.js`, shared popups in `explore.js`, pure logic in `explorelogic.js` and `graphlogic.js`), nav entries Browse and Graph, Home card slot "Explore the collection", Help section. The old Browse tab in `review.js` is removed (its address redirects). New package (not imported anywhere): `var/outputs/museum-review-small-nb-20261028.zip`, id dd616fb89817, 73.6 MB. Real-package blind check: `var/outputs/verify/explore_real.py <zip> <empty scratch dir>`: 0 leaks. Decisions worth knowing: "confirmed" needs 2 agreeing reviewers (`CONFIRM_MIN`); Browse shows others' agreed answers, so it is documented as "do it last"; graph default minimum similarity 0.30 is a display filter only. Not tried on a real tablet, in Electron, or with real reviewers. The force layout looks like a hairball for photographs with many strong links (hover highlights a node's lines; the minimum-similarity slider and 1 step are the remedies).

## Name combobox: choose a known name or type your own (2026-10-28, uncommitted until reviewed)

Every field where a reviewer types a person's name ('Corrected name' in 'Is the name right?', the name field and the 'Someone else' field in Face labelling; 'Same name?' has no text field, Browse search is a search not a name entry) is now an accessible combobox: `static/js/combobox.js` (DOM), `namematch.js` (pure matching/ranking, node tests in `tests/js/namematch.test.js`), `nicknames.js` (GENERATED from `cv_experiments/aliases.py` by `scripts/gen_name_tables.py`; a test fails when it drifts), CSS `.nc-*` in `app.css`. Data: `GET /api/names` (`routes_explore.py`, reviewer role, ETag/304, `private, no-cache`): file-name leads exactly as written (whitespace normalised only; spelling variants stay separate entries), counted over NON-blind photographs; a name that occurs only on blind photographs is not listed. Typed text is always kept as typed; a 'New name' tag and a one-line 'Did you mean X?' hint (rule in `cv_experiments/namehint.py`, JS port checked for parity in `tests/test_name_hint.py`) never change the text by themselves. Independence: in 'Is the name right?', the blind pass and 'Someone else' the list is plain relevance only (no suggestions, the file name's name is not ranked or pre-selected); only the assisted pass adds a separate 'Suggested by the computer' group above the full list. NOT recorded: whether a name was picked or typed (the decision payload and the annotation record have no such field; adding one needs a schema change; the page only sets `data-picked` on the input). Tests: `tests/test_server_explore.py::TestNames`, authz matrix, `tests/test_web_namecombo_e2e.py` (Chrome, 1366x768 and 1024x768), real package: `var/outputs/verify/names_real.py <zip> <empty scratch dir>`. Found on the way, NOT changed: the older `names` list in `GET /api/annotate/images` (no longer used by the page) still carries names that exist only on blind photographs (2 on the real small package).

## Results so far, with honesty notes

- Recognition on weak filename labels: top-1 about 0.73-0.82 (leave-one-photograph-out, same-photograph pairs excluded, ~20-38 people). The 0.899 after provisional aliases is NOT an accuracy gain: the merge uses face similarity, so it is circular. No identity accuracy can be claimed until reviewers verify.
- Detection accuracy is unmeasured: no face annotations exist yet.
- Only the cutoff chosen on validation people (about 0.25-0.26 cosine) has any held-out support, from ~20 test pairs.

## What needs the user (cannot be done by builders)

1. Deploy the web app (own VPS, domain, cost approval; docs/DEPLOY.md, including 'First-hour checks on the real VPS': confirm real client IPs in the audit log).
2. Create reviewer accounts, send the logins, collect exports, run the merge/verified/eval scripts (docs/VERIFIED_LABELS.md).
3. Initial or edit docs/results/annotation_policy.md before anyone annotates.
4. Museum email: start with a small ask (the 'Same person?' pair check, ~15 minutes); see conversation history for the wording.
5. Review data/private/person_alias_suggestions.csv (or let reviewers answer 'Same name?'), same-photograph groups and duplicate contact sheets in var/outputs/.
6. Confirm the museum's data-handling statement (draft in docs/DEPLOY.md, not legal advice).

## Conventions

- Models: coordinator on Sonnet; builders are `cv-builder` (Sonnet), lookups `lookup` (Haiku), reviews `reviewer` (Opus). Agent definitions live in .claude/agents/ and load only at session start.
- Use `.venv/bin/python`; tests: `.venv/bin/python -W ignore -m unittest discover -s tests`, `node --test tests/js/<file>`, `cd desktop && npm test`.
- Commit messages end with the attribution line given by the harness. Check staged files for data/private, var/, images, zips, .env before every commit.
- Never edit or delete the museum image folder. Keep the frozen pilot and blind subset untouched.
