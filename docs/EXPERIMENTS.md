# CV experiment protocol

## Research question

Can pretrained face embeddings retrieve the correct people from historical museum photographs, and which changes improve performance without increasing false matches? First establish a baseline; then decide whether fine-tuning is warranted. This protocol takes priority over application work.

## 1. Data preparation — immediate task

- Inventory source paths, content hashes, dimensions, format and frame count without editing originals. Retain all source aliases for exact duplicates.
- Propose near-duplicates using image similarity and review them manually. Perceptual similarity is not proof of duplicate content or identity. Put scans, crops and derived versions of the same photograph in a common source group. Record related exposures where known.
- Select an initial 50–100-photo pilot spanning portraits, groups and album pages, with varying face sizes and image quality. This is a workload target, not a statistically sufficient benchmark claim.
- Manually annotate all visible faces in the detection subset, including hard faces the model misses. Record an explicit unassessable flag where a face box cannot be established reliably. Document the inclusion policy before scoring.
- For recognition, obtain verified per-face person IDs and distinct photographs of repeated people. Record reviewer, evidence and certainty. Tentative filename names are annotation leads only. If verified labels are unavailable, run detection and prepare review outputs, but do not claim identity accuracy.

Minimal records: image ID, source group ID, path, frame index; face ID, source-oriented box, person ID or null, certainty, evidence, reviewer; split membership and version. Store original-image coordinates after EXIF orientation. Keep albums and source grouping traceable.

## 2. Freeze the experiment partitions

Use gallery/reference photos, validation queries, and final test queries with nonoverlapping source groups. Known identities can appear in both gallery and queries, using different photographs. Unknown queries must be verified identities intentionally absent from the gallery. Unidentified images alone are not reliable unknown ground truth.

If fine-tuning is attempted, reserve a separate verified training partition. Prefer training identities disjoint from validation/test identities for claims of generalization to new people. If identities overlap, disclose it and limit the claim to adaptation for those known people. Never put test photographs, their augmentations, or restored copies into training or reference growth.

Small identity counts may prevent separate training, validation and testing. In that case prioritize a pretrained baseline and report that fine-tuning is unsupported. Two images per person do not supply all partitions. Save a versioned split file and random seed; a seed alone is insufficient.

## 3. Detection baseline

Select an exact pretrained detector checkpoint after checking hardware and runtime compatibility. Run original scans with recorded resize policy. Save all boxes, landmarks, confidence, runtime and model version. Generate overlays for visual review.

Match predicted and annotated boxes one-to-one at a documented IoU threshold (initially 0.5). Report precision, recall, misses and false detections by portrait/group/album and face size. Tiling or photo-region cropping is an experiment to compare, not a silent change to the baseline.

Deliverable: runnable notebook or script, pinned environment, saved detections, reviewed overlays and detection report. Include failures in reporting.

## 4. Recognition baseline

Use a pinned pretrained embedding checkpoint, documented alignment and normalization, and cosine similarity. Begin with originals. Run both verified/manual crops and full detection-to-recognition processing, reporting end-to-end misses separately.

Retrieve distinct identities, preserving supporting reference faces. Start with maximum reference similarity per person as a documented baseline; recognize that people with many references may gain an advantage. Compare alternate aggregation only using validation data.

Report top-1/top-5 retrieval for known queries, unknown false accepts, known rejection and coverage at each validation threshold. Include counts and uncertainty. Show score distributions and representative errors. State whether retrieval metrics are conditional on successful detection; also report end-to-end results.

## 5. Improvement and fine-tuning

Use error analysis to choose one change at a time: input resolution/tiling, conservative contrast treatment, alternate pretrained checkpoint, restoration, or fine-tuning. Keep query sets and scoring consistent. Do not select a model based on final-test performance.

For fine-tuning, first count distinct verified people and photographs in the training partition. Augmentation does not create independent people or source evidence. Choose a limited adaptation strategy based on available data and compute, retain the pretrained baseline, monitor validation performance, and stop if overfitting or false accepts worsen. Record trainable layers, loss, learning rate, seed and checkpoint selection rule.

Restoration and colorization may invent facial details. Evaluate them as separate conditions, retaining originals and recording settings. A visually pleasing output is not evidence of improved recognition.

## 6. Decision before application work

Produce a short report with verified data counts, split integrity, detection results, retrieval results, rejection tradeoffs, runtime and failure examples. Agree usable scope and operating criteria with the user/instructor before opening the final test. Do not invent a universal accuracy threshold or describe technical test passes as CV success.

Possible decisions: proceed with recognition-assisted review; restrict to sufficiently large portraits; continue adaptation experiments; or revise the research objective if identity evidence is insufficient. Only then prioritize FastAPI and Electron. A notebook is sufficient to demonstrate the CV pipeline during this phase.

## Suggested research artifacts

- data manifests, annotations and versioned split files (local, excluded from public source control)
- notebooks/01_detection_baseline.ipynb or equivalent executable script
- reproducible recognition/evaluation scripts
- run configurations, metrics and error-analysis report

These are planned outputs, not files already implemented. No model inference or recognition evaluation has run yet.
