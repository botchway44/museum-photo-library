# Adapting the face model to historical photographs (dry run)

Status: Level 1 built and run on weak filename labels. Result: **insufficient data, no gain claimed** (docs/results/adapter_experiment.md). Stage 2 is design only.

## 1. What is and is not adapted

The recogniser (insightface buffalo_l, ArcFace w600k_r50, ONNX) is inference-only and stays frozen. Level 1 learns a small map on the stored 512-d embeddings: `x -> L2norm((x - mean) @ W)`, with `W` of shape 512 x k (k <= 512). The output is L2-normalised, so linking, suggestions and evaluation code can use it unchanged (`Adapter.transform`).

Candidates (numpy only, closed form, `cv_experiments/adapt.py`):
1. PCA whitening (unsupervised, shrinkage on the eigenvalues).
2. Within-class covariance normalisation / LDA flavour: whiten with the total covariance, then keep the k directions with least within-person variance, estimated from same-person faces in different photographs (one face per person per exclusion group). Shrinkage towards a scaled identity, because there are very few same-person samples.

Each is fitted either on the labelled training faces only, or with an unsupervised pool (all other faces that pass the leakage filters) for the covariance.

**Torch is not installed** in `.venv`; nothing was installed and `requirements-lock.txt` is untouched. What torch would add: a residual linear layer trained with a metric-learning loss (cosine margin, supervised contrastive, or triplet with hard negatives), mini-batching, and later a fine-tuned head over augmented crops. With about 10 training people who have a same-person pair, a learned layer would mostly memorise them; the closed-form maps have far fewer free parameters, so torch is not the bottleneck. The bottleneck is labelled people.

## 2. Labels and splits (leakage controls)

- Labels are WEAK filename leads (`people.build_people_leads` with no alias map). Alias merges are never used for labels because the automatic aliases come from face similarity (circular). Alias pairs (manual, auto, confirmed, suggestions) are read only to keep possibly-same people on one side of a split.
- Person-disjoint train / validation / test with a fixed seed (`make_three_way_split`, built on `linking.make_split` and `person_units`): people who share an exclusion group (same photograph, near-duplicate, same source) or may be the same person are one unit and never straddle a split. Written to `data/private/adapter_split.json`.
- Excluded from every training set and from the unsupervised pool: all faces of validation and test people, the images they are labelled on, their exclusion groups; every pilot (`pilot_v1_frozen.csv`) and blind (`blind_subset.csv`) image and its whole exclusion group; with `--verified-labels`, every verified image, its group and every verified person key.
- `assert_no_leakage` runs before every training and the tests prove it fires on an injected violation. Unlabelled images of unknown content could still show a held-out person (their identity is not known to anyone); they only feed the covariance, never labels.
- Hyperparameters (276 candidates) are chosen on validation people only (pair AUC, tie top-1). The test split is read once per adapter: `eval_adapter.py` writes `adapter.npz.test_eval.json` and refuses a second test evaluation unless `--allow-retest`, and then the report says RETEST. (During this build the report layout was changed twice after the first test run; the guard file was deleted and the identical, deterministic numbers regenerated. Nothing was tuned on them.)
- Everything is deterministic for fixed inputs and seed (tests compare weights and config bytes).

## 3. Evaluation (identical for baseline and adapter)

Gallery = the held-out people's faces only. Each face that has another face of the same person in a different exclusion group is a query; its own group is removed (`linking.suggest`); top-1/top-5 over distinct people. Pairs across different groups: same-person vs different-person cosine, AUC and TPR at 1% and 5% FPR. Intervals: person-level bootstrap (2000 resamples); the adapter-minus-baseline difference uses the same resampled people for both systems (paired). Fewer than 15 held-out persons or 40 queries prints "INSUFFICIENT DATA" and marks the numbers unreliable. Because distractors are only the held-out people, top-k is easier than the full-gallery numbers in poc_linking_report.md; do not compare the two.

## 4. Commands

```
.venv/bin/python scripts/experiments/train_adapter.py [--seed 0] [--verified-labels data/private/verified_faces.csv]
.venv/bin/python scripts/experiments/eval_adapter.py  [--verified-labels data/private/verified_faces.csv] [--n-boot 2000]
```
Outputs: `var/outputs/adapter/adapter.npz` (+ `.config.json`, `val_grid.csv`; git-ignored), `data/private/adapter_split.json`, `docs/results/adapter_experiment.md` (+ `.config.json`; aggregate only). With `--verified-labels`, the held-out set is the model-independent verified faces (status and independent_status verified or verified_by_source), the adapter must have been trained with the same flag (otherwise eval refuses), and the report is `adapter_experiment_verified.md`, clearly labelled. No verified labels exist yet, so that path is tested on synthetic data only.

## 5. Result so far

See docs/results/adapter_experiment.md. In short: 8 held-out test persons and 17 queries, far below the 15 / 40 floor; the paired differences span zero. Only 10 training people have a same-person pair across different photographs. This says nothing for or against adapting; it says the filename-labelled data are too small to tell.

## 6. Stage 2 (NOT IMPLEMENTED): domain adaptation with augmented crops

`train_adapter.py --stage2-augment` prints "not implemented" and exits with code 2. Design only; do not run until verified labels exist.

Idea: make the map (or a small head) robust to the historical look (blur, sepia/yellowing, grayscale, low contrast, tight/loose crop, JPEG damage) by training so that a face and its degraded copy map close together, and different people stay apart. Needs fresh embeddings of the augmented faces, so the face model must be re-run on each augmented crop (the stored embeddings cannot be augmented in embedding space).

Steps: (1) from the training split only (same filters as section 2), take each face's detector crop with margin; (2) apply seeded augmentations (blur, sepia, grayscale, contrast/gamma, random crop and shift, JPEG quality 20-60); (3) re-detect/re-embed each copy; (4) add pairs (original, augmented) as positives in the supervised map, still validating on held-out people; (5) evaluate exactly as in section 3 on verified held-out faces.

Cost estimate from the measured ~0.1 s per image: all 4,050 faces x 5 augmentations x 0.1 s = 2,025 s (about 34 min); x 10 augmentations = 4,050 s (about 68 min). Training faces only (about 120 labelled, or roughly 3,600 pool faces for the unsupervised part) is 1 to 30 minutes. Scale linearly (faces x augmentations x seconds). Disk: 512 floats per copy, about 8 MB per 4,000 copies.

Risks: augmentations may not match real degradation (a sepia filter is not a faded albumen print); the detector may fail on augmented crops (count and report failures, do not drop silently); augmented copies of one face are not independent samples and must stay in one person unit/group; a model trained on synthetic degradations can learn the augmentations rather than identity; gains measured on weak labels would again be unreliable. The same leakage rules and the same test-once rule apply, and the pilot, blind and verified images must stay out.

## 7. Recommended next step

Collect verified labels (the "Same person?" pair check is the cheapest source), build `verified_faces.csv`, retrain with `--verified-labels` so those people and photographs are held out, and evaluate on them. Re-run on a different seed. Only if at least 15 verified people and 40 queries show a paired interval above 0 on top-1 and AUC is the adapter worth adopting. If it is flat, the data are the limit; prefer collecting more verified people over more modelling.
