"""allsky-edge command line.

  allsky-edge capture   [-v]          one capture cycle (systemd timer)
  allsky-edge monitor   [-v] [--once] station monitor loop (systemd service)
  allsky-edge cleanup   [-v] [--dry-run]
  allsky-edge site-info                write _station/site.yaml
  allsky-edge calibrate                estimate thr_black from buffered frames (enables culling)
  allsky-edge set-thr   --thr VALUE | --remove   set / remove thr_black manually
  allsky-edge status                   config / services / calibration overview
  allsky-edge update    [--check] [-y] [--packages]   update from GitHub, re-run install.sh
  allsky-edge version
"""
import argparse
import csv
import glob
import json
import os
import sys

from . import version
from .config import CALIB_PATH, CONF_PATH, Config
from .util import run


def cmd_capture(a):
    from .capture import main
    return main(a)


def cmd_monitor(a):
    from .monitor import main
    return main(a)


def cmd_cleanup(a):
    from .cleanup import main
    return main(a)


def cmd_site_info(a):
    from .station import main
    return main(a)


def _calib_rows():
    if not os.path.exists(CALIB_PATH):
        return {}
    with open(CALIB_PATH, newline="") as fp:
        return {r["site"]: r for r in csv.DictReader(fp)}


def _write_calib(rows):
    os.makedirs(os.path.dirname(CALIB_PATH), exist_ok=True)
    with open(CALIB_PATH, "w", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=["site", "n", "n_dark", "read_noise", "factor", "thr_black"])
        w.writeheader()
        for k in sorted(rows):
            w.writerow({f: rows[k].get(f, "") for f in w.fieldnames})


def _stream_calibrate(cmd, timeout):
    """Run the cull container and pass its output through line by line (it used to be printed only at
    the end, so a run of several minutes looked stuck). Progress lines `  k/N` get elapsed time + ETA."""
    import re
    import subprocess
    import threading
    import time
    t0 = time.monotonic()
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    except FileNotFoundError:
        print(f"ERROR: {cmd[0]}: not found")
        return 127
    killer = threading.Timer(timeout, p.kill)
    killer.start()
    try:
        for line in p.stdout:
            line = line.rstrip("\n")
            m = re.match(r"^\s*(\d+)/(\d+)\s*$", line)
            if m and int(m.group(1)) > 0:
                k, total, el = int(m.group(1)), int(m.group(2)), time.monotonic() - t0
                eta = el / k * (total - k)
                line = f"{line}   {el / 60:.1f} min elapsed, about {eta / 60:.1f} min left"
            print(line, flush=True)
        rc = p.wait()
    except KeyboardInterrupt:                  # docker got the same Ctrl+C and stops the container
        p.wait()
        print("\nCancelled; camera_calib.csv is unchanged.")
        return 130
    finally:
        killer.cancel()
    if rc != 0 and time.monotonic() - t0 >= timeout:
        print(f"ERROR: calibrate did not finish within {timeout // 60} min")
    return rc


def cmd_calibrate(a):
    cfg = Config()
    stream, sdir = cfg.stream(a.camera), cfg.stream_dir(a.camera)
    n = len(glob.glob(os.path.join(sdir, "*", "*", "AllSkyImage", "*", "*.dng")))
    print(f"{stream}: {n} buffered DNG(s) in {sdir}")
    if n < 50:
        print("Too few frames. Let the station run >= 2 nights before calibrating.")
        return 1
    os.makedirs(os.path.dirname(CALIB_PATH), exist_ok=True)
    if not os.path.exists(CALIB_PATH):
        _write_calib({})
    cmd = ["docker", "run", "--rm", "--network", "none", "--user", f"{os.getuid()}:{os.getgid()}",
           "-e", "PYTHONUNBUFFERED=1",
           "-v", f"{sdir}:/data:ro", "-v", f"{os.path.dirname(CALIB_PATH)}:/calib",
           cfg.get("CULL_IMAGE"), "calibrate", "/data", "--site", stream,
           "--n", str(a.n), "--workers", "2", "--out", "/calib/camera_calib.csv"]
    print(f"Measuring {min(a.n, n)} randomly chosen DNG(s) with 2 workers; a Pi 4 needs about "
          f"{max(1, round(min(a.n, n) / 60))} min or more. Progress every 20 frames; Ctrl+C is safe "
          "(nothing is written until the end).", flush=True)
    rc = _stream_calibrate(cmd, timeout=3600)
    if rc == 0:
        row = _calib_rows().get(stream, {})
        if row and (row.get("n_dark") in (None, "") or int(row["n_dark"]) < 5):
            print("WARNING: fewer than 5 dark frames sampled; culling stays risky. Removing entry.")
            rows = _calib_rows()
            rows.pop(stream, None)
            _write_calib(rows)
            return 1
        from .station import write_site_yaml
        write_site_yaml(cfg, verbose=False)
        print(f"Culling is now ACTIVE for {stream} (thr_black={row.get('thr_black')}).")
    return rc


