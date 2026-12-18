"""allsky-edge update: pull the newest code from GitHub and re-apply it.

  allsky-edge update              show what changes, update, re-run install.sh (restarts services)
  allsky-edge update --check      only report; exit 0 = up to date, 10 = update available, 1 = error
  allsky-edge update --yes        do not ask for confirmation
  allsky-edge update --packages   also install new system packages (install.sh without --skip-packages)

Safety:
- site.conf lives outside the repo and is never touched; install.sh keeps every answer
- refuses when tracked files in the repo were edited, or local commits are not on GitHub
- fast-forward only
- the allsky-cull image is pulled first (slow, needs no lock)
- waits for a running capture to finish and holds the capture lock while switching code
- if install.sh fails, rolls back to the previous commit and re-runs install.sh
- the result is written to the station log (logs/allsky_YYYYMMDD.log, module UPDATE);
  the new version reaches the server through site.yaml (software.edge_version) and frames rows
"""
import fcntl
import os
import shlex
import subprocess
import sys
import time

from . import REPO_DIR, version
from .config import Config
from .util import DailyLog, run

EXIT_AVAILABLE = 10


class UpdateError(Exception):
    pass


def _git(*args, timeout=60):
    rc, out, err = run(["git", "-C", REPO_DIR, *args], timeout=timeout)
    if rc != 0:
        raise UpdateError(f"git {' '.join(args)}: {(err or out).strip()}")
    return out.strip()


def state(fetch=True):
    if not os.path.isdir(os.path.join(REPO_DIR, ".git")):
        raise UpdateError(f"{REPO_DIR} is not a git clone; reinstall with 'git clone' (see the manual)")
    try:
        upstream = _git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    except UpdateError:
        raise UpdateError("the current branch has no upstream; run: "
                          f"git -C {REPO_DIR} branch --set-upstream-to=origin/main")
    if fetch:
        try:
            _git("fetch", "--quiet", upstream.split("/", 1)[0], timeout=180)
        except UpdateError as e:
            raise UpdateError(f"cannot reach the update server ({e})")
    behind = int(_git("rev-list", "--count", "HEAD..@{u}"))
    rc, new_ver, _ = run(["git", "-C", REPO_DIR, "show", "@{u}:VERSION"], timeout=20)
    return {
        "upstream": upstream,
        "head": _git("rev-parse", "HEAD"),
        "up": _git("rev-parse", "@{u}"),
        "behind": behind,
        "ahead": int(_git("rev-list", "--count", "@{u}..HEAD")),
        "dirty": _git("status", "--porcelain", "--untracked-files=no"),
        "log": _git("log", "--oneline", "--no-decorate", "HEAD..@{u}") if behind else "",
        "new_version": new_ver.strip() if rc == 0 else "?",
    }


def _install_cmd(packages):
    override = os.environ.get("ALLSKY_UPDATE_INSTALL")      # tests only
    if override:
        return shlex.split(override)
    return [os.path.join(REPO_DIR, "install.sh"), "--non-interactive"] + ([] if packages else ["--skip-packages"])


def _pull_cull_image(cfg):
    """Pull the cull image. Returns None on success (or nothing to pull), else a short reason.
    Right after the first install the login shell is not in the docker group yet, so plain
    `docker` is denied; then sudo is used, and on a terminal sudo may ask for the password
    (`sudo -n` alone failed silently on a station that needs one)."""
    img = cfg.get("CULL_IMAGE")
    if not cfg.getbool("CULL_ENABLED") or not img:
        return None
    print(f"- pulling {img}", flush=True)
    rc, out, err = run(["docker", "pull", "-q", img], timeout=1800)
    if rc != 0 and "permission denied" in (out + err).lower():
        sudo = ["sudo"] if sys.stdin.isatty() else ["sudo", "-n"]
        rc, out, err = run(sudo + ["docker", "pull", "-q", img], timeout=1800)
    if rc != 0:
        reason = (err or out).strip().splitlines()[-1:] or ["?"]
        print(f"  WARNING: pull failed, keeping the current image ({reason[0][:200]})")
        return reason[0][:200]
    return None


