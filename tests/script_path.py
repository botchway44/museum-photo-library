"""Where a script lives: scripts/<group>/<name>.py (groups: pipeline, analysis, owner, experiments) or scripts/<name>.py."""
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def script_path(name):
    """Path of scripts/<group>/<name> (name with or without .py/.sh); raises if it is not found."""
    if "." not in name:
        name += ".py"
    hits = sorted(SCRIPTS.glob(name)) + sorted(SCRIPTS.glob("*/" + name))
    if not hits:
        raise FileNotFoundError("no script named " + name)
    return hits[0]
