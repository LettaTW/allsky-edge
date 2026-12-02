"""Shared helpers: daily human log, JSONL append, time, exposure suffix."""
import datetime as dt
import json
import os
import subprocess


def now_local():
    return dt.datetime.now().astimezone()


def iso(ts):
    return ts.isoformat(timespec="seconds")


def exp_suffix(us):
    """Historical filename suffix: 3 significant digits + power of ten (µs).
    200 -> '2000', 8000000 -> '8004', 100 -> '1000', 50 -> '0500'."""
    s = str(int(us))
    if len(s) < 3:
        return f"{int(us):03d}0"
    return f"{s[:3]}{len(s) - 3}"


class DailyLog:
    """[YYYY-MM-DD HH:MM:SS] [LEVEL] [MODULE] Message  ->  <stream_dir>/logs/allsky_YYYYMMDD.log"""

    def __init__(self, stream_dir, echo=False):
        self.dir = os.path.join(stream_dir, "logs")
        self.echo = echo

    def __call__(self, level, module, msg):
        t = dt.datetime.now()
        line = f"[{t:%Y-%m-%d %H:%M:%S}] [{level}] [{module}] {msg}"
        try:
            os.makedirs(self.dir, exist_ok=True)
            with open(os.path.join(self.dir, f"allsky_{t:%Y%m%d}.log"), "a", encoding="utf-8") as fp:
                fp.write(line + "\n")
        except OSError:
            pass
        if self.echo:
            print(line, flush=True)


def append_jsonl(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as fp:
        fp.write(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n")


def run(cmd, timeout=60):
    """Run a command, return (rc, stdout, stderr); never raises for missing binaries."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return 127, "", f"{cmd[0]}: not found"
    except subprocess.TimeoutExpired:
        return 124, "", f"{cmd[0]}: timeout after {timeout}s"


def ntp_synced():
    rc, out, _ = run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"], timeout=10)
    if rc != 0:
        return None
    return out.strip() == "yes"
