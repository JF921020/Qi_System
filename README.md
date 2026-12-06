# Qi 無線充電預測工具

以 Django 管理 Rx IC／Charger IC 效率資料，並在瀏覽器即時計算無線充電效率、輸入功率與各階損耗。支援公司 AD 帳號登入（經 AD 驗證 API）、CSV／Excel 多電壓匯入、效率曲線檢視與編輯，以及歷史機型紀錄（含線圈圖片）。

## 功能概覽

- **即時計算**：計算在瀏覽器以 JavaScript 執行，調整參數時不呼叫後端。
- **IC 資料庫**：保存型號、電壓、曲線或固定效率、來源與最後修改者；Rx IC 與 Charger IC 分開管理。
- **多電壓匯入**：既有電壓不覆蓋，新電壓照常新增，重複項目以紅字提示。
- **曲線工作台**：搜尋 X 值、依 X 遞增顯示、分頁與即時 SVG 繪圖。
- **歷史數據**：機型規格與線圈圖片存於資料庫；Rx／Charger IC 關聯到 IC 設定，卡片依該曲線查表效率。
- **帳號**：計算頁與 IC 清單公開；以公司 AD 帳號登入後即可使用所有功能（IC 資料寫入、歷史數據）。

資料庫保存 IC 設定、歷史機型（含線圈圖片）與平台帳號，不保存匯入用的原始 Excel／CSV。數位化工具的自訂曲線僅供當次計算。

## 本機啟動（Windows／PowerShell）

### 1. 準備環境

需要：

- Python 3.11 以上（Pillow 13 需求；Pillow 12 以下有已知漏洞，見 `outputs/security/`）
- MariaDB 10.6 以上（或 MySQL 8）；`mysqlclient` 在 Windows 有預編譯套件，Linux 需先安裝 `libmariadb-dev`、`pkg-config`、`gcc`
- Node.js（僅執行 JS 測試時需要；網站本身不需前端建置）

套件安裝在專案根目錄的虛擬環境 `.venv`（已排除於 Git）。安裝 Python 時勾選「Add to PATH」；伺服器上另勾選「Install for all users」，讓 Windows 服務帳號讀得到 venv 引用的基底 Python。以下命令均在含 `manage.py` 的專案根目錄執行：

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

之後文件中的 `python` 命令都假設已啟用 venv（提示字元前出現 `(.venv)`）；開新的終端機要重新執行 `.venv\Scripts\Activate.ps1`。若 PowerShell 拒絕執行指令碼，可執行 `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`，或不啟用而直接以 `.venv\Scripts\python.exe` 取代 `python`。

- venv 內寫死建立時的路徑，不可從其他電腦或資料夾複製，請在每台機器的專案根目錄自行建立。
- 升級 Python 次版本（例：3.12 → 3.13）後，刪除 `.venv` 重新建立並重裝套件。

### 2. 建立資料庫

資料庫使用 `utf8mb4` 字元集與不分大小寫的定序（`_ci`），與程式的機型、型號重複判斷一致：

```sql
CREATE DATABASE qi_platform CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'qi_app'@'%' IDENTIFIED BY '請替換為強密碼';
GRANT ALL PRIVILEGES ON qi_platform.* TO 'qi_app'@'%';
```

`migrate` 需要建立資料表的權限。執行 Django 測試會另建 `test_qi_platform`，需再授權：`GRANT ALL PRIVILEGES ON test_qi_platform.* TO 'qi_app'@'%';`。

### 3. 環境設定 `.env`

首次設定時複製範本（已有 `.env` 請直接編輯）：

```powershell
Copy-Item .env.example .env
```

本機開發的最小設定：

```dotenv
DB_NAME=qi_platform
DB_USER=qi_app
DB_PASSWORD=你的資料庫密碼
DB_HOST=127.0.0.1
DB_PORT=3306
DJANGO_DEBUG=true
DJANGO_SECRET_KEY=
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
FORCE_SCRIPT_NAME=
AD_AUTH_URL=http://127.0.0.1:15678/webhook/8822ffd2-f822-441a-bd4c-da30bd70f143
AD_AUTH_API_USER=merry
AD_AUTH_API_PASSWORD=與測試用 AD 驗證服務相同的 API 密碼
```

