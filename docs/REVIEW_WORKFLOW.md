# Team review workflow

Purpose: turn the provisional data we have now (names read from file names, face detections, "looks like" suggestions) into reviewer judgments that can serve as verified ground truth, and measure how reliable the suggestions are. Nothing a reviewer says is applied automatically: every output is a file you read and copy yourself.

All commands run from the project root with `.venv/bin/python`.

## 1. Build the package

```
.venv/bin/python scripts/build_review_package.py            # seed 0, today's date
.venv/bin/python scripts/build_review_package.py --seed 1 --date 20261101 --n-unid-top 400
```

Writes (all under the ignored `var/` folder):

- `var/outputs/review_package/` - the self-contained page: `index.html`, `data.js` (+ `data.json`, same content), `thumbs/` (800 px for photos used in a task, 480 px for browse-only photos), `crops/` (160 px loose face crops with context), `README_FOR_REVIEWERS.txt`.
- `var/outputs/museum-review-<YYYYMMDD>.zip` - the same folder, zipped (what you send).
- `var/outputs/review_package.config.json` - arguments, input fingerprints and summary. It is kept outside the zipped folder because it contains your local paths.

The build only reads the museum image folder. It is deterministic: the same inputs and seed give the same `data.json` and the same `package_id`. Do not rebuild with different data or seed between sending the package and merging, because item ids (`pair_id` etc.) change with the data; `package_id` is stored in every exported row and merge warns if it sees more than one.

Current build (seed 0, 2140 photos): zip 82 MB, folder 91 MB (target < 200 MB). Sizes are tuned with `--thumb-max`, `--browse-thumb-max`, `--thumb-quality`.

### What is in each task (current build) and reviewer workload

Minutes assume one reviewer does every item at about 4 s each. Reviewers need not finish: the queue order is shuffled per reviewer, so stopping early is fine.

| tab | items | doubly reviewed (shown to all) | minutes at 4 s |
|---|---|---|---|
| Same person? (pairs) | 500 | 125 | 33 |
| Is the name right? | 321 | 80 | 21 |
| Same photograph? | 337 | 84 | 22 (these show two large photos; real time is probably longer) |
| Same name? | 13 | 3 | 1 |
| Browse and comment | optional | - | - |

Whole package for one reviewer: about 77 minutes at 4 s per decision, so plan 2 to 3 sessions of 30 minutes. With three reviewers who each do about 40% of the queue, every doubly-reviewed item still gets answered by everybody, which is what makes agreement measurable.

Pair mix (500 pairs): 300 suggestions for unidentified photos (240 top suggestions, 60 at ranks 2-3), 100 suggestions for identified photos (70 top, 30 at ranks 2-3), and 100 control pairs (20%): 50 random pairs with cosine <= 0.10 and 50 pairs of faces whose file names give different people. Suggestions are sampled evenly over score bands (<0.20, 0.20-0.25, 0.25-0.30, 0.30-0.40, >=0.40) so each band has a usable count. Faces narrower than 40 px are never shown. No pair is ever two faces of the same photo or of the same exclusion group (near-duplicates, same-photograph pairs, shared file-name stem).

Controls look exactly like suggestions. The default view shows no score and no provenance. A "Details" button shows both; opening it is logged and the answer to that item is set aside by merge and eval (it still appears in `review_decisions.csv` with `details_used=1`). The reviewer README asks people not to open it.

Controls measure two things only: whether reviewers say "Same" to obviously unrelated faces, and whether they say "Same" to faces whose file names differ. There are no positive controls (known same-person pairs); add them if you want a sensitivity check, it needs a small change in `build_pair_pool`.

Task notes:
- *Is the name right?* shows the file-name name (that is the point of the task) with face boxes; for multi-face photos the reviewer clicks the face that matches. A correct answer on a multi-face photo needs the face to be picked.
- *Same photograph?* mixes duplicate candidates not yet decided in `dup_decisions.csv`, same-photograph pairs (collapsed from face pairs to image pairs) and a seeded sample of 100 adjacent-exposure pairs. Answers: same exposure, different exposure same sitting, different photo, unsure.
- *Same name?* is the 13 rows of `person_alias_suggestions.csv`, with up to 4 photos per spelling.
- *Browse and comment* is the existing link browser. It shows names and "looks like" lists, so reviewers are told to do it last.

## 2. Send it to the team

1. Send `var/outputs/museum-review-<date>.zip` only to named team members, by a channel you control (a private share, a USB stick). Do not put it in a public or class-wide drive, an email list, git, or any hosted site. It contains the photographs and the names taken from file names.
2. Tell people: unzip, open `index.html` in Chrome, read `README_FOR_REVIEWERS.txt` (one page), type your name the same way every time, click "Export my progress" at the end of each session and send you the downloaded `.csv` (and `.json`, optional).
3. Keep a list of who got the package and ask for deletion when the review is closed.

The page works from `file://`, needs no network and no server, and keeps nothing outside the reviewer's browser except the files they export. Autosave uses the browser's local storage; if that is blocked the page says so and downloads a progress file every 25 answers.

## 3. Collect

Put every file you receive into one folder, for example `var/outputs/review_exports/` (private, ignored by git). Several exports per reviewer are fine, and a `.csv` and `.json` of the same export are fine: merge keeps the latest record per reviewer, task and item.

## 4. Merge

```
.venv/bin/python scripts/merge_reviews.py --in-dir var/outputs/review_exports
.venv/bin/python scripts/merge_reviews.py --in-dir var/outputs/review_exports --min-reviewers 1   # exploratory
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
.venv/bin/python scripts/eval_reviews.py            # writes docs/results/review_feedback.md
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
