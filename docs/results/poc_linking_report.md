# POC person-linking report (tasks L1 + L2)

**WEAK-LABEL EVALUATION.** Labels are provisional filename leads, not ground truth, and the number of independent people behind every figure is small (see the people column). Near-duplicate and same-photograph groups are automatic candidates, not curator-confirmed. Scores are cosine similarities, not probabilities. Everything is a suggestion, never a confirmed identity. Aggregate numbers only; private detail is in data/private/ (same_photo_pairs.csv, person_alias_suggestions.csv, label_conflicts.csv, linking_split.json).

## Inputs

- Faces: 4050 in 2140 images (2077 images with >=1 face)
- Lead kinds (images): {"group": 44, "single": 268, "surname_only": 47, "uncertain": 13}
- Gallery: 252 faces, 176 people (single-kind leads on single-face images); person keys merged by aliases: 21 (auto 21; provisional auto merges ON)
- Image-level leads not in gallery (multi-face or no face): 16
- Exclusion groups: 388 images in a multi-image group, largest group 6 images (dup candidates 112 pairs, source groups absent/empty, same-photograph pairs 259). Filename stems use duplicates.normalise_stem with its generic-name filter and group cap (<=8 images).
- Same-photograph exclusion (two criteria, both automatic and unconfirmed): (1) face pairs in different images with cosine >= 0.86 and eye-line-normalised landmark geometry diff <= 0.036: 233 pairs; (2) reproductions below that cosine: cosine >= 0.60 AND geometry <= 0.030 AND image aspect ratios within x1.30 AND both faces >= 32 px AND (filename-stem/accession match, images with <= 2 faces only, OR face-crop pHash distance <= 10 of 64 bits): 26 pairs, of which 20 join images no other rule already grouped. Together 259 pairs -> 158 groups (347 images). A sample of the new criterion-2 groupings is in /Users/emmanuelasamoahbotwe/Documents/Github/Final Semester/Computer Vision/Project/var/outputs/same_photo_review (private contact sheet). Reporting-only 'same-sitting' flag (adjacent exposure: cosine >= 0.70, geometry <= 0.12, not same-photograph): 1130 pairs.
- Label quality flags (not removed): 4 keys with low mean intra-key cosine (label_conflicts.csv); 36 alias suggestions for review (person_alias_suggestions.csv; the 'auto' ones are applied provisionally, see docs/reference/ALIASES.md).
- Suggestions: 4050 faces have >=1 suggestion; top-5 distinct people, max similarity per person
- Link threshold for face_links.csv: 0.400 (cosine); face links: 3792; image-level edges: 3326 (1828 among images with <=2 faces)

## Before / after versus L1

| quantity | L1 | L2 |
|---|---|---|
| images in an exclusion group | 417 | 388 |
| face links at 0.40 (exclusion groups, no same-photograph rule) | 3990 | 4104 |
| face links at 0.40 (with same-photograph exclusion) | - | 3792 |
| image edges | 3372 | 3326 |
| gallery | 208 faces / 160 people | 252 faces / 176 people |
| leave-one-image-out top-1 | 63/75 = 0.840 (28 people) | 89/99 = 0.899 [0.824, 0.944] (38 people) |
| leave-one-image-out top-5 | 71/75 = 0.947 | 94/99 = 0.949 [0.887, 0.978] |
| multi-face hide-the-lead | 2/6 top-1, 6/6 top-5 (any face) | any face 6/6 = 1.000 [0.610, 1.000]; best face 6/6 = 1.000 [0.610, 1.000] (not an accuracy) |
| largest image component at 0.40 | 823 | 836 (all edges) / 111 (<=2-face images) |
| 2-hop neighbourhood | median 6, max 224 | median 6, max 224 |
| threshold | 0.257 (chosen and scored on the same 92/21430 pairs; TAR 89/92) | 0.277 chosen on validation people; test people FAR 0.0048, TAR 30/33 |

## Provisional name aliases: before / after

'Before' repeats this run without the provisional auto aliases (--no-aliases-auto); 'after' is the primary run above. Same same-photograph exclusions in both (259 same-photograph pairs, 158 groups, 347 images); only person keys differ. 21 person keys were merged (auto 21). Weak-label numbers, aliases are automatic and unconfirmed; merging can only move a person's faces into one key.