| 變數 | 預設 | 說明 |
| --- | --- | --- |
| `DJANGO_DEBUG` | `false` | 未設定即為正式模式，此時必須提供 `DJANGO_SECRET_KEY`；本機開發請設 `true` |
| `DJANGO_SECRET_KEY` | — | `DEBUG=true` 且留白時每次啟動隨機產生（重啟後登入狀態會失效） |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1,[::1]` | 只填主機名稱，不含協定、埠號或路徑 |
| `DJANGO_REQUIRE_LOGIN` | `false` | 設 `true` 時全站需登入才能瀏覽（IC 曲線、歷史數據、線圈圖檔與附件）；網站可從外網連到時建議開啟 |
| `DJANGO_HTTPS` | `false` | 全站 HTTPS 時設 `true`：啟用 Secure Cookie、HTTPS 轉向與 HSTS；本機 HTTP 開發勿設定 |
| `DJANGO_SSL_REDIRECT` | `true` | 僅 `DJANGO_HTTPS=true` 時有效；由 IIS 負責轉向時可設 `false` |
| `DJANGO_HSTS_SECONDS` | `3600` | 僅 `DJANGO_HTTPS=true` 時有效；確認穩定後可調為 `31536000` |
| `DJANGO_SESSION_HOURS` | `8` | 登入有效時數；`DJANGO_SESSION_EXPIRE_AT_BROWSER_CLOSE`（預設 `true`）關閉瀏覽器即登出 |
| `DJANGO_AUDIT_LOG_FILE` | `logs/audit.log` | IC 匯入／修改／刪除的稽核日誌 |
| `DB_ENGINE` | `mysql` | MariaDB／MySQL。仍可設 `mssql` 連 SQL Server，但需另裝 `mssql-django` 與 ODBC Driver 18 |
| `DB_PORT` | — | MariaDB 預設 `3306` |

產生金鑰（已有正式金鑰請沿用，不可使用曾出現在 Git 歷史中的值）：

```powershell
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

`.env` 已排除於 Git；不要把真實密碼或 OAuth 憑證填入 `.env.example`。

### 4. 初始化並啟動

```powershell
python manage.py migrate
python manage.py check
python manage.py collectstatic --noinput
python -m waitress --listen=127.0.0.1:8000 config.wsgi:application
```

開啟 <http://127.0.0.1:8000/>。Ctrl+C 停止；修改 Python 或模板後需重啟，修改靜態資源後需重新 `collectstatic` 並重啟。

測試時要讓同網路的其他電腦連入，改成監聽所有網卡，並把本機的主機名稱或 IP 加入 `DJANGO_ALLOWED_HOSTS`：

```powershell
python -m waitress --listen=0.0.0.0:8000 config.wsgi:application
```

此時 Windows 防火牆需允許 TCP 8000（建議限制來源網段）。登入時 AD 密碼會經過網路傳送，其他電腦要登入時建議改用下方「Windows Server」的 HTTPS 架構，或經 SSH Tunnel 連線。

另開 PowerShell 檢查，兩者應回傳 HTTP 200：

```powershell
curl.exe -s -o NUL -w "%{http_code}\n" http://127.0.0.1:8000/accounts/login/
curl.exe -I http://127.0.0.1:8000/static/main/qi-tool.css
```

## AD 帳號登入

網站只使用公司 AD 帳號登入：登入頁送出帳號密碼後，由後端呼叫「AD 驗證 API」核對（`apps/accounts/ad.py`），平台不保存密碼，不提供平台自有的帳號密碼登入，也不開放 Django `/admin/`。登入不需要 HTTPS 回呼或第三方網站，內網 HTTP 與 SSH Tunnel 都能使用。

**AD 驗證 API 介面**（美律 AD 驗證 API 與測試用服務相同）

| 項目 | 內容 |
| --- | --- |
| 請求 | `POST AD_AUTH_URL`，標頭 `Authorization: Basic base64(AD_AUTH_API_USER:AD_AUTH_API_PASSWORD)`，本文 `{"username": base64(帳號), "password": base64(密碼)}` |
| 成功 | 2xx 且 `{"success": true}` |
| 帳密錯誤 | `{"success": false}` → 顯示「AD 帳號或密碼錯誤」，並計入失敗次數 |
| API 帳密錯誤 | 401／403 且沒有 `success` 欄位 → 「拒絕本系統的連線帳號」 |
| 其他 | 連不到或回應異常 → 「無法連線／回應異常」 |

