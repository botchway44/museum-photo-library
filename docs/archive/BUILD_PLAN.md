# Build plan — CV experiments

Execution plan for docs/archive/EXPERIMENTS.md. Each task is bounded, has acceptance criteria, and names its owner agent.

## Roles

| Agent | Model | Use |
| --- | --- | --- |
| Coordinator (main session) | Sonnet | Decomposes, dispatches, integrates, commits, talks to the user |
| `cv-builder` | Sonnet | All construction: one task ID per invocation |
| `lookup` | Haiku | Counts, greps, listings, log and output summaries |
| `reviewer` | Opus | Gate review after tasks marked REVIEW; leakage and metric audit |
| User | — | Manual annotation, identity verification with the museum, final-test approval |

Coordinator workflow per task: lookup (if facts needed) -> cv-builder -> run tests -> reviewer (gate tasks) -> fix -> commit on a branch -> merge to main. Independent tasks run in parallel; tasks touching the same file do not. Builders never commit.

## Environment (done)

Python 3.11 venv `.venv`; `pip install -e ".[cv,notebook]"`; lock in `requirements-lock.txt`. insightface 0.7.3, `buffalo_l` (SCRFD det_10g detector + ArcFace w600k_r50 embedder) in `var/models`, SHA-256 pinned in `cv_experiments/env_check.py`. Runs on CPU (Apple M5 Pro, 48 GB); CoreML provider available but unvalidated, so CPU is the baseline. `python -m cv_experiments.env_check` must pass.

Model terms: insightface weights are non-commercial research only. Fine for coursework; confirm before museum deployment.

## Directory layout

```
cv_experiments/        importable code (manifest, groups, detect, evaluate, ...)
scripts/               thin CLI entry points
notebooks/             stripped (nbstripout) analysis notebooks
tests/                 synthetic-data unit tests
data/private/          manifests, annotations, splits (git-ignored)
var/outputs/           overlays, crops, embeddings (git-ignored)
docs/results/          committed aggregate reports and metrics JSON
```

## Phase A — Data preparation

**A1 Manifest** (builder). `scripts/pipeline/build_manifest.py` writes `data/private/manifest.csv`: image_id (stable hash of sha256), sha256, all source paths (aliases), top-level folder category (identified/unidentified/album), album, width, height (EXIF-oriented), format, frames, filename-derived name lead (nullable, flagged "lead only"). Reads originals in place; does not need the Library catalog. Accept: row per distinct sha256 (expect 2,140), alias count matches 2,212 files minus 72 redundant; test with synthetic dirs; reruns byte-identical.

**A2 Near-duplicate groups** (builder, REVIEW). Perceptual hash (pHash + dHash) plus embedding-free image similarity; candidate pairs under a conservative Hamming threshold, plus filename-stem matches (e.g. `1965.401 Lizzie Bourne` jpg vs `65_401 Lizzie Bourne` tif, `(1024x683)` resized copies). Output `data/private/dup_candidates.csv` with pair thumbnails in `var/outputs/dups/` and a contact sheet. Union-find into `source_group_id` only for pairs the user confirms; exact duplicates grouped automatically. Accept: every exact-duplicate group in one source group; candidate review sheet renders; test on synthetic resized/cropped copies.
**USER STEP**: confirm/reject candidate pairs from the contact sheet (file `data/private/dup_decisions.csv`).

**A3 Name-lead census** (lookup then builder). Parse names from Identified People filenames; count distinct leads and how many appear in 2+ distinct source groups. Output counts only to `docs/results/identity_census.md`. This answers whether recognition can be evaluated; it is not ground truth. Accept: report with counts and the 'Possibly'/ambiguous cases listed separately.

**A4 Pilot selection** (builder). Stratified sample of 80 source groups from the manifest: category, face-size proxy (image size), plus all A3 repeated-lead groups. Seeded; writes `data/private/pilot.csv` and the selection config. Accept: stratum counts reported; deterministic.

## Phase B — Detection baseline

**B1 Detector runner** (builder). `cv_experiments/detect.py` + `scripts/pipeline/run_detection.py`: EXIF-orient, run buffalo_l detector at recorded det_size (640 default; 1280 variant as a flag), save per-image JSON of boxes [x,y,w,h], 5 landmarks, score, runtime, plus model checksum and config; `--max-edge` resize policy recorded and boxes mapped back to original coordinates. Accept: boxes in original frame verified with a synthetic scaled test; resumable; overlays written to `var/outputs/overlays/`.

