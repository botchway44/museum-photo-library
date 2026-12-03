#!/usr/bin/env python
"""One guided command for the whole data pipeline, from the museum photo folder to a review package imported into a local server.

  python scripts/run_pipeline.py --list                 show the steps, in order, with what each one makes
  python scripts/run_pipeline.py --dry-run              print every command that would run (nothing is executed)
  python scripts/run_pipeline.py                        run all steps; a step whose output already exists is skipped
  python scripts/run_pipeline.py --from detect          start at a step      (--to STEP stops after one)
  python scripts/run_pipeline.py --only manifest leads  run just these steps
  python scripts/run_pipeline.py --only name_cleanup --redo   run a step again although its output exists

Rules: it stops at the first failure; it checks what a step needs first and says exactly where to get a missing input; the museum photo
folder is only ever read; nothing is uploaded and no cloud service is used; it never touches a Docker stack and never passes --force to the
importer. AI output (name judging, caption reading, "looks like" suggestions) is a proposal, never ground truth: only answers that people
confirm in the review app count. See docs/SETUP.md and docs/HOW_IT_WORKS.md.
"""
from __future__ import annotations

import argparse
import importlib.util
import platform
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
COLLECTION_NAME = "Brick Store Museum--Experiential Project Fall _26"
COLLECTION = ROOT / COLLECTION_NAME
MODEL_FILE = ROOT / "var" / "models" / "models" / "buffalo_l" / "det_10g.onnx"
PRIV = "data/private"
NC = PRIV + "/name_cleanup"
OUT = "var/outputs"
# The package the team reviews now (id e53d3c35be32, docs/HANDOFF.md). The date string only names the files; the build is deterministic.
DEFAULT_PACKAGE_DATE = "20261116d"
REVIEW_DATA = "var/review_data"

NO_COLLECTION = ("The museum photo folder is missing: " + COLLECTION_NAME + "/ must sit in the repository root.\n"
                 "  It is private and is never in git. Get the archive from the museum / the course project owner (we do not redistribute images),\n"
                 "  check it:  shasum -a 256 -c '" + COLLECTION_NAME + ".zip.sha256'   (the expected hash is in docs/SETUP.md)\n"
                 "  then unzip it in the repository root. This tool only reads it.")
NO_PRIVATE = ("Missing private file: {rel}\n"
              "  Decisions made by people and judged names are not in git. Ask the project owner for the private bundle (made with\n"
              "  scripts/owner/export_private_bundle.py, sent over a private channel, never GitHub) and unpack it with:\n"
              "      python scripts/owner/import_private_bundle.py <bundle.zip>\n"
              "  See docs/SHARING.md.")
NO_MODEL = ("Face model files are missing ({rel}). Download them (about 280 MB, checksummed, one time):\n"
            "      python -m cv_experiments.env_check --download     (or run the step:  python scripts/run_pipeline.py --only model)")


@dataclass
class Step:
    name: str
    title: str
    cmds: list                                   # each: (argv list, cwd Path)
    outputs: list = field(default_factory=list)  # relative paths; the step is skipped when ALL exist
    collection: bool = False                     # reads the museum photo folder
    model: bool = False                          # needs the face model files
    cv: bool = False                             # needs the [cv] Python packages
    web: bool = False                            # needs the [web] Python packages
    node: bool = False                           # needs node + npm
    private: list = field(default_factory=list)  # relative paths that must exist before this step (not made by earlier steps)
    inputs: list = field(default_factory=list)   # relative paths made by earlier steps that must exist before this one
    skip_if: list = field(default_factory=list)  # relative paths: the step is also skipped when ANY of these exists (it only feeds that file)
    heavy: str = ""                              # a note shown in --list
    note: str = ""


def py(*args):
    return ([PY] + list(args), ROOT)


def build_steps(package_date: str, review_data: str) -> list:
    zip_rel = "%s/museum-review-small-nb-%s.zip" % (OUT, package_date)
    # Exactly the flags of the current package (config of var/outputs/review_package_small_nb_20261116d: the --small-first-ask preset =
    # 50 pairs, informative strategy, 30 / 20 / 12 / 10 limits, plus --neighbors, the cleaned people table and the name mapping).
    package = py("scripts/pipeline/build_review_package.py", "--small-first-ask", "--neighbors", "--date", package_date,
                 "--leads", NC + "/people_leads_clean.csv", "--name-cleanup", NC + "/mapping.json")
    return [
        Step("check", "Check this computer (Python, Node, packages, photo folder, model). Changes nothing.", [], collection=True),
        Step("webapp", "Build the web front end (npm ci, npm run build).",
             [(["npm", "ci"], ROOT / "webapp"), (["npm", "run", "build"], ROOT / "webapp")], outputs=["webapp/dist/index.html"], node=True),
        Step("model", "Download the face model buffalo_l and verify its checksums.",
             [py("-m", "cv_experiments.env_check", "--download")], outputs=["var/models/models/buffalo_l/det_10g.onnx"], collection=True, cv=True,
             note="needs the internet once, for the model only; no photo leaves this computer"),
        Step("manifest", "Read the photo folder: one row per photo (id, size, folder, name from the file name).",
             [py("scripts/pipeline/build_manifest.py", "--root", COLLECTION_NAME)], outputs=[PRIV + "/manifest.csv"], collection=True),
        Step("duplicates", "Find copies and near-copies of the same scan (proposals for people to confirm).",
             [py("scripts/pipeline/find_duplicates.py")], outputs=[PRIV + "/dup_candidates.csv"], collection=True, inputs=[PRIV + "/manifest.csv"]),
        Step("detect", "Find faces and compute face embeddings (InsightFace buffalo_l, on this computer).",
             [py("scripts/pipeline/run_detection.py")], outputs=[OUT + "/embeddings.npy", OUT + "/embeddings_index.csv"], collection=True, model=True, cv=True,
             inputs=[PRIV + "/manifest.csv"], heavy="the slow step: about 10-30 minutes on a laptop CPU for 2140 photos; resumable"),
        Step("aliases", "Propose 'same person, different spelling' name pairs (provisional, nobody confirmed them).",
             [py("scripts/pipeline/detect_aliases.py")], outputs=[PRIV + "/person_aliases_auto.csv"], cv=True,
             inputs=[PRIV + "/manifest.csv", OUT + "/embeddings.npy"]),
        Step("leads", "Turn file-name names into a people table (before the name clean-up).",
             [py("scripts/pipeline/normalize_leads.py")], outputs=[PRIV + "/people_leads.csv"], inputs=[PRIV + "/manifest.csv"]),
        Step("links", "Face links and 'looks like' suggestions (proposals only). Report goes to var/, not into docs/.",
             [py("scripts/pipeline/build_links.py", "--report", OUT + "/poc_linking_report.md")],
             outputs=[PRIV + "/face_suggestions.csv", PRIV + "/link_edges.csv", PRIV + "/same_photo_pairs.csv"], cv=True,
             inputs=[OUT + "/embeddings.npy", PRIV + "/people_leads.csv", PRIV + "/dup_candidates.csv"]),
        Step("captions", "Read caption text on the photos with Apple Vision on this Mac (local OCR), link it to faces, list typed names.",
             [py("scripts/pipeline/read_captions.py", "--all", "--build"), py("scripts/pipeline/link_captions.py", "--seed", "0"), py("scripts/pipeline/build_caption_names.py")],
             outputs=[PRIV + "/caption_leads.csv", PRIV + "/caption_names.csv"], collection=True, inputs=[PRIV + "/manifest.csv", OUT + "/detections"],
             heavy="macOS only (needs swiftc). Not needed if you imported the private bundle: it already holds caption_leads.csv and caption_names.csv"),
        Step("name_cleanup", "Name clean-up: rules, then apply the judged names with the safe-apply policy, then structured names.",
             [py("scripts/pipeline/name_cleanup.py", "extract"), py("scripts/pipeline/name_cleanup.py", "stage1"), py("scripts/pipeline/name_cleanup.py", "agree"),
              py("scripts/pipeline/name_cleanup.py", "apply"), py("scripts/pipeline/name_structure.py", "agree"), py("scripts/pipeline/name_structure.py", "apply")],
             outputs=[NC + "/mapping.json", NC + "/applied.csv", NC + "/structured_names.json"], inputs=[PRIV + "/manifest.csv"],
             private=[NC + "/batches/out_00.json", NC + "/pass2/out.json", NC + "/structured_pass1.json", NC + "/pass2/structured_out.json",
                      NC + "/decisions.csv"],
             note="the judged names (batches/out_*.json, structured_pass1.json) are LLM work saved as files; they come from the private bundle. "
                  "Re-run with --redo to prove mapping.json is reproduced from them"),
        Step("leads_clean", "People table from the cleaned names (written next to the others; the original table is not overwritten).",
             [py("scripts/pipeline/normalize_leads.py", "--name-cleanup", NC + "/mapping.json", "--out", NC + "/people_leads_clean.csv",
                 "--album-review", NC + "/album_leads_review_clean.csv")],
             outputs=[NC + "/people_leads_clean.csv"], inputs=[PRIV + "/manifest.csv", NC + "/mapping.json"]),
        Step("albums", "Check the album display names (review_server/data/album_display_names.json, in git) against the folders. Changes nothing.",
             [], inputs=[PRIV + "/manifest.csv"]),
        Step("pilot_pages", "Display copies (max 1600 px) of the 80 face-labelling pilot photos, for the face-labelling section.",
             [py("scripts/pipeline/build_annotation_page.py")], outputs=[OUT + "/annotate/annotate.config.json"], collection=True,
             inputs=[PRIV + "/manifest.csv", OUT + "/detections"], private=[PRIV + "/pilot_v1_frozen.csv", PRIV + "/blind_subset.csv"],
             skip_if=[zip_rel], note="only feeds the review zip: skipped when that finished zip is already there (starter kit made with --with-package)"),
        Step("groups_set", "Choose the 'groups' face-labelling images by a fixed rule and write their display copies.",
             [py("scripts/pipeline/build_groups_set.py")], outputs=[PRIV + "/groups_set.csv"], collection=True,
             inputs=[PRIV + "/manifest.csv", OUT + "/detections", PRIV + "/caption_leads.csv"],
             private=[PRIV + "/pilot_v1_frozen.csv", PRIV + "/blind_subset.csv"]),
        Step("package", "Build the review package (the small first ask + neighbours; blind images stay blind). New file names; never overwrites.",
             [package], outputs=[zip_rel], collection=True, cv=True,
             inputs=[PRIV + "/manifest.csv", OUT + "/embeddings.npy", PRIV + "/face_suggestions.csv", PRIV + "/link_edges.csv",
                     PRIV + "/dup_candidates.csv", PRIV + "/same_photo_pairs.csv", PRIV + "/person_alias_suggestions.csv",
                     PRIV + "/caption_names.csv", PRIV + "/caption_leads.csv", PRIV + "/groups_set.csv", OUT + "/annotate/annotate.config.json",
                     NC + "/people_leads_clean.csv", NC + "/mapping.json"],
             private=[PRIV + "/pilot_v1_frozen.csv", PRIV + "/blind_subset.csv"],
             heavy="a few minutes (thumbnails of all photos)"),
        Step("import", "Import the package into a LOCAL review database (%s). Not the Docker app; never --force." % review_data,
             [([PY, "-m", "review_server", "--data-dir", review_data, "import-package", zip_rel], ROOT)],
             outputs=[review_data + "/review.sqlite3"], web=True, inputs=[zip_rel],
             note="then: create users and serve, see the 'next' lines printed at the end"),
    ]