帳號 `MERRY\joseph`、`joseph@merry.com.tw`、`JOSEPH` 都視為 `joseph`。同一帳號連續失敗 `AD_LOGIN_MAX_FAILURES` 次（預設 5）會鎖定 `AD_LOGIN_LOCK_SECONDS` 秒（預設 900）；同一來源 IP 的上限是 4 倍。

```dotenv
AD_AUTH_URL=http://127.0.0.1:15678/webhook/8822ffd2-f822-441a-bd4c-da30bd70f143
AD_AUTH_API_USER=merry
AD_AUTH_API_PASSWORD=API 連線密碼
# HTTPS 憑證：留白＝驗證；內部 CA 填 CA 憑證檔路徑；false＝不驗證（僅限測試）
AD_AUTH_VERIFY=
```

### 測試用 AD 驗證服務與切換到美律

`docker/ad-auth/` 是自製的測試用 AD 驗證服務，介面、路徑與埠號都和美律 AD 驗證 API 相同。測試環境指向它；正式環境只要把 `AD_AUTH_URL` 的主機改成美律的位址，並填入美律提供的 API 帳密，程式完全不用改。

| 環境 | `AD_AUTH_URL` |
| --- | --- |
| Docker（`--profile ad-mock`） | `http://ad-auth:15678/webhook/8822ffd2-f822-441a-bd4c-da30bd70f143` |
| 同一台機器直接執行 | `http://127.0.0.1:15678/webhook/8822ffd2-f822-441a-bd4c-da30bd70f143` |
| 正式（美律） | `https://<美律主機>:15678/webhook/8822ffd2-f822-441a-bd4c-da30bd70f143` |

```bash
# Docker：.env.docker 設定 AD_MOCK_API_PASSWORD，且 AD_AUTH_API_PASSWORD 填相同的值
docker compose --profile ad-mock up -d --build
docker compose exec ad-auth python ad_auth_server.py user add autotest     # 新增測試帳號（密碼輸入時不顯示）
docker compose exec ad-auth python ad_auth_server.py user list

# 不用 Docker：複製 docker/ad-auth/.env.example 為 .env 並填 AD_MOCK_API_PASSWORD
cd docker/ad-auth
python3 ad_auth_server.py user add autotest
nohup python3 ad_auth_server.py serve >> ad_auth.log 2>&1 &
python3 ad_auth_server.py check autotest      # 以平台相同格式呼叫 API，確認服務與帳密
```

測試帳號只保存 PBKDF2-SHA256 雜湊。切換到美律前，可在平台主機執行 `python3 docker/ad-auth/ad_auth_server.py check <自己的帳號> --url <美律網址>`，先確認連線與帳密都正常。

| 身分 | 權限 |
| --- | --- |
| 訪客（未登入） | 使用計算頁、瀏覽 IC 清單；看不到歷史數據 |
| 平台使用者（以 AD 帳號登入即是） | 所有功能：匯入、編輯、刪除 IC 設定；新增歷史數據，並檢視／編輯／刪除／匯出自己新增的紀錄（別人的紀錄看不到） |

要停用某個帳號，將資料庫 `accounts_platform_user` 該列的 `is_active` 設為 0。先前以 Google 登入建立的帳號仍保留在資料庫（登入方式顯示「Google（已停用）」），但無法再登入。這些帳號的歷史數據要改由 AD 帳號接手時，需在資料庫將該列的 `ad_username` 設為對應的 AD 帳號。

寫入操作與登出受 CSRF 保護。平台使用者存於 `accounts_platform_user`，IC 最後修改者與歷史數據量測人員皆關聯此資料表。

## IC 效率資料匯入

### 操作與命名

1. 以管理者身分進入 `/ics/rx/` 或 `/ics/charger/`，選擇「匯入效率資料」。
2. 上傳 UTF-8 CSV 或 `.xlsx`。Excel 須選一張工作表；列出工作表時不寫入資料庫。
3. 檔案沒有電壓欄時手動填電壓（例如 `3.8`、`5`、`12`）；有電壓欄時以檔案為準。
4. 查看新增訊息與紅字提醒，重新載入計算頁即可使用新設定。

