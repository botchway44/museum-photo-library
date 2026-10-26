# Handoff for Claude or the next implementation agent

## Read first

Read README.md, docs/PLAN.md and docs/DESKTOP_CONTRACT.md. The latest user direction is CV experiments first: validate recognition and investigate fine-tuning before application infrastructure. Electron remains the eventual desktop interface. Read docs/EXPERIMENTS.md before starting work. Do not replace it with Streamlit. Do not train from scratch or auto-confirm model guesses.

## Current implementation

museum_backend/library.py owns schema v1, managed originals, source provenance, SHA-256 deduplication, image validation and pagination. museum_backend/cli.py provides import/stats/list. tests/test_library.py checks duplicate imports, corrupt-file isolation, changed-source history, missing-original recovery and nested-storage exclusion.

No API, face model, face/people tables, job queue or Electron code yet. No accuracy claim is supported. Current import works synchronously and can be rerun safely; job persistence and cancellation remain pending. A crash between file placement and database commit may leave an unreferenced original; future reconciliation should report or reuse it, never delete source collection files.

## Environment status

Python 3.11 venv with insightface 0.7.3 / onnxruntime 1.31 / buffalo_l, verified by `python -m cv_experiments.env_check` on 2026-10-25 (CPU; 2 faces found on the sample portrait). Sub-agents: `.claude/agents/` (cv-builder=Sonnet, lookup=Haiku, reviewer=Opus). Task breakdown with acceptance criteria: docs/BUILD_PLAN.md. Next task: A1.

## Next bounded task

Prepare the evaluation manifest and duplicate/source groups, then build a reproducible face-detection notebook or script on a representative pilot. Save overlays and detection outputs for manual verification. Establish per-face identity annotations and frozen splits before reporting recognition accuracy. Follow with an original-image pretrained recognition baseline, error analysis and controlled improvement experiments.

Inspect available hardware and choose/pin a compatible model and environment. Record checkpoint provenance, preprocessing and configuration. Report separately any model-installation blocker, missing annotations or actual measured failure. Do not fabricate ground truth from filenames or count app tests as recognition validation.

Defer persistent application jobs, FastAPI, Electron and packaging until the research feasibility decision. Keep the existing catalog as reusable supporting code. Fine-tuning is a possible research phase, conditional on independent verified training data; it is not automatic retraining after each label correction.

Use temporary libraries for tests. Never edit or delete the supplied museum images. Never commit images, generated databases, model weights or environment folders. Avoid adding new infrastructure until this local workflow needs it.

## Completion evidence expected

Initial verification: all five unittest cases passed. A temporary-library smoke test imported one actual collection file for each extension JPG, JPEG, PNG, BMP and TIFF, then reimported all five: five initial imports, five duplicate results, five catalog records. The temporary test library was removed automatically. The complete collection has not been imported into a persistent library or benchmarked for recognition.

Report implemented functionality, exact tests run, pending limitations, and how to launch the result. Update this handoff as the build evolves. Keep research claims separate from passing software tests.
