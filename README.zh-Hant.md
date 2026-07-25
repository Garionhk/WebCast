# WebCast 📡

> 語言：[English](README.md) ・ **繁體中文**

透過受密碼保護的公開網址進行遠端瀏覽器串流 —— 封裝為單一可攜式 Windows `.exe`。

WebCast 在主機端的內建無頭 Chromium 中**本機**算繪網站，只把 JPEG 影格串流給單一遠端檢視者，並把輸入事件回傳。檢視者可在任何網頁瀏覽器中，透過通道（tunnel）建立的公開網址檢視並操控該頁面 —— 檢視端不需安裝任何軟體，主機端除了封裝在 exe 內的瀏覽器以外，也不需要任何瀏覽器。

- **僅支援 Windows。** 透過 PyInstaller `--onefile` 產生單一可攜式 `.exe`。
- **不需系統瀏覽器** —— 內建可攜式的 Chrome for Testing，於首次啟動時解壓縮。
- **單一使用者、單一工作階段** —— 同一時間僅允許一位檢視者。
- **原生 CDP** —— 直接透過 Chrome DevTools Protocol 驅動瀏覽器（不使用 Playwright / Selenium / pyppeteer）。
- **上限 8–15 fps 的 JPEG 畫面串流**，於伺服器端節流。
- **密碼保護**，採用 PBKDF2 雜湊、簽章式工作階段 Cookie、依 IP 的登入鎖定，以及導覽時的 SSRF 防護。

---

## 運作原理

```
 檢視者（任何瀏覽器）                            主機（本 exe）
 ┌───────────────────┐    公開網址      ┌──────────────────────────────────┐
 │  畫布 + 輸入       │◀──────────────▶ │  通道（cloudflared / ssh）        │
 │  (viewer.html)    │     tunnel      │            │                      │
 └───────────────────┘                 │   FastAPI + Uvicorn (127.0.0.1)   │
        ▲  JPEG 影格                    │            │  WS /stream          │
        │  輸入事件                     │   BrowserManager（原生 CDP）       │
        └───────────────────────────────│            │                      │
                                        │   無頭 Chrome for Testing          │
                                        └──────────────────────────────────┘
```

1. 內建 Chromium 於首次啟動時解壓縮一次到 `%LOCALAPPDATA%\WebCast\chromium\`。
2. 以無頭模式啟動，並在自動選取的空閒連接埠上開啟遠端偵錯。
3. WebCast 透過 CDP 連線、附掛到頁面目標（flatten 模式）、將視口設為 1280×800，並啟動 JPEG 畫面串流。
4. FastAPI 提供登入頁與檢視頁，以及雙向的 `/stream` WebSocket。影格傳給檢視者（依 `fps_cap` 節流）；滑鼠／鍵盤／捲動事件回傳並透過 CDP 派送到頁面。
5. 通道（預設為 Cloudflare quick tunnel）把本機伺服器公開在一個公開網址上，並顯示於系統匣。

---

## 從原始碼執行

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python build\fetch_chromium.py        REM 下載 Chrome for Testing 至 build\
python -m webcast.main
```

首次啟動時，WebCast 會（透過系統匣對話框）提示你設定密碼，接著解壓縮 Chromium、啟動伺服器與通道，並在系統匣顯示公開網址。用任何瀏覽器開啟該網址、輸入密碼，即可看到遠端頁面。在上方網址列輸入網址即可導覽。

> 從原始碼執行時，`build\fetch_chromium.py` 必須已產生 `build\chrome-win64.zip`（或在 config 資料庫中將 `browser_path` 設為現有的 `chrome.exe`）。封裝後的 exe 已內含 Chromium，兩者皆不需要。

---

## 建置單一 exe

```bat
build\build.bat
```

此指令會：

1. 建立 venv 並安裝 `requirements.txt` 與 PyInstaller，
2. 下載 Chrome for Testing（Stable, win64）→ `build\chrome-win64.zip`，
3. 下載 `cloudflared.exe` → `build\cloudflared.exe`，
4. 對 `build\webcast.spec` 執行 PyInstaller，
5. 產生 **`dist\WebCast.exe`**。

結果可在**未安裝 Python、也未安裝瀏覽器**的乾淨 Windows 電腦上執行。

完成首次完整建置後，若只變更了程式碼，可使用快速重建路徑（略過 venv、相依套件安裝與下載，僅重新執行 PyInstaller）：

```bat
build\build.bat rebuild
```

### 預期大小與首次啟動行為