def _capture_lock(cfg, wait_s):
    """Hold the capture lock so no capture runs while the code changes. None = timed out."""
    d = cfg.get("STAGING_ROOT")
    os.makedirs(d, exist_ok=True)
    fp = open(os.path.join(d, ".capture.lock"), "w")
    deadline = time.monotonic() + wait_s
    said = False
    while True:
        try:
            fcntl.flock(fp, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fp
        except BlockingIOError:
            if time.monotonic() >= deadline:
                fp.close()
                return None
            if not said:
                print("- a capture is running; waiting for it to finish ...", flush=True)
                said = True
            time.sleep(2)


def main(a):
    if not a.check and os.geteuid() == 0:
        print("ERROR: run as the station user (not root/sudo); sudo is used when needed.")
        return 1
    cur = version()
    try:
        s = state()
    except UpdateError as e:
        print(f"ERROR: {e}")
        return 1

    print(f"installed : {cur}")
    print(f"available : {s['new_version']}+{s['up'][:7]}  ({s['upstream']})")
    if s["behind"] == 0:
        extra = f" ({s['ahead']} local commit(s) not on {s['upstream']})" if s["ahead"] else ""
        print("Up to date." + extra)
        return 0
    print(f"{s['behind']} new commit(s):")
    for line in s["log"].splitlines():
        print(f"  {line}")
    if s["ahead"]:
        print(f"ERROR: {s['ahead']} local commit(s) are not on {s['upstream']}; cannot fast-forward.\n"
              f"  Inspect: git -C {REPO_DIR} log {s['upstream']}..HEAD")
        return 1
    if s["dirty"]:
        print("ERROR: files in the program folder were edited (site.conf is not affected):")
        for line in s["dirty"].splitlines():
            print(f"  {line}")
        print(f"  Keep a copy and discard the edits:  git -C {REPO_DIR} stash")
        return 1
    if a.check:
        print("Update available. Run: allsky-edge update")
        return EXIT_AVAILABLE

    if not a.yes and sys.stdin.isatty():
        if input("Update now? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Cancelled.")
            return 1

    cfg = Config()
    log = DailyLog(cfg.stream_dir(1)) if not cfg.validate() else (lambda *x: None)
    pull_failed = _pull_cull_image(cfg)

    lock = _capture_lock(cfg, a.wait)
    if lock is None:
        print(f"ERROR: the capture did not finish within {a.wait} s; nothing changed. Try again later.")
        return 1
    old = s["head"]
    cmd = _install_cmd(a.packages)
    try:
        print(f"- switching code {old[:7]} -> {s['up'][:7]}")
        _git("merge", "--ff-only", "--quiet", "@{u}")
        print(f"- running {' '.join(os.path.basename(c) if i == 0 else c for i, c in enumerate(cmd))}", flush=True)
        rc = subprocess.call(cmd, cwd=REPO_DIR)
        if rc != 0:
            print(f"ERROR: install.sh failed (exit {rc}); rolling back to {old[:7]}", flush=True)
            _git("reset", "--hard", "--quiet", old)
            rc2 = subprocess.call(cmd, cwd=REPO_DIR)
            msg = f"update to {s['new_version']}+{s['up'][:7]} failed (install.sh exit {rc}); rolled back to {cur}"
            if rc2 != 0:
                msg += f"; re-running install.sh on the old version also failed (exit {rc2})"
                print(f"ERROR: re-running install.sh on {old[:7]} failed too. Run ./install.sh by hand.")
            log("ERROR", "UPDATE", msg)
            return 1
    except UpdateError as e:
        print(f"ERROR: {e}")
        log("ERROR", "UPDATE", f"update failed: {e}")
        return 1
    finally:
        lock.close()

    new = version()
    print(f"Updated: {cur} -> {new}")
    log("INFO", "UPDATE", f"allsky-edge {cur} -> {new}")
    _report_services(log)
    if pull_failed:                              # repeated here: the first warning scrolls away under install.sh
        img = cfg.get("CULL_IMAGE")
        print(f"WARNING: the cull image was NOT updated ({pull_failed}).\n"
              f"  Fix:  sudo docker pull {img} && allsky-edge site-info")
        log("WARN", "UPDATE", f"cull image not updated: {pull_failed}")
    return 0


SERVICES = ("allsky-capture.timer", "allsky-monitor.service", "allsky-cleanup.timer")


def _report_services(log):
    """After install.sh restarted everything: show that the station is running again."""
    rc, _, _ = run(["systemctl", "--version"], timeout=5)
    if rc != 0:
        return                                   # no systemd (tests, non-Pi hosts)
    down = []
    for unit in SERVICES:
        _, out, _ = run(["systemctl", "is-active", unit], timeout=5)
        st = out.strip() or "?"
        print(f"  {unit:24s}: {st}")
        if st != "active":
            down.append(f"{unit}={st}")
    if down:
        print("WARNING: not running: " + ", ".join(down) + "  (check: journalctl -u <unit> -n 50)")
        log("WARN", "UPDATE", "after update not running: " + ", ".join(down))
