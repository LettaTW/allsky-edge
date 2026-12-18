# allsky-edge

Edge software for AllSky all-sky camera stations (Raspberry Pi + Raspberry Pi camera).

Developed and maintained by the **Communications and Intelligence for the Atmosphere (CIA) Lab**（智能通訊太空實驗室）,
Department of Space Science and Engineering, National Central University, Taiwan.
Questions and bug reports: [GitHub Issues](https://github.com/LettaTW/allsky-edge/issues).

- **Capture** – short and long exposures every 10 minutes (DNG raw + JPG/PNG preview), via `rpicam-still`
- **Cull before upload** – all-black / all-white frames are detected with
  [allsky-cull](https://github.com/LettaTW/allsky-cull) and deleted *before* they are synced;
  a small thumbnail and a metadata row are kept for auditing
- **Metadata** – one JSON line per frame (actual exposure, gain, sensor temperature, cull statistics, …)
- **Monitoring** – system, clock (NTP) and sync (Syncthing / Tailscale) telemetry, each sensor with its own interval
- **Sync (optional)** – Syncthing send-only folders to your receiving server; optional Tailscale for
  restricted networks. Without sync, data simply stays on the Pi
- **One-command install** – interactive `install.sh`, systemd timers/services, re-runnable

📖 **Installation manual (Traditional Chinese): [docs/INSTALL.zh-TW.md](docs/INSTALL.zh-TW.md)**
📄 Data format: [docs/DATA_FORMAT.md](docs/DATA_FORMAT.md)

## Quick start

On a fresh 64-bit Raspberry Pi OS (Bookworm or newer):

```bash
sudo apt install -y git
git clone https://github.com/LettaTW/allsky-edge.git ~/allsky-edge
cd ~/allsky-edge && ./install.sh
```

Then let the station run for two nights and enable culling:

```bash
allsky-edge calibrate
```

## How a capture cycle works

```
rpicam-still ──► staging (~/.allsky-staging, not synced)
                  │
                  ▼
           allsky-cull (Docker) ── KEEP ─────────► ~/<unit ID>/YYYYMM/DD/AllSkyImage/<class>/
                  │
                  └──── BLACK/WHITE ─► delete; thumbnail → AllSkyImage/culled/
                  ▼
           frames_YYYYMMDD.jsonl (every frame, kept or not)
```

Cameras without a calibration entry are **marked only, never deleted**.

## Receiving server

On the server, accept each new unit with [server/approve-unit.sh](server/approve-unit.sh). It creates the
folder at `<root>/<unit ID>` as **Receive Only + Ignore Delete** (the Pi deletes data older than
`BUFFER_DAYS`; without Ignore Delete the server copy would be deleted too):

```bash
curl -fsSLO https://raw.githubusercontent.com/LettaTW/allsky-edge/main/server/approve-unit.sh
sudo bash approve-unit.sh <Pi device ID> <unit ID>      # add, or fix an existing folder
sudo bash approve-unit.sh --check                       # verify every folder under the data root
sudo bash approve-unit.sh --pending                     # devices/folders waiting for approval
```

Options: `--root DIR` (default `~/AllSkyData` of the Syncthing user), `--address tcp://IP:22000`,
`--dry-run`. Needs Syncthing 1.x/2.x and python3.

## Commands

| Command | Purpose |
|---------|---------|
| `allsky-edge status` | configuration, last frames, service state |
| `allsky-edge capture [-v]` | run one capture cycle (normally by `allsky-capture.timer`) |
| `allsky-edge monitor [--once]` | telemetry loop (normally `allsky-monitor.service`) |
| `allsky-edge cleanup [--dry-run]` | retention cleanup (normally `allsky-cleanup.timer`) |
| `allsky-edge calibrate` | estimate the cull threshold from buffered frames |
| `allsky-edge set-thr --thr V` / `--remove` | set / remove a threshold manually |
| `allsky-edge site-info` | regenerate `_station/site.yaml` (also at boot and daily; includes a hardware / software inventory) |
| `allsky-edge syncthing-setup` | pair with the receiving server, create/share folders |
| `allsky-edge update [--check]` | update from GitHub and re-apply (see below) |
| `allsky-focus` | live preview + space-bar capture for focusing (pauses the schedule) |

### Updating

```bash
allsky-edge update --check   # exit 0 = up to date, 10 = update available
allsky-edge update           # shows the new commits, asks, then updates
```

`update` pulls the allsky-cull image, waits for a running capture to finish, fast-forwards the code
and re-runs `install.sh --non-interactive --skip-packages` (add `--packages` to also install new
system packages). `site.conf` is never touched. It refuses when program files were edited or local
commits are not on GitHub, and rolls back to the previous version if `install.sh` fails.
Afterwards it shows whether the capture/monitor/cleanup services are running again.
The result is written to the station log (`[UPDATE]`); the version reaches the server via `site.yaml`.
Versions before 0.4.0 update once by hand:
`cd ~/allsky-edge && git pull && ./install.sh --non-interactive --skip-packages`.

## Configuration

`~/.config/allsky-edge/site.conf` (written by `install.sh`, see
[config/site.conf.example](config/site.conf.example)). Secrets, server addresses and coordinates
are entered at install time and never stored in this repository.

## Repository layout

```
allsky_edge/     Python package (standard library only)
bin/             allsky-edge, allsky-focus
systemd/         unit templates
config/          site.conf.example, lens_models.csv
docs/            installation manual, data format
server/          approve-unit.sh (run on the receiving server)
tests/           end-to-end test with a fake camera; approve-unit test with a fake Syncthing
install.sh
```

## Development

The end-to-end test runs anywhere with Python 3.9+, Docker and some sample DNGs:

```bash
docker build -t allsky-cull:test ../allsky-cull
FAKE_SAMPLES=/path/to/samples CULL_IMAGE=allsky-cull:test tests/e2e.sh
tests/approve-unit.sh        # server script; needs only bash + python3
tests/update.sh              # allsky-edge update; Linux + git + python3, no network
```

`FAKE_SAMPLES` must contain `Del_Black`, `Del_White`, `Keep1`, `Keep2`, `Keep3` as `.dng` + `.jpg`.

## Acknowledgements

Developed at the Communications and Intelligence for the Atmosphere (CIA) Lab,
Department of Space Science and Engineering, National Central University, Taiwan.

## License

[MIT](LICENSE)
