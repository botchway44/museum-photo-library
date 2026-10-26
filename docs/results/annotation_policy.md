# Face annotation policy (DEFAULT, for you to edit)

Status: DRAFT DEFAULT written by the tooling. Nothing here is a decision until you have read it, changed what you disagree with,
and initialled the box at the bottom. The annotation pages embed the SHA-256 of this file in the page and in every exported CSV;
the scorer warns if the file is missing or differs from the hash in the CSV. **If you edit this file after you start annotating,
earlier annotations were made under the old policy: re-run the page builder, and say so in the report.**

## One-line reminder

Tight box forehead-to-chin; count profiles and tilted faces; faces in photos/paintings = unassessable; back of head is not a face; under 20 px wide = unassessable; occluded counts if eyes or mouth visible.

## Decisions

| # | Topic | Default decision | Your change (if any) |
|---|-------|------------------|----------------------|
| 1 | Box extent | **Tight box from the top of the forehead (hairline) to the bottom of the chin, and from the left to the right edge of the face (ears excluded, hair above the hairline excluded).** For a profile, from the forehead to the chin and from the nose tip back to the ear opening. Draw it to the face you can see, not the face you infer. | |
| 2 | Profiles | **Count** a face seen in profile (one eye visible). Box as in 1. | |
| 3 | Heavily tilted / turned / looking down | **Count** if forehead-to-chin extent can still be judged, however much the head is rolled or pitched. Box follows the face, axis-aligned (boxes are not rotated). | |
| 4 | Faces in a photograph-within-a-photograph (framed picture, album page, newspaper) | **Mark `unassessable`** (draw the box if you can, press `u`). They are excluded from both precision and recall. Not counted as a model false detection and not as a miss. | |
| 5 | Faces in paintings, drawings, statues, signs | **Mark `unassessable`**, same handling as 4. | |
| 6 | Back of head / head seen entirely from behind | **Not a face.** Draw nothing; if the model drew a box, `reject` it. | |
| 7 | Minimum assessable size | **A face narrower than 20 px (in ORIGINAL image pixels, box width) is `unassessable`**, even if you can see it. | |
| 8 | Occlusion (hand, hat brim, other person, mask, shadow) | **Count** if the eyes OR the mouth are visible; box the whole face extent as if unoccluded. If neither eyes nor mouth are visible: not a face. | |
| 9 | Heavy blur / very low contrast / damaged emulsion | **Count** if you can say with confidence it is a face; otherwise `unassessable`. Never guess a face into existence to match the model. | |
| 10 | Crowd faces you cannot separate | Box each separable face; unseparable clusters: `unassessable`. | |
| 11 | Model box that covers a real face but is badly placed | **Accept and fix** the box (drag/resize); do not reject-and-redraw. A small shift is a normal edit; a box you leave unedited is recorded as `edited=0`. | |
| 12 | Model box on something that is not a face | **Reject.** | |
| 13 | Skipping an image | Use **skip** only when you cannot annotate the image, and **always pick a reason**: `hard`, `ambiguous`, `no-faces-visible`, `other`. More than 10% skipped makes the scorer warn. | |
| 14 | Names / identity | Out of scope for the detection pilot. Fill name, certainty and evidence only if you are sure; filenames are leads, not truth. | |

## Procedure (anti-anchoring)

1. Annotate the **blind subset** first in `blind.html` (no model boxes at all). Export `face_annotations_blind.csv`.
2. Import that CSV into `index.html` (assisted) to unlock the same images, then review them with model boxes.
3. Annotate the remaining images in the assisted page.
4. Do not change this policy between steps 1 and 3 without recording it.

## Sign-off

Reviewed and edited by: ______________________   Initials: ________   Date: ____________

Notes on changes made to this file:

