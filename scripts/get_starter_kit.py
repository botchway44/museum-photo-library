"""Get the starter kit and set everything up: find it (or open the download page and wait for it), check it, import it, run the pipeline.

  python scripts/get_starter_kit.py            # the whole thing
  python scripts/get_starter_kit.py KIT.zip    # you already have the file somewhere
  python scripts/get_starter_kit.py --no-run   # stop after the import

The kit is private museum data from the team's drive (the link is below, access is by invitation). A browser sign-in is needed, so the script
cannot download it for you: it opens the page, you press Download, and it picks the file up from your Downloads folder by itself.
"""
from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KIT_NAME = "starter-kit-20261202.zip"
KIT_SHA256 = "818d26cdffc9f380c96ad02dabee4c989a12527c4297353073575274f5026042"
DRIVE_LINK = "https://drive.google.com/file/d/17sU7Nk4tDCEGEZXviB_8fIHgaXJgF1-7/view?usp=sharing"
SEARCH = [ROOT, Path.home() / "Downloads", Path.cwd()]


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def find_kit() -> Path | None:
    for d in SEARCH:
        p = d / KIT_NAME
        if p.is_file():
            return p
    return None


def finished(p: Path) -> bool:
    """A download in progress changes size; wait until two looks, two seconds apart, agree."""
    a = p.stat().st_size
    time.sleep(2)
    return p.exists() and p.stat().st_size == a and a > 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("kit", nargs="?", help="path to the kit zip if you already have it")
    ap.add_argument("--no-run", action="store_true", help="stop after importing the kit (do not run the pipeline)")
    ap.add_argument("--wait-minutes", type=int, default=30)
    a = ap.parse_args(argv)

    kit = Path(a.kit).expanduser() if a.kit else find_kit()
    if kit is None:
        print("The starter kit is not on this computer yet.\n")
        print("  1. A page is opening in your browser. Sign in with the account the team shared it with.")
        print("  2. Click Download (the arrow at the top right). Keep the name %s." % KIT_NAME)
        print("  3. Come back here. I will notice the file by myself (looking in the repository folder and in Downloads).\n")
        print("  If the page does not open, use this link: " + DRIVE_LINK + "\n")
        webbrowser.open(DRIVE_LINK)
        end = time.time() + a.wait_minutes * 60
        while time.time() < end and kit is None:
            time.sleep(3)
            p = find_kit()
            if p is not None and finished(p):
                kit = p
        if kit is None:
            print("Gave up waiting after %d minutes. Download the kit, then run this again (or: just start path/to/%s)." % (a.wait_minutes, KIT_NAME), file=sys.stderr)
            return 2
    if not kit.is_file():
        print("Not found: %s" % kit, file=sys.stderr)
        return 2

    print("Found the kit: %s\nChecking that it downloaded whole ..." % kit)
    got = sha256(kit)
    if got != KIT_SHA256:
        print("The file does not match the expected checksum (a new kit, or a broken download).\n  expected %s\n  got      %s" % (KIT_SHA256, got), file=sys.stderr)
        print("Download it again. If the team sent you a newer kit, ask them for its checksum and pass --force-checksum is NOT available: edit KIT_SHA256 in this script.", file=sys.stderr)
        return 3
    print("Checksum ok.")

    if (ROOT / "data" / "private" / "name_cleanup" / "mapping.json").exists():
        print("The kit is already imported here (data/private/ has its files), so I skip the import. To replace those files use:\n  python scripts/owner/import_private_bundle.py %s --force" % kit)
        r = subprocess.CompletedProcess([], 0)
    else:
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "owner" / "import_private_bundle.py"), str(kit)], cwd=ROOT)
    if r.returncode != 0:
        print("\nThe import stopped (see above). If it says files already exist, the kit is probably imported already: run the next step directly:\n  python scripts/run_pipeline.py", file=sys.stderr)
        return r.returncode
    if a.no_run:
        print("\nImported. Next:  python scripts/run_pipeline.py")
        return 0
    print("\nKit imported. Running the pipeline (steps already covered by the kit are skipped) ...\n")
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "run_pipeline.py")], cwd=ROOT).returncode


if __name__ == "__main__":
    sys.exit(main())
