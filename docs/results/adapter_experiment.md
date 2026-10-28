# Adapter experiment (weak filename labels, dry run)

Aggregate numbers only. No names, ids or images. Never an identity accuracy claim.

**Dry run on WEAK labels.** Person labels are derived from file names (aliases NOT applied, because they use face similarity and would be circular). Filenames are leads, not ground truth; some are wrong or mean a different person. The real verdict needs verified reviewer labels (`--verified-labels`).

Adapter: pca_whiten, chosen on validation persons only: `{"dims": 64, "kind": "pca_whiten", "pool": "labelled_only", "shrink": 0.3}`. Training: 99 people / 117 labelled faces (10 people with a same-person pair across different photographs), unsupervised pool 3579 faces. Pilot and blind images and their same-photograph groups excluded from all training.

Protocol (identical for baseline and adapter): the gallery is the held-out people's faces only; every face with another face of the same person in a different exclusion group (same photograph / near-duplicate / same source) is a query; its own group is removed; top-k lists distinct people. Pairs: same-person vs different-person cosines across different groups, AUC and TPR at fixed FPR. Intervals: person-level bootstrap (2000 resamples, seed 0); differences use the same resampled persons for both systems. Because the distractor pool is only the held-out people, top-k is easier than the full-gallery figures in poc_linking_report.md and is not comparable with them.

**Summary: INSUFFICIENT DATA (fewer than 15 held-out persons; fewer than 40 queries). On 8 held-out persons / 17 queries the adapter shows no detectable change and the data cannot show one either way. No gain is claimed.**

### Test persons (held out)

TEST persons: never used for training or selection.

Held-out persons contributing queries: **8**; queries: **17**; gallery faces: 58; people in gallery (distractor pool, held-out only): 49; same-person pairs: 10; different-person pairs: 1641.

**INSUFFICIENT DATA: fewer than 15 held-out persons; fewer than 40 queries. The numbers below are printed but UNRELIABLE.**

| metric | raw (baseline) [95% CI] | adapter [95% CI] | adapter minus baseline [95% paired CI] |
|---|---|---|---|
| top-1 (leave-one-image-out) | 0.706 [0.417, 1.000] | 0.765 [0.467, 1.000] | +0.059 [0.000, 0.200] |
| top-5 (leave-one-image-out) | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | +0.000 [0.000, 0.000] |
| pair AUC | 0.996 [0.989, 1.000] | 0.995 [0.985, 1.000] | -0.002 [-0.006, 0.001] |
| TPR at FPR 1% | 1.000 [0.308, 1.000] | 0.900 [0.286, 1.000] | -0.100 [-0.364, 0.000] |
| TPR at FPR 5% | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | +0.000 [0.000, 0.000] |

Read:
- top-1: difference +0.059, 95% interval [0.000, 0.200] -> inconclusive (interval spans 0) [UNRELIABLE: insufficient data]
- pair AUC: difference -0.002, 95% interval [-0.006, 0.001] -> inconclusive (interval spans 0) [UNRELIABLE: insufficient data]
- INSUFFICIENT DATA (fewer than 15 held-out persons; fewer than 40 queries). All numbers on this split are UNRELIABLE and must not be used to claim a gain or a loss.

### Validation persons (used to choose the adapter's hyperparameters; optimistic for the adapter, information only)

Held-out persons contributing queries: **7**; queries: **20**; gallery faces: 65; people in gallery (distractor pool, held-out only): 49; same-person pairs: 18; different-person pairs: 2050.

**INSUFFICIENT DATA: fewer than 15 held-out persons; fewer than 40 queries. The numbers below are printed but UNRELIABLE.**

| metric | raw (baseline) [95% CI] | adapter [95% CI] | adapter minus baseline [95% paired CI] |
|---|---|---|---|
| top-1 (leave-one-image-out) | 0.900 [0.667, 1.000] | 0.950 [0.833, 1.000] | +0.050 [0.000, 0.167] |
| top-5 (leave-one-image-out) | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | +0.000 [0.000, 0.000] |
| pair AUC | 0.999 [0.995, 1.000] | 1.000 [0.997, 1.000] | +0.000 [-0.001, 0.003] |
| TPR at FPR 1% | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | +0.000 [0.000, 0.000] |
| TPR at FPR 5% | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | +0.000 [0.000, 0.000] |

Read:
- top-1: difference +0.050, 95% interval [0.000, 0.167] -> inconclusive (interval spans 0) [UNRELIABLE: insufficient data]
- pair AUC: difference +0.000, 95% interval [-0.001, 0.003] -> inconclusive (interval spans 0) [UNRELIABLE: insufficient data]
- INSUFFICIENT DATA (fewer than 15 held-out persons; fewer than 40 queries). All numbers on this split are UNRELIABLE and must not be used to claim a gain or a loss.

## What it would take to trust a gain

- At least 15 held-out persons and 40 queries on verified (reviewer-agreed, model-independent) labels, not filename leads.
- A paired person-level interval for the difference that excludes 0 on both top-1 and pair AUC, on a test set that was evaluated once.
- More training people with 2 or more distinct photographs than the handful available now; with a 512-d embedding and this few same-person samples, a learned map mostly fits noise.
- The same result when re-split with another seed.