型號取自 CSV 檔名或 Excel 工作表名稱：移除 `Charger`／`cherger`／`Rx` 前綴及 `_5V`、`_3.8V` 等末尾電壓後綴，再產生「型號_電壓」設定名稱。例如 `Charger_MP2733_5V.csv` → 型號 `MP2733`。

編輯 IC 資料時，設定名稱不開放修改：畫面上僅顯示，並隨 IC 型號／工作電壓即時同步；儲存時一律由後端依「型號_電壓V」重新產生（歷史資料未填電壓時為型號本身），送出的名稱會被忽略。若新名稱與同類 IC 既有設定衝突，會在 IC 型號欄位提示且不儲存。

- **檔名的 `_5V` 不作為電壓來源**，沒有電壓欄仍須手動輸入。
- Rx／Charger 類別由匯入頁面決定，不由檔名前綴決定。
- 設定的「來源」會自動附上電壓來源與檔名／工作表名稱；表頭前的說明列不會匯入，也不加入來源。

### CSV 格式與電壓來源

多電壓範例（虛構資料，每個電壓至少 3 個有效點）：

```csv
voltage_v,current_ma,efficiency_percent
5,100,80
5,500,90
5,1000,92
9,100,82
9,500,91
9,1000,93
```

沒有電壓欄時，手動輸入的電壓套用於整份檔案：

```csv
current_ma,efficiency_percent
100,80
500,90
1000,92
```

| 資料 | 支援欄名與單位 |
| --- | --- |
| 電流 | `current_ma`／`Iout (mA)`，或 `current_a`／`Iout (A)` |
| 功率 | `power_w`／`Pout (W)` |
| 百分比效率 | `efficiency_percent`／`效率 (%)`／`效率(%)`，0～100 |
| 小數效率 | `efficiency_fraction`／`效率（小數）`，0～1 |
| 優先電壓 | `VBAT (V)`／`VBAT`／`vbat_v` |
| 其他電壓 | `voltage_v`／`工作電壓 (V)`／`VIN (V)` |

同時有 VBAT 與 VIN 時使用 VBAT，VBAT 空白或無效也不會逐列改用 VIN。沒有 VBAT 時須能唯一辨識其他電壓欄。手動電壓不會篩選檔案內的電壓。電流與功率同時存在時優先使用電流。

### 重複電壓的處理

以 **IC 類別＋型號（不分大小寫）＋電壓** 判斷重複，不比較效率內容。假設資料庫已有 Charger／MP2733／5V：

| 匯入內容 | 處理結果 |
| --- | --- |
| 5V、9V、12V | 5V 不寫入並以紅字提醒；新增 9V、12V |
| 只有 5V | 留在匯入頁，紅字提示沒有可新增的電壓 |
| 無電壓欄，手動填 5V | 電壓欄顯示紅字，拒絕匯入 |
| 無電壓欄，手動填 9V | 新增 9V |

既有曲線、名稱、來源與最後修改資訊保持不變；要更新既有曲線請使用編輯功能。同一份無電壓欄的檔案手動填不同電壓會視為不同設定，請自行確認量測條件。

### 驗證與限制

- 上限 5 MB、10000 列（含表頭與說明）、每列 100 欄；表頭須在前 10 列內。
- 每個非空電壓組至少 3 點；X 必須非負且同組不可重複；匯入時依 X 排序。
- 空白效率略過，0% 保留；整組效率空白時不建立該電壓並提示；全部沒有有效點時拒絕匯入。
- 非數值、非有限值、超出範圍、公式或不支援的格式會回報錯誤。
- Excel 效率依儲存格顯示精度四捨五入後換算，`General` 保留原值；CSV 使用原始數值。
- 重複電壓的內容仍須通過驗證；任一組資料錯誤或新設定名稱衝突會阻止整批新增。
- 新增在資料庫交易中進行，失敗會回滾；同時匯入發生衝突時可能需要重試。

## 歷史數據紀錄

不另設管理頁，全部在效能計算頁操作：

