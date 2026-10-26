# POC person-linking report (task L1)

**WEAK-LABEL EVALUATION.** Labels are provisional filename leads, not ground truth; near-duplicate groups are candidates not yet curator-confirmed. Scores are cosine similarities, not probabilities. All outputs are suggestions, never confirmed identities. Aggregate numbers only.

## Inputs

- Faces: 4050 in 2140 images (2077 images with >=1 face)
- Lead kinds (images): {"group": 37, "single": 224, "surname_only": 46, "uncertain": 11}
- Gallery: 208 faces, 160 people (single-kind leads on single-face images)
- Image-level leads not in gallery (multi-face or no face): 16
- Exclusion groups: 417 images in a multi-image group (dup candidates 112 pairs, source groups absent/empty)
- Suggestions: 4050 faces have >=1 suggestion; top-5 distinct people, max similarity per person
- Link threshold: 0.400 (cosine); face links: 3990; image-level edges: 3372

## Link graph (union-find on image edges)

| min score | components with >=2 images | largest | sizes of top 5 |
|---|---|---|---|
| 0.40 | 207 | 823 | 823, 8, 8, 7, 7 |
| 0.50 | 304 | 229 | 229, 83, 19, 19, 19 |
| 0.60 | 301 | 151 | 151, 57, 31, 18, 14 |
| 0.70 | 285 | 132 | 132, 17, 15, 13, 12 |

Hop-limited neighbourhood (max_hops=2, min_score=0.40): median 6, max 224 photos reachable per photo.

## Leave-one-image-out retrieval (weak labels)

Queries: gallery faces of people with >=2 labelled images; the query's own image/near-duplicate group is removed from the gallery. Conditional on successful detection of exactly one face in the labelled image. Distractor people in gallery: 160.

| metric | value | Wilson 95% | cluster bootstrap 95% (by person) |
|---|---|---|---|
| queries / people | 75 / 28 | | |
| top-1 | 63/75 = 0.840 | [0.741, 0.906] | [0.692, 0.950] |
| top-5 | 71/75 = 0.947 | [0.871, 0.979] | [0.870, 1.000] |

## Hide-the-lead test (weak labels)

For each person with >=2 labelled images, one image's label is withheld and all its detected faces are queried; recovered if the person is in the top suggestions of any face.

| image type | images / people | top-1 | top-5 |
|---|---|---|---|
| single-face image | 75 / 28 | 63/75 = 0.840 [0.741, 0.906] | 71/75 = 0.947 [0.871, 0.979] |
| multi-face image (any face) | 6 / 3 | 2/6 = 0.333 [0.097, 0.700] | 6/6 = 1.000 [0.610, 1.000] |

(single-face rows overlap with leave-one-image-out by construction.)

## Same-person vs different-person cosine

Pairs of gallery faces from different source groups. Pairs are not independent; intervals on pair rates are indicative only.

| pair type | n pairs | mean | p5 | p50 | p95 | p99 |
|---|---|---|---|---|---|---|
| same person | 92 | 0.682 | 0.409 | 0.717 | 0.902 | 0.959 |
| different person | 21430 | 0.038 | -0.082 | 0.031 | 0.183 | 0.257 |

Histogram: `var/outputs/linking_cosine_hist.png`

## Suggested threshold

Threshold giving false-accept rate 0.010 on different-person pairs: **0.257** (check: 215/21430 = 0.0100 of different-person pairs at or above). At that threshold, same-person pairs accepted: 89/92 = 0.967 [0.908, 0.989].
Run threshold used for face_links.csv: 0.400.

Caveats: filename leads can be wrong; 'different person' pairs may include the same real person under different labels (inflates false accepts); near-duplicate groups are unconfirmed; all counts are small.
