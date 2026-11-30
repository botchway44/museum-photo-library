# Museum photo project: short report (draft, 2026-10-26)

Aggregate numbers only. Every figure comes from a file in `docs/results/` and can be regenerated with the scripts named in `docs/HANDOFF.md`. No identity accuracy is claimed. Two kinds of accepted label exist and are never mixed: a name the museum wrote in a photograph's file name (accepted as written, source `filename, by the museum`, NOT checked by us) and a name that reviewers took part in (see section 6). No reviewer has verified any identity yet.

## 1. Goal

The Brick Store Museum has about 2,200 scanned photographs, many of people. Only a few hundred have names (in the filename). The project asks: can a pretrained face model find the faces and suggest who the unlabelled people might be, and can museum staff confirm those suggestions quickly enough to build a trustworthy answer key?

## 2. The collection

- 2,212 image files, 2,140 distinct after removing 72 exact copies.
- By folder: 324 identified (named in the filename), 1,293 unidentified, 523 album scans (seven family albums; two of them have named files).
- Names in filenames are provisional. Most identified photos are single-person portraits: 253 of the 324 have exactly one detected face, 70 have two or more.
- About one image in six has a same-photograph twin (the same print scanned twice, a resized copy, or a crop): 259 face pairs, forming 158 groups of 347 images. These are found automatically and are not yet confirmed by a person.

## 3. What was built

| Part | What it does |
|---|---|
| Catalog and manifest | Hashes and lists every image, parses provisional names from filenames |
| Detection and embeddings | Pretrained insightface `buffalo_l` on CPU: face boxes, landmarks, 512-number face embeddings |
| Suggestions and linking | For every face, the top five most similar named people, with chains of linked photos |
| Duplicate and same-photograph detection | Hashes, filename stems and landmark geometry, so copies don't count as independent evidence |
| Name aliases | Nickname rules plus face evidence merge spellings like Gracie and Grace provisionally; reviewers confirm |
| Caption reading | Local text recognition for typed captions on scans; handwriting is shown to people as a crop, not read by machine |
| Review web app | Login, same-person check, a check of names read off the pictures (captions), same-photograph check, spelling check, and a face-labelling task with a blind mode, suggestions and control items |
| Electron shell | A locked-down desktop client for the same app |
| Verified-labels pipeline | Turns reviewer answers into an answer key and evaluates the model against it |

Engineering checks: 637 Python tests, 72 JavaScript tests and 28 desktop tests pass. The hosted app had two independent security reviews by a separate model (the second said go for a small team) and the findings were fixed and re-tested.

## 4. Results so far

### Detection (not scored)

All 2,140 images were processed in about four minutes with no failures. The detector found 4,050 faces in 2,077 images; 63 images have none. Median face width is 75 px, and the smallest 5% are under 35 px. Alternative settings (larger input, tiling, lower threshold) add 100 to 120 candidate faces, but nobody has checked whether they are real: this is a count of candidates, not accuracy. Blind check (20 images, 43 faces annotated blind): the annotator boxed whole heads, so the standard overlap score (IoU 0.5) is unusable (recall 0.02). A looser, post-hoc rule (detector box centre inside the annotated box) finds 43 of 43 faces (interval 0.92 to 1.00); 34 of the 77 detector boxes fall outside every annotated box and are unchecked, so precision is between 0.56 and 1.00. Details in `docs/results/detection_blind_headlevel.md`. Box tightness and the remaining 60 pilot images are not yet measured.

### Recognition against filename labels (weak labels)

Test: hide one labelled photo, find the nearest named person among the others, with same-photograph copies excluded. About 20 to 40 people contribute queries, so the intervals are wide.

| Variant | Queries / people | Top-1 | Top-5 |
|---|---|---|---|
| Same-photograph criterion 1 only | 74 / 28 | 0.797 | 0.946 |
| Raw exclusion groups only | 86 / 33 | 0.814 | 0.953 |
| Both same-photograph criteria, no alias merging | 72 / 27 | 0.792 [0.684, 0.869] | 0.944 |
| With provisional aliases | 99 / 38 | 0.899 | 0.949 |

Read this as roughly 0.79 to 0.81 top-1 and about 0.94 to 0.95 top-5. The 0.899 is not an improvement: the alias merge uses face similarity as evidence, so merged people already look alike and the test gets easier. A threshold chosen on one half of the people and checked on the other half accepted 30 of 33 same-person pairs and 37 of 7,699 different-person pairs. That is the only held-out result, and it rests on few people.

### Names from other sources

- Aliases: 53 candidate spelling pairs, 22 merged provisionally, 13 left for review, 18 rejected. A hand check of the face crops found none clearly wrong.
- Captions: 131 images have a caption. Typed captions are read reliably but are rare (5 faces get a typed-name suggestion). Handwriting, which is most of the text, was read correctly only about one time in five, so it is never used as a suggestion.

## 5. What cannot be claimed

- No identity accuracy. A top-1 hit means the nearest labelled person's filename matches, not that the person is who the label says.
- No detection accuracy yet.
- No claim that recognition generalises to people with no named photograph, to unidentified photos, or to group photos.
- Scores are similarities, not probabilities.

## 6. How the answer key gets built

Reviewers sign in to the web app and answer short questions: are these two faces the same person, is the name that the computer read off a photograph's caption right, is this the same photograph, do these two spellings mean one person. In the labelling task they box and name faces; the first 20 images have no model boxes so they can be annotated without bias, and 15% of suggestions are deliberately weak, to measure how often people click yes without looking. A face counts as reviewer-verified only when two reviewers agree, or one agrees with a typed caption or the file-name name. Separately, a name read from a photograph's file name was written on purpose by the museum, so it is an accepted label (`museum_filename`: "filename, by the museum") without any reviewer; it is kept distinguishable in every table (`label_source`), is never presented as reviewer-verified or as model output, is not applied to an ambiguous name ("Possibly", "?", "or") or to a blind-subset image, and nobody here has checked it. Reviewers are not asked whether a file-name name is right. Names read by the computer from a caption are different: they stay machine readings that a reviewer must check. The verified-labels scripts then measure how often the model's suggestions are right, by similarity score, and how many unlabelled faces get a verified identity. They say "insufficient data" until at least 20 verified people have two or more photographs.

## 7. Next steps

1. Annotate the 20 blind images, then the rest of the pilot: gives detection precision and recall.
2. Deploy the web app and invite museum staff to a short first task (the same-person check).
3. Run the verified-labels scripts on their answers: the first real accuracy numbers.
4. Decide, from those numbers, whether fine-tuning or restoration is worth trying. Neither has been attempted.

## 8. Limitations of this draft

Everything on weak labels depends on filenames that can be wrong. The group and same-photograph sets are automatic. The caption hand-check covers a sample of 40 captions judged by one person. The deployed app has not been tested on a real server.
