#!/usr/bin/env python
"""Pack the cleaned-up names and the people's decisions into ONE private zip (explicit step; never automatic, never committed).

  python scripts/owner/export_private_bundle.py                       -> var/outputs/private-bundle-<date>.zip  (text/data files only, no photos)
  python scripts/owner/export_private_bundle.py --with-package [--package var/outputs/museum-review-small-nb-20261116d.zip]
        also adds the built review package. That zip holds small THUMBNAILS of museum photographs: you are asked to confirm.

  python scripts/owner/export_private_bundle.py --starter-kit [--with-package]
        STARTER KIT: also the derived data of the slow steps (manifest, face boxes, face embeddings, links, aliases ...), so a teammate can skip
        them. Names, face boxes and face numbers: PRIVATE. No photos, no model, no database, no answers, no .env.

PRIVATE: museum data, share only with the project team over a private channel, never GitHub. See docs/SHARING.md.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import private_bundle as B  # noqa: E402

DEFAULT_PACKAGE = ROOT / "var" / "outputs" / "museum-review-small-nb-20261116d.zip"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], epilog=B.LABEL)
    ap.add_argument("--out", help="bundle file to write (default var/outputs/private-bundle-<UTC date and time>.zip); never overwritten")
    ap.add_argument("--with-package", action="store_true", help="also include the built review package (it contains photo thumbnails)")
    ap.add_argument("--package", default=str(DEFAULT_PACKAGE), help="the package zip for --with-package (default %(default)s)")
    ap.add_argument("--starter-kit", action="store_true", help="also include the derived data of detection and the other slow steps (see docs/SHARING.md)")
    ap.add_argument("--yes", action="store_true", help="do not ask to confirm --with-package")
    ap.add_argument("--root", default=str(ROOT), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    root = Path(a.root)
    out = Path(a.out) if a.out else root / "var" / "outputs" / (("starter-kit-%s.zip" if a.starter_kit else "private-bundle-%s.zip") % time.strftime("%Y%m%d-%H%M%S", time.gmtime()))
    package = None
    if a.with_package:
        package = Path(a.package)
        print("WARNING: the review package contains small thumbnails of museum photographs. Only send it to people who are already allowed to see the collection.")
        if not a.yes and input("Type 'yes' to include %s: " % package.name).strip().lower() != "yes":
            print("Cancelled; nothing written.")
            return 1
    try:
        m = B.build_bundle(out, root=root, package=package, starter_kit=a.starter_kit)
    except B.BundleError as e:
        print("error: %s" % e, file=sys.stderr)
        return 2
    total = sum(e["bytes"] for e in m["files"])
    print("wrote %s  (%d files, %.1f MB unpacked)" % (out, len(m["files"]), total / 1e6))
    for e in m["files"]:
        print("  %-9s %s  %s" % (e["kind"], e["sha256"][:12], e["path"]))
    print("\n" + B.LABEL)
    if a.starter_kit:
        print(B.KIT_NOTICE)
        print("Only named teammates, on a Northeastern drive, with the museum's / instructor's permission. Never GitHub. The museum photo archive is sent separately.")
    print("Send it over a private channel. The receiver runs:  python scripts/owner/import_private_bundle.py <file>")
    print("Tip: tell them this value so they can compare:  shasum -a 256 '%s'" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
