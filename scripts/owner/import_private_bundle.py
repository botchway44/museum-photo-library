#!/usr/bin/env python
"""Unpack a private bundle (made by scripts/owner/export_private_bundle.py) into data/private/ after checking every file's sha256.

  python scripts/owner/import_private_bundle.py <bundle.zip>              verify, then unpack; refuses if a target file already exists
  python scripts/owner/import_private_bundle.py <bundle.zip> --verify-only   only check the hashes and list the files
  python scripts/owner/import_private_bundle.py <bundle.zip> --force      replace existing files (old ones are moved aside, not deleted)
  python scripts/owner/import_private_bundle.py <bundle.zip> --no-package skip the review package even if the bundle has one

Writes only under data/private/ (and var/outputs/*.zip for a package). Never touches the museum photo folder, Docker or any database.
PRIVATE: museum data, share only with the project team over a private channel, never GitHub.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import private_bundle as B  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], epilog=B.LABEL)
    ap.add_argument("bundle")
    ap.add_argument("--force", action="store_true", help="replace existing files (moved to data/private/_replaced_by_import_<time>/)")
    ap.add_argument("--verify-only", action="store_true")
    ap.add_argument("--no-package", action="store_true")
    ap.add_argument("--root", default=str(ROOT), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    try:
        if a.verify_only:
            m = B.verify_bundle(Path(a.bundle))
            print("OK: all %d files match their sha256." % len(m["files"]))
            print(m["label"])
            for e in m["files"]:
                print("  %-9s %s" % (e["kind"], e["path"]))
            return 0
        r = B.import_bundle(Path(a.bundle), root=Path(a.root), force=a.force, with_package=not a.no_package)
    except B.BundleError as e:
        print("error: %s" % e, file=sys.stderr)
        return 2
    print("verified and unpacked %d files into %s" % (len(r["written"]), a.root))
    if r["moved"]:
        print("replaced %d existing files (old versions moved to data/private/_replaced_by_import_*/)" % len(r["moved"]))
    if r["skipped"]:
        print("skipped: " + ", ".join(r["skipped"]))
    if r["manifest"].get("contains_photo_thumbnails") and not a.no_package:
        print("this bundle held a review package (small photo thumbnails): keep it private")
    print(B.LABEL)
    if r["manifest"].get("starter_kit"):
        print(B.KIT_NOTICE)
    if B.KIT_GUIDE in r["written"]:
        print("picture guide for new reviewers (real screenshots, PRIVATE): %s" % (Path(a.root) / B.KIT_GUIDE))
    print("next: python scripts/run_pipeline.py --list     (steps whose outputs now exist are skipped)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
