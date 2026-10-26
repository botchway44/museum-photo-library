# POC person-linking report (tasks L1 + L2)

**WEAK-LABEL EVALUATION.** Labels are provisional filename leads, not ground truth, and the number of independent people behind every figure is small (see the people column). Near-duplicate and same-photograph groups are automatic candidates, not curator-confirmed. Scores are cosine similarities, not probabilities. Everything is a suggestion, never a confirmed identity. Aggregate numbers only; private detail is in data/private/ (same_photo_pairs.csv, person_alias_suggestions.csv, label_conflicts.csv, linking_split.json).

## Inputs

- Faces: 4050 in 2140 images (2077 images with >=1 face)
- Lead kinds (images): {"group": 37, "single": 224, "surname_only": 46, "uncertain": 11}
- Gallery: 208 faces, 160 people (single-kind leads on single-face images); aliases applied from person_aliases.csv: 0
- Image-level leads not in gallery (multi-face or no face): 16
- Exclusion groups: 373 images in a multi-image group, largest group 6 images (dup candidates 112 pairs, source groups absent/empty, same-photograph pairs 233). Filename stems use duplicates.normalise_stem with its generic-name filter and group cap (<=8 images).
- Same-photograph exclusion: face pairs in different images with cosine >= 0.86 and eye-line-normalised landmark geometry diff <= 0.036: 233 pairs -> 153 groups (330 images). Reporting-only 'adjacent exposure' flag (cosine >= 0.80, geometry <= 0.08, not same-photograph): 358 pairs.
- Label quality flags (not removed): 3 keys with low mean intra-key cosine (label_conflicts.csv); 13 alias suggestions for review (not applied).
- Suggestions: 4050 faces have >=1 suggestion; top-5 distinct people, max similarity per person
- Link threshold for face_links.csv: 0.400 (cosine); face links: 3856; image-level edges: 3348 (1840 among images with <=2 faces)

## Before / after versus L1

| quantity | L1 | L2 |
|---|---|---|
| images in an exclusion group | 417 | 373 |
| face links at 0.40 (exclusion groups, no same-photograph rule) | 3990 | 4104 |
| face links at 0.40 (with same-photograph exclusion) | - | 3856 |
| image edges | 3372 | 3348 |
| gallery | 208 faces / 160 people | 208 faces / 160 people |
| leave-one-image-out top-1 | 63/75 = 0.840 (28 people) | 52/63 = 0.825 [0.714, 0.900] (23 people) |
| leave-one-image-out top-5 | 71/75 = 0.947 | 59/63 = 0.937 [0.848, 0.975] |
| multi-face hide-the-lead | 2/6 top-1, 6/6 top-5 (any face) | any face 3/6 = 0.500 [0.188, 0.812]; best face 2/6 = 0.333 [0.097, 0.700] (not an accuracy) |
| largest image component at 0.40 | 823 | 837 (all edges) / 111 (<=2-face images) |
| 2-hop neighbourhood | median 6, max 224 | median 6, max 224 |
| threshold | 0.257 (chosen and scored on the same 92/21430 pairs; TAR 89/92) | 0.248 chosen on validation people; test people FAR 0.0118, TAR 19/20 |

## Link graph

Union-find components with >=2 nodes. 'image, all edges' is the L1 definition; 'image, <=2-face images' uses only edges between images with at most 2 detected faces (crowd photos no longer bridge people); 'face' components join individual faces.

| graph | min score | components (>=2) | largest | top 5 sizes |
|---|---|---|---|---|
| image, all edges | 0.40 | 191 | 837 | 837, 8, 8, 7, 7 |
| image, all edges | 0.50 | 285 | 229 | 229, 82, 19, 19, 19 |
| image, all edges | 0.60 | 274 | 151 | 151, 56, 31, 18, 14 |
| image, all edges | 0.70 | 249 | 130 | 130, 17, 13, 13, 12 |
| image, <=2-face images | 0.40 | 263 | 111 | 111, 88, 30, 16, 15 |
| image, <=2-face images | 0.50 | 286 | 57 | 57, 16, 15, 9, 8 |
| image, <=2-face images | 0.60 | 271 | 57 | 57, 13, 13, 9, 8 |
| image, <=2-face images | 0.70 | 238 | 49 | 49, 12, 11, 9, 8 |
| face | 0.40 | 525 | 410 | 410, 55, 37, 27, 25 |
| face | 0.50 | 552 | 34 | 34, 20, 18, 15, 14 |
| face | 0.60 | 486 | 34 | 34, 18, 17, 14, 13 |
| face | 0.70 | 375 | 28 | 28, 16, 14, 14, 13 |

Hop-limited neighbourhood (max_hops=2, min_score=0.40, all edges): median 6, max 224 photos reachable per photo; with <=2-face edges only: median 3, max 59. The viewer marks any chain containing a link below 0.50 as weak.

