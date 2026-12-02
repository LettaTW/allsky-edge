"""allsky-edge: capture, cull, monitor and sync tooling for AllSky edge stations (Raspberry Pi)."""
import os
import subprocess

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def version():
    """'<VERSION>+<git short hash>' (git part omitted when unavailable)."""
    try:
        with open(os.path.join(REPO_DIR, "VERSION")) as fp:
            v = fp.read().strip()
    except OSError:
        v = "0.0.0"
    try:
        h = subprocess.run(["git", "-C", REPO_DIR, "rev-parse", "--short", "HEAD"],
                           capture_output=True, text=True, timeout=5).stdout.strip()
        if h:
            v += "+" + h
    except (OSError, subprocess.SubprocessError):
        pass
    return v
