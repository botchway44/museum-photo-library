# Team review workflow

Purpose: turn the provisional data we have now (names read from file names, face detections, "looks like" suggestions) into reviewer judgments that can serve as verified ground truth, and measure how reliable the suggestions are. Nothing a reviewer says is applied automatically: every output is a file you read and copy yourself.

All commands run from the project root with `.venv/bin/python`.

## 0. Ask for little first: the small first package and reviewer shares

500 pairs is far too much to ask of a museum volunteer (about 3.5 hours at 25 s each). Build a small package for the first ask:

```
.venv/bin/python scripts/pipeline/build_review_package.py --small-first-ask --date 20261028
```

Preset (explicit limits override it): `--pairs-limit 50 --pair-strategy informative --labels-limit 30 --dups-limit 20 --aliases-limit 12 --groups-limit 10`. Choose your own sizes with those options: pairs 30-60 for a 15-25 minute ask, name check 20-40, same photograph 10-30, same name up to the whole pool (36), groups images 5-15 (face labelling takes minutes per image, not seconds; the 80-image pilot is never reduced). A limited build writes to NEW names (`var/outputs/review_package_small_<date>/`, `museum-review-small-<date>.zip`, `review_package_small_<date>.config.json`) and refuses to overwrite any of them; without limits nothing changes.

Selection rule for pairs (`--pair-strategy informative`, default when a limit is given; `random` = seeded sample): never a pair touching the blind subset or two faces of the same photograph; at most 2 pairs per photograph; 10 clear positives (real suggestions scoring >= cutoff 0.277 + margin 0.10) and 10 clear negatives (the deliberately unrelated low-score pairs) as anchors, seeded, so the answer key is calibrated; the other 30 are real suggestions whose model similarity is nearest the cutoff (0.277, chosen on validation people only, docs/results/poc_linking_report.md; it has only ~33 held-out same-person pairs behind it), nearest first. The list is ordered most informative first with the anchors spread evenly (field `pri`, never shown to reviewers), so the shared core of 20 holds both kinds. Other tasks: name check takes the clearest items first (one name, one detected face, name not marked uncertain), same photograph takes a round-robin mix of candidate kinds, same name prefers spellings with photographs on both sides, groups takes a seeded subset. Everything is deterministic given the seed, and the rule and counts are in the config (`summary.selection`).

Built 2026-10-28 (seed 0, package fc08378f0684, zip 73.3 MB, not imported anywhere): pairs 50 (30 near the cutoff with scores 0.270-0.284, 10 clear positives >= 0.415, 10 clear negatives <= 0.092; 8 anchors fall in the first 20), name check 30 of 365, same photograph 20 of 326, same name 12 of 36, face labelling 80 pilot + 10 groups images. At 25 s per item, one reviewer doing everything: pairs 20.8 min, name check 12.5, same photograph 8.3, same name 5.0 (46.7 minutes, plus face labelling). The shared core alone (20 pairs, 15 names, 10 photographs, 6 spellings) is about 13 minutes.

Add `--neighbors` to also write `neighbors.json` for Browse, the photo page and the Graph (for each face its 8 most similar faces in other photographs: face ids and cosine only, same-photograph copies and the 20 blind-subset images excluded, faces under 40 px wide left out). The package then goes to names with `nb` in them (`museum-review-small-nb-<date>.zip`, `review_package_small_nb_<date>/`, `review_package_small_nb_<date>.config.json`), the package id covers the file, and old packages without it keep importing. Built 2026-10-28 (seed 0, same options as above plus `--neighbors`): package dd616fb89817, zip 73.6 MB, 3700 faces with neighbours, 29600 links, neighbors.json 974 KB; not imported anywhere (checked in a scratch data dir: `var/outputs/verify/explore_real.py`, 6507 responses, 0 blind leaks).

### Reviewer shares (hosted app)

With two or more reviewers each person gets their own order of the pool (`review_server/tasks.reviewer_order`): first a shared core, the same items in the same order for everybody (20 items, at most half of a small pool; the lowest `pri` when the package has one, else lowest hash), then everything else in an order that depends on the reviewer (hash of user and item), with items that nobody else has answered yet before those somebody has (a skip does not count as an answer). So stopping anywhere still leaves at least the core answered by everybody (needed for agreement), and later reviewers are sent to uncovered items. A person's own answers never reorder their own queue; other people's answers can, between page loads. The Team page shows coverage per task (items with 0, 1, 2 or more answers). The old doubly-reviewed order (`dbl`) is still used by the offline page only.