- exe 約 **120–180 MB** —— Chromium 內含其中，此為預期結果。
- **首次啟動**時，exe 會解壓縮 Chromium 一次到 `%LOCALAPPDATA%\WebCast\chromium\<tag>\`（數秒）。並寫入標記檔，使後續啟動偵測到既有解壓縮而快速啟動。
- 設定與密碼存放於 `%LOCALAPPDATA%\WebCast\config.db`。

---

## 設定

設定存放於 `%LOCALAPPDATA%\WebCast\config.db`（SQLite，單一資料列）。可在 WebCast 停止時用任何 SQLite 工具編輯，或從系統匣變更密碼與啟動／停止通道與切換語言。

| 設定                  | 預設         | 說明                                                  |
|-----------------------|--------------|-------------------------------------------------------|
| `local_port`          | `8765`       | FastAPI 綁定的本機連接埠（通道將其公開）。            |
| `fps_cap`             | `12`         | 伺服器端影格率上限（實務上限制於 8–15）。             |
| `tunnel_provider`     | `cloudflare` | `cloudflare` 或 `localhostrun`。                      |
| `allow_internal`      | `0`          | 若為 `1`，SSRF 防護允許私有／回送目標。               |
| `browser_path`        | （空）       | 明確指定的 `chrome.exe`；略過內建解壓縮。            |
| `viewer_policy`       | `reject`     | `reject` 拒絕第二位檢視者，或 `takeover` 接手。       |
| `language`            | `en`         | UI 預設語言：`en` 或 `zh-Hant`。                      |
| `lockout_max_attempts`| `5`          | 鎖定前，每個 IP 的失敗登入次數。                      |
| `lockout_cooldown_secs`| `300`       | 鎖定持續秒數。                                        |

### 語言

- UI 提供 **English** 與 **繁體中文**。
- 從**系統匣選單 →「語言」**設定操作端的預設語言（亦套用於系統匣與對話框）。
- 每位**檢視者**可在登入頁或檢視頁右上角點按語言連結自行切換；該選擇以 Cookie 保存，不影響其他人。

### 通道供應者

- **cloudflare**（預設）：執行內建的 `cloudflared.exe tunnel --url …`，並使用配發的 `*.trycloudflare.com` 網址。若內建二進位檔遺失，會改用 `PATH` 上的 `cloudflared`。
- **localhostrun**：使用 Windows 內建的 OpenSSH 用戶端（`ssh -R 80:127.0.0.1:<port> nokey@localhost.run`）—— 不需封裝任何東西。需有 Windows OpenSSH 用戶端（Windows 10/11 內建）。

---

## 安全性說明

- **請把公開網址視為面向惡意網際網路。** 任何取得該網址者都能到達登入頁；只有密碼能保護工作階段。
- **密碼**：以 PBKDF2-HMAC-SHA256 雜湊（≥200,000 次迭代、每次安裝隨機鹽）存於 SQLite。絕不以明文儲存或記錄。無原生加密相依套件。
- **工作階段**：簽章且帶時間戳的 Cookie（`itsdangerous`），`HttpOnly` + `SameSite=Lax`。除鎖定計數器外無伺服器端工作階段儲存。
- **登入鎖定**：某 IP 失敗達 `lockout_max_attempts` 次後，鎖定 `lockout_cooldown_secs` 秒。
- **SSRF 防護**：`/navigate` 拒絕非 `http(s)` 協定，以及解析到私有／回送／連結本機範圍（127/8、10/8、172.16/12、192.168/16、169.254/16、`::1`、`fc00::/7` …）的主機，除非已設定 `allow_internal`。
- **單一使用者／單一工作階段**：僅一個瀏覽器工作階段與一位活躍檢視者。第二位檢視者會被拒絕（或依 `viewer_policy` 接手）。
- **綁定於 localhost**：伺服器僅在 `127.0.0.1` 監聽；對外曝露完全經由你控制的通道。從系統匣停止通道會立即下線。

> 內建的 Chrome for Testing 為原生 Chromium，無設定檔資料；以可拋棄的暫存設定檔執行，並於結束時刪除。

---

## 疑難排解

- **系統匣顯示通道啟動失敗**：Cloudflare quick tunnel 偶爾在某些網路上受到速率限制或封鎖。可從系統匣重試，或將 `tunnel_provider` 切換為 `localhostrun`。
- **檢視者顯示「已有檢視者連線」**：這是單一檢視者政策。關閉另一個分頁，或將 `viewer_policy` 設為 `takeover`。
- **白色畫面**：遠端瀏覽器啟動於 `about:blank`（白色頁面）。在網址列輸入網址即可載入內容。
- **首次啟動較慢**：這是一次性的 Chromium 解壓縮；後續啟動很快。
- **找不到記錄檔**：路徑為 `%LOCALAPPDATA%\WebCast\webcast.log`（`AppData` 預設為隱藏資料夾）。按 **Win+R**，貼上 `%LOCALAPPDATA%\WebCast` 後按 Enter 即可開啟。