def exists(rel) -> bool:
    return (ROOT / rel).exists()


def is_done(s: Step) -> bool:
    """The step's outputs are all there, or the finished file it only feeds is there."""
    return (bool(s.outputs) and all(exists(o) for o in s.outputs)) or any(exists(o) for o in s.skip_if)


def will_run(steps, redo=False, explicit=()) -> list:
    """Steps (other than 'check') that would really execute. The model download is only needed when a step that uses the model will run."""
    todo = [s for s in steps if s.name != "check" and (redo or not is_done(s))]
    if not redo and "model" not in explicit and not any(s.model for s in todo):
        todo = [s for s in todo if s.name != "model"]
    return todo


def python_ok() -> bool:
    return sys.version_info >= (3, 10)


def have_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def problems_for(step: Step, redo_names=()) -> list:
    """What blocks this step right now (empty list: it can run)."""
    out = []
    if not python_ok():
        out.append("Python 3.10 or newer is needed; this is %s. On macOS the system python3 is 3.9: use uv (see docs/SETUP.md)." % platform.python_version())
    if step.collection and not COLLECTION.is_dir():
        out.append(NO_COLLECTION)
    if step.model and not MODEL_FILE.exists():
        out.append(NO_MODEL.format(rel=MODEL_FILE.relative_to(ROOT)))
    if step.cv and not all(have_module(m) for m in ("numpy", "cv2", "insightface")):
        out.append('The CV Python packages are missing. Run:  uv pip install -e ".[cv]"')
    if step.web and not all(have_module(m) for m in ("fastapi", "uvicorn", "argon2")):
        out.append('The web Python packages are missing. Run:  uv pip install -e ".[web]"')
    if step.node and not (shutil.which("node") and shutil.which("npm")):
        out.append("node and npm are missing (Node 20.19 or newer; https://nodejs.org or `brew install node`).")
    for rel in step.private:
        if not exists(rel):
            out.append(NO_PRIVATE.format(rel=rel))
    for rel in step.inputs:
        if not exists(rel):
            out.append("Missing input %s: made by an earlier step. Run the earlier steps first (python scripts/run_pipeline.py --list)." % rel)
    return out