| quantity | before (no auto aliases) | after (auto aliases) |
|---|---|---|
| gallery | 252 faces / 197 people | 252 faces / 176 people |
| independent people with leave-one-image-out queries | 27 | 38 |
| leave-one-image-out queries | 72 | 99 |
| top-1 | 57/72 = 0.792 [0.684, 0.869] | 89/99 = 0.899 [0.824, 0.944] |
| top-5 | 68/72 = 0.944 [0.866, 0.978] | 94/99 = 0.949 [0.887, 0.978] |
| person units for the split | 182 | 166 |
| validation half, top-1 | 37/44 = 0.841 [0.706, 0.921] (44 queries / 15 people) | 51/54 = 0.944 [0.849, 0.981] (54 queries / 20 people) |
| test half, top-1 | 20/28 = 0.714 [0.529, 0.847] (28 queries / 12 people) | 38/45 = 0.844 [0.712, 0.923] (45 queries / 18 people) |
| face links at 0.40 / image edges | 3792 / 3326 | 3792 / 3326 |
| threshold chosen on validation people | 0.269 | 0.277 |

Merging keys changes which pairs count as 'same person'; more same-person queries can move top-1 either way. Reading the change as an accuracy gain would be wrong: both columns use the same provisional filename labels and the merged keys are unconfirmed. In particular the detector uses face similarity as evidence (a merge needs faces that do not contradict, and pairs with supporting faces are merged), so the merged people are by construction the ones whose faces already look alike: that is circular and raises leave-one-image-out top-1 mechanically. The table shows the effect of the merge, not an improvement of the model.

## Link graph

Union-find components with >=2 nodes. 'image, all edges' is the L1 definition; 'image, <=2-face images' uses only edges between images with at most 2 detected faces (crowd photos no longer bridge people); 'face' components join individual faces.

| graph | min score | components (>=2) | largest | top 5 sizes |
|---|---|---|---|---|
| image, all edges | 0.40 | 189 | 836 | 836, 8, 8, 7, 7 |
| image, all edges | 0.50 | 282 | 229 | 229, 82, 19, 19, 19 |
| image, all edges | 0.60 | 269 | 151 | 151, 56, 31, 18, 14 |
| image, all edges | 0.70 | 244 | 130 | 130, 17, 13, 13, 12 |
| image, <=2-face images | 0.40 | 261 | 111 | 111, 88, 30, 16, 15 |
| image, <=2-face images | 0.50 | 284 | 57 | 57, 16, 15, 9, 8 |
| image, <=2-face images | 0.60 | 268 | 57 | 57, 13, 13, 9, 8 |
| image, <=2-face images | 0.70 | 235 | 49 | 49, 12, 11, 9, 8 |
| face | 0.40 | 510 | 407 | 407, 55, 37, 27, 25 |
| face | 0.50 | 535 | 34 | 34, 20, 18, 15, 14 |
| face | 0.60 | 467 | 34 | 34, 18, 17, 14, 13 |
| face | 0.70 | 358 | 28 | 28, 16, 14, 14, 13 |

Hop-limited neighbourhood (max_hops=2, min_score=0.40, all edges): median 6, max 224 photos reachable per photo; with <=2-face edges only: median 3, max 59. The viewer marks any chain containing a link below 0.50 as weak.

## Leave-one-image-out retrieval (weak labels)

Queries: gallery faces of people with >=2 gallery faces in different groups; the query's own image/near-duplicate/same-photograph group is removed. Conditional on exactly one detected face in the labelled image. Distractor people in gallery: 176.

| metric | value [Wilson 95%] | cluster bootstrap 95% (by person) |
|---|---|---|
| queries / independent people | 99 / 38 | |
| top-1 | 89/99 = 0.899 [0.824, 0.944] | [0.802, 0.969] |
| top-5 | 94/99 = 0.949 [0.887, 0.978] | [0.878, 1.000] |

**Split by person units** (seed 0): the validation/test split is made over 166 merged person units, not over raw keys. A unit is a connected component of identical person_key, possibly-same pairs (person_aliases.csv and person_alias_suggestions.csv; used only to keep such people on one side, labels are unchanged) and people whose gallery faces share an exclusion group; 9 multi-person units (19 people) were kept whole and asserted not to straddle the halves.

| half | queries | people | top-1 [Wilson] | top-1 person-cluster bootstrap | top-5 [Wilson] | top-5 cluster bootstrap |
|---|---|---|---|---|---|---|
| validation | 54 | 20 | 51/54 = 0.944 [0.849, 0.981] | [0.848, 1.000] | 53/54 = 0.981 [0.902, 0.997] | [0.935, 1.000] |
| test | 45 | 18 | 38/45 = 0.844 [0.712, 0.923] | [0.674, 0.963] | 41/45 = 0.911 [0.793, 0.965] | [0.767, 1.000] |

