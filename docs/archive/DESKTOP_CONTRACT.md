# Electron integration contract — planned, not implemented

This is a future integration reference. Implementation is deferred until the CV feasibility review in PLAN.md; it is not the next build task.

## Process boundary

Electron main starts a bundled Python service bound only to 127.0.0.1 on an allocated port. Generate a per-launch token and pass it through a private process channel; do not log it or expose it to renderer content. Main/preload mediates a narrow typed API. Disable renderer Node integration; enable context isolation and sandboxing. Validate IPC arguments and avoid arbitrary filesystem access from renderer messages.

Readiness must include protocol version and port. Add startup timeout, actionable crash messages and orderly shutdown. All long-running requests return persistent job IDs. Tokens and backend process lifetimes belong to the main process. Do not broadly enable CORS.

Use Electron's OS-specific application-data location for installed libraries. Development defaults to var/library. Resolve resource paths independently of working directory. No Python installation or terminal commands should be required of museum staff.

## Proposed API v1

| Operation | Endpoint | Result |
| --- | --- | --- |
| Readiness | GET /v1/health | protocol version, schema version, model availability |
| Import | POST /v1/imports | 202 with job_id; selected path supplied through trusted main process |
| Job status | GET /v1/jobs/{id} | state, processed/total, counts, per-file errors |
| Cancel | POST /v1/jobs/{id}/cancel | request cancellation at safe boundary |
| Photo list | GET /v1/photos?limit=50&offset=0 | items and total; maximum page size 200 |
| Photo detail | GET /v1/photos/{id} | sources, dimensions, regions and faces |
| Preview | GET /v1/photos/{id}/preview | bounded derived image, never arbitrary file paths |
| People | GET/POST /v1/people | stable IDs, names and curator notes |
| Face assignment | POST /v1/faces/{id}/assignments | append reviewed decision with expected revision |
| Candidates | GET /v1/faces/{id}/candidates | distinct person IDs, supporting reference faces, scores and versions |

Define request/response models and contract tests before implementing Electron callers. Mutation conflicts return 409; malformed inputs return validation errors; missing records return 404. Do not leak local paths or stack traces through user-facing errors. Originals are served only by catalog IDs through authenticated endpoints.

## Packaging gate

Package an early shell with the Python runtime on the museum target OS. Verify clean-machine launch, model setup and checksums, missing-model behavior, process termination, library persistence after upgrade, and offline use after setup. Installer signing and distribution come after the development prototype. Electron packaging alone does not bundle Python or ML weights.