**B2 Annotation tooling** (builder). Generate annotation sheets: pilot images with model boxes drawn and numbered, plus a CSV template `data/private/face_annotations.csv` (image_id, face_id, x,y,w,h, unassessable, person_id, certainty, evidence, reviewer). Minimal local review page (single static HTML, no server) to draw/accept/reject boxes and export CSV. Accept: round-trips CSV; coordinates remain in original-frame pixels after display scaling (tested).
**USER STEP**: annotate all faces in the pilot (policy: faces at least 20 px wide count; smaller or ambiguous marked unassessable). Document the policy in `docs/results/annotation_policy.md` before scoring.

**B3 Detection evaluation** (builder, REVIEW). One-to-one greedy IoU>=0.5 matching by descending score; precision/recall/misses by category and face-size bin; bootstrap CIs over images. Unit tests with hand-computed cases. Report `docs/results/detection_baseline.md` + metrics JSON. Reviewer verifies matching and that unassessable faces are excluded consistently.

**B4 Detection variants** (builder). One change at a time vs baseline on the same pilot: det_size 1280, 2x upsample, tiling for album pages. Same scorer. Accept: comparison table; no variant promoted without validation evidence.

## Phase C — Recognition baseline (gated on verified identities)

Gate: at least 20 verified people with 2+ distinct-source-group photographs, confirmed by the user/museum. If fewer, do C1 only for score-distribution and similar-pair inspection and report identity accuracy as unsupported.

**C1 Embedding extraction** (builder). Aligned 112x112 ArcFace embeddings for annotated faces (manual-box path: landmarks from model run constrained to the annotated box) and for all detected faces (end-to-end path). Store embeddings with model hash in `var/outputs/embeddings/`. Accept: L2-normalised, deterministic, versions recorded.

**C2 Splits** (builder, REVIEW). `scripts/make_splits.py`: assign source groups to gallery / validation / test; hold out a set of verified identities as unknowns; seed + written split file `data/private/splits_v1.json` with checksum. Test asserts zero group overlap and unknown identities absent from the gallery. Reviewer audits leakage before anything is scored.

**C3 Retrieval evaluation** (builder, REVIEW). Cosine, max-per-person aggregation, distinct-person top-5 with supporting faces; validation-only threshold selection; top-1/top-5, unknown false-accept, known rejection, coverage; manual-crop and end-to-end reported separately; CIs by bootstrap over source groups; score histograms and error gallery. Report `docs/results/recognition_baseline.md`.

## Phase D — Improvement

Per-error-analysis, one change at a time on validation: preprocessing (CLAHE/upscale), alternate pretrained checkpoint (e.g. `antelopev2`) if licence-permitted, restoration (GFPGAN/CodeFormer) as separate condition with originals retained. Fine-tuning only if C2 yields a training identity partition disjoint from validation/test and large enough; otherwise report unsupported. Each experiment is its own builder task with its own report; reviewer gates any model promotion.

## Phase E — Feasibility review

Reviewer audits the full pipeline for leakage and claims; coordinator drafts `docs/results/feasibility_report.md` (counts, split integrity, detection, retrieval, thresholds, failures, runtime). **USER STEP**: approve scope and operating criteria, then authorise a single run on the final test split. Only then plan FastAPI/Electron.

## Dependencies and parallelism

A1 -> A2, A3 (parallel) -> A4 -> B1 (can start after A1, parallel with A2-A4) -> B2 -> user annotates -> B3 -> B4. C1 can be built while annotation is in progress; C2/C3 wait on verified identities. Parallel builder tasks must not edit the same module.

## Time budget (set deadline when known)

Week 1: A1-A4, B1, B2, start annotation. Week 2: finish annotation, B3, B4, identity verification. Week 3: C1-C3. Week 4: D (preprocessing/checkpoint comparison; restoration if time). Week 5: feasibility review and report. Fine-tuning, restoration and any application work are stretch goals. Replace with real dates once the deadline is confirmed.

## Definition of done per task

Tests pass; outputs reproducible from a documented command; config and versions saved; gate tasks reviewed by `reviewer` with findings resolved; HANDOFF.md updated; claims limited to measured results.