## 1. Build the package

```
.venv/bin/python scripts/pipeline/build_review_package.py            # seed 0, today's date
.venv/bin/python scripts/pipeline/build_review_package.py --seed 1 --date 20261101 --n-unid-top 400
```

Writes (all under the ignored `var/` folder):

- `var/outputs/review_package/` - the self-contained page: `index.html`, `data.js` (+ `data.json`, same content), `thumbs/` (800 px for photos used in a task, 480 px for browse-only photos), `crops/` (160 px loose face crops with context), `README_FOR_REVIEWERS.txt`.
- `var/outputs/museum-review-<YYYYMMDD>.zip` - the same folder, zipped (what you send).
- `var/outputs/review_package.config.json` - arguments, input fingerprints and summary. It is kept outside the zipped folder because it contains your local paths.

The build only reads the museum image folder. It is deterministic: the same inputs and seed give the same `data.json` and the same `package_id`. Do not rebuild with different data or seed between sending the package and merging, because item ids (`pair_id` etc.) change with the data; `package_id` is stored in every exported row and merge warns if it sees more than one.

Current build (seed 0, 2140 photos, package b632ffa37971, built 2026-10-26, policy v2, caption crops, task A6): zip 115.7 MB, folder 124.4 MB (target < 200 MB); 2140 thumbnails, 665 face crops (reference faces of the suggestions), plus the face-labelling section (146 display images: 80 pilot + 66 groups) and 15 caption crops (0.3 MB). The previous packages (16198dfed2c9 with the old policy hash, c5b7f70c4eaf before the caption crops) are superseded; the 80-image pilot, its blind subset and its detections fingerprint are unchanged. Sizes are tuned with `--thumb-max`, `--browse-thumb-max`, `--thumb-quality`.

Options added for the hosted server (task W5a): `--annotate/--no-annotate` (default: include `annotate/annotate.json` and `annotate/images/` when every image of `data/private/pilot_v1_frozen.csv` is in the manifest and has a display copy in `var/outputs/annotate/images/`, which `scripts/pipeline/build_annotation_page.py` writes), `--pilot`, `--blind-file`, `--annotate-images`, `--policy`, `--leads`, `--exclude-images` (default `data/private/blind_subset.csv`). The annotate section holds model boxes of the blind subset, so it is NOT in `data.js`/`index.html`, but it is in the zip: the zip built with it is for the server; for the offline fallback build with `--no-annotate`. **The 20 blind-subset images are left out of the pair, name, same-photograph and same-name tasks** (they would show model crops/boxes before the blind pass); they remain in Browse, where the server hides their boxes until the reviewer finishes them blind.

Name leads: the label task now also covers photos in albums whose file names give a lead (album captions with four or more name tokens become 'group' captions, as in `people.py`), and every task shows "Album folder: <name>" next to a face/photo that comes from an album. Pair, name and alias items are built from the regenerated `people_leads.csv` / `face_suggestions.csv` / `person_alias_suggestions.csv` (album leads included).

### What is in each task (current build) and reviewer workload

