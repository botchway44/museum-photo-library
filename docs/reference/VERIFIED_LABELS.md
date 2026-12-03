# Verified labels: from reviewer exports to one answer key

Purpose: the whole review effort exists to answer two questions. Which faces now have an identity we can trust, and how often is the model right? These two scripts turn everything reviewers did into one answer key (`verified_faces.csv`) and use only that key to measure the model (`docs/results/verified_labels.md`). Nothing here edits your curated files, and nothing is applied automatically.

All commands run from the project root with `.venv/bin/python`.

## 1. Workflow

1. **Collect the exports** and put every file in `var/outputs/review_exports/` (private, git-ignored). From the admin page of the web app download, for the current package:
   - the review export (`/api/admin/export.csv`: pairs, "Is the name right?" answers (names read off captions; older exports also hold file-name answers, still read), aliases, same photograph), plus any `.csv`/`.json` that offline reviewers sent you;
   - for every reviewer and both modes the face-labelling export (admin page, "annotations"), and the same with `set=groups` for the groups set;
   - **the suggestion log** (`suggestions.csv`). Always include it. Without it the script cannot tell a name a reviewer typed from a suggestion they accepted, cannot see who rubber-stamped controls, and says so (`assisted_votes_without_suggestion_log`). The combined export (`export-combined.csv`) also carries the answers and is enough for this purpose.
   Exports may overlap or repeat (the Excel-safe variant is understood, a later snapshot of an image replaces an earlier one); missing files are fine.
2. **Build the answer key**: `.venv/bin/python scripts/analysis/build_verified_labels.py`
3. **Measure**: `.venv/bin/python scripts/analysis/eval_verified.py` (writes `docs/results/verified_labels.md`, aggregate numbers only).
4. Re-run both whenever new exports arrive; same inputs give byte-identical outputs.

Useful options: `--exports-dir`, `--out-dir`, `--min-reviewers 2`, `--flag-min-control-accepts 1` (0 = never flag), `--no-confirmed-aliases`, `--no-auto-aliases`, `--emit-all-different`. Inputs it reads if present (never writes): `people_leads.csv`, `caption_names.csv`, `manifest.csv`, the alias files, `same_photo_pairs.csv`, `same_photo_confirmed.csv`, `dup_candidates.csv`/`dup_decisions.csv`, `var/outputs/embeddings_index.csv` (file-name leads count only for photographs with exactly one detected face) and `var/outputs/review_package/data.json` (which pair is a control, its score band and rank). Every run prints and records (`data/private/verified_labels.config.json`) which alias files were used, the input fingerprints and the counts.

## 2. What a status means (the rules)

One reviewer gives at most one vote per face. A vote is a name typed in the face-labelling page, a suggestion accepted there, "the name is right/wrong (and here is the right one)", or a "Same person?" answer about a face whose identity is already known. A vote marked "uncertain" is ignored. Names are mapped through the alias files first.

| status | meaning | used for evaluation |
|---|---|---|
| `verified` | two or more distinct reviewers give the same person | yes |
| `verified_by_source` | exactly one reviewer, and the file-name or typed-caption name for this face says the same person, and nothing contradicts it | yes |
| `museum_filename` | **accepted label, source "filename, by the museum".** The name came from the photograph's file name, which the museum wrote on purpose, and no reviewer voted a different person. It is NOT checked by us, NOT reviewer-verified and NOT model output; the table says so in `label_source`. Applies to a clean single-person name only, to the only face of a photograph or to the face a reviewer chose in Face labelling by tapping the file-name name on it (that tap picks the face; it is not a vote on identity), and never to a blind-subset image | yes, always reported as its own source |
| `conflict` | reviewers name different people (two against one is still a conflict) | never |
| `single_reviewer` | one reviewer, nothing else agrees | no |
| `flagged_reviewer` | the only support is accepted suggestions from a reviewer who was flagged (below) | no |
| `unverified` | only a typed-caption reading exists (a machine reading nobody checked), or a file-name name that cannot be accepted (ambiguous, blind image, a reviewer called it wrong, or only an auto alias connects it) | no |

Faces any reviewer marked unassessable are left out. A face a reviewer drew by hand gets a private id (`<face>@reviewer_NN`), so two reviewers' hand-drawn boxes are never merged: such a face reaches `single_reviewer` at most (a hand-drawn face has no file-name lead to agree with).

**Controls and rubber-stamping.** A control is a face whose first suggestion is deliberately weak. A reviewer who accepts one is flagged (`reviewer_reliability.csv`, `flagged`): all their *accepted-suggestion* answers carry no weight (typed names and label answers still count). This is stricter than "excluded unless another reviewer confirms": a flagged vote does not help another reviewer's single vote reach `verified`. A suggestion accepted on a control is never a vote. Blind-mode annotations never contain suggestion answers (by construction, and any such row in a combined file is ignored and counted).

**`independent_status`** repeats the decision using only evidence that does not come from the model: accepted "looks like" suggestions and "Same person?" answers about model suggestions are left out. Recognition accuracy is measured on these faces only; otherwise the model would be graded on identities it proposed itself.

**"Same person?" answers.** They label a face only through a known identity (a face that is already `verified`/`verified_by_source`, or one with a file-name lead that no reviewer called wrong): the other face gets a vote for that person (`pair_anchor` says `verified` or `source`). One round only, no chaining. A "Different" against a verified face makes a verified candidate a conflict. Control pairs never vote. Pairs of faces from the same source (same image, same photograph, near-duplicate, confirmed same exposure) are excluded.