def check_everything(steps, todo=None) -> int:
    """The 'check' step: report every prerequisite once, never change anything. Returns the number of hard problems.
    Only what the steps that will really run need is required (todo): after a starter kit import, no model and no CV packages are needed
    for the steps it covers. With nothing done yet, everything is required, as before."""
    bad = 0
    if todo is None:
        todo = [s for s in steps if s.name != "check"]
    need = lambda attr: any(getattr(s, attr) for s in todo)

    def line(ok, what, fix="", needed=True):
        nonlocal bad
        print("   [%s] %s" % ("ok" if ok else ("MISSING" if needed else "not needed"), what))
        if not ok and needed:
            bad += 1
            if fix:
                print("        " + fix.replace("\n", "\n        "))

    line(python_ok(), "Python >= 3.10 (this is %s)" % platform.python_version(), "On macOS use:  uv venv --python 3.11 .venv && source .venv/bin/activate")
    line(bool(shutil.which("node") and shutil.which("npm")), "node + npm (20.19 or newer)", "Only needed to build the web front end (step webapp).", need("node"))
    line(all(have_module(m) for m in ("numpy", "cv2", "insightface")), "CV packages (numpy, opencv, insightface)", 'uv pip install -e ".[cv]"', need("cv"))
    line(all(have_module(m) for m in ("fastapi", "uvicorn", "argon2")), "web packages (fastapi, uvicorn, argon2)", 'uv pip install -e ".[web]"', need("web"))
    line(COLLECTION.is_dir(), "photo folder '%s/'" % COLLECTION_NAME, NO_COLLECTION, need("collection"))
    line(MODEL_FILE.exists(), "face model files (var/models)", NO_MODEL.format(rel=MODEL_FILE.relative_to(ROOT)), need("model"))
    priv_needed = sorted({p for s in todo for p in s.private})
    for rel in priv_needed:
        line(exists(rel), "private file " + rel, NO_PRIVATE.format(rel=rel))
    line(shutil.which("swiftc") is not None, "swiftc (only for local caption OCR, macOS; skip it if you use the private bundle)")
    bad -= 1 if shutil.which("swiftc") is None else 0  # swiftc is optional
    return bad


