# Typed caption reading (task C1): aggregate results

Status: the reading ran over the WHOLE collection (task A6; the C1 proof of concept ran on a 997-image sample), all local. Captions are leads, never ground truth. No names or images in this file; every number is an aggregate.

## What was run

- OCR: Apple Vision (`VNRecognizeTextRequest`, accurate, en-US, automatic language detection off, language correction on) through a small Swift tool, `tools/ocr/ocr.swift`, compiled with `swiftc -O` to `var/bin/ocr` (git-ignored). Driven from Python by `scripts/pipeline/read_captions.py` over a JSONL contract (`path,width,height,lines[{text,confidence,box}]`, pixel boxes, top-left origin). If `swiftc` or the binary is missing the script exits 2 with a clear message. No network code exists in the tool or the scripts; images are only read, EXIF-oriented temporary JPEG copies went to `var/outputs/ocr_tmp/` and were deleted (directory removed after the run).
- C1 sample run (seed 0): 324 identified + 523 album + 150 random unidentified = 997 images. 997 OCR runs, 0 errors, 67 s wall clock. 1,301 text lines in total.
- Classification, grouping, linking and parsing: `scripts/pipeline/link_captions.py` (`cv_experiments/captions.py`). Output `data/private/caption_leads.csv` (contract columns plus `link_status, block_id, category, album, label_rect, text_class`), contact sheet `var/outputs/caption_review/contact_sheet.html` (60 seeded linked captions).

## Method (short)

