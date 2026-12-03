# Name cleanup ("LLM as judge")

The names the museum put in file names (`name_lead` in the private manifest) contain file junk: folder labels, scanner counters, catalog
numbers, lower-case spellings. This cleanup removes the junk that is certain and lists everything else for a person to decide.
It changes how a name is displayed. It does not decide who anyone is, and AI output is never ground truth.

## What it does

1. **Extract** (`scripts/pipeline/name_cleanup.py extract`): the distinct `name_lead` strings with a count per string -> `data/private/name_cleanup/distinct_raw.csv`.
2. **Stage 1, rules** (`cv_experiments/name_cleanup.py`, function `stage1`). Every output carries reason codes. The rules never change a letter
   inside a name (no spelling correction); they only touch the edges, punctuation, whitespace and case:
   - `prefix_people_file`, `suffix_people_files`: a `People_File_` prefix or a ` - People Files` suffix.
   - `apostrophe_s`: `_s` becomes `'s`; other underscores become spaces.
   - `catalog_id_prefix`, `catalog_id_suffix`: leading `KFL 193`-style or `1965.401`-style ids, trailing `89.I.12.1`-style accession numbers.
   - `counter_parenthesis`, `counter_trailing_number`, `counter_glued_digits`: a trailing `(1)`, ` 42` or glued `025` of one to three digits. A
     4-digit number (year), a year range, `2nd` and `c.1890` are never touched.
   - `case_title`: only when the whole string has no capital letter; keeps `McX` and particles (van, de, von).
   - `scanner_name`: `image00008`, `IMG_0042` and the like become kind `not_a_name` with an empty name.
3. **Stage 2, LLM judge.** An LLM reads every distinct string in batches of about 60 (`batches/in_NN.json`, produced by `stage1`) and writes one JSON
   record per string: `raw, clean, kind (person | group | person_with_context | description | not_a_name | ambiguous), confidence (high | medium |
   low), change_type, reason`, plus `possible_variant_of` when a string looks like a spelling variant of another. The exact instructions are
   `data/private/name_cleanup/JUDGE_INSTRUCTIONS.md` (the same text is used for both passes). The judge may not invent or fix a spelling, fill in a
   missing surname or merge variants. Outputs: `batches/out_NN.json`.
4. **Second, independent pass** on a reproducible random sample of 40 strings (`pass2/in.json`, seed in the script): a fresh judge sees only the
   instructions and the raw strings, never the first answers. `scripts/pipeline/name_cleanup.py agree` reports the agreement on `clean` and on `kind`.
5. **Safe-apply policy** (`safe_decision`). A string is changed only if ALL hold: kind person or person_with_context with two or more words (or a pure
   scanner name, which is cleared); confidence high; change_type whitespace, prefix_suffix_junk, punctuation, case or counter; the letters of the
   cleaned name equal the letters of the stage 1 output (so no letter was added, dropped or changed); not flagged as a possible variant; and
   the second pass, where it saw the string, agrees on `clean` and `kind`.
   Everything else is NOT applied: descriptions, groups, ambiguous strings, one-word names, medium and low confidence, variants, any removal of
   words, any parenthesis with real information (maiden names, years, `Possibly`).
6. **Curator decisions** (`decisions.csv`: raw, decision, note). A review row can be approved (`apply`) or marked `keep`. `apply` is accepted
   only when the suggested name equals the stage 1 rule output, so an approval can remove junk (catalog id, counter) or fix `_s` but never
   change or drop a letter or a word. `keep` leaves the string unchanged and the row stays in `review.csv` marked `kept as is`. A review row
   whose suggestion equals the raw string needs no action and goes to `no_action.csv` instead of the review table. Rows with a different
   suggestion and no decision stay `open` in `review.csv`.
7. **Outputs** (all in `data/private/name_cleanup/`, git-ignored): `applied.csv` (raw, clean, reason), `review.csv` (raw, suggested, kind,
   confidence, reason, possible_variant_of, status), `no_action.csv`, `variants.csv`, `mapping.json` (what the pipeline reads), `apply_log.json` (counts and merges).

## Nothing useful is thrown away: structured names

Every distinct name string gets ONE structured record, written by the judge and checked by code (`cv_experiments/name_structure.py`,
`scripts/pipeline/name_structure.py`, instructions in `STRUCTURE_INSTRUCTIONS.md`). It replaces the earlier typed fragments (they are migrated into it):

```
{raw, people: [{name, title, role_or_relation, maiden_or_other_name, position, uncertain}], is_group, group_label, event_or_subject, place,
 dates: [{text, kind: year|range|date}], catalog_ids, counters, folder_codes, notes, confidence, judge_pass}
```

Example (generic): `Mrs. Ann Example Wedding Photo` gives person `Ann Example`, title `Mrs.`, event `Wedding Photo`; `Mr. and Mrs. Sam Test` gives two people
(`is_group` true, medium confidence: only a proposal); `Ann Example back row, 1st on the left` gives position `back row, 1st on the left`.