def check_albums() -> int:
    import csv
    import json
    path = ROOT / "review_server" / "data" / "album_display_names.json"
    try:
        mapping = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        print("   ERROR: cannot read %s: %s" % (path.relative_to(ROOT), e))
        return 1
    with open(ROOT / PRIV / "manifest.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    col = "album" if rows and "album" in rows[0] else None
    albums = {r[col] for r in rows if r.get(col)} if col else set()
    unknown = [k for k in mapping if albums and k not in albums]
    print("   %d display-name entries, %d album folders in the manifest" % (len(mapping), len(albums)))
    for k in unknown:
        print("   WARNING: '%s' is not an album folder name in the manifest" % k)
    return 0


def show(argv, cwd) -> str:
    """A command as a person would type it (the interpreter path is shortened to 'python')."""
    shown = ["python" if k == 0 and a == PY else a for k, a in enumerate(argv)]
    return shlex.join(shown) + ("    (in %s/)" % cwd.relative_to(ROOT) if cwd != ROOT else "")


def run_cmd(argv, cwd) -> int:
    print("   $ " + show(argv, cwd), flush=True)
    return subprocess.run(argv, cwd=str(cwd)).returncode


def unpack_collection(dry: bool) -> None:
    """If only the museum archive (.zip) is in the repository root, check its hash and unpack it here. The archive is only read."""
    zp = ROOT / (COLLECTION_NAME + ".zip")
    if COLLECTION.is_dir() or not zp.is_file():
        return
    import hashlib
    import zipfile
    if dry:
        print("(dry run) would verify and unpack %s into the repository root" % zp.name)
        return
    sha_file = zp.with_name(zp.name + ".sha256")
    if sha_file.is_file():
        want = sha_file.read_text().split()[0]
        h = hashlib.sha256()
        with open(zp, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != want:
            raise SystemExit("The archive's checksum does not match %s. Get the file again; nothing was unpacked." % sha_file.name)
        print("archive checksum ok")
    else:
        print("note: no .sha256 file next to the archive, so its checksum was not checked (expected value: docs/SETUP.md)")
    with zipfile.ZipFile(zp) as z:
        for n in z.namelist():
            t = (ROOT / n).resolve()
            if not str(t).startswith(str(ROOT.resolve()) + "/"):
                raise SystemExit("The archive holds an unsafe path (%s); nothing was unpacked." % n)
        print("unpacking the museum photos into the repository root ...")
        z.extractall(ROOT)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("--list", action="store_true", help="list the steps and exit")
    ap.add_argument("--dry-run", action="store_true", help="print the commands and the state of each step; run nothing")
    ap.add_argument("--from", dest="start", metavar="STEP", help="first step to run")
    ap.add_argument("--to", dest="stop", metavar="STEP", help="last step to run")
    ap.add_argument("--only", nargs="+", metavar="STEP", help="run just these steps")
    ap.add_argument("--redo", action="store_true", help="run selected steps even when their output exists (never deletes anything first)")
    ap.add_argument("--package-date", default=DEFAULT_PACKAGE_DATE, help="label in the package file names (default %(default)s = the current package)")
    ap.add_argument("--review-data", default=REVIEW_DATA, help="data folder of the LOCAL review server to import into (default %(default)s)")
    a = ap.parse_args(argv)

    unpack_collection(a.dry_run or a.list)
    steps = build_steps(a.package_date, a.review_data)
    names = [s.name for s in steps]
    for n in (a.start, a.stop, *(a.only or [])):
        if n and n not in names:
            print("Unknown step '%s'. Steps: %s" % (n, ", ".join(names)), file=sys.stderr)
            return 2

    if a.list:
        for i, s in enumerate(steps, 1):
            print("%2d. %-12s %s" % (i, s.name, s.title))
            if s.outputs:
                print("    makes: " + ", ".join(s.outputs))
            if s.heavy:
                print("    note:  " + s.heavy)
            if s.note:
                print("    note:  " + s.note)
        return 0

    if a.only:
        selected = [s for s in steps if s.name in a.only]
    else:
        i0 = names.index(a.start) if a.start else 0
        i1 = names.index(a.stop) if a.stop else len(steps) - 1
        selected = steps[i0:i1 + 1]

    todo = will_run(selected, a.redo, a.only or [])
    mode = "DRY RUN (nothing is executed)" if a.dry_run else "RUN"
    print("%s: %s" % (mode, " -> ".join(s.name for s in selected)))
    print("Photo folder: %s (read only)\n" % COLLECTION_NAME)
    for n, s in enumerate(selected, 1):
        print("[%d/%d] %s: %s" % (n, len(selected), s.name, s.title))
        if s.name == "check":
            bad = check_everything(selected, todo)
            if bad and not a.dry_run:
                print("\nStopped: fix the MISSING items above, then run again.")
                return 2
            continue
        if not a.redo and is_done(s):
            print("   skip: output already exists (%s). Use --redo to run it again." % (s.outputs[0] if s.outputs and all(exists(o) for o in s.outputs) else s.skip_if[0]))
            continue
        if s not in todo:
            print("   skip: not needed (no step that uses it will run).")
            continue
        blockers = problems_for(s)
        if blockers:
            for b in blockers:
                print("   BLOCKED: " + b)
            if a.dry_run:
                for argv_, cwd in s.cmds:
                    print("   would run: " + show(argv_, cwd))
                continue
            print("\nStopped at step '%s'. Fix the above, then run again (finished steps are skipped)." % s.name)
            return 2
        if s.name == "albums":
            if not a.dry_run and check_albums():
                return 1
            continue
        for argv_, cwd in s.cmds:
            if a.dry_run:
                print("   would run: " + show(argv_, cwd))
            elif run_cmd(argv_, cwd) != 0:
                print("\nSTOPPED: step '%s' failed (command above). Nothing after it was run. Fix it and run again; finished steps are skipped." % s.name)
                return 1
        if not a.dry_run and s.outputs and not all(exists(o) for o in s.outputs):
            print("\nSTOPPED: step '%s' finished but did not make: %s" % (s.name, ", ".join(o for o in s.outputs if not exists(o))))
            return 1
        if not a.dry_run:
            print("   done.")
    print("\n" + ("Dry run finished." if a.dry_run else "Pipeline finished."))
    print("next (local, one computer):")
    print("   REVIEW_ENV=dev REVIEW_INSECURE_COOKIES=1 REVIEW_SECRET_KEY=$(python -c 'import secrets;print(secrets.token_urlsafe(40))') \\")
    print("   python -m review_server --data-dir %s create-admin boss     # then:  ... serve --port 8000   ->  http://127.0.0.1:8000/app/" % a.review_data)
    print("   Docker: docs/DEPLOY.md. Do not run `docker compose down -v` on a stack that holds anyone's answers.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