- Line filter: Vision confidence >= 0.5, >= 3 letters, >= 60% alphabetic, horizontal, aspect >= 1.5, height 0.6% to 12% of image height. Vision confidence is nearly useless here: almost every kept line scores 1.0, including misread handwriting.
- Blocks: stacked lines of similar height, horizontally overlapping and left- or centre-aligned, gap <= 1 line height.
- Label rectangle: grow a rectangle around the block while the next strip stays light (>= 165 background); `typed_label` = light rectangle closed by darker pixels on all 4 sides with >= 50 grey levels of contrast to its surroundings; `light_region` = closed on 2 or 3 sides (mats, card mounts, paper); `unlabelled` = no light rectangle, kept only if it looks like a printed name at confidence >= 0.85. Photographer imprints and addresses (street, Mass., Boston, Co., ...) are rejected by keyword.
- Linking: a face belongs to the caption directly below it in its column (face centre within the caption's horizontal span +- 0.5 face widths, gap <= 4.5 face heights, smallest gap wins). One caption owning one face: `linked`. Several faces in a row under a group caption: `group` (one row per face). Several similar faces under a single-name caption: all `ambiguous`; one clearly largest face (>= 2.5x area): linked, discounted. Contested by another caption at a similar gap, or score < 0.45: `ambiguous`. No face: `face_id` empty. Score = 0.5 * horizontal alignment + 0.5 * (1 - gap / max gap).
- Name parsing (conservative, nothing merged into existing person keys): relationship phrases ("brother of ...", "daughter of ...", anything after a spaced dash), dates and non-name parentheses go to `notes` only. Titles Mr/Miss/Dr/Capt are stripped. Decision for a married woman printed `Mrs. <Husband Given> <Surname> (<Given Maiden>)`: `parsed_name` = `<Given Maiden> <Surname>` with alias `<Given Maiden>`, and the printed form in notes; this keeps her from colliding with her husband's key. `Mrs. <Husband Given> <Surname>` with no maiden name keeps the title (`Mrs <Husband Given> <Surname>`) for the same reason. A one-word alias is not guessed (kind uncertain, no parsed name). kind: single (2 to 4 capitalised name tokens, passes `people.normalize_lead`), group (and, &, family, plural words, <= 7 tokens), otherwise uncertain. If a multi-line block does not parse but its first line is a clean name, the first line is the name and the rest goes to notes.
- Comparison with the filename lead (`people.normalize_lead`): agree_exact (same token set after dropping titles, or the printed form), agree_overlap (>= 2 shared tokens covering >= 60% of the smaller set), conflict (anything else, including a shared surname only), adds_name (filename lead none or surname-only), lead_group (filename lead is a group: not compared).

## Full collection (task A6): what was run and what it gives

- `scripts/pipeline/read_captions.py --all` OCRed every manifest image: 2,140 images (997 from the C1 sample were kept, 1,143 new ones read), 0 errors, about a minute and a half for the new ones. Local only, resumable (an image with a result file is skipped), results git-ignored (`var/outputs/ocr/`). `scripts/pipeline/link_captions.py` was then re-run over all of them (same rules and parameters as C1, nothing tuned).
- OCR lines kept: 1,410 (C1 sample: 1,301). The 1,143 newly read images are almost all unidentified photographs and added only 6 captions in 6 images (the C1 note that unidentified photographs carry almost no text holds for the whole group: 6 of 1,293 unidentified images).

Retained text blocks by category and class (aggregate, one row per caption block; `typed_label` = the strict class, see Method):

| | identified | album | unidentified | all |
|---|---|---|---|---|
| images with a caption (any class) | 43 | 82 | 6 | 131 |
| images with a `typed_label` caption | 12 | 0 | 1 | 13 |
| caption blocks (any class) | 53 | 96 | 6 | 155 |
| by class: typed_label / light_region / unlabelled | | | | 18 / 67 / 70 |
| kind single / group / uncertain | | | | 91 / 2 / 62 |
| `typed_label` blocks by kind (single / uncertain) | | | | 8 / 10 |

Faces (a caption is linked to the faces under it; one row per face, a face has at most one caption):

- Faces with a caption: 67 faces in 63 images (identified 18 images, album 43, unidentified 2); 44 `linked`, 23 `ambiguous`, no `group` rows. By class of the caption: light_region 31 faces, unlabelled 28, typed_label 8. 88 of the 155 caption blocks have no face.
- 53 of the 63 captioned images have a single detected face, 10 have two or more.
- Typed class only (`typed_label`): 8 faces (7 `linked`, 1 `ambiguous`); 5 of them have a parsed single name with a `linked` link: **5 faces in 4 images** (identified). These are the only faces that can get a text suggestion, see below.

## How the captions are used in the web labelling task (A6)

- **Typed captions only become text.** `data/private/caption_names.csv` (`scripts/pipeline/build_caption_names.py`, git-ignored) lists a face only when its best caption has text class `typed_label`, link status `linked` or `group`, parsed kind `single` and a parsed name; one row per face, every row has `source = caption`: 5 faces in 4 images. The reviewer sees "From caption: X" with a Yes button next to the picture of the caption and an explicit "machine reading, may be wrong" label. I looked at all 5 crops: all five are typewritten and the readings are right; the one thing to know is that `Mrs. <Husband> <Surname> (<Given Maiden>)` is rendered as `<Given Maiden> <Surname>` by the parser (the printed form is in `notes`), so the offered name is a derived form of the printed text. This is 5 faces, so it says nothing about the reliability of `typed_label` beyond the C1 hand check below (11 of 17 typed_label captions read fully right there, because the class also contains hand-lettered stickers and pencil notes).
- **Every captioned face gets a caption crop, whatever the class.** For typed, light-region and unlabelled (handwriting and other) captions and for `ambiguous` links the package carries a JPEG of the caption block plus a small margin (at most 700 px wide, cropped from the EXIF-oriented original), shown as "Caption on the photo" next to the face so the reviewer reads the handwriting themselves. Handwriting and unclear text are never transcribed to the reviewer: no OCR text is sent for them. An ambiguous link shows the crop with the note that the caption may belong to a neighbouring face and never a name.
- **Nothing is merged automatically.** Caption names are not added to the gallery or to `people_leads`. They are a lead of source `caption`; they reach the verified labels only through a reviewer's confirmation (the answer is logged with `accepted_source = caption` and the caption crop columns in the admin suggestion log), which is the job of the verified-labels builder.
- **Coverage in the current package** (annotate images only: 80 pilot + 66 groups): 15 captioned faces in 11 images (typed_label 6, light_region 4, unlabelled 5; 10 `linked`, 5 `ambiguous`), 3 of them with a typed name; none is in the blind subset. Crops add 0.3 MB to the package. The groups set rule now also admits an image with two or more faces that has a caption crop: see `docs/reference/REVIEW_WORKFLOW.md`.

## C1 sample: aggregate numbers (997 sampled images; for the whole collection see above)

Retained text blocks (any class) vs strict typed label:

| | all retained blocks | `typed_label` only |
|---|---|---|
| images with a caption: identified | 43 | 12 |
| images with a caption: album | 82 | 0 |
| images with a caption: unidentified (150 sampled) | 0 | 0 |
| captions (blocks) | 149 | 17 |
| by class | unlabelled 69, light_region 63, typed_label 17 | 17 |
| kind single / group / uncertain | 89 / 2 / 58 | 8 / 0 / 9 |
| names parsed (single kind) | 89 | 8 |

Comparison of the parsed names with the filename lead:

| | all (89) | typed_label (8) |
|---|---|---|
| agree, exact normalised key | 15 | 2 |
| agree, token overlap | 7 | 2 |
| conflict | 17 | 1 |
| adds a name (filename lead none or surname-only) | 47 | 0 |
| filename lead is a group (not compared) | 3 | 3 |

The 17 conflicts and most of the 47 added names come from handwriting that Vision misread (see accuracy below), so they are not evidence of wrong filenames. The one typed conflict is a pencil note misread, against a two-person lead.

Faces:

- Face rows in the CSV: 65 (43 `linked`, 22 `ambiguous`), no `group` rows, on 237 detected faces in the 125 captioned images. 65 distinct faces get some caption; 29 get a caption that parsed as a name (single or group kind, status linked or group). For the 17 typed captions: 8 faces linked, 5 with a parsed name.
- 8 of the 17 typed captions have a face; 9 are unlinked.

## Accuracy: hand check (done by me, viewing the crops, not independent ground truth)

Strict: an OCR text counts as correct only if every word of the caption block is right; the link is judged on geometry only (does this caption belong to the portrait it was linked to), independent of the OCR text.

Random 40 captions (seed 1, all retained classes; montages `var/outputs/caption_review/handcheck_*.jpg`, index `data/private/caption_handcheck_index.csv`):

- OCR text correct: 15 of 40. By my reading of the crop, 29 of the 40 are handwriting, 10 typewritten, printed or hand-lettered slips and stickers, 1 newspaper. Handwriting: 6 of 29 correct (21%). Typewritten, printed or sticker: 9 of 10 correct (the miss is a typed slip whose second line, "2nd", was dropped). The newspaper caption was misread.
- 8 of the 40 are not person-name captions at all (studio imprints, index headers, column headings); they were retained because the rules cannot tell.
- Captions that received a face: 15 (11 `linked`, 4 `ambiguous`). Link correct: 14 of 15. Of the 11 `linked`, 10 correct (one group-photo caption was attached to a single child's face); all 4 `ambiguous` pointed at the right face.
- Unlinked: 25. I judged at least 7 of them as having a portrait the caption belongs to, which the rules missed (label beside the portrait, or a sticker on the case, or the caption above the photo).

All 17 `typed_label` captions (montages `typedcheck_*.jpg`, index `data/private/caption_typedcheck_index.csv`):

- 6 are real typewritten captions or slips; of the 17, OCR correct 11 of 17 (6 wrong: hand-lettered stickers with partial or dropped words, pencil notes, a cut-off label). The typewritten ones were all read correctly.
- 8 have a face. Link correct: 7 of 8 (a caption naming two men, painted on a photo, was attached to one face; one `ambiguous` link was right). 9 unlinked: 2 correctly (a group title, a pencil note), 7 missed (a sticker inside or beside a daguerreotype case).
- `typed_label` is a weak proxy for typed: besides the typewritten ones it contains hand-lettered stickers, pencil and painted lettering; and it misses typed slips with low contrast to the table (at least 4 of the 40 random ones were typed slips classed `unlabelled` or `light_region`). Its recall and precision were not measured beyond these counts.

## Failure modes

- Handwriting is the bulk of the text on albums and in the identified set (29 of the 40 random captions). Vision reads some of it ("clean" cursive) and misreads much of it; the confidence is always about 1.0 so it cannot be used to filter. This is not supported: do not use handwriting OCR output as a name source without a person checking it. A scrawl on a negative edge is the same case.
- Typewritten captions on white slips are read reliably; this is the part that works (the album-page example with two cabinet cards each with a typed label under it is read and linked correctly to both faces).
- Imprints, index pages, headings and newspaper text pass the rules (8 of 40) and appear as `uncertain` or wrongly as `single` rows; the parser cannot tell "Births Names" from a name.
- Layouts other than "portrait above caption" are not linked: caption beside the portrait, sticker on the case or inside the frame, caption above the photo, a caption over a group photo with one detected face (linked wrongly once).
- Block merging can truncate a caption (a name continued after a gap, a line below at a different size).
- Sample too small for any rate beyond the counts above (40 random + 17 typed, judged by one person); the unidentified sample (150) produced 0 captions.

## Reproduce

```
.venv/bin/python scripts/pipeline/read_captions.py --all                     # task A6: every image, resumable
.venv/bin/python scripts/pipeline/link_captions.py --seed 0
.venv/bin/python scripts/pipeline/build_caption_names.py                     # typed-class names only -> data/private/caption_names.csv
.venv/bin/python scripts/pipeline/build_groups_set.py                        # groups set incl. captioned images
.venv/bin/python scripts/pipeline/build_review_package.py --annotate         # caption crops + names into the package
# the C1 sample run (997 images) and its hand check:
.venv/bin/python scripts/pipeline/read_captions.py --build --seed 0 --n-unidentified 150
.venv/bin/python scripts/pipeline/link_captions.py --seed 0 --handcheck 40 --hc-seed 1 --handcheck-typed
.venv/bin/python -m unittest tests.test_captions
```

Config records: `var/outputs/ocr/_config.json` (image ids, tool source hash, engine settings, `all_images`), `data/private/caption_leads.csv.config.json`, `data/private/caption_names.csv.config.json` (rule, aggregate counts), `data/private/groups_set.config.json`, `var/outputs/review_package.config.json`, `var/outputs/caption_review/stats.json`. Note: the hand-check tables below were made on the C1 sample and have not been redone for the whole collection (the 1,143 new images added 6 captions).
