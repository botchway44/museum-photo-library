# Verified labels: what the model gets right (aggregate only)

**These numbers are measured against reviewer-verified labels on a sample, not against ground truth about the collection.** A face is verified only when two distinct reviewers agree (or one reviewer agrees with a file-name or typed-caption name). Reviewers can be wrong together. Wilson 95% intervals treat items as independent although faces repeat within people and reviewers repeat across items, so they are optimistic. Cells with fewer than 20 items say 'insufficient data' and no rate is claimed. No names, file names or paths appear here; reviewers are reviewer_01, reviewer_02 ...

## 0. Inputs and answer-key size

- verified faces table: 255 rows; verified pairs: 0 rows; reviewers: 0; suggestion answers: 0.
- alias files used for the build: person_aliases USED (0 rows); person_aliases_auto USED (22 rows); person_aliases_confirmed absent (0 rows); person_aliases_rejected absent (0 rows); edges dropped: {'shadowed_auto': 1}.
- alias status relied on by verified faces: {}.

| status | faces |
|---|---|
| verified | 0 |
| verified_by_source | 0 |
| conflict | 0 |
| single_reviewer | 0 |
| flagged_reviewer | 0 |
| unverified | 255 |

Verified people (status verified or verified_by_source): 0; with faces in 2 or more distinct source photographs: 0. Model-independent verified faces (evidence that does not come from accepted 'looks like' suggestions or from pair answers about them): 0.

## 1. Reviewer reliability

No reviewer data: nothing to report.

## 2. (a) Precision of the model's suggestions

From verified 'Same person?' pairs (>= 2 reviewers agree, or two verified identities; duplicate photographs counted once; same-source pairs excluded):

| group | precision [Wilson 95%] |
|---|---|
| all suggestions | no data (0 items) |
| for unidentified photos | no data (0 items) |
| for identified photos | no data (0 items) |

From face-labelling answers on non-control faces, candidate judged right when two or more unflagged reviewers agree:

| group | precision [Wilson 95%] |
|---|---|
| no usable answers | no data |

From face-labelling answers on non-control faces, candidate judged right when ONE unflagged reviewer (not verified; shown for scale only):

| group | precision [Wilson 95%] |
|---|---|
| no usable answers | no data |

## 3. (b) Recognition on verified identities

Model-independent verified faces: 0, people: 0, people with faces in >= 2 distinct source photographs under the linking.py exclusion rules: 0 (0 verified faces have no embedding row).

**Unsupported: at least 20 verified people with 2 or more distinct photographs are needed; recognition accuracy is not claimed.**

## 4. (c) 'Looks like' acceptance and rubber-stamping

| reviewers | non-control faces accepted | controls accepted (rubber-stamp rate) |
|---|---|---|
| all | no data (0 items) | no data (0 items) |
| unflagged only | no data (0 items) | no data (0 items) |

A control's top suggestion is a deliberately weak candidate, so every acceptance there is a rubber-stamp or a wrong guess. Skipped faces are excluded.

## 5. (d) Label error of file-name and typed-caption names

Among faces verified by two or more reviewers on model-independent evidence, share where the verified person differs from the source name:

| source | differs from verified person [Wilson 95%] |
|---|---|
| file-name name | no data (0 items) |
| typed caption name | no data (0 items) |

## 6. (e) Coverage: what the review gave the museum

- Unlabelled faces (faces of unidentified or album photographs with no clean file-name name): 3520. With a verified identity: 0/3520 = 0.0% [0.0, 0.1]. Of these, model-independent: 0/3520 = 0.0% [0.0, 0.1].
- **Suggestions for unlabelled faces judged right** (headline): verified 'Same person?' pairs for unidentified photos judged Same: no data (0 items); distinct unlabelled faces with at least one such verified-right suggestion: 0.
- Face-labelling answers on faces without a file-name name: faces whose suggestions were judged by two or more reviewers who agree: 0; of these with a right suggestion: no data (0 items). A further 0 such faces have a right suggestion from ONE reviewer only (not verified).

Counts in this section are shown without the 20-item cut-off because they are headline counts, not rates to compare; read them with the sample sizes above.