Minutes below are the old planning figure of 4 s per item, which was wrong: one person was timed at about 27 s per answer on 'Same person?' (11 answers in 5 minutes), so multiply by about 6 (25 s per item is the planning figure now; the app measures each reviewer's own pace). Reviewers need not finish: see 'Reviewer shares' below.

| tab | items | doubly reviewed (shown to all) | minutes at 4 s |
|---|---|---|---|
| Same person? (pairs) | 500 | 125 | 33 |
| Is the name right? | 365 (312 identified + 53 album leads) | 91 | 24 |
| Same photograph? | 326 | 82 | 22 (these show two large photos; real time is probably longer) |
| Same name? | 16 | 4 | 1 |
| Face labelling, pilot set (hosted app only) | 80 images (20 blind first), 243 model boxes | - | not on the 4 s scale: assumption of 1 to 2 minutes per image gives roughly 80 to 160 minutes for the whole pilot; time the first five images and adjust |
| Face labelling, groups set (hosted app only) | 66 images (all assisted, none blind), 273 model boxes | - | assumption: 1.5 to 3 minutes per image because each face is also named: about 100 to 200 minutes; answering the suggestions of a face is about 5 to 10 s, so the 516 faces of both sets with suggestions add about 45 to 85 minutes if every one is answered; reading a caption crop is about 10 s for each of the 15 captioned faces (about 3 minutes in all). Estimates, not measurements |
| Browse, photo page and Graph | optional | - | - |

Whole review package for one reviewer (four tasks): about 80 minutes at 4 s per decision, so plan 2 to 3 sessions of 30 minutes; face labelling is in addition. With three reviewers who each do about 40% of the queue, every doubly-reviewed item still gets answered by everybody, which is what makes agreement measurable.

Pair mix (500 pairs): 300 suggestions for unidentified photos (240 top suggestions, 60 at ranks 2-3), 100 suggestions for identified photos (70 top, 30 at ranks 2-3), and 100 control pairs (20%): 50 random pairs with cosine <= 0.10 and 50 pairs of faces whose file names give different people. Suggestions are sampled evenly over score bands (<0.20, 0.20-0.25, 0.25-0.30, 0.30-0.40, >=0.40) so each band has a usable count. Faces narrower than 40 px are never shown. No pair is ever two faces of the same photo or of the same exclusion group (near-duplicates, same-photograph pairs, shared file-name stem).

Controls look exactly like suggestions. The default view shows no score and no provenance. A "Details" button shows both; opening it is logged and the answer to that item is set aside by merge and eval (it still appears in `review_decisions.csv` with `details_used=1`). The reviewer README asks people not to open it.

Controls measure two things only: whether reviewers say "Same" to obviously unrelated faces, and whether they say "Same" to faces whose file names differ. There are no positive controls (known same-person pairs); add them if you want a sensitivity check, it needs a small change in `build_pair_pool`.

Task notes:
- *Is the name right?* (changed 2026-11-11, project owner decision) is no longer asked for file-name names: the museum wrote those on purpose and they are accepted as labels (`filename, by the museum`). The task now shows only names the computer READ OFF a typed caption on the photograph, with the caption picture and "machine reading, may be wrong". The numbers in this older section (365 items, the preset `--labels-limit`) describe the retired file-name task; new packages carry no file-name label items. For a multi-face photograph the file-name name is offered on every face in Face labelling and the reviewer taps the face it belongs to.
- *Same photograph?* mixes duplicate candidates not yet decided in `dup_decisions.csv`, same-photograph pairs (collapsed from face pairs to image pairs) and a seeded sample of 100 adjacent-exposure pairs. Answers: same exposure, different exposure same sitting, different photo, unsure.
- *Same name?* is the 13 rows of `person_alias_suggestions.csv`, with up to 4 photos per spelling.
- *Browse* (own pages: Browse, a photograph's page, More like this, Graph) shows names, "looks like" lists and other reviewers' agreed 'Same person?' answers, so reviewers are told to do it last. Comments and flags are made on a photograph's page (popup).

### Groups set, suggestions and controls (task A5) and captions (task A6)

```
.venv/bin/python scripts/pipeline/read_captions.py --all              # OCR over every image (local, resumable; once)
.venv/bin/python scripts/pipeline/link_captions.py --seed 0           # data/private/caption_leads.csv
.venv/bin/python scripts/pipeline/build_caption_names.py              # data/private/caption_names.csv: typed-class captions only (5 faces now)
.venv/bin/python scripts/pipeline/build_groups_set.py                 # data/private/groups_set.csv + display copies of the groups images (66 now)
.venv/bin/python scripts/pipeline/build_annotation_page.py            # local pages (policy hash, pilot only)
.venv/bin/python scripts/pipeline/build_review_package.py --annotate  # package incl. groups set, suggestions, control list
```

`--groups` (default `data/private/groups_set.csv`; used when the file exists), `--suggest/--no-suggest`, `--suggest-control-frac` (0.15), `--caption-names` (optional OCR hook CSV `image_id,face_id,caption_name`, default `data/private/caption_names.csv`), `--caption-leads` (default `data/private/caption_leads.csv`: every captioned face of the annotate images gets a caption crop) and `--captions/--no-captions`. Suggestions are built only for faces of the annotate images; candidates come from `data/private/face_suggestions.csv` (reference faces of blind-subset photographs are never used); the control list is seeded by `--seed`; reference crops are added to `crops/`. The summary printed by the build and `var/outputs/review_package.config.json` list the counts (faces with suggestions, controls, filename suggestions, reference crops). Details: `docs/reference/SERVER_API_NOTES.md`, "Looks like suggestions".

**Groups set rule (A6).** Photographs that are not in the frozen pilot, have two or more detected faces and either (a) are identified or album photographs whose file name gives a lead of kind single, group, surname_only or uncertain (the A5 rule: 59 images on this collection; the "74" quoted for the A5 rule did not reproduce here) or (b) have a caption, meaning a caption is linked to at least one face so that a caption crop is shown (any category, typed or handwritten). Result: 66 images = 56 by lead only + 3 by both + 7 by caption only (the 7 are all album photographs without a usable file-name lead; counts per source and category are in `data/private/groups_set.config.json` and the `source` column of `groups_set.csv`). Every image is in exactly one set; the pilot file is untouched. Only 10 of the 63 captioned photographs have two or more faces (53 have one face), which is why the caption rule adds only 7: captioned single-face photographs are in neither set.

**Caption names and caption crops (A6).** `data/private/caption_names.csv` holds ONLY typed-class captions (text class `typed_label`, link `linked`/`group`, kind `single`, a parsed name; one row per face, `source=caption`): 5 faces in 4 images, 3 of them in the annotate images. Handwriting, light-region/unlabelled text and ambiguous links never become a text suggestion. Every captioned face of the annotate images gets a crop of its caption block in the package (`annotate/captions/<image>_cap<N>.jpg`, at most 700 px wide): 15 faces, 11 images, 15 crop files, of which 5 are ambiguous links and 3 carry a typed name. The server delivers a crop, a caption name or a caption link for a blind-subset photograph only after the same reviewer has unlocked it. Caption names are NOT added to the gallery or `people_leads`; they are recorded as source `caption` and reach the verified labels only when a reviewer accepted them (`accepted_source=caption` in the suggestion log; the verified-labels builder decides what to do with those).

Evaluation after people have labelled (admin export of the suggestion log): `scripts/analysis/score_suggestions.py` (acceptance rate, acceptance on controls = rubber-stamp rate, acceptance by score band). The groups set is scored separately by `scripts/analysis/score_annotations.py` (see the admin guide) and is not part of the detection baseline.

## 2. Send it to the team

1. Send `var/outputs/museum-review-<date>.zip` only to named team members, by a channel you control (a private share, a USB stick). Do not put it in a public or class-wide drive, an email list, git, or any hosted site. It contains the photographs and the names taken from file names.
2. Tell people: unzip, open `index.html` in Chrome, read `README_FOR_REVIEWERS.txt` (one page), type your name the same way every time, click "Export my progress" at the end of each session and send you the downloaded `.csv` (and `.json`, optional).
3. Keep a list of who got the package and ask for deletion when the review is closed.

The page works from `file://`, needs no network and no server, and keeps nothing outside the reviewer's browser except the files they export. Autosave uses the browser's local storage; if that is blocked the page says so and downloads a progress file every 25 answers.

## 3. Collect

Put every file you receive into one folder, for example `var/outputs/review_exports/` (private, ignored by git). Several exports per reviewer are fine, and a `.csv` and `.json` of the same export are fine: merge keeps the latest record per reviewer, task and item.

## 4. Merge

```
.venv/bin/python scripts/analysis/merge_reviews.py --in-dir var/outputs/review_exports
.venv/bin/python scripts/analysis/merge_reviews.py --in-dir var/outputs/review_exports --min-reviewers 1   # exploratory
```

Writes into `data/private/` (ignored by git; all contain names or ids):

| file | content |
|---|---|
| `review_decisions.csv` | one row per reviewer decision (latest per reviewer/task/item), with source file and number of versions collapsed |
| `review_consensus.csv` | per item: reviewers, counts, `status` = `consensus` (>= 2 reviewers, all identical), `conflict` (>= 2, any dissent; "can't tell" and "unsure" count as dissent), `single` (one reviewer), `skipped` |
| `verified_identities.csv` | `face_id, person_key, source, n_reviewers`: only faces whose label item was judged by >= `--min-reviewers` reviewers who agree on the decision, the face and (for corrections) the corrected name; source is `filename+reviewer confirmed` or `reviewer corrected`. Caption/group leads, multi-face photos without a picked face, conflicts and unsure answers contribute nothing |
| `person_aliases_confirmed.csv` | SUGGESTED aliases (same-name items with agreed "same"), in `person_aliases.csv` format |
| `same_photo_confirmed.csv` | SUGGESTED same-photograph outcomes: `confirm` (same exposure), `reject` (different photo), `same_sitting`, with the item's source |
| `review_agreement.csv` | pairwise reviewer agreement per task and pooled |
| `review_notes.csv` | reviewer notes, comments and flags (missing faces, wrong boxes) |

`--min-reviewers` defaults to 2 for the verified/confirmed outputs. Merge never writes `person_aliases.csv` or `dup_decisions.csv` and refuses to if asked to. To adopt a suggestion, open the `*_confirmed.csv`, check it, and copy rows yourself: aliases into `person_aliases.csv`; `confirm`/`reject` rows with source `dup_candidate:*` into `dup_decisions.csv` (the other sources are not duplicate-candidate rows; use them as exclusion evidence for linking if you decide to).

Agreement is reported as percent agreement and Cohen's kappa for each pair of reviewers over the items both judged (skips and detail-opened answers excluded). Kappa is refused ("not computed") below 10 overlapping items and reported as undefined when the answers show no variation. Percent agreement and counts are always printed.

## 5. Evaluate

```
.venv/bin/python scripts/analysis/eval_reviews.py            # writes docs/results/review_feedback.md
```

Reports, with Wilson 95% intervals and counts: (i) precision of "looks like" suggestions as judged by reviewers, Same / (Same + Different), by score band, by rank and by photo type; (ii) the share of control pairs judged Same (low-score and different-name controls); (iii) the share of file-name names judged Wrong; (iv) leave-one-photograph-out top-1/top-5 on reviewer-verified identities, only if at least 20 verified people each have faces in 2 or more distinct photographs under the `linking.py` exclusion rules (reviewer-confirmed same-exposure pairs are added to those exclusions), otherwise it states that recognition is unsupported. The report holds aggregate numbers only (no names, file names or paths) and says it reflects reviewer judgment on a sample.

Read (i) next to (ii): if reviewers say "Same" to controls at a rate close to the precision of the low score bands, those bands are not informative. A different-name control judged Same can also be a real alias or a wrong file name, so it is an upper bound on reviewer false accepts. Intervals treat judgments as independent although pairs and people repeat, so they are optimistic.

Run it only after merge. Re-running overwrites `docs/results/review_feedback.md` (use `--out` to write elsewhere). No such report exists yet: there are no reviewer decisions.

## 6. Where data goes, privacy

- Images and the package: `var/outputs/` (git-ignored; `*.zip`, `*.jpg` also ignored). Never commit, upload or email them.
- Reviewer exports, merged decisions, consensus, verified identities, aliases/same-photo suggestions: `data/private/` (git-ignored). Exports contain reviewer names and the names typed in corrections.
- Only `docs/results/review_feedback.md` (aggregate) is meant to be shared or committed.
- The page loads no external script, font or image and makes no network request; the package can be opened offline.
- Anyone who has the package has all the photographs and the file-name names: treat it like the collection itself.

## 7. Tests

`.venv/bin/python -m unittest discover -s tests` runs the package build (counts, determinism, controls and same-photograph exclusion, doubly-reviewed overlap), merge (conflicts, latest-record rule, kappa by hand, alias non-overwrite), eval (hand-computed precision and Wilson intervals), a three-reviewer simulation, Python/JS ordering parity, the node tests (`node --test tests/js`) and a headless-Chrome run of the built page from `file://` that decides in every task, exports, clears and re-imports, and feeds the exported CSV through merge. The Chrome test is skipped if Chrome is not at `/Applications/Google Chrome.app` (set `CHROME`).
