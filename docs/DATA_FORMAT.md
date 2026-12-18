# Data format

Everything an edge station produces lives in its Syncthing folder(s) and, when sync is enabled, is mirrored to the
receiving server. All JSON timestamps are ISO 8601 with UTC offset (e.g. `2026-12-02T10:30:00+08:00`).

## Naming

| Term | Rule | Example |
|------|------|---------|
| `site_id` | `allsky` + station number + location code | `allsky05abcd` |
| unit ID / `camera_id` | `site_id` + `-NN` (n-th unit = Pi + camera at the location; increases on replacement). Also the hostname and data folder name. Legacy stations: no suffix | `allsky05abcd-01`, `allsky02ncyuls` |
| frame file | `<YYYYMMDDhhmmss>_<suffix>.{dng,jpg,png}` (local time) | `20261202103000_8004.dng` |
| suffix | exposure µs: first 3 significant digits + power of ten | 200 µs → `2000`, 8 s → `8004` |
| `frame_id` | `<camera_id>/<YYYYMMDDhhmmss>_<suffix>` | `allsky05abcd-01/20261202103000_8004` |

## Layout

```
<unit ID>/
  YYYYMM/DD/
    AllSkyImage/<class>/<frame>.dng + .jpg|.png      kept frames (class: S, L, ...)
    AllSkyImage/culled/<class>/<frame>_thumb.png     thumbnails of deleted junk frames
    frames_YYYYMMDD.jsonl                            one row per frame (incl. deleted / failed)
  logs/allsky_YYYYMMDD.log                           human log
  _station/                                          unit / site description
    site.yaml, site_history/site_<ts>.yaml           station description + history
    camera_calib.csv                                 cull thresholds in use
    telemetry/telemetry_YYYYMMDD.jsonl               monitoring readings
```

## `frames_YYYYMMDD.jsonl`

One JSON object per frame and line.

| Field | Type | Meaning |
|-------|------|---------|
| `frame_id` | str | unique id (see above) |
| `camera_id` | str | unit ID |
| `ts_local` | str | capture time (from file name) |
| `exposure_class` | str | `S`, `L`, … |
| `exposure_us_set` | int | requested exposure |
| `exposure_us_actual` | int | `ExposureTime` reported by the camera |
| `analogue_gain`, `digital_gain` | float | actual gains |
| `colour_gains` | [float, float] | AWB gains (R, B) |
| `sensor_temp_c` | float | sensor temperature |
| `lux` | float | libcamera's scene lux estimate |
| `gain_set`, `awb_set` | str\|null | configured values (null = auto) |
| `dng_path`, `preview_path` | str\|null | relative to the unit folder; null when deleted / failed |
| `dng_bytes`, `preview_bytes` | int | sizes at capture |
| `preview_format` | str | `jpg` / `png` |
| `cull_label` | str | `KEEP`, `BLACK`, `WHITE`, `UNCALIBRATED` (not deleted), `ERROR` (not deleted), `SKIPPED` (culling off) |
| `cull_rule_label` | str | what the rule says, even when uncalibrated |
| `cull_p01`, `cull_p99`, `cull_std`, `cull_mean` | float | ROI statistics of the raw luma, on the 16-bit scale (see below) |
| `cull_thr_black` | float\|null | threshold used (null = uncalibrated) |
| `raw_white_level`, `raw_black_level` | int\|null | the DNG's own WhiteLevel / BlackLevel (BlackLevel is a list if channels differ); null when culling is off or the file was unreadable. Since 0.5.0 (allsky-cull 0.2.1) |
| `culled` | bool | frame deleted on the edge before upload |
| `thumb_path` | str | thumbnail of a deleted frame |
| `ntp_synced` | bool\|null | clock synchronized at capture |
| `capture_status` | str | `ok`, `error`, `timeout` |
| `error` | str | camera error message (failed captures) |
| `software_version` | str | allsky-edge version + git hash |

**Raw value scale.** Depending on the rpicam/libcamera version, IMX477 DNGs are written either on a 16-bit scale
(BlackLevel 4096, WhiteLevel 65535) or on a 12-bit scale (256 / 4095, the same data not shifted left by 4).
Since allsky-cull 0.2.1 the `cull_*` statistics are always on the 16-bit scale (12-bit files are multiplied by 16),
so thresholds and calibrations work for both. Rows without `raw_white_level` (older versions) carry the file's own
scale: a 12-bit station's values are 16 × smaller.

## `telemetry_YYYYMMDD.jsonl`