**Aliases.** Precedence when mapping names: a pair in `person_aliases_rejected.csv` is never used; then `person_aliases_confirmed.csv`, then `person_aliases.csv` (manual), then `person_aliases_auto.csv` (provisional rows only). `alias_status` in `verified_faces.csv` says what a face's person relied on (`none|manual|confirmed|auto`, worst case). **A name that only an auto alias connects to the file-name or caption never makes `verified_by_source`**; two reviewers who agree on the same person after mapping do make `verified`, and the face shows `alias_status=auto` so you can look at it.

**Not accepted, listed for the owner.** A file-name name that is ambiguous ("Possibly ...", a question mark, "or", a title in the middle: people_leads kind `uncertain`) is never accepted. `build_verified_labels.py` writes them to `data/private/ambiguous_filename_leads.csv` (private) and counts them. Group captions and surname-only names are not single people and are not accepted either. A caption reading that disagrees with the file name: the file name stays the accepted label and the disagreement is counted (`filename_caption_conflict_kept_filename`).

**Which numbers use what.** The recognition evaluation and the coverage of accepted faces use all accepted faces (`museum_filename` too) and print the split by `label_source`; `verified_pairs.csv`, the gallery file and `train_adapter`/`eval_adapter` keep using reviewer-involved labels only (status verified / verified_by_source). Nothing in these files claims that an identity is correct: the museum-written label is accepted as written.

## 3. What you get (all in `data/private/`, git-ignored)

| file | content |
|---|---|
| `verified_faces.csv` | one row per face with any evidence: `face_id, image_id, person_key, display_name, evidence_sources, n_reviewers, n_agree, n_disagree, status, certainty (lowest of the reviewers' certainties), set (pilot/groups/review), first_ts, last_ts` plus `independent_status, alias_status, pair_anchor, n_flagged, filename_key, caption_key, candidate_keys, label_source` (`museum_filename`, `reviewer+museum_filename` or `reviewer`: who stands behind the label) |
| `verified_pairs.csv` | same/different pairs: from "Same person?" consensus (two or more reviewers, all the same) and from two model-independent verified identities (same key = same, different keys = different, only for reviewed pairs unless `--emit-all-different`). Status `verified`, `conflict`, `single_reviewer`, `undecided`, `excluded_same_source`. Copies of one photograph count once (`n_collapsed`). Control pairs are not included |
| `reviewer_reliability.csv`, `reviewer_agreement.csv` | per reviewer (reviewer_01, ...): control accept rate, flagged, agreement with the others, kappa only where two reviewers share at least 10 items (otherwise refused with the reason) |
| `reviewer_map.csv` | pseudonym to reviewer name. Private: it is the only place the two meet |
| `verified_suggestion_answers.csv` | normalised answers to "looks like" suggestions (input of the evaluation) |
| `verified_gallery_leads.csv` | see section 5 |

## 4. How much data is enough

The report says "insufficient data" for any rate with fewer than 20 items and prints no percentage. Recognition accuracy (leave-one-photograph-out top-1/top-5, person-level validation/test split with the threshold chosen on validation people only) needs at least **20 verified people with faces in 2 or more distinct source photographs**, counted on model-independent evidence; below that the report says it is unsupported and claims nothing. That is also the Phase C gate in `docs/archive/BUILD_PLAN.md`. Even above it, intervals are optimistic (faces repeat within people), and the "test" half is a half of the verified people, not the project's frozen final test.

Read the headline (section 6 of the report) as counts: how many unidentified and album faces now have a verified identity, and how many suggestions for unlabelled faces were judged right by two agreeing reviewers.

## 5. Promoting aliases, and feeding the gallery

- Aliases: `scripts/analysis/merge_reviews.py` writes `person_aliases_confirmed.csv` (reviewer-agreed "same person" for name pairs). The verified-label build already applies it (and says so) but never changes `person_aliases.csv`. To make an alias permanent, open `person_aliases_confirmed.csv`, check it, and copy the rows you accept into `person_aliases.csv` yourself; a pair you reject goes into `person_aliases_rejected.csv`, which overrides every other file. Auto (provisional) aliases are never promoted by these scripts.
- Gallery: `--use-verified` in `build_links.py` is out of scope. Instead `verified_gallery_leads.csv` is written in the `people_leads.csv` format (`person_key, display_name, kind, image_ids, source, album`, `source=verified`, only `verified` and `verified_by_source` faces) with the extra columns `face_ids`, `n_faces`, `n_independent_faces`, so a later change can read it and add the verified faces to the gallery (including faces of multi-face photographs, which `people_leads.csv` alone cannot express). Prefer the model-independent faces if the gallery is later evaluated.

## 6. Privacy and what is committed

Names, file names and ids stay in `data/private/`. `docs/results/verified_labels.md` holds aggregate numbers and reviewer_NN only. Images are never touched.

## 7. Known limits

- Reviewers who all anchor on the same wrong file name look like agreement; `label error of file names` (report section 5) helps to judge how often that happens.
- A control could, rarely, be a genuine match; one accepted control flags a reviewer (change with `--flag-min-control-accepts`).
- Two reviewers' hand-drawn boxes for the same face are not matched (no box matching); both stay single-reviewer.
- Pair and annotation evidence is collapsed per source group only for pairs; two different faces in the same photograph pair count once if they share a verdict and person.