## Leave-one-image-out retrieval (weak labels)

Queries: gallery faces of people with >=2 gallery faces in different groups; the query's own image/near-duplicate/same-photograph group is removed. Conditional on exactly one detected face in the labelled image. Distractor people in gallery: 160.

| metric | value [Wilson 95%] | cluster bootstrap 95% (by person) |
|---|---|---|
| queries / independent people | 63 / 23 | |
| top-1 | 52/63 = 0.825 [0.714, 0.900] | [0.667, 0.939] |
| top-5 | 59/63 = 0.937 [0.848, 0.975] | [0.846, 1.000] |

Split by people (validation half / test half, seed 0): validation: 34 queries / 11 people, top-1 32/34 = 0.941 [0.809, 0.984], top-5 32/34 = 0.941 [0.809, 0.984]; test: 29 queries / 12 people, top-1 20/29 = 0.690 [0.508, 0.827], top-5 27/29 = 0.931 [0.780, 0.981]

## Sensitivity of leave-one-image-out to the exclusion rules and labels

All rows are weak-label numbers. 'People' is the number of independent identities contributing queries; queries from the same person are correlated, so the Wilson intervals (which treat queries as independent) are too narrow.

| variant | queries | people | top-1 [Wilson] | top-5 [Wilson] |
|---|---|---|---|---|
| raw (L2 exclusion groups, no same-photograph rule, no aliases) | 75 | 28 | 63/75 = 0.840 [0.741, 0.906] | 71/75 = 0.947 [0.871, 0.979] |
| same-photograph pairs excluded | 63 | 23 | 52/63 = 0.825 [0.714, 0.900] | 59/63 = 0.937 [0.848, 0.975] |
| same-photograph + adjacent exposures excluded | 56 | 20 | 45/56 = 0.804 [0.682, 0.887] | 52/56 = 0.929 [0.830, 0.972] |
| same-photograph excluded + person_aliases.csv applied (0 aliases; the reported primary result) | 63 | 23 | 52/63 = 0.825 [0.714, 0.900] | 59/63 = 0.937 [0.848, 0.975] |
| same-photograph excluded + reviewer-suggested aliases applied (sensitivity only, not applied in outputs) | 78 | 29 | 72/78 = 0.923 [0.842, 0.964] | 75/78 = 0.962 [0.893, 0.987] |

## Hide-the-lead test (weak labels)

For each image with a single-kind lead whose person has >=2 labelled images, the label is withheld and the face(s) are queried.

- Single-face image: the one face belongs to the person; hit only if the person is in THAT face's suggestions. Overlaps leave-one-image-out by construction.
- Multi-face image (no face is labelled, mean 2.7 faces): 'any face' = the person is in the suggestions of at least one face (optimistic; grows with the number of faces); 'best face' = only the face with the highest top-1 score is read. **The multi-face rows are not an accuracy**: the correct face is unknown and small n.

| image type | images / people | top-1 [Wilson] | top-5 [Wilson] |
|---|---|---|---|
| single-face image | 63 / 23 | 52/63 = 0.825 [0.714, 0.900] | 59/63 = 0.937 [0.848, 0.975] |
| multi-face, any face | 6 / 3 | 3/6 = 0.500 [0.188, 0.812] | 6/6 = 1.000 [0.610, 1.000] |
| multi-face, best face | 6 / 3 | 2/6 = 0.333 [0.097, 0.700] | 6/6 = 1.000 [0.610, 1.000] |

## Same-person vs different-person cosine

Pairs of gallery faces from different exclusion groups. Pairs are not independent; intervals on pair rates are indicative only.

| pair type | n pairs | mean | p5 | p50 | p95 | p99 |
|---|---|---|---|---|---|---|
| same person | 83 | 0.666 | 0.428 | 0.696 | 0.839 | 0.866 |
| different person | 21425 | 0.038 | -0.082 | 0.031 | 0.182 | 0.257 |

Histogram: `var/outputs/linking_cosine_hist.png`

## Threshold (selected on validation people, reported on test people)

Gallery people were split into validation and test halves (seed 0, saved in linking_split.json). The threshold for false-accept rate 0.010 was chosen on validation pairs only: **0.248**. Validation: 63 same-person / 5812 different-person pairs (FAR 0.0103, TAR 0.984; in-sample). Test (not used to choose it): same-person accepted 19/20 = 0.950 [0.764, 0.991]; different-person accepted 57/4825 = 0.0118.
Run threshold used for face_links.csv: 0.400 (a fixed provisional value, not the selected one).

Caveats: filename leads can be wrong; 'different person' pairs may include one real person under two labels (inflates false accepts); near-duplicate and same-photograph groups are unconfirmed; the test half has few same-person pairs, so its rates are very uncertain.
