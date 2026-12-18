# AllSky Edge 安裝手冊

> 適用：Raspberry Pi（64-bit Raspberry Pi OS Bookworm 以上）＋ Raspberry Pi 相機
> 對應版本：allsky-edge 0.5.x
> 開發與維護：國立中央大學 太空科學與工程學系 智能通訊太空實驗室（Communications and Intelligence for the Atmosphere, CIA Lab）
> 授權：MIT
> 問題回報：[GitHub Issues](https://github.com/LettaTW/allsky-edge/issues)
> English overview: [README.md](../README.md)

這份手冊帶你從一張空白 SD 卡開始，裝好一台會自動拍照、清除廢檔、記錄狀態的全天空相機（AllSky）站，
並可選擇把資料自動同步到你自己的伺服器。照順序做完約需 1 小時（不含硬體施工）。

---

## 目錄
1. [系統在做什麼](#1-系統在做什麼)
2. [準備清單](#2-準備清單)
3. [硬體安裝](#3-硬體安裝)
4. [燒錄 SD 卡](#4-燒錄-sd-卡)
5. [第一次開機與連線](#5-第一次開機與連線)
6. [執行 install.sh](#6-執行-installsh)
7. [Raspberry Pi Connect 遠端連線](#7-raspberry-pi-connect-遠端連線)
8. [設定接收伺服器（選用）](#8-設定接收伺服器選用)
9. [Tailscale（選用）](#9-tailscale選用)
10. [對焦與測試拍照](#10-對焦與測試拍照)
11. [驗收清單](#11-驗收清單)
12. [啟用廢檔清洗（校正）](#12-啟用廢檔清洗校正)
13. [日常維運與疑難排解](#13-日常維運與疑難排解)
14. [附錄](#14-附錄)

---

## 1. 系統在做什麼

```
每 10 分鐘（整點對齊）
  rpicam-still 拍短曝 S、長曝 L（DNG 原始檔 + 預覽圖）
     │  先存到暫存區 ~/.allsky-staging（不會被同步）
     ▼
  allsky-cull 判定：KEEP / BLACK（全黑）/ WHITE（全白）
     ├─ KEEP ──────────────► 移到資料夾 ~/<單位名稱>/YYYYMM/DD/AllSkyImage/{S,L}/
     └─ BLACK/WHITE ───────► 刪除，只留一張幾 KB 的縮圖＋一筆紀錄
     ▼
  每張影格寫一行到 frames_YYYYMMDD.jsonl
     ▼
  （選用）Syncthing 把資料夾同步到接收伺服器

另外：監控程式持續記錄 CPU 溫度、磁碟、NTP 校時、同步狀態；
      有同步時，每天 03:30 清掉 Pi 上超過 7 天的資料（伺服器上有完整副本）。
```

**名詞**
| 名詞 | 意思 | 例子 |
|------|------|------|
| site_id（站名） | `allsky` + 站號 + 地點縮寫 | `allsky05abcd` |
| 單位名稱（unit ID） | 站名 + `-` + 機號。一個單位＝一台 Pi＋一台相機；同時也是主機名稱與資料夾名稱 | `allsky05abcd-01` |
| 機號 | 此地點的第幾個單位；汰換或加裝時遞增 | `-01` → `-02` |

---

## 2. 準備清單

- AllSky 設備一套（Raspberry Pi＋相機＋魚眼鏡頭＋外殼）
- 網路線一條（PoE 供電＋網路）
- microSD 卡（建議 64 GB 以上，A2 等級）與讀卡機
- 一台電腦（Windows / macOS / Linux），與 Pi 在同一個網路
- 自己決定：**站號**（兩位數）與**地點縮寫**（小寫英數）
- 現場資訊：**經緯度、海拔**（手機地圖或 GPS 即可，小數點後 5 位）
- 選用：
  - **接收伺服器**（任何能跑 Syncthing 的電腦／NAS），要先知道它的 Syncthing **Device ID**
  - **Raspberry Pi ID** 帳號（Raspberry Pi Connect 遠端連線，免費註冊）
  - **Tailscale** 帳號（網路擋住 Syncthing 時）

> 不一定螢幕和鍵鼠：燒錄時預先設好帳號與 SSH，之後可以全程遠端操作。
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
   | 主機名稱 | 單位名稱，例如 `allsky05abcd-01`（安裝程式也會檢查並可代為修改） |
   | 使用者名稱 | **小寫**，建議統一用 `allsky` |
   | 密碼 | 自訂並妥善保存 |
   | 無線網路 | 用網路線就不必設 |
   | 地區設定 | 你的時區，例如 `Asia/Taipei` |
   | 服務 → **啟用 SSH** | 勾選，使用密碼登入 |
5. 寫入，完成後把 SD 卡插回 Pi，接上網路線開機。

---

## 5. 第一次開機與連線

開機約 1～2 分鐘後，在電腦的終端機（Windows：PowerShell）輸入：

```bash
ssh <使用者名稱>@<主機名稱>.local
# 例：ssh allsky@allsky05abcd-01.local
```

連不上時，到路由器／DHCP 管理頁面找 Pi 的 IP，改用 `ssh allsky@192.168.x.x`。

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
| Station number | 站號，兩位數 | 自訂，例如 `05` |
| Location code | 地點縮寫，小寫英數 | 自訂，例如 `abcd` |
| Site name | 站點全名／說明 | 自由填寫 |
| Latitude / Longitude / Altitude | 經緯度（十進位度）、海拔（公尺） | **一定要填**，影像幾何校正會用到 |
| Time zone | 時區 | `Asia/Taipei` |
| Install date | 安裝日期 | 今天 |
| Data root | 資料存放位置 | 預設（家目錄） |
| Unit number | 機號：此地點第幾個單位（汰換時遞增） | 第一次安裝 `1` |
| older folder name without -NN? | 資料夾不加 `-NN`（僅限既有舊站） | `no` |
| Days of data kept on the Pi | Pi 上保留天數，`0`＝永不刪 | 有同步 `7`；不同步會自動設為 `0` |
| lens | 鏡頭型號（選單） | 依實際鏡頭 |
| Exposure classes | 曝光檔位 `名稱:微秒` | 預設 `S:100 L:4000000`（100µs 與 4s） |
| Analogue gain / White balance | 增益、白平衡 | 留空＝自動 |
| Preview format | 預覽圖格式 | `jpg` |
| Capture interval | 拍攝間隔（分鐘） | `10` |
| Delete all-black/all-white frames? | 刪除全黑／全白廢檔 | `yes`（校正前只標記，不會刪） |
| Send data to a receiving server? | 是否同步到伺服器 | 有伺服器 `yes`，否則 `no` |
| Receiving server's Syncthing Device ID | 伺服器的裝置 ID | 見第 8 節 |
| Reach the server through Tailscale? | 網路擋住 Syncthing 時 | 見第 9 節 |
| Set up Raspberry Pi Connect? | 遠端連線 | `yes` |

安裝程式會自動完成：
- 安裝 Docker（與 Syncthing、Tailscale、Raspberry Pi Connect，若選擇）
- 設定時區、啟用 NTP 校時
- 下載清洗工具映像 `allsky-cull`
- （同步時）Syncthing：加入伺服器裝置、建立 Send Only 資料夾並分享給伺服器
- 建立自動排程（拍攝每 10 分鐘、監控常駐、清理每天）
- 產生站點資訊檔 `_station/site.yaml`（含 Pi 型號、作業系統、相機軟體與 SD 卡等軟硬體資訊；
  開機與每天清理時會自動更新，有變動才留下歷史版本）

結束時會印出：
```
 This device ID : XXXXXXX-XXXXXXX-...
 Streams       : allsky05abcd-01
```
有同步時，用這兩行到伺服器上完成第 8 節的設定。

> 設定檔在 `~/.config/allsky-edge/site.conf`。之後要改設定，可以直接重跑 `./install.sh`
> （上次的答案會變成預設值）。
> 安裝完請**登出再登入一次**，讓 docker 群組權限生效。

---

## 7. Raspberry Pi Connect 遠端連線

安裝程式選 `yes` 時會自動安裝並執行登入，畫面會出現一個網址：

1. 用瀏覽器開啟該網址，以你的 **Raspberry Pi ID** 登入（沒有帳號可以當場免費註冊）。
   多台站點建議共用同一個帳號，方便集中管理。
2. 之後在任何地方打開 <https://connect.raspberrypi.com>，同一個帳號登入，就能看到這台 Pi：
   - **Remote shell**：瀏覽器裡的終端機
   - **Screen sharing**：桌面畫面（桌面版 OS 才有），對焦時使用

> 不要再安裝 XRDP：它和 Raspberry Pi Connect 會衝突。
> 之後若要手動登入：`rpi-connect signin`；看狀態：`rpi-connect status`。

---

## 8. 設定接收伺服器（選用）

資料會以 Syncthing 從 Pi（**Send Only**）送到伺服器（建議設為 **Receive Only**）。
伺服器可以是任何裝了 [Syncthing](https://syncthing.net/) 的 Linux／Windows／macOS 電腦或 NAS。

**安裝前**：在伺服器的 Syncthing 網頁介面（預設 <http://127.0.0.1:8384>）
→ 右上「動作 → 顯示 ID」，複製 **Device ID**，安裝時填入。

**安裝後**：伺服器的網頁介面會陸續跳出提示：
1. 「新裝置 … 想要連線」→ **新增裝置**
2. 「… 想要分享資料夾 allsky05abcd-01」→ **新增**，並設定：
   - 資料夾路徑：自訂，例如 `/data/allsky/allsky05abcd-01`
   - 進階 → 資料夾類型：**Receive Only**
3. **忽略刪除（Ignore Delete）**：「動作 → 進階 → 資料夾 → allsky05abcd-01」勾選 **Ignore Delete**

> ⚠️ **第 3 步很重要**：Pi 只保留 7 天、每天清理舊資料。伺服器若沒有勾選 Ignore Delete，
> Pi 的清理會同步刪掉伺服器上的資料。

**建議用核准腳本**（Linux 伺服器，Syncthing 1.x／2.x，需要 python3）。路徑由腳本組成 `<資料根目錄>/<單位名稱>`，
並固定設成 Receive Only + Ignore Delete，不會漏設或打錯：
```bash
curl -fsSLO https://raw.githubusercontent.com/LettaTW/allsky-edge/main/server/approve-unit.sh
sudo bash approve-unit.sh --pending                         # 看有哪些裝置／資料夾在等核准
sudo bash approve-unit.sh <Pi 的 Device ID> allsky05abcd-01  # 核准；資料夾已存在時會改正設定
sudo bash approve-unit.sh --check                           # 檢查資料根目錄下所有資料夾，有問題會標 NG
```
- 資料根目錄預設是執行 Syncthing 的使用者的 `~/AllSkyData`，可用 `--root /data/allsky` 指定
- 會自動找出執行 Syncthing 的使用者；要先看會做哪些改動，加 `--dry-run`
- 走 Tailscale 時可加 `--address tcp://<Pi 的 Tailscale IP>:22000` 固定位址
- 如果資料夾已經在別的路徑、或已分享給另一台 Pi，腳本會停下來，不做任何改動

也可以手動下指令（效果相同）：
```bash
EDGE=<Pi 的 Device ID>; STREAM=allsky05abcd-01; DEST=/data/allsky
syncthing cli config devices add --device-id "$EDGE" --name "$STREAM"
syncthing cli config folders add --id "$STREAM" --label "$STREAM" --path "$DEST/$STREAM" --type receiveonly
syncthing cli config folders "$STREAM" devices add --device-id "$EDGE"
syncthing cli config folders "$STREAM" ignore-delete set true
```
（若 Syncthing 以其他使用者身分執行，在前面加 `sudo -u <該使用者> env HOME=<其家目錄>`。）

同一地點有多個單位（或汰換後的新單位）時，每個單位都是獨立的裝置與資料夾，各做一次上述步驟。

---

## 9. Tailscale（選用）

學校或公司網路的防火牆可能擋住 Syncthing。這時讓 Pi 與伺服器都加入同一個
[Tailscale](https://tailscale.com/) 虛擬網路，Pi 直接連到伺服器的 Tailscale 位址。

- 伺服器先安裝 Tailscale 並登入，記下它的 Tailscale IP（`tailscale ip -4`）
- 安裝時回答 `Reach the server through Tailscale?` → `yes`，輸入伺服器的 Tailscale IP
- 詢問 auth key 時：
  - 有 key（Tailscale 後台 → Settings → Keys 產生）→ 貼上，自動加入
  - 沒有 → 直接 Enter，畫面會出現網址，用與伺服器**同一個 Tailscale 帳號**登入核准
- 確認：`tailscale status` 能看到伺服器

不確定是否需要：先選 `no`，裝完 30 分鐘後在第 11 節驗收看是否連得上；連不上再重跑
`./install.sh` 改成 `yes`。

---

## 10. 對焦與測試拍照

對焦需要看即時畫面：用 Raspberry Pi Connect 的 **Screen sharing** 開桌面，打開終端機：

```bash
allsky-focus                              # 預設：用本站短曝光參數（例 S:100 → 100µs，增益/白平衡同本站）
allsky-focus --shutter 20000 --gain 1.0   # 參數語法和 rpicam-hello / rpicam-still 原生一樣
allsky-focus -d ~/focus2 --shutter 4000000   # -d 指定存檔資料夾（預設 ~/focus）
```
- 命令列有給 rpicam 參數時，**完全取代**預設參數；常用的參數可以寫進 `site.conf` 的 `FOCUS_ARGS="..."` 當預設
- 啟動時會印出實際使用的參數；預覽開不起來會提示可直接測試的 `rpicam-hello` 指令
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
camera 1    : allsky05abcd-01  exposures=S:100 L:4000000  cull=UNCALIBRATED (mark only)
   last      2026-12-02T10:30:00+08:00 S ok UNCALIBRATED
   last      2026-12-02T10:30:00+08:00 L ok UNCALIBRATED
allsky-capture.timer    : active
allsky-monitor.service  : active
allsky-cleanup.timer    : active
```

- [ ] `last` 兩行都是 `ok`
- [ ] `ls ~/allsky05abcd-01/$(date +%Y%m)/$(date +%d)/AllSkyImage/L/` 有 `.dng` 與 `.jpg`
- [ ] `tail ~/allsky05abcd-01/logs/allsky_$(date +%Y%m%d).log` 沒有 ERROR
- [ ] `timedatectl` 顯示 `System clock synchronized: yes`
- 有同步時：
  - [ ] 伺服器的資料夾有收到檔案
  - [ ] `allsky-edge monitor --once` 有輸出 `st_server_connected ... 1`

---

## 12. 啟用廢檔清洗（校正）

每台相機的讀取雜訊不同，「全黑」門檻 `thr_black` 要**逐台校正**。
**校正前只會標記、不會刪除任何檔案**，所以新站可以放心先跑。

- 至少跑滿 **2 個晚上**後執行：
  ```bash
  allsky-edge calibrate
  # 成功會顯示：Culling is now ACTIVE for allsky05abcd-01 (thr_black=...)
  ```
  夜間樣本不足時會拒絕啟用，再多等幾天重試即可。
  - 會隨機抽 200 張 DNG 計算，Pi 4 約要 3～5 分鐘；每 20 張顯示一次進度和預估剩餘時間。
    建議在 tmux 裡跑（遠端斷線也不會中斷）。中途 Ctrl+C 是安全的，結果要算完才會寫入。
  - 升級前拍的舊 DNG 也能用：cull 0.2.1 起依每張 DNG 自己的白階換算到 16-bit 尺度，
    12-bit 和 16-bit 的站用同一套門檻（見 `docs/DATA_FORMAT.md`）。
- 已知門檻值（例如同型相機已校正過）：
  ```bash
  allsky-edge set-thr --thr 150
  ```
- 關閉清洗：`allsky-edge set-thr --remove`

被刪除的影格在 `AllSkyImage/culled/{S,L}/*_thumb.png` 留有縮圖，
`frames_YYYYMMDD.jsonl` 中有完整紀錄（`cull_label`、統計值、`culled: true`），可事後稽核。

---

## 13. 日常維運與疑難排解

**更新程式**
```bash
allsky-edge update --check   # 只檢查：0 = 已是最新，10 = 有新版本
allsky-edge update           # 列出新版本的變更，確認後更新（加 -y 不詢問）
```
更新會依序：拉取新版 allsky-cull 映像 → 等目前的拍攝結束 → 切換到新版程式 →
重跑 `install.sh --non-interactive --skip-packages`（重啟服務）。
- `site.conf` 不會被改動，原本的設定全部保留；更新時不會改主機名稱
- 程式資料夾裡的檔案被改過、或有沒推上 GitHub 的 commit 時，會停下來不更新
- `install.sh` 失敗時會自動退回原本的版本
- 更新完會列出拍攝、監控、清理三個服務的狀態，沒有在跑的會顯示 WARNING
- 新版本需要安裝新的系統套件時，加 `--packages`
- 剛裝好、還沒登出再登入的 shell 沒有 docker 權限，拉映像會改用 `sudo`，可能會要求輸入密碼。
  映像沒拉成功時，程式照樣更新，但最後會再印一次
  `WARNING: the cull image was NOT updated`，照它給的指令補拉即可：
  `sudo docker pull ghcr.io/lettatw/allsky-cull:latest && allsky-edge site-info`
- 結果寫進站上的 log（`logs/allsky_YYYYMMDD.log`，`[UPDATE]`），新版本號會隨 `site.yaml` 同步到伺服器

0.4.0 以前的版本沒有 `update` 指令，第一次要手動更新：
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
| `allsky-edge update --check` | 檢查有沒有新版本 |
| `journalctl -u allsky-capture -n 50` | 拍攝程式的系統 log |
| `systemctl list-timers 'allsky*'` | 下次執行時間 |

**停用／移除**
```bash
sudo systemctl disable --now allsky-capture.timer allsky-monitor.service allsky-cleanup.timer
```
（資料與設定不會被刪除。）

**疑難排解**
| 症狀 | 檢查 |
|------|------|
| `capture_status: error`、log 有 `no cameras available` | 排線是否插好、`rpicam-hello --list-cameras`；對焦程式是否還開著 |
| `cull_label: ERROR` | `docker images` 有沒有 allsky-cull；`groups` 是否含 docker（重新登入） |
| 時間不對 | `timedatectl`；`sudo timedatectl set-ntp true` |
| 伺服器收不到 | `allsky-edge monitor --once` 看 `st_server_connected`；伺服器是否已接受裝置與資料夾（第 8 節）；網路受限考慮第 9 節 |
| 磁碟快滿（log 有 WARN Disk usage） | 伺服器是否斷線太久；`BUFFER_DAYS` 是否太大；不同步時要自行搬走資料 |
| 長曝 timeout | 曝光時間是否超過拍攝間隔；`journalctl -u allsky-capture` |

---

## 14. 附錄

**Pi 上的目錄**
```
~/allsky-edge/                     程式（git）
~/.config/allsky-edge/site.conf    本站設定（不進 git）
~/.config/allsky-edge/camera_calib.csv  清洗門檻
~/.allsky-staging/                 暫存區（拍完、清洗前）
~/<單位名稱>/                      資料夾（同步時即 Syncthing 資料夾）
  YYYYMM/DD/AllSkyImage/{S,L}/     影像 .dng + 預覽
  YYYYMM/DD/AllSkyImage/culled/    被刪影格縮圖
  YYYYMM/DD/frames_YYYYMMDD.jsonl  影格紀錄
  logs/allsky_YYYYMMDD.log         文字 log
  _station/                        單位與站點資訊
    site.yaml, site_history/, camera_calib.csv
    telemetry/telemetry_YYYYMMDD.jsonl
```

**檔名規則**：`<YYYYMMDDhhmmss>_<曝光代碼>`，時間為本地時間；
曝光代碼 = 微秒的前三位有效數字 + 10 的次方數（200µs → `2000`，8s → `8004`）。

資料欄位定義見 [DATA_FORMAT.md](DATA_FORMAT.md)。