def cmd_set_thr(a):
    cfg = Config()
    stream = cfg.stream(a.camera)
    rows = _calib_rows()
    if a.remove:
        rows.pop(stream, None)
        print(f"Removed calibration for {stream}; culling disabled for this camera.")
    else:
        rows[stream] = dict(site=stream, n="", n_dark="", read_noise=f"{a.thr / 1.6:.1f}",
                            factor="1.6", thr_black=f"{a.thr:.1f}")
        print(f"{stream}: thr_black={a.thr:.1f} (manual). Culling ACTIVE.")
    _write_calib(rows)
    from .station import write_site_yaml
    write_site_yaml(cfg, verbose=False)
    return 0


def cmd_status(a):
    cfg = Config()
    print(f"allsky-edge {version()}")
    print(f"config      : {CONF_PATH} ({'ok' if os.path.exists(CONF_PATH) else 'MISSING'})")
    for e in cfg.validate():
        print(f"  ! {e}")
    print(f"site_id     : {cfg.site_id}")
    print(f"data root   : {cfg.get('DATA_ROOT')}")
    calib = _calib_rows()
    for n in cfg.cameras:
        s = cfg.stream(n)
        thr = calib.get(s, {}).get("thr_black")
        print(f"camera {n}    : {s}  exposures={cfg.cam(n, 'EXPOSURES')}  "
              f"cull={'ACTIVE thr=' + thr if thr and cfg.getbool('CULL_ENABLED') else ('off' if not cfg.getbool('CULL_ENABLED') else 'UNCALIBRATED (mark only)')}")
        days = sorted(glob.glob(os.path.join(cfg.stream_dir(n), "*", "*", "frames_*.jsonl")))
        if days:
            with open(days[-1]) as fp:
                last = fp.readlines()[-2:]
            for line in last:
                r = json.loads(line)
                print(f"   last      {r.get('ts_local')} {r.get('exposure_class')} "
                      f"{r.get('capture_status')} {r.get('cull_label', '')}")
    for unit in ("allsky-capture.timer", "allsky-monitor.service", "allsky-cleanup.timer"):
        rc, out, _ = run(["systemctl", "is-active", unit], timeout=5)
        print(f"{unit:24s}: {out.strip() or '?'}")
    return 0


def build_parser():
    p = argparse.ArgumentParser(prog="allsky-edge")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("capture"); s.add_argument("-v", "--verbose", action="store_true"); s.set_defaults(func=cmd_capture)
    s = sub.add_parser("monitor"); s.add_argument("-v", "--verbose", action="store_true")
    s.add_argument("--once", action="store_true", help="sample all sensors once and print"); s.set_defaults(func=cmd_monitor)
    s = sub.add_parser("cleanup"); s.add_argument("-v", "--verbose", action="store_true")
    s.add_argument("--dry-run", action="store_true"); s.set_defaults(func=cmd_cleanup)
    s = sub.add_parser("site-info"); s.set_defaults(func=cmd_site_info)
    s = sub.add_parser("calibrate"); s.add_argument("--camera", type=int, default=1)
    s.add_argument("--n", type=int, default=200); s.set_defaults(func=cmd_calibrate)
    s = sub.add_parser("set-thr"); s.add_argument("--camera", type=int, default=1)
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--thr", type=float); g.add_argument("--remove", action="store_true")
    s.set_defaults(func=cmd_set_thr)
    s = sub.add_parser("syncthing-setup", help="pair with the receiving server + create/share stream folders")
    s.add_argument("--print-id", action="store_true")
    s.set_defaults(func=lambda a: __import__("allsky_edge.stsetup", fromlist=["main"]).main(
        ["--print-id"] if a.print_id else []))
    s = sub.add_parser("update", help="update allsky-edge from GitHub and re-apply it")
    s.add_argument("--check", action="store_true", help="only report (exit 10 = update available)")
    s.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    s.add_argument("--packages", action="store_true", help="also install new system packages")
    s.add_argument("--wait", type=int, default=900, help="max seconds to wait for a running capture")
    s.set_defaults(func=lambda a: __import__("allsky_edge.update", fromlist=["main"]).main(a))
    s = sub.add_parser("status"); s.set_defaults(func=cmd_status)
    s = sub.add_parser("version"); s.set_defaults(func=lambda a: print(version()) or 0)
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    return a.func(a) or 0


if __name__ == "__main__":
    sys.exit(main())