With about 20 and 18 people in the two halves this comparison has very little statistical power. Person-cluster intervals from so few people are wide, and a bootstrap that resamples a handful of people can degenerate (an interval of [1.000, 1.000] only says every resampled person was a hit; it is not evidence of perfection). The gap between the halves mostly reflects which people fall on which side: the person with the most queries (10) is in the validation half. The split exists to keep the threshold selection honest (see below); it does NOT demonstrate that top-1 generalises to new people, and no claim of that kind is made.

## Sensitivity of leave-one-image-out to the exclusion rules and labels

All rows are weak-label numbers. 'People' is the number of independent identities contributing queries; queries from the same person are correlated, so the Wilson intervals (which treat queries as independent) are too narrow. The primary headline is the bold row; 'same-sitting' excludes adjacent exposures of the same sitter (cosine >= 0.70, geometry <= 0.12), a stricter test that removes near-neighbours taken at one sitting.

| variant | queries | people | top-1 [Wilson] | top-5 [Wilson] |
|---|---|---|---|---|
| raw (exclusion groups of L2: dups, stems; no same-photograph rule, no aliases) | 86 | 33 | 70/86 = 0.814 [0.719, 0.882] | 82/86 = 0.953 [0.886, 0.982] |
| same-photograph criterion 1 only (cosine >= 0.86) | 74 | 28 | 59/74 = 0.797 [0.692, 0.873] | 70/74 = 0.946 [0.869, 0.979] |
| **PRIMARY: same-photograph criteria 1 + 2 excluded** (aliases applied: 21 keys merged; auto 21) | 99 | 38 | 89/99 = 0.899 [0.824, 0.944] | 94/99 = 0.949 [0.887, 0.978] |
| primary + same-sitting excluded (adjacent exposure: cosine >= 0.70 and geometry <= 0.12) | 71 | 26 | 61/71 = 0.859 [0.760, 0.922] | 66/71 = 0.930 [0.846, 0.970] |
| primary + reviewer-suggested aliases applied (sensitivity only, not applied in outputs) | 91 | 34 | 81/91 = 0.890 [0.809, 0.939] | 86/91 = 0.945 [0.878, 0.976] |

## Per-person breakdown (primary leave-one-image-out queries)

People are anonymised (P01 = most queries); names are in data/private/linking_per_person.csv. Queries from one person are not independent, and the largest person (10 queries of 99) carries a large share of the pooled number.

| person | queries | top-1 hits | top-5 hits |
|---|---|---|---|
| P01 | 10 | 10 | 10 |
| P02 | 4 | 4 | 4 |
| P03 | 4 | 4 | 4 |
| P04 | 4 | 4 | 4 |
| P05 | 4 | 4 | 4 |
| P06 | 3 | 3 | 3 |
| P07 | 3 | 3 | 3 |
| P08 | 3 | 3 | 3 |
| P09 | 3 | 3 | 3 |
| P10 | 3 | 3 | 3 |
| P11 | 3 | 2 | 3 |
| P12 | 3 | 3 | 3 |
| P13 | 2 | 2 | 2 |
| P14 | 2 | 2 | 2 |
| P15 | 2 | 2 | 2 |
| P16 | 2 | 2 | 2 |
| P17 | 2 | 0 | 0 |
| P18 | 2 | 2 | 2 |
| P19 | 2 | 2 | 2 |
| P20 | 2 | 2 | 2 |
| P21 | 2 | 2 | 2 |
| P22 | 2 | 2 | 2 |
| P23 | 2 | 2 | 2 |
| P24 | 2 | 2 | 2 |
| P25 | 2 | 0 | 0 |
| P26 | 2 | 0 | 2 |
| P27 | 2 | 2 | 2 |
| P28 | 2 | 2 | 2 |
| P29 | 2 | 2 | 2 |
| P30 | 2 | 2 | 2 |
| P31 | 2 | 2 | 2 |
| P32 | 2 | 2 | 2 |
| P33 | 2 | 2 | 2 |
| P34 | 2 | 0 | 1 |
| P35 | 2 | 2 | 2 |
| P36 | 2 | 2 | 2 |
| P37 | 2 | 2 | 2 |
| P38 | 2 | 1 | 2 |

| sensitivity | top-1 | top-5 |
|---|---|---|
| pooled (primary) | 89/99 = 0.899 [0.824, 0.944] | 94/99 = 0.949 [0.887, 0.978] |
| leave-one-person-out, range over dropping each person | 0.888 to 0.918 | 0.944 to 0.969 |
| without the largest person (10 queries): 89 queries / 37 people | 79/89 = 0.888 [0.805, 0.938] cluster [0.788, 0.958] | 84/89 = 0.944 [0.875, 0.976] cluster [0.872, 1.000] |
| macro average over people (each person weighs 1), person bootstrap | 0.873 [0.768, 0.965] | 0.934 [0.855, 1.000] |
| each person capped at 3 queries (effective n 88) | 0.886 | 0.943 |