- **新增**：管理者在計算頁左側按「💾 紀錄到歷史數據」，視窗會帶入目前的電池（容量、電壓、C-rate、充電時數）、線圈規格（Type、尺寸、Ls、Q、DCR、線圈效率，隔磁片填 NCS）與所選 Rx／Charger IC（「自訂效率」不是資料庫 IC，維持未關聯）。**機型名稱與客戶／專案為必填**；機型重複或數值不合法時在欄位下顯示紅字，不會寫入。充電電流＝容量 × C-rate ÷ 1000、功率＝電流 × 電壓，由系統計算。儲存後切到「💾 歷史數據」分頁。
- **編輯／刪除**：在歷史數據分頁的卡片檢視按「✎ 編輯資料／圖片」，可修改欄位、追加或刪除線圈圖片、刪除機型。**只有新增該筆紀錄的量測人員可以檢視、編輯或刪除**（含線圈圖片／文件與 Excel 匯出）；其他人（含其他管理者與未登入訪客）看不到這筆紀錄，直接呼叫 API 或圖片網址會得到 404。沒有量測人員的舊紀錄任何管理者皆可檢視與編輯。機型名稱仍為全站唯一，與他人紀錄同名時會被要求改名。
- **量測人員**：新增時自動記錄目前登入者（名稱與平台使用者 ID），不可修改；只有本人看得到自己的紀錄。
- **線圈圖片／文件**：一次可選多個，數量不限。圖片為 PNG／JPEG／WebP／GIF，單張 3 MB 以內，像素總數上限 4000 萬，以 Pillow 驗證，可在卡片預覽。文件為 PDF、Word（.doc/.docx）、Excel（.xls/.xlsx）、PowerPoint（.ppt/.pptx），單檔 20 MB 以內，以檔頭／Office 套件結構確認內容與副檔名相符；文件不提供預覽，`/history/images/<id>` 一律以 `Content-Disposition: attachment` 回應供下載。兩者都存入資料庫（`history_coilimage.data`，`varbinary(max)`）。
- **刪除 IC**：歷史資料保留，關聯改為「未關聯」。

JSON API：`/history/api/records/`（新增）、`/history/api/records/<id>/`（更新）、`<id>/delete/`、`<id>/images/<圖片id>/delete/`，皆限管理者、POST 並檢查 CSRF。分頁資料由主頁以 `json_script`（`#qi-history`）提供，只包含目前登入者自己的紀錄；未登入者拿到空清單。

## 曲線與計算方式

- 工作台使用 SVG：X 軸固定從 0 到搜尋結果的最大 X 值，分成 10 格（最大值為 0 時只顯示零刻度）；Y 軸為效率 0～100%。搜尋影響圖表範圍，表格分頁不影響；超過 300 點時保留完整連線但不逐點畫圓點。
- 資料庫可保存 W、A、mA 軸；mA 資料傳到計算頁前換算為 A。曲線採線性插值，超出範圍時使用端點效率並提示；固定效率不隨電流或功率改變。
- 電壓是量測條件，不會自動限制計算頁的 IC 選項；請選擇符合實際條件的曲線，並確認 Rx 效率是否已含線圈／Tx 損耗。歷史展示引用目前曲線，不是不可變的量測快照。
- 計算入口為 `qi-tool-calculation.js` 的 `calculate()`，UI 由 `triggerCalc()` 更新。此工具使用經驗模型，結果不等同硬體實測。

## 部署

### Windows Server

架構：「使用者 →（HTTPS 443）IIS →（http 127.0.0.1:8000）Waitress → Django」。IIS 負責憑證與 HTTP→HTTPS 轉向，Waitress 只監聽本機，8000 埠不對外開放。

**1. 事前準備**

