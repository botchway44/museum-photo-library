# Face annotation policy (DEFAULT, for you to edit)

Policy version: **v2 (2026-10-26)**. v1 treated every photograph-within-a-photograph as unassessable; that is wrong for this collection (see rows 4 and 5). v1 was never initialled by the reviewer and no annotation was ever made under it, so there is nothing to redo: the first annotations will be made under v2. The SHA-256 of this file changed with the edit (old `5621242d63225962cf2d86c733cff8ce99f7d19ebc0d6c5eed8c87b2df2d6dd6`; the new value is whatever the pages and exports embed).

Status: DRAFT DEFAULT written by the tooling. Nothing here is a decision until you have read it, changed what you disagree with,
and initialled the box at the bottom. The annotation pages embed the SHA-256 of this file in the page and in every exported CSV;
the scorer warns if the file is missing or differs from the hash in the CSV. **If you edit this file after you start annotating,
earlier annotations were made under the old policy: re-run the page builder, and say so in the report.**

## One-line reminder

Tight box forehead-to-chin; count profiles and tilted faces; portraits on mounted prints, cabinet cards or album pages are NORMAL faces (box and name them), but a face that is only a depicted object in the scene (framed picture on a wall, painting, statue, newspaper halftone, poster) = unassessable; back of head is not a face; under 20 px wide = unassessable; occluded counts if eyes or mouth visible.

## Decisions

| # | Topic | Default decision | Your change (if any) |
|---|-------|------------------|----------------------|
| 1 | Box extent | **Tight box from the top of the forehead (hairline) to the bottom of the chin, and from the left to the right edge of the face (ears excluded, hair above the hairline excluded).** For a profile, from the forehead to the chin and from the nose tip back to the ear opening. Draw it to the face you can see, not the face you infer. | |
| 2 | Profiles | **Count** a face seen in profile (one eye visible). Box as in 1. | |
| 3 | Heavily tilted / turned / looking down | **Count** if forehead-to-chin extent can still be judged, however much the head is rolled or pitched. Box follows the face, axis-aligned (boxes are not rotated). | |
| 4 | Faces on mounted prints, cabinet cards and photographs placed on an album page or mount (the scanned object IS the photograph of people) | **Normal, assessable faces.** Box them like any other face, accept/fix model boxes, and name them if you can. In this collection the 523 album images are scans of album pages with mounted prints and cabinet cards, and these portraits are exactly the faces the museum wants identified. Examples that COUNT: a cabinet-card portrait pasted on an album page; four small oval portraits on one page; a carte-de-visite held on a mount; a tintype in its paper sleeve; a studio group on a mounted print. The usual size, blur and occlusion rules (7, 8, 9) still apply to them. | |
| 5 | Faces that are a depicted OBJECT inside the scene (a framed picture hanging on a wall behind the sitter, a painting, a drawing, a statue or bust, a newspaper halftone, a poster, a sign, a doll) | **Mark `unassessable`** (draw the box if you can, press `u`). Excluded from precision and recall; not a model false detection and not a miss. Test: is the face part of the scanned print's own subject (normal, row 4) or a picture of a person that appears as an item within that subject (unassessable)? Examples that are UNASSESSABLE: a framed portrait on the parlour wall behind a seated woman; a statue in a park; a newspaper clipping photo glued next to the print (a halftone is a printed screen, not a photograph of the sitter); a painting in an interior. If an album page itself has a clipping or framed card pasted on it, a real photographic portrait on the mount counts (row 4), a halftone does not. | |
| 6 | Back of head / head seen entirely from behind | **Not a face.** Draw nothing; if the model drew a box, `reject` it. | |
| 7 | Minimum assessable size | **A face narrower than 20 px (in ORIGINAL image pixels, box width) is `unassessable`**, even if you can see it. | |
| 8 | Occlusion (hand, hat brim, other person, mask, shadow) | **Count** if the eyes OR the mouth are visible; box the whole face extent as if unoccluded. If neither eyes nor mouth are visible: not a face. | |
| 9 | Heavy blur / very low contrast / damaged emulsion | **Count** if you can say with confidence it is a face; otherwise `unassessable`. Never guess a face into existence to match the model. | |
| 10 | Crowd faces you cannot separate | Box each separable face; unseparable clusters: `unassessable`. | |
| 11 | Model box that covers a real face but is badly placed | **Accept and fix** the box (drag/resize); do not reject-and-redraw. A small shift is a normal edit; a box you leave unedited is recorded as `edited=0`. | |
| 12 | Model box on something that is not a face | **Reject.** | |
| 13 | Skipping an image | Use **skip** only when you cannot annotate the image, and **always pick a reason**: `hard`, `ambiguous`, `no-faces-visible`, `other`. More than 10% skipped makes the scorer warn. | |
| 14 | Names / identity | Out of scope for the detection scores, but recorded in the web labelling task. Fill name, certainty and evidence only if you are sure; filenames, captions and the web page's 'looks like' suggestions are leads, not truth (some suggestions are deliberately wrong, to measure rubber-stamping: answer from what you see). | |

## Procedure (anti-anchoring)

1. Annotate the **blind subset** first in `blind.html` (no model boxes at all). Export `face_annotations_blind.csv`.
2. Import that CSV into `index.html` (assisted) to unlock the same images, then review them with model boxes.
3. Annotate the remaining images in the assisted page.
4. Do not change this policy between steps 1 and 3 without recording it.

## Sign-off

Reviewed and edited by: ______________________   Initials: ________   Date: ____________

Notes on changes made to this file:

- v2 (2026-10-26, by the project tooling at the project lead's instruction): rows 4 and 5 rewritten (mounted prints, cabinet cards and photographs on an album page are normal faces; only depicted objects in the scene are unassessable), one-line reminder updated, version line added. The policy had not been initialled by the reviewer and no annotation existed, so no annotation is invalidated. Annotation pages, the review package and any server import built before this edit embed the old hash and must be rebuilt.