## Hide-the-lead test (weak labels)

For each image with a single-kind lead whose person has >=2 labelled images, the label is withheld and the face(s) are queried.

- Single-face image: the one face belongs to the person; hit only if the person is in THAT face's suggestions. Overlaps leave-one-image-out by construction.
- Multi-face image (no face is labelled, mean 2.7 faces): 'any face' = the person is in the suggestions of at least one face (optimistic; grows with the number of faces); 'best face' = only the face with the highest top-1 score is read. **The multi-face rows are not an accuracy**: the correct face is unknown and small n.

| image type | images / people | top-1 [Wilson] | top-5 [Wilson] |
|---|---|---|---|
| single-face image | 99 / 38 | 89/99 = 0.899 [0.824, 0.944] | 94/99 = 0.949 [0.887, 0.978] |
| multi-face, any face | 6 / 3 | 6/6 = 1.000 [0.610, 1.000] | 6/6 = 1.000 [0.610, 1.000] |
| multi-face, best face | 6 / 3 | 6/6 = 1.000 [0.610, 1.000] | 6/6 = 1.000 [0.610, 1.000] |

## Same-person vs different-person cosine

Pairs of gallery faces from different exclusion groups. Pairs are not independent; intervals on pair rates are indicative only.

| pair type | n pairs | mean | p5 | p50 | p95 | p99 |
|---|---|---|---|---|---|---|
| same person | 111 | 0.635 | 0.356 | 0.652 | 0.832 | 0.886 |
| different person | 31492 | 0.041 | -0.080 | 0.035 | 0.186 | 0.262 |

Histogram: `var/outputs/linking_cosine_hist.png`

## Threshold (selected on validation people, reported on test people)

Gallery people were split into validation and test halves (seed 0, saved in linking_split.json). The threshold for false-accept rate 0.010 was chosen on validation pairs only: **0.277**. Validation: 78 same-person / 7918 different-person pairs (FAR 0.0101, TAR 0.987; in-sample). Test (not used to choose it): same-person accepted 30/33 = 0.909 [0.764, 0.969]; different-person accepted 37/7699 = 0.0048.
Run threshold used for face_links.csv: 0.400 (a fixed provisional value, not the selected one).

Caveats: filename leads can be wrong; 'different person' pairs may include one real person under two labels (inflates false accepts); near-duplicate and same-photograph groups are unconfirmed; same-person pairs are not independent (a person with n labelled images contributes n(n-1)/2 of them, so a few people with many images dominate the test pairs); the effective sample is the handful of test people.

## What may be claimed (and what may not)

Everything below rests on WEAK labels (filename text) and on a small number of people (26 to 38 contribute queries, depending on the exclusion rule and alias choice; about 20-29 people in round terms).

May be said:

- On weak filename labels, with same-photograph copies excluded (criteria 1 + 2), leave-one-image-out top-1 was 89/99 = 0.899 [0.824, 0.944] and top-5 94/99 = 0.949 [0.887, 0.978]; person-clustered 95% intervals [0.802, 0.969] and [0.878, 1.000]. Across the exclusion/alias variants in the sensitivity table top-1 ranged from 0.797 to 0.899. These are suggestion-retrieval rates against provisional labels, not identification accuracies.
- The same-sitting sensitivity (adjacent exposures also removed) and the per-person/leave-one-person-out rows show how far the number moves with one person or with near-neighbour photographs; the headline should be read with that spread, not as a point value.
- The only held-out statement: a cosine cutoff chosen on validation people's pairs only (0.277 for target false-accept rate 0.010) accepted 30 of 33 same-person pairs and 37 of 7699 different-person pairs of the test people (only 33 same-person test pairs; Wilson interval for the accepted share [0.764, 0.969]). Name variants are unresolved, so some 'different-person' pairs may be one real person under two labels, and some 'same-person' pairs may be mislabelled; the rates can be off in either direction.

May not be said:

- No identity accuracy: a top-1 hit means the nearest labelled person's filename equals another photograph's filename, not that the person is who the label says.
- No claim that top-1 generalises to new people, and no claim from the validation-versus-test difference (about 20 and 18 people in the halves, no power).
- No claim about the wider collection, about people with a single labelled photograph (they cannot be queried), or about crowd/multi-face photographs (the multi-face rows are not an accuracy).
- Scores are cosine similarities, not probabilities; same-photograph and near-duplicate groups are automatic and not curator-confirmed.
