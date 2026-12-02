"""Demo server with SYNTHETIC data: no museum photos, no model, no network.

Builds a made-up review package (drawn faces, invented names) in a temporary folder, imports it into a throw-away database, creates a demo
admin and two demo reviewers with printed passwords, and serves the real web app at http://127.0.0.1:<port>/app/. Ctrl-C stops it and deletes
everything it made. It never touches var/, data/private/ or any running Docker stack.

  .venv/bin/python scripts/demo_server.py [--port 8770] [--seconds 3600]

Needs the web extras (`uv pip install -e ".[web]"`) and the built front end (`cd webapp && npm ci && npm run build`).
"""
from __future__ import annotations

import argparse
import signal
import socket
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))


def port_is_free(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--seconds", type=int, default=3600, help="stop by itself after this long (default one hour)")
    args = ap.parse_args(argv)

    if not (ROOT / "webapp" / "dist" / "index.html").exists():
        print("The web front end is not built yet. Run:  cd webapp && npm ci && npm run build   (needs Node 20.19 or newer)", file=sys.stderr)
        return 2
    if not port_is_free(args.port):
        print("Port %d is already in use. Pick another one:  --port %d" % (args.port, args.port + 1), file=sys.stderr)
        return 2
    try:
        import fastapi  # noqa: F401
        import PIL  # noqa: F401
        import webapp_rig
    except ImportError as e:
        print('A Python package is missing (%s). Run:  uv pip install -e ".[web]"' % e, file=sys.stderr)
        return 2

    webapp_rig.free_port = lambda: args.port  # the rig asks for a free port; we want the chosen one
    rig = webapp_rig.Rig().start()
    print("=" * 70)
    print("DEMO with made-up data (no museum photos). Open: %s/app/" % rig.base)
    print("  reviewer   user: review1   password: %s" % rig.pw["r1"])
    print("  reviewer   user: review2   password: %s" % rig.pw["r2"])
    print("  admin      user: boss      password: %s" % rig.pw["admin"])
    print("(The app asks you to choose a new password at the first sign-in; any 12+ character password works.)")
    print("Everything is deleted when you press Ctrl-C (or after %d s)." % args.seconds)
    print("=" * 70, flush=True)
    def stop(*_):
        raise KeyboardInterrupt  # SIGTERM and SIGINT both end in the clean-up below

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        time.sleep(args.seconds)
    except KeyboardInterrupt:
        pass
    finally:
        rig.stop()
        print("demo stopped, temporary data deleted")
    return 0


if __name__ == "__main__":
    sys.exit(main())
