# Experiment data

`data/private/` holds manifests, duplicate groups, annotations and frozen splits. It is git-ignored because it contains collection paths and personal names. Back it up separately; it is the only copy of manual annotation work.

Generated images (overlays, crops) go to `var/outputs/`, also ignored. Only aggregate metrics and reports in `docs/results/` are committed.