Long format: one measurement per line. Each sensor has its own sampling interval.

```json
{"ts":"2026-12-02T10:30:00+08:00","sensor_id":"allsky05abcd-01.sys","metric":"cpu_temp_c","value":48.2,"unit":"degC"}
{"ts":"2026-12-02T10:30:00+08:00","sensor_id":"allsky05abcd-01.sync","metric":"st_completion_pct","value":100,"unit":"%","tag":"allsky05abcd-01"}
```

| sensor | metrics |
|--------|---------|
| `<unit>.sys` | `cpu_temp_c`, `load1/5/15`, `mem_used_pct`, `disk_used_pct`, `disk_free_gb`, `uptime_s`, `throttled_flags` |
| `<unit>.clock` | `ntp_synced`, `ntp_offset_ms`, `ntp_server_ok` (tag = server) |
| `<unit>.sync` | `net_default_route`, `st_api_ok`, `st_server_connected` (tag = connection type), `st_server_last_seen_s`, `st_completion_pct`, `st_need_bytes`, `st_local_bytes`, `st_errors` (tag = folder), `tailscale_up` |

Booleans are stored as 0/1. `tag` is optional.

## `site.yaml`

Generated from `site.conf` by `allsky-edge site-info` (also run by `install.sh`, `set-thr` / `calibrate`, at
monitor start, i.e. after every boot or update, and by the daily cleanup). When the content changes, the previous
version is copied to `site_history/`; `revision_at` is when that content was first written. Top-level keys:
`schema, site_id, unit_id, unit_no, inst_num, location_code, name, latitude, longitude, altitude_m, timezone, hostname,
installed_at, buffer_days, cull_enabled, use_tailscale, cameras[], sensors[], software, system, revision_at`.

`software`: `edge_version` (allsky-edge version + git hash), `cull_version` (the cull image's version label; asked
through `sudo -n docker` when the shell has no docker group yet, kept from the previous file when neither works).
Images built before cull 0.2.1 carry the label `latest` instead of a version.

`system` (since 0.5.0): hardware / software inventory; any value can be null when it cannot be read.

| Key | Source | Example |
|-----|--------|---------|
| `pi_model` | `/proc/device-tree/model` | `Raspberry Pi 4 Model B Rev 1.5` |
| `pi_revision` | `/proc/cpuinfo` Revision | `d03115` |
| `pi_serial` | `/proc/device-tree/serial-number` | `10000000a1b2c3d4` |
| `memory_mb` | `/proc/meminfo` MemTotal | `7812` |
| `os`, `debian_version` | `/etc/os-release` PRETTY_NAME, `/etc/debian_version` | `Debian GNU/Linux 13 (trixie)`, `13.2` |
| `kernel`, `arch` | `uname -r`, `uname -m` | `6.12.47+rpt-rpi-v8`, `aarch64` |
| `firmware` | `vcgencmd version`: build date + hash | `Mar 17 2025 10:50:39 2bb2ae640f39` |
| `bootloader` | `vcgencmd bootloader_version`, first line (Pi 4/5) | `2025/02/12 10:51:52` |
| `rpicam_apps`, `libcamera` | `rpicam-still --version` | `v1.9.0`, `v0.5.1+rpt20250722` |
| `python` | interpreter running allsky-edge | `3.13.5` |
| `storage` | disk holding the data root: `device`, `type` (`sd` / `mmc` / `nvme` / `usb` / `other`), `size_gb`, `filesystem_gb`; SD / eMMC: `name`, `manfid`, `oemid`, `manufactured` (MM/YYYY), `serial` (from the card's CID); other disks: `name` (model), `vendor`, `serial` | `type: sd, size_gb: 127.9, name: SN128` |
| `packages` | installed versions (`dpkg-query`) of rpicam-apps, libcamera, firmware, kernel, python3, docker-ce, syncthing, rpi-connect, tailscale | `rpi-connect: 2.16.0` |

`cameras[]` (one entry): `camera_id, unit_no, rpicam_index, sensor_model, lens_model, installed_at, orientation,
exposures[] (exposure_class, exposure_us, gain, awb), preview_format, capture_interval_min`.

`sensors[]`: `sensor_id, kind, interval_s, driver`.

## `logs/allsky_YYYYMMDD.log`

`[YYYY-MM-DD HH:MM:SS] [LEVEL] [MODULE] Message` — levels `INFO WARN ERROR DATA`, modules
`SYNC CAMERA SYSTEM CLEANUP CULL MONITOR`.
