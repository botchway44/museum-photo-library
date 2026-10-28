# Detection check on the 20 blind images (head-level, post hoc)

Aggregate numbers only. Annotator drew boxes around the whole head (hair, neck, part of the shoulders); the policy asks for forehead to chin and the detector draws face-sized boxes. The annotator chose not to redraw them.

## Pre-specified score (IoU >= 0.5): not usable

43 annotated faces, 77 detector boxes, 1 match: precision 0.013, recall 0.023. This reflects the box convention, not detection quality. Annotated boxes are a median 1.97x as wide as the detector's (range 1.43 to 3.19); median IoU of matched pairs 0.32. Do not quote these as detector accuracy.

## Post-hoc score (chosen after seeing the result above)

A face counts as found when the centre of a detector box lies inside the annotated box.

- Recall: 43 of 43 annotated faces (95% Wilson interval 0.92 to 1.00), 20 images.
- Detector boxes with the centre inside an annotated box: 43 of 77 (0.56). The other 34 are not verified: they may be false boxes or real faces the annotator did not box (small or background faces). Precision is therefore between 0.56 and 1.00.

## What this does not show

- Box tightness: not measured (head vs face convention).
- Precision: unresolved until a person checks the 34 extra boxes (assisted page).
- 20 images, stratified, not representative; the metric was changed after seeing the first result, so treat it as a diagnostic.