- 向 IT 申請固定 IP、內部 DNS 名稱（例：`qi.example.com`）與該名稱的 SSL 憑證；防火牆只開 443（及 80 供轉向）。
- 安裝 Python（Install for all users、Add to PATH）、MariaDB、IIS，以及 IIS 的 [URL Rewrite](https://www.iis.net/downloads/microsoft/url-rewrite) 與 [Application Request Routing](https://www.iis.net/downloads/microsoft/application-request-routing) 模組、[NSSM](https://nssm.cc/)。
- 資料庫依「建立資料庫」一節建立 `qi_app` 帳號，不要使用 `sa`。

**2. 程式與設定**

在專案根目錄（例：`D:\Qi_System`）建立 venv 並安裝套件（不需系統管理員身分）：

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

`.env` 至少設定：

```dotenv
DJANGO_DEBUG=false
DJANGO_SECRET_KEY=正式環境專用金鑰
DJANGO_ALLOWED_HOSTS=qi.example.com,localhost,127.0.0.1
DJANGO_HTTPS=true
DB_NAME=qi_platform
DB_USER=qi_app
DB_PASSWORD=強密碼
DB_HOST=127.0.0.1
DB_PORT=3306
AD_AUTH_URL=https://<美律主機>:15678/webhook/8822ffd2-f822-441a-bd4c-da30bd70f143
AD_AUTH_API_USER=美律提供的 API 帳號
AD_AUTH_API_PASSWORD=美律提供的 API 密碼
AD_AUTH_VERIFY=C:\certs\merry-ca.pem
FORCE_SCRIPT_NAME=
```

備份資料庫後於已啟用 venv 的終端機執行：

```powershell
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py check --deploy
```

**3. 註冊 Windows 服務（NSSM）**

可用 `deploy\windows\install-service.ps1` 一次完成步驟 2 的 venv／套件／`migrate`／`collectstatic`／`check --deploy` 與本步驟（需系統管理員 PowerShell；可重複執行，服務已存在時會更新設定並重啟，紀錄超過 10 MB 自動輪替）：

```powershell
.\deploy\windows\install-service.ps1          # NSSM 不在 PATH 時加 -Nssm C:\路徑\nssm.exe；不想 migrate 加 -SkipMigrate
```

手動設定的對應命令：

```powershell
New-Item -ItemType Directory -Force D:\Qi_System\logs | Out-Null
nssm install QiSystem "D:\Qi_System\.venv\Scripts\python.exe" "-m waitress --listen=127.0.0.1:8000 --url-scheme=https --threads=8 config.wsgi:application"
nssm set QiSystem AppDirectory D:\Qi_System
nssm set QiSystem AppStdout D:\Qi_System\logs\waitress.log
nssm set QiSystem AppStderr D:\Qi_System\logs\waitress.log
nssm set QiSystem Start SERVICE_AUTO_START
nssm start QiSystem
```

服務必須直接指定 venv 內的 `python.exe`（服務不會執行 `Activate.ps1`），用它啟動即會載入 venv 的套件；專案不在 `D:\Qi_System` 時請一併替換路徑。重建 venv 後需 `nssm restart QiSystem`。`--url-scheme=https` 讓 Django 把經 IIS 轉入的請求視為 HTTPS（Waitress 本身不提供 TLS），搭配 `DJANGO_HTTPS=true` 不會產生轉向迴圈。

**4. IIS 反向代理**

可用 `deploy\windows\setup-iis.ps1` 完成下列 1–4（需系統管理員 PowerShell，憑證須先匯入「本機電腦 → 個人」）。站台根目錄預設為 `C:\inetpub\qi-system`，只放 `web.config`，不指向專案資料夾：

```powershell
Get-ChildItem Cert:\LocalMachine\My | Format-List Subject, Thumbprint, NotAfter   # 查憑證指紋
.\deploy\windows\setup-iis.ps1 -HostName qi.example.com -CertThumbprint <指紋>
```

手動設定步驟：

1. 新增站台，繫結 https 443、主機名稱 `qi.example.com` 與憑證（另加 http 80 繫結供轉向）。
2. 伺服器層級 →「Application Request Routing Cache」→「Server Proxy Settings」→ 勾選 **Enable proxy**。
3. 保留原始 Host（`DJANGO_ALLOWED_HOSTS` 依賴它）：

   ```powershell
   & $env:windir\system32\inetsrv\appcmd.exe set config -section:system.webServer/proxy /preserveHostHeader:true /commit:apphost
   ```

4. 站台根目錄放 `web.config`（完整版見 `deploy/windows/web.config`，另含錯誤回應直通與上傳大小設定）：

   ```xml
   <configuration>
     <system.webServer>
       <rewrite>
         <rules>
           <rule name="ToHttps" stopProcessing="true">
             <match url="(.*)" />
             <conditions><add input="{HTTPS}" pattern="off" /></conditions>
             <action type="Redirect" url="https://{HTTP_HOST}/{R:1}" redirectType="Permanent" />
           </rule>
           <rule name="ToWaitress" stopProcessing="true">
             <match url="(.*)" />
             <action type="Rewrite" url="http://127.0.0.1:8000/{R:1}" />
           </rule>
         </rules>
       </rewrite>
     </system.webServer>
   </configuration>
   ```

其他代理架構請參考 [Waitress 反向代理文件](https://docs.pylonsproject.org/projects/waitress/en/stable/reverse-proxy.html)。

**5. AD 登入**

確認伺服器連得到 `AD_AUTH_URL`（內部 CA 簽發的憑證需設定 `AD_AUTH_VERIFY`）後，以 AD 帳號登入一次測試。

**6. 更新程式**

```powershell
nssm stop QiSystem
git pull
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python manage.py migrate          # 先備份資料庫
python manage.py collectstatic --noinput
nssm start QiSystem
```

### Linux

先依 [Microsoft 文件](https://learn.microsoft.com/sql/connect/odbc/linux-mac/installing-the-microsoft-odbc-driver-for-sql-server) 安裝 `msodbcsql18` 與 `unixodbc`：

```bash
python3 -m venv .venv            # Debian／Ubuntu 需先安裝 python3-venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput
python -m waitress --listen=127.0.0.1:8000 config.wsgi:application
```

對外服務另需反向代理、HTTPS 與服務管理（如 systemd）。

### Docker

映像檔以 `python:3.12-slim-bookworm` 為基礎，已內含 MariaDB 用戶端函式庫（`libmariadb3`）與 XGBoost 需要的 `libgomp1`，建置時自動執行 `collectstatic`，以非 root 帳號 `qi` 透過 Waitress 在容器 8000 埠提供服務。相關檔案：`Dockerfile`、`docker-compose.yml`、`docker/entrypoint.sh`、`.env.docker.example`、`.dockerignore`。

```bash
cp .env.docker.example .env.docker      # 填入資料庫、DJANGO_SECRET_KEY、DJANGO_ALLOWED_HOSTS 等
docker compose up -d --build            # 連既有的 MariaDB
docker compose --profile db up -d --build   # 開發測試：一併啟動 MariaDB 11.4 容器並建立資料庫與帳號
docker compose logs -f web
```

- 設定值都放在 `.env.docker`（不進版控），各項說明同 `.env.example`；本機的 `.env` 不會被建進映像檔。
- 容器內的 `localhost` 是容器本身：外部 MariaDB 填主機名稱或 IP；Docker Desktop 連本機 MariaDB 用 `host.docker.internal`；`--profile db` 時 `DB_HOST=db`，並讓 `MARIADB_DATABASE／USER／PASSWORD` 與 `DB_NAME／USER／PASSWORD` 相同。
- `DJANGO_MIGRATE_ON_START=true` 時容器啟動會先執行 `migrate`。正式機建議設為 false，先備份資料庫再手動執行 `docker compose run --rm web python manage.py migrate`。
- 對外埠預設 8000，可用 `QI_HTTP_PORT` 調整。前面有 Nginx／IIS 反向代理時設定 `WAITRESS_TRUSTED_PROXY`（代理在別台或另一個容器填 `*`），讓 Waitress 採用 `X-Forwarded-Proto／For`；全站 HTTPS 另設 `DJANGO_HTTPS=true`。
- 測試環境加上 `--profile ad-mock` 一併啟動測試用 AD 驗證服務（見「AD 帳號登入」）。
- 更新程式：以控制台「SSH 上傳部署」上傳程式後執行 `docker compose up -d --build`，或 `git pull` 後執行同一指令。上傳的圖檔與附件存在資料庫；稽核日誌存在 `qi-logs` volume。

### 靜態檔案與子路徑

- WhiteNoise 提供 `collectstatic` 收集到 `staticfiles/` 的資源。頁面 CSS／JS 網址帶 `?v=<版本>`，版本取自 `main`、`ICmanage` 靜態檔的最後修改時間，更新後瀏覽器會自動抓新版。
- 若入口是 `/proxy/8000/` 且代理轉送時會移除此前綴，設定 `FORCE_SCRIPT_NAME=/proxy/8000`；網站在根目錄時留白。

## 測試與維護

```powershell
python manage.py check
python manage.py test apps.main apps.ICmanage apps.accounts apps.history config
```

- 測試會建立測試資料庫並自動寫入 12 筆原內建 IC 設定（`config/test_runner.py`，資料來自 `apps/main/tests/fixtures/seed_ic_settings.json`）；正式資料庫不會寫入這些資料。
- Django 測試會透過 Node.js 一併執行瀏覽器端 JS 測試，也可單獨執行，例如 `node apps/main/tests/js/request_flow.cjs`。
- 測試涵蓋計算、AD 登入（以模擬回應測試 API 介面、帳號對應、失敗鎖定與錯誤訊息）、CSV／Excel 匯入、重複電壓、交易回滾、曲線互動與歷史數據；不代表美律 AD 驗證 API、IIS 或實際伺服器已通過驗證。

| 位置 | 內容 |
| --- | --- |
| `apps/<app>/tests/test_*.py` | Django 測試 |
| `apps/<app>/tests/js/*.cjs` | 瀏覽器端 JS 測試（Node.js，無額外依賴） |
| `apps/<app>/tests/fixtures/` | 測試資料，例如曲線基準、舊版計算結果 |
| `apps/<app>/tests/helpers.py` | 共用輔助，例如 AD 登入模擬、JS 計算呼叫 |
| `config/tests/` | 部署設定、轉址與資料庫錯誤解析測試 |

| 狀況 | 檢查位置 |
| --- | --- |
| CSS／圖表更新未生效 | 是否已 `collectstatic` 並重啟服務 |
| `DisallowedHost` | `DJANGO_ALLOWED_HOSTS` 與代理傳送的 Host |
| 登入顯示「尚未設定 AD 驗證服務」 | `.env`／`.env.docker` 是否填了 `AD_AUTH_URL`、`AD_AUTH_API_USER`、`AD_AUTH_API_PASSWORD` |
| 登入顯示「無法連線至 AD 驗證服務」 | 平台能否連到 `AD_AUTH_URL`；測試服務是否已啟動（Docker 用 `--profile ad-mock`）；HTTPS 憑證是否需設定 `AD_AUTH_VERIFY` |
| 登入顯示「拒絕本系統的連線帳號」 | `AD_AUTH_API_USER／AD_AUTH_API_PASSWORD` 與 AD 驗證服務的設定不一致 |
| 登入顯示「登入失敗次數過多」 | 等 `AD_LOGIN_LOCK_SECONDS` 秒後再試，或重啟平台清除計數 |
| 匯入後沒有新增資料 | 紅字是否列出全部重複電壓，或有格式／名稱錯誤 |
| 無法編輯歷史數據 | 是否為該筆紀錄的量測人員 |
| 資料庫結構錯誤 | 程式與 migration 是否同步；先備份，再查 `showmigrations` |

請定期備份資料庫（平台帳號、IC 設定與含線圈圖片的歷史數據）；刪除 IC 不會自動恢復原始資料。

## 程式位置

| 路徑 | 用途 |
| --- | --- |
| `config/settings.py`、`.env.example` | Django 與環境變數設定 |
| `config/context_processors.py` | 靜態資源版本號（`asset_version`） |
| `config/db_errors.py` | 解析資料庫錯誤代碼，儲存失敗時顯示 |
| `config/test_runner.py` | 測試用 IC 種子資料 |
| `config/wsgi.py` | Waitress 使用的 WSGI 入口 |
| `apps/main/templates/main/index.html` | 主計算頁 |
| `apps/main/static/main/qi-tool-calculation.js` | 計算與輸入驗證 |
| `apps/main/static/main/qi-tool-*.js` | 互動、歷史、數位化與診斷；`qi-tool-history-record.js` 為歷史數據視窗 |
| `apps/main/templates/main/history_dialog.html`、`apps/history/views.py` | 歷史數據視窗與 JSON API |
| `apps/history/` | 歷史機型與線圈圖片：模型、圖片驗證（`images.py`）、前端資料（`catalog.py`） |
| `apps/ICmanage/importer.py` | CSV／Excel 解析、電壓分組與數值驗證 |
| `apps/ICmanage/forms.py`、`views.py` | 匯入重複判斷、儲存與訊息 |
| `apps/ICmanage/models.py`、`catalog.py` | IC 模型與前端曲線目錄 |
| `apps/ICmanage/static/ICmanage/curve-workbench.js` | SVG 曲線、軸刻度與點位互動 |
| `apps/accounts/` | AD 登入（`ad.py` 呼叫 AD 驗證 API）、平台帳號 |
| `docker/ad-auth/` | 測試用 AD 驗證服務（與美律 AD 驗證 API 相同介面） |

## 已知落差

`setup-mssql.ps1`、`start-server.ps1` 不在此專案中，本文件已改用直接命令。
