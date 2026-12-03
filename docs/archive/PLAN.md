# Reviewed implementation plan — CV experiments first

## Current priority

Establish whether face detection and identity retrieval work on this collection before expanding application infrastructure. The existing catalog is supporting code only. FastAPI, persistent application jobs, Electron screens and packaging are deferred until the CV feasibility review. See EXPERIMENTS.md for the immediate research workflow.

## Objective and scope

Build a museum desktop library that detects faces, retrieves possible identities, and lets staff verify and correct individual face assignments. Use pretrained models initially. Corrections update references, not model weights. Electron is the delivery interface; Python owns processing and data operations.

Required: imports, browsing, photo regions, face boxes, people, suggestions, confirmed assignments, audit history, unknown/insufficient-quality outcomes, export, backup and reproducible evaluation.

Research priorities: baseline detection and recognition, error analysis, controlled preprocessing experiments, and fine-tuning if verified training data supports it. Colorization, date estimation and application polish remain optional later work.

## Evidence and limits

Collection audit on 2026-10-25: 2,212 image files; 324 identified-folder files, 1,354 unidentified-folder files, 534 family-album files. Includes 2 BMP files missed in the initial count. SHA-256 audit found 61 duplicate groups and 72 redundant copies, hence 2,140 distinct byte sequences. 1,453 images have a longest edge at most 800 pixels. All image headers opened; that earlier audit did not fully decode every frame. Twenty examples were visually inspected in the prior review. No face model has been benchmarked.

Folder names are context, not verified identity evidence. At least four identified-folder names contain 'Possibly'. A single filename may accompany several people. Catalog identifiers must not be interpreted as capture dates. Repeated source scans and near-duplicates need grouping before evaluation; exact hashing alone is insufficient.

## Architecture

- Electron main process manages desktop lifecycle and launches the packaged Python backend.
- React/TypeScript renderer uses a narrow preload bridge. Python service owns database writes.
- FastAPI is the planned HTTP adapter around independently testable application services.
- SQLite is suitable for a single local library. A shared multi-computer service is a separate deployment scope.
- Store originals separately from previews and restorations. Preserve checksums and original source paths.
- Begin with direct normalized-embedding similarity search. Store model and preprocessing versions; never compare incompatible embeddings.
- Jobs must be persistent, resumable, cancellable and safe to retry. UI redraws must not trigger processing.
- Restoration runs in a separate dependency environment or worker if required by conflicting ML dependencies.

## Data contract to implement

Scan/photo records already exist. Next schema migrations add photo regions, faces, people, assignment events, suggestions, model runs, embeddings and jobs. A photo region represents one photograph on a scanned album page. A face belongs to one region, and a verified assignment links that face to a person.

Coordinates: use pixels on the EXIF-oriented source frame, top-left origin, boxes [x,y,width,height]. Store frame index and coordinate dimensions. Region-local model outputs must be transformed into source-frame coordinates before persistence. Preview scaling must never overwrite stored coordinates. Start with frame zero and expose a clear notice for multi-frame files until frame selection is implemented.

Keep proposed, confirmed, rejected and superseded decisions distinct. Retain reviewer, timestamp, reason and prior assignment. Corrections and reference updates must be transactional. Person merges must be reversible without losing source decisions. A renamed person retains the same stable ID.

## Build sequence and gates

1. Evaluation data: create an image manifest, exact-duplicate groups and manually reviewed near-duplicate candidates. Annotate faces and verified identities on a representative pilot. Preserve uncertain names as uncertain. Freeze source-group splits before comparing models.
2. Detection baseline: run a pinned pretrained detector on original scans; save face boxes, landmarks, confidence, latency and visual overlays. Compare against manual face annotations, including missed faces.
3. Recognition baseline: align faces, compute pretrained embeddings, and compare distinct-person candidates against verified gallery identities. Evaluate both manually supplied crops and end-to-end detected faces to distinguish detection failures from recognition failures.
4. Improvement experiments: analyze errors by face size, pose, damage and image type. Compare controlled preprocessing and another checkpoint where justified. Test restoration separately. Fine-tune only when disjoint, verified training data is adequate, always retaining the frozen pretrained baseline.
5. CV feasibility review: produce reproducible validation results, failure examples and a proposed operating threshold. Agree the useful operating scope and success criteria before opening the final test. If results are weak, continue experiments or narrow the scope before building application infrastructure.
6. Application integration: after the CV decision, expose proven services through FastAPI, then implement the minimal Electron library and curator correction flow. Electron remains the intended desktop delivery format.
7. Final evaluation and distribution: run the untouched final test, evaluate reference growth without test-query leakage, and package only after target-OS testing.

Agents should work on research data preparation and detection/recognition experiments first. Share one manifest, annotation schema and split definition. Do not prioritize APIs, job queues or UI implementation ahead of CV evidence.

## Evaluation

Curator-verify distinct photographs of repeated identities. The suggested 20–40 people is a pilot target, not proof of adequate statistical power. Do not assume unidentified photographs are known negatives. Unknown evaluation uses verified people intentionally absent from the gallery. Keep duplicate scans, derived crops and related exposures together when splitting source groups.

Use separate reference, validation and final query sets. Choose thresholds and person-level aggregation on validation data. Feedback examples must not come from final test queries. Compare a fixed gallery with an expanded verified gallery on the same held-out queries.

Report detection precision/recall, top-1/top-5 identity retrieval, unknown false-accept rate, known-person rejection, review time, sample counts and uncertainty. Break down by face size and photograph type. Scores are similarity values, not probabilities. Small tests cannot establish a very low false-match rate reliably.

Do not invent an accuracy target before the museum agrees its acceptable review burden. If retrieval is weak, retain the useful catalog/review application and report the limitations honestly.

## Resources and unresolved choices

- InsightFace: https://github.com/deepinsight/insightface — candidate recognition framework; code is MIT, supplied models are restricted to non-commercial research. Confirm exact checkpoint terms before museum deployment.
- GFPGAN: https://github.com/TencentARC/GFPGAN — restoration experiment; documentation acknowledges possible identity changes.
- CodeFormer: https://github.com/sczhou/CodeFormer — quality/fidelity tradeoff; evaluate originals separately.
- FastAPI: https://fastapi.tiangolo.com/ — planned local API.
- Electron: https://www.electronjs.org/docs/latest/ — planned desktop shell and packaging.

Still needed: museum target OS, user hardware, project deadline, verified repeated identities and deployment/model permission. Target OS does not block CV experiments; hardware and available verified identities determine the experiment setup. Pin and smoke-test an exact model/runtime combination before relying on GPU acceleration. Confirm that the course accepts pretrained-model evaluation as its research contribution.
