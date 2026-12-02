# AllSky Edge 安裝手冊

> 適用：Raspberry Pi（64-bit Raspberry Pi OS Bookworm 以上）＋ Raspberry Pi 相機
> 對應版本：allsky-edge 0.1.x
> English overview: [README.md](../README.md)

這份手冊帶你從一張空白 SD 卡開始，裝好一台會自動拍照、清除廢檔、回傳資料的 AllSky 站。
照順序做完約需 1 小時（不含硬體施工）。

---

## 目錄
1. [系統在做什麼](#1-系統在做什麼)
2. [準備清單](#2-準備清單)
3. [硬體安裝](#3-硬體安裝)
4. [燒錄 SD 卡](#4-燒錄-sd-卡)
5. [第一次開機與連線](#5-第一次開機與連線)
6. [執行 install.sh](#6-執行-installsh)
7. [Raspberry Pi Connect 遠端連線](#7-raspberry-pi-connect-遠端連線)
8. [Tailscale（受限網路的站點才需要）](#8-tailscale受限網路的站點才需要)
9. [cia 端核准（管理者）](#9-cia-端核准管理者)
10. [對焦與測試拍照](#10-對焦與測試拍照)
11. [驗收清單](#11-驗收清單)
12. [啟用廢檔清洗（校正）](#12-啟用廢檔清洗校正)
13. [現役站升級](#13-現役站升級)
14. [日常維運與疑難排解](#14-日常維運與疑難排解)
15. [附錄](#15-附錄)

---

## 1. 系統在做什麼

```
每 10 分鐘（整點對齊）
  rpicam-still 拍短曝 S、長曝 L（DNG 原始檔 + 預覽圖）
     │  先存到暫存區 ~/.allsky-staging（不會被同步）
     ▼
  allsky-cull 判定：KEEP / BLACK（全黑）/ WHITE（全白）
     ├─ KEEP ──────────────► 移到同步資料夾 ~/<stream>/YYYYMM/DD/AllSkyImage/{S,L}/
     └─ BLACK/WHITE ───────► 刪除，只留一張幾 KB 的縮圖＋一筆紀錄
     ▼
  每張影格寫一行到 frames_YYYYMMDD.jsonl
     ▼
  Syncthing 把同步資料夾送到 cia 伺服器

另外：監控程式持續記錄 CPU 溫度、磁碟、NTP、Syncthing 狀態；
      每天 03:30 清掉 Pi 上超過 7 天的資料（cia 上有完整副本）。
```

**名詞**
| 名詞 | 意思 | 例子 |
|------|------|------|
| site_id（站名） | `allsky` + 站號 + 地點縮寫 | `allsky05abcd` |
| stream（相機資料流） | 站名 + 相機編號，一台相機一個，也是同步資料夾名稱 | `allsky05abcd_01` |
| 舊站 | 2026 年以前建立的站，第 1 台相機沒有 `_01` 後綴 | `allsky02ncyuls` |

---

## 2. 準備清單

- AllSky 設備一套（Raspberry Pi＋相機＋魚眼鏡頭＋外殼）
- 網路線一條（PoE 供電＋網路）
- microSD 卡（建議 64 GB 以上，A2 等級）與讀卡機
- 一台電腦（Windows / macOS / Linux），與 Pi 在同一個網路
- 向管理者索取：
  - **cia 伺服器的 Syncthing Device ID**
  - **實驗室共用帳號**（Raspberry Pi Connect／Tailscale 登入用）
  - 站號、地點縮寫
  - 需要 Tailscale 的站點：**cia 的 Tailscale IP**（與 auth key，可選）
- 現場資訊：**經緯度、海拔**（手機地圖或 GPS 即可，小數點後 5 位）

> 不需要螢幕和鍵鼠：燒錄時預先設好帳號與 SSH，之後全程遠端操作。
> 對焦時需要看即時畫面，用 Raspberry Pi Connect 的螢幕分享即可。

---

## 3. 硬體安裝

> ***施工中***：外殼、相機固定、鏡頭朝向（天頂）、防水與供電的步驟待補。

---

## 4. 燒錄 SD 卡

1. 在電腦安裝 **Raspberry Pi Imager**：<https://www.raspberrypi.com/software/>
2. （SD 卡用過、有奇怪分割區時）先清空：Windows 可用 `diskpart` 的 `clean`
   參考：<https://recoverit.wondershare.com/tw/format-hard-drive/format-hard-drive-diskpart-cmd.html>
3. 開啟 Imager：
   - **裝置**：選對應的 Raspberry Pi 型號
   - **作業系統**：Raspberry Pi OS **(64-bit)**（有桌面版，對焦時螢幕分享較方便）
   - **儲存裝置**：選 SD 卡
4. 按「下一步」→「**編輯設定**」（OS customisation），**一定要設定**：
   | 項目 | 填法 |
   |------|------|
   | 主機名稱 | 站名，例如 `allsky05abcd` |
   | 使用者名稱 | **小寫**，建議與站名相同（例如 `allsky05abcd`） |
   | 密碼 | 自訂，記下來交給管理者 |
   | 無線網路 | 用網路線就不必設 |
   | 地區設定 | 時區 `Asia/Taipei` |
   | 服務 → **啟用 SSH** | 勾選，使用密碼登入 |
5. 寫入，完成後把 SD 卡插回 Pi，接上網路線開機。

---

## 5. 第一次開機與連線

開機約 1～2 分鐘後，在電腦的終端機（Windows：PowerShell）輸入：

```bash
ssh <使用者名稱>@<主機名稱>.local
# 例：ssh allsky05abcd@allsky05abcd.local
```

連不上時，到路由器／DHCP 管理頁面找 Pi 的 IP，改用 `ssh allsky05abcd@192.168.x.x`。

登入後先更新系統：
```bash
sudo apt update && sudo apt full-upgrade -y
sudo reboot
```

確認相機有抓到：
```bash
rpicam-hello --list-cameras
# 應列出 0 : imx477 [...] 之類的感光元件
```

---

## 6. 執行 install.sh

```bash
sudo apt install -y git
git clone https://github.com/LettaTW/allsky-edge.git ~/allsky-edge
cd ~/allsky-edge
./install.sh
```

安裝程式會逐題詢問，`[ ]` 內是預設值，直接按 Enter 就是採用預設。

| 問題 | 說明 | 建議 |
|------|------|------|
| Station number | 站號，兩位數 | 管理者提供 |
| Location code | 地點縮寫，小寫英數 | 管理者提供 |
| Site name | 站點全名／說明 | 自由填寫 |
| Latitude / Longitude / Altitude | 經緯度（十進位度）、海拔（公尺） | **一定要填**，幾何校正會用到 |
| Time zone | 時區 | `Asia/Taipei` |
| Install date | 安裝日期 | 今天 |
| Data root | 資料存放位置 | 預設（家目錄） |
| existing (legacy-named) station? | 是否為 2026 年前的舊站 | 新站 `no` |
| Days of data kept on the Pi | Pi 上保留天數 | `7` |
| Camera numbers | 這站有幾台相機 | `1`；兩台填 `1 2` |
| rpicam index | 相機在 Pi 上的編號 | 預設 |
| lens | 鏡頭型號（選單） | 依實際鏡頭 |
| Exposure classes | 曝光檔位 `名稱:微秒` | 預設 `S:200 L:8000000`（200µs 與 8s） |
| Analogue gain / White balance | 增益、白平衡 | 留空＝自動（與歷史資料一致） |
| Preview format | 預覽圖格式 | `jpg` |
| Capture interval | 拍攝間隔（分鐘） | `10` |
| Delete all-black/all-white frames? | 上傳前刪除廢檔 | `yes`（校正前只標記，不會刪） |
| cia server Syncthing Device ID | cia 的裝置 ID | 管理者提供 |
| Does this site need Tailscale? | 校園網路擋 Syncthing 時才需要 | 見第 8 節 |
| Set up Raspberry Pi Connect? | 遠端連線 | `yes` |

安裝程式會自動完成：
- 安裝 Docker、Syncthing（與 Tailscale、Raspberry Pi Connect，若選擇）
- 設定時區、啟用 NTP 校時
- 下載清洗工具映像 `allsky-cull`
- Syncthing：加入 cia 裝置、建立 sendonly 同步資料夾並分享給 cia
- 建立自動排程（拍攝每 10 分鐘、監控常駐、清理每天）
- 產生站點資訊檔 `_station/site.yaml`

結束時會印出：
```
 This device ID : XXXXXXX-XXXXXXX-...
 Streams       : allsky05abcd_01
```
**把這兩行傳給管理者**，進行第 9 節的 cia 端核准。

> 設定檔在 `~/.config/allsky-edge/site.conf`。之後要改設定，可以直接重跑 `./install.sh`
> （上次的答案會變成預設值）。
> 安裝完請**登出再登入一次**，讓 docker 群組權限生效。

---

## 7. Raspberry Pi Connect 遠端連線

安裝程式選 `yes` 時會自動安裝並執行登入，畫面會出現一個網址：

1. 用瀏覽器開啟該網址，以**實驗室共用帳號**登入 Raspberry Pi ID（帳號向管理者索取）。
2. 之後在任何地方打開 <https://connect.raspberrypi.com>，同一個帳號登入，就能看到這台 Pi：
   - **Remote shell**：瀏覽器裡的終端機
   - **Screen sharing**：桌面畫面（桌面版 OS 才有），對焦時使用

> 不要再安裝 XRDP：它和 Raspberry Pi Connect 會衝突。
> 之後若要手動登入：`rpi-connect signin`；看狀態：`rpi-connect status`。

---

## 8. Tailscale（受限網路的站點才需要）

部分站點在校園網路內，防火牆會擋住 Syncthing 的連線，這時讓 Pi 加入 Tailscale 虛擬網路，
直接連到 cia 的 Tailscale 位址。

- 安裝時回答 `Does this site need Tailscale?` → `yes`
- 輸入 **cia 的 Tailscale IP**（管理者提供）
- 詢問 auth key 時：
  - 有 key（管理者在 Tailscale 後台產生）→ 貼上，自動加入
  - 沒有 → 直接 Enter，畫面會出現網址，用**實驗室共用帳號**登入核准
- 確認：`tailscale status` 能看到 cia 伺服器

不確定是否需要：先選 `no`，裝完 30 分鐘後在第 11 節驗收看 cia 是否連得上；連不上再重跑
`./install.sh` 改成 `yes`。

---

## 9. cia 端核准（管理者）

> 這一節由**管理者**在 cia 伺服器上操作。伺服器位址、帳號與資料路徑見內部管理文件。

收到站點傳來的 Device ID 與 stream 名稱後：

```bash
ssh <管理者帳號>@<cia 伺服器>
ST="sudo -u <執行 syncthing 的使用者> env HOME=<該使用者家目錄> syncthing cli"
EDGE=<站點的 Device ID>
STREAM=<stream 名稱，例如 allsky05abcd_01>
DEST=<cia 上的資料根目錄>

# 1) 加入站點裝置
$ST config devices add --device-id "$EDGE" --name "$STREAM"

# 2) 建立接收資料夾（ID 必須與站點相同 = stream 名稱）
$ST config folders add --id "$STREAM" --label "$STREAM" \
    --path "$DEST/$STREAM" --type receiveonly
$ST config folders "$STREAM" devices add --device-id "$EDGE"

# 3) 與現有站點資料夾設定一致（見下方說明）
$ST config folders "$STREAM" ignore-delete set true

# 4) 確認
$ST config folders "$STREAM" paused get     # false
$ST show connections | grep -A3 "$EDGE"     # connected: true（可能需要幾分鐘）
```

- 一站多相機時，每個 stream 重複步驟 2～3，裝置只要加一次。
- 使用 Tailscale 的站點：若連線不穩，可再固定站點位址
  `$ST config devices "$EDGE" addresses add tcp://<站點 Tailscale IP>:22000`。
- **ignore-delete**：Pi 只保留 7 天、每天清理舊資料。cia 必須「忽略刪除」，
  否則 Pi 的清理會同步刪掉 cia 上的資料。**新增前先確認現有站點的設定**：
  `$ST config folders <現有站點的資料夾 ID> ignore-delete get`，新資料夾與它一致。

---

## 10. 對焦與測試拍照

對焦需要看即時畫面：用 Raspberry Pi Connect 的 **Screen sharing** 開桌面，打開終端機：

```bash
allsky-focus              # 預設存到 ~/focus，曝光 30ms，增益 2.0
allsky-focus ~/focus 20000 1.0   # 指定資料夾、曝光(µs)、增益
```
- 會先**暫停自動拍攝**，結束時自動恢復
- `空白鍵`：拍一張（PNG＋DNG）　`q`：離開
- 調整鏡頭焦距，直到星點或遠方景物最銳利

單張手動拍攝參數（參考）：
```bash
rpicam-still --shutter 20000 --gain 2.0 -e png -r -o test.png
```
| 參數 | 意思 |
|------|------|
| `--shutter 20000` | 曝光時間（微秒） |
| `--gain 2.0` | 增益；1.0 約為最低 ISO |
| `-e png` | 預覽編碼格式 |
| `-r` | 另存 RAW（.dng） |
| `-o` | 檔名 |
詳見 <https://www.raspberrypi.com/documentation/computers/camera_software.html>

---

## 11. 驗收清單

裝完等到下一個整 10 分鐘，執行：

```bash
allsky-edge status
```
應看到：
```
camera 1    : allsky05abcd_01  exposures=S:200 L:8000000  cull=UNCALIBRATED (mark only)
   last      2026-12-02T10:30:00+08:00 S ok UNCALIBRATED
   last      2026-12-02T10:30:00+08:00 L ok UNCALIBRATED
allsky-capture.timer    : active
allsky-monitor.service  : active
allsky-cleanup.timer    : active
```

- [ ] `last` 兩行都是 `ok`
- [ ] `ls ~/allsky05abcd_01/$(date +%Y%m)/$(date +%d)/AllSkyImage/L/` 有 `.dng` 與 `.jpg`
- [ ] `tail ~/allsky05abcd_01/logs/allsky_$(date +%Y%m%d).log` 沒有 ERROR
- [ ] `timedatectl` 顯示 `System clock synchronized: yes`
- [ ] 管理者確認 cia 上 `<資料根目錄>/<stream>/` 有收到檔案
- [ ] `allsky-edge monitor --once` 有輸出 `st_cia_connected ... 1`

---

## 12. 啟用廢檔清洗（校正）

每台相機的讀取雜訊不同，「全黑」門檻 `thr_black` 要**逐台校正**。
**校正前只會標記、不會刪除任何檔案**，所以新站可以放心先跑。

- **新站**：至少跑滿 **2 個晚上**後執行
  ```bash
  allsky-edge calibrate --camera 1
  # 成功會顯示：Culling is now ACTIVE for allsky05abcd_01 (thr_black=...)
  ```
  夜間樣本不足時會拒絕啟用，再多等幾天重試即可。
- **已在 cia 校正過的舊站**：直接套用 cia 上校正好的值（向管理者索取）
  ```bash
  allsky-edge set-thr --camera 1 --thr 150
  ```
- 關閉某台相機的清洗：`allsky-edge set-thr --camera 1 --remove`

被刪除的影格在 `AllSkyImage/culled/{S,L}/*_thumb.png` 留有縮圖，
`frames_YYYYMMDD.jsonl` 中有完整紀錄（`cull_label`、統計值、`culled: true`），可事後稽核。

---

## 13. 現役站升級

舊站使用 `allsky_capture_sync.sh` + cron。升級步驟：

```bash
# 1) 備份舊腳本與排程
cp ~/allsky_capture_sync.sh ~/allsky_capture_sync.sh.bak
crontab -l > ~/crontab.bak

# 2) 安裝
git clone https://github.com/LettaTW/allsky-edge.git ~/allsky-edge
cd ~/allsky-edge && ./install.sh
#   - 站號、地點縮寫填原本的值
#   - "existing (legacy-named) station?" → yes（資料夾維持原名，不加 _01）
#   - Exposure classes 填原腳本實際使用的值
#   - cia Device ID 照填；既有的同步資料夾會被沿用，cia 端不必再核准
```
安裝程式會自動停用舊的 cron 行（備份在 `~/.config/allsky-edge/crontab.bak.*`）。

**回退**（新版有問題時）：
```bash
sudo systemctl disable --now allsky-capture.timer allsky-monitor.service allsky-cleanup.timer
crontab ~/crontab.bak
```

---

## 14. 日常維運與疑難排解

**更新程式**
```bash
cd ~/allsky-edge && git pull && ./install.sh --non-interactive --skip-packages
```

**常用指令**
| 指令 | 用途 |
|------|------|
| `allsky-edge status` | 總覽：設定、最近影格、排程狀態 |
| `allsky-edge capture -v` | 手動拍一輪（會等相機空出來） |
| `allsky-edge monitor --once` | 立即讀一次監控值 |
| `allsky-edge cleanup --dry-run` | 看會清掉哪些舊資料 |
| `allsky-edge site-info` | 改完 site.conf 後更新 site.yaml |
| `journalctl -u allsky-capture -n 50` | 拍攝程式的系統 log |
| `systemctl list-timers 'allsky*'` | 下次執行時間 |

**疑難排解**
| 症狀 | 檢查 |
|------|------|
| `capture_status: error`、log 有 `no cameras available` | 排線是否插好、`rpicam-hello --list-cameras`；對焦程式是否還開著 |
| `cull_label: ERROR` | `docker images` 有沒有 allsky-cull；`groups` 是否含 docker（重新登入） |
| 時間不對 | `timedatectl`；`sudo timedatectl set-ntp true` |
| cia 收不到 | `allsky-edge monitor --once` 看 `st_cia_connected`；校園網路考慮第 8 節 Tailscale |
| 磁碟快滿（log 有 WARN Disk usage） | cia 是否斷線太久；`BUFFER_DAYS` 是否太大 |
| 長曝 timeout | 曝光時間是否超過拍攝間隔；`journalctl -u allsky-capture` |

---

## 15. 附錄

**Pi 上的目錄**
```
~/allsky-edge/                     程式（git）
~/.config/allsky-edge/site.conf    本站設定（不進 git）
~/.config/allsky-edge/camera_calib.csv  清洗門檻
~/.allsky-staging/                 暫存區（拍完、清洗前）
~/<stream>/                        Syncthing 同步資料夾
  YYYYMM/DD/AllSkyImage/{S,L}/     影像 .dng + 預覽
  YYYYMM/DD/AllSkyImage/culled/    被刪影格縮圖
  YYYYMM/DD/frames_YYYYMMDD.jsonl  影格紀錄
  logs/allsky_YYYYMMDD.log         文字 log
  _station/                        站點資訊（只在第 1 台相機）
    site.yaml, site_history/, camera_calib.csv
    telemetry/telemetry_YYYYMMDD.jsonl
```

**檔名規則**：`<YYYYMMDDhhmmss>_<曝光代碼>`，時間為本地時間；
曝光代碼 = 微秒的前三位有效數字 + 10 的次方數（200µs → `2000`，8s → `8004`）。

資料欄位定義見 [DATA_FORMAT.md](DATA_FORMAT.md)。
