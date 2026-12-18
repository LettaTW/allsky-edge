"""Retention cleanup on the edge (allsky-cleanup.timer, daily).

Deletes, per stream, data older than BUFFER_DAYS judged by the *directory/file name date*
(not mtime): <YYYYMM>/<DD>/ day folders, logs/allsky_YYYYMMDD.log and
_station/telemetry/telemetry_YYYYMMDD.jsonl. `_station/site.yaml` and its history are never touched.
"""
import datetime as dt
import glob
import os
import re
import shutil

from .config import Config
from .util import DailyLog


def _older(d, cutoff):
    return d < cutoff


def clean_stream(stream_dir, cutoff, log, dry=False):
    removed = []
    for month in glob.glob(os.path.join(stream_dir, "[0-9]" * 6)):
        ym = os.path.basename(month)
        for day in glob.glob(os.path.join(month, "[0-9][0-9]")):
            try:
                d = dt.date(int(ym[:4]), int(ym[4:]), int(os.path.basename(day)))
            except ValueError:
                continue
            if _older(d, cutoff):
                removed.append(day)
                if not dry:
                    shutil.rmtree(day, ignore_errors=True)
        if not dry and os.path.isdir(month) and not os.listdir(month):
            os.rmdir(month)
    pats = [(os.path.join(stream_dir, "logs", "allsky_*.log"), r"allsky_(\d{8})\.log$"),
            (os.path.join(stream_dir, "_station", "telemetry", "telemetry_*.jsonl"),
             r"telemetry_(\d{8})\.jsonl$")]
    for pat, rx in pats:
        for f in glob.glob(pat):
            m = re.search(rx, f)
            if not m:
                continue
            try:
                d = dt.datetime.strptime(m.group(1), "%Y%m%d").date()
            except ValueError:
                continue
            if _older(d, cutoff):
                removed.append(f)
                if not dry:
                    os.remove(f)
    return removed


def main(args=None):
    cfg = Config()
    days = cfg.getint("BUFFER_DAYS", 7)
    if days <= 0:
        refresh_site_yaml(cfg)
        return 0   # retention disabled: keep everything
    cutoff = dt.date.today() - dt.timedelta(days=days)
    dry = bool(args and getattr(args, "dry_run", False))
    for n in cfg.cameras:
        sd = cfg.stream_dir(n)
        log = DailyLog(sd, echo=bool(args and getattr(args, "verbose", False)))
        log("INFO", "CLEANUP", f"Starting data retention cleanup (Retention: {days} days, cutoff < {cutoff}).")
        removed = clean_stream(sd, cutoff, log, dry)
        log("INFO", "CLEANUP", f"{'Would remove' if dry else 'Removed'} {len(removed)} item(s).")
        if dry:
            for r in removed:
                print(r)
    if not dry:
        refresh_site_yaml(cfg)
    return 0


def refresh_site_yaml(cfg, log=None):
    """Daily (and at monitor start): rewrite site.yaml so OS / package / hardware changes reach the
    server. A new site_history entry only appears when the content really changed."""
    try:
        from .station import write_site_yaml
        write_site_yaml(cfg, verbose=False)
    except Exception as e:  # never break cleanup / monitoring over the description file
        if log:
            log("WARN", "SYSTEM", f"site.yaml refresh failed: {type(e).__name__}: {e}")