Rules: the letters of a person's name are never changed (no spelling fixes, no filled-in surnames); possible spelling variants stay flags
(`variant_of`); one-word names stay one-word; years and dates are never stripped (a year stays in the name and is also in `dates`); the list
of people of a group is a proposal. `coverage_missing` proves the split is lossless: every word of the raw string is in some field (the words
Possibly/and/or/at are carried by `uncertain` and the structure). The people[] of group photographs is exposed for a later "Who is who?" task
(not built).

The displayed name changes only when the record is a single named person (no group, no alternative, no maiden or other name, not low
confidence), the displayed letters are a subsequence of the current name's letters (words only move out, nothing is added or reordered) and the
record covers every raw word; dates written in the raw string stay in the name. Otherwise the name stays and only the metadata is attached.

Two judge passes: pass 1 by the main judge, pass 2 by an independent judge that sees only the instructions and the raw strings, over a
random sample of 40 plus every string that pass 1 marked as a group or with 3+ people. `scripts/pipeline/name_structure.py agree` compares field by field
(is_group, number of people, person names, titles, positions, event, place, group label, dates, codes) and writes `pass2/structured_agreement.json`.

Outputs in `data/private/name_cleanup/`: `structured_pass1.json` (judge output), `structured_names.json` and `structured_names.csv` (final records,
flat view for the validator), and `meta` in `mapping.json` (the compact object that goes into the package). The package carries it as optional
`name_meta` on each image in `data.json` (only when it says more than "one person with a title"; the importer stores image payloads as they are).
Blind-subset photographs get no `name_meta`. The server cleans it (`_clean_name_meta` in `review_server/routes_explore.py`) and exposes it on
`/api/photo/{id}`, Browse items and hierarchy photo nodes; the photo page and the photo popup show it as small grey labelled lines (Person, Title,
Relation, Event, Place, Position, Dates, Catalogue no., Scan no., Note).

Re-run order: `name_cleanup.py extract, stage1, apply`, write the judge outputs, then `name_structure.py agree` and `name_structure.py apply`.

Albums have the same idea: `review_server/album_names.py` derives `album_meta` from the raw folder name (a trailing 4-digit number from 1700 to 2030
is a `year`, any other trailing number a `folder_code`). The mapping file `review_server/data/album_display_names.json` takes the number out of the
label for three folders (for example `Sample Family 1918` is shown as `Sample Family` with `Year 1918` in small grey text); the raw folder name stays
the ID and the search still finds the raw name, the label and the number. The mapping file may also use `{"label": ..., "meta": [...]}`.

## How the pipeline uses it

- `scripts/pipeline/build_review_package.py --name-cleanup data/private/name_cleanup/mapping.json` replaces `name_lead` in memory after the manifest is
  read and keeps the original in the row as `name_lead_raw`. The manifest file and the file names are never touched. The package config records the
  mapping hash and the counts. Pass a matching `--leads` file (next point), because the face-labelling section reads the people table.
- `scripts/pipeline/normalize_leads.py --name-cleanup mapping.json --out <other file>` writes a people table from the cleaned names. Write it to another
  path; do not overwrite the existing `people_leads.csv`.
- The original string for every changed name is in `applied.csv`, not in the package.
- Accepted-label logic is unchanged: person keys and kinds come from `people.normalize_lead`, which already ignored case, `People_File_` and digits.
  A test checks that the automatic safe fixes leave key and kind identical. The curator-approved `_s` -> `'s` fix changes the key of a group string (`berry s` becomes `berrys`); group keys are never labels. Names that become identical after cleaning merge only at case/whitespace/junk
  level; `apply_log.json` lists each such merge. Spelling variants, titles (Capt / Captain) and nicknames are never merged.

## Re-running

`python scripts/run_pipeline.py --only name_cleanup leads_clean --redo` runs all of this in order (docs/SETUP.md). On a copy of the private folder it reproduced `mapping.json`, `applied.csv`, `review.csv`, `variants.csv` and the structured files byte for byte (2026-12-02). The judge outputs are inputs: they come from the private bundle (docs/SHARING.md).

```
.venv/bin/python scripts/pipeline/name_cleanup.py extract
.venv/bin/python scripts/pipeline/name_cleanup.py stage1        # writes stage1.csv, batches/in_NN.json, pass2/in.json
# judge: follow JUDGE_INSTRUCTIONS.md, write batches/out_NN.json (same order as in_NN.json) and pass2/out.json
.venv/bin/python scripts/pipeline/name_cleanup.py agree
.venv/bin/python scripts/pipeline/name_cleanup.py apply
```
`apply` stops if a string is missing, duplicated or a record is invalid.

## Approving a review row

Open `review.csv`, add a line to `decisions.csv` (`raw,apply,note` or `raw,keep,note`) and re-run `apply`. An approved row keeps its letters
(see step 6); if a name must change spelling, that is a curator decision made in `person_aliases.csv`, not here. Re-build the people table and the package afterwards.

## Limits

- The judge is an LLM: its labels (kind, confidence) are opinions, which is why only cosmetic, letter-preserving fixes are applied.
- Agreement of the two passes is measured on 40 strings, most of them plain names, so it says little about the hard cases.
- `Mc` handling covers `Mc` only (not `Mac`); a lower-case name is only title-cased when it has no capital letter at all.
- Names are not checked against any record: a clean string can still be a wrong or misspelled name.
- Only the manifest names are cleaned; caption-read names and reviewer answers are separate data.
