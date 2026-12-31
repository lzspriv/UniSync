# UniSync

接手開發請先讀[開發交接](HANDOFF.md)，查看目前進度、待驗收項目與安全測試方式。調整公告來源請看[設定維護指南](CONFIG_MAINTENANCE.md)。

UniSync 是一個針對國立臺灣師範大學公告來源設計的公告同步與通知系統。專案目標是把分散在各學術單位、行政單位、研究中心網站上的公告整合起來，讓使用者可以依照「單位分類」或「全域關鍵字」訂閱，並在有新公告時透過 Discord 或 Telegram 收到通知。

這個專案目前包含：

- 靜態前端儀表板：Google 登入、公告來源選單、公告預覽、Live Feed、通知偏好設定。
- Python 爬蟲引擎：定時抓取各校網公告，解析日期、標題、連結、置頂公告與特殊網站格式。
- Supabase 後端：儲存使用者、訂閱偏好、公告資料與全域關鍵字。
- GitHub Actions 自動化：設定為每小時整點排程，實際啟動及完成時間以執行紀錄為準。

## 文檔導覽

| 文檔 | 用途 |
| --- | --- |
| [README.md](README.md) | 專案總覽、系統架構、本機快速啟動與目錄結構 |
| [HANDOFF.md](HANDOFF.md) | 開發交接主檔：目前進度、待驗收項目、試用門檻與程式碼修改入口 |
| [CONFIG_MAINTENANCE.md](CONFIG_MAINTENANCE.md) | 設定與維運操作說明：來源規則、唯讀檢查、七天觀察報告、推播重試與資料庫維護 |
| [SCRAPER_REPORT.md](SCRAPER_REPORT.md) | 爬蟲可靠性修復（766 / 768 可用）與並行擷取、批次查重效能驗收紀錄 |
| [AGENTS.md](AGENTS.md) | AI 代理與開發者協作守則 |

## 專案特色

- 支援大量校內來源：目前設定檔包含 768 個公告分類、46 組 selector preset。見[爬蟲驗收報告](SCRAPER_REPORT.md)。
- 多層級訂閱選單：依行政組織、學術單位、學院、系所、中心與公告類型整理。
- 分類訂閱：同一分類可從不同單位找到，勾選和取消會連動，計數與儲存只算一次。父層半選表示只訂閱了一部分。
- 全域關鍵字雷達：使用者可以輸入關鍵字，未來只要新公告標題或來源命中就會通知。
- 公告預覽：前端會讀取 `category-previews.json`，不用每次打開頁面都查 Supabase。
- Live Feed：登入後顯示使用者訂閱與全域關鍵字命中的近期公告。
- 通知管道：目前支援 Discord Webhook 與 Telegram Bot。
- 去重處理：同一公告若出現在多個分類，會以 URL 正規化後合併處理。
- 置頂公告處理：針對部分網站的置頂公告避免誤判為最新公告。

## 系統架構

```mermaid
flowchart LR
    A["GitHub Actions<br>每小時排程"] --> B["Python Scraper"]
    B --> C["config/university-config.json"]
    B --> D["Supabase<br>announcements"]
    B --> E["category-previews.json"]
    D --> F["Discord / Telegram 通知"]
    G["index.html 靜態前端"] --> H["Supabase Auth<br>Google Login"]
    G --> I["Supabase DB<br>profiles / subscriptions / announcements"]
    G --> E
```

整體流程：

1. GitHub Actions 依排程執行 `src/main.py`。
2. `main.py` 讀取 `config/university-config.json` 中的公告來源設定。
3. `source_runner.py` 按主機分組，最多同時處理三組。同組循序抓取，依設定順序合併公告。
4. 先批次確認已知網址，未命中時仍逐筆檢查原網址、正規化網址及別名。
5. 新公告寫入 Supabase `announcements`。已知網址在其他分類再次出現時，只補齊缺少的分類，不重新推播。
6. 非靜默模式下，系統只對符合日期條件的新公告比對分類訂閱與全域關鍵字。
7. 若命中，透過 Discord 或 Telegram 發送通知。
8. 輸出 `category-previews.json` 與 `source-health.json`。抓取失敗時保留上次預覽，詳見[維護指南](CONFIG_MAINTENANCE.md)。

## 前端功能

前端入口是 `index.html`，搭配 `css/style.css` 與 `js/` 內的模組。

- `js/auth.js`：Supabase 初始化、Google 登入、使用者通知設定、訂閱儲存。
- `js/main.js`：訂閱選單、公告預覽、Live Feed、公告聚合顯示。
- `js/keywords.js`：全域關鍵字新增、刪除、預覽與同步。
- `js/menu-data.js`：載入 `config/university-config.json`，建立前端選單資料。

使用者登入後可以：

- 勾選公告分類。
- 儲存 Discord Webhook。
- 儲存 Telegram Bot Token 與 Chat ID。
- 新增全域關鍵字。
- 查看近期 Live Feed。
- 點擊眼睛圖示預覽各分類近期公告。

## 後端與資料庫

後端主要使用 Supabase，核心資料表包含：

- `profiles`：使用者通知設定與全域關鍵字。
- `user_subscriptions`：使用者訂閱的分類。
- `announcements`：爬蟲同步後的公告資料。

完整資料庫初始化腳本尚未納入版本控制。同步需既有資料表與 `announcements(url, category_id)` 唯一約束。只做本機測試與來源檢查無須資料庫。

GitHub Actions 執行爬蟲時需要使用 Supabase service role key，請放在 GitHub Repository Secrets：

- `SUPABASE_URL`
- `SUPABASE_KEY`

前端使用的是 Supabase publishable/anon key，可以公開放在靜態頁中；資料安全主要依靠 Supabase RLS policy 控制。

## 爬蟲設定

公告來源集中管理在：

- `config/university-config.json`

設定檔主要分成：

- `schema`：前端訂閱選單的階層結構。
- `categories`：每個公告分類的實際 URL、owner、label 與爬取設定。
- `selectorPresets`：可重複使用的 selector/parser 設定。

新增公告來源時，通常只需要：

1. 在 `categories` 新增分類設定。
2. 在 `schema` 中把分類放到對應單位底下。
3. 若網站格式特殊，新增或調整 `selectors.parser`。
4. 新增或移除分類時先執行 `python scripts/sync_category_previews.py`，再做設定檢查。

更完整的維護規則請看 [CONFIG_MAINTENANCE.md](CONFIG_MAINTENANCE.md)。

## 本機開發

### 1. 安裝 Python 依賴

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
```

### 2. 建立環境變數（只做唯讀測試可略過）

在專案根目錄建立 `.env`：

```env
SUPABASE_URL=你的 Supabase URL
SUPABASE_KEY=你的 Supabase service role key
```

### 3. 驗證設定、執行測試與唯讀抽查

```powershell
python scripts\validate_config.py
python -m pytest -q -p no:cacheprovider tests
python scripts\check_all_sources.py --category-id gismee_news
```

若修改前端訂閱或選單邏輯，可另跑瀏覽器隔離測試 `node --test tests/subscriptions.test.cjs`（環境需求見[設定維護指南](CONFIG_MAINTENANCE.md#訂閱與推播驗證)）。

### 4. 執行爬蟲同步

注意：此步驟會寫入 Supabase、更新本機快取，且可能實際通知訂閱者。測試來源請用上一步的唯讀指令。

```powershell
python src\main.py
```

### 5. 啟動前端

前端是靜態頁，可以用 VS Code Live Server 或任一靜態伺服器開啟 `index.html`。

若要讓 Google 登入在正式網址可用，請到 Supabase Dashboard 設定：

- Authentication > URL Configuration > Site URL
- Authentication > URL Configuration > Redirect URLs

把正式部署網址加入允許清單。

## GitHub Actions

自動化工作流程位於 `.github/workflows/`：

- **`scrape.yml`（UniSync Auto Scraper）**：每小時整點排程（上限 45 分鐘），先驗證設定再抓取公告、寫入 Supabase、發送通知，並以 `[skip ci]` 自動提交有變動的 `category-previews.json` 與 `source-health.json`。手動觸發時填入 `category_id`（單一 ID 或 `all`）為唯讀檢查；勾選 `silent`（或尚無非空 `source-health.json` 時）為靜默寫入不推播。操作細節見[設定維護指南](CONFIG_MAINTENANCE.md#實站來源檢查)。
- **`ci.yml`（CI）**：於 PR、推送 `main` 或手動觸發時執行設定驗證、Python 測試套件與語法編譯檢查。
- **`observation.yml`（UniSync Seven-Day Report）**：唯讀統計指定七天觀察窗內的排程紀錄與歷史健康快照，輸出驗收摘要，不連資料庫也不爬校網。詳見[設定維護指南](CONFIG_MAINTENANCE.md#七天觀察報告)。

## 通知邏輯

新公告通知會由兩種條件觸發：

- 分類訂閱：公告所屬分類符合使用者勾選的分類。
- 全域關鍵字：公告標題、來源或分類標籤包含使用者設定的關鍵字。

同一則公告如果同時符合多個分類或多個關鍵字，依 Discord Webhook 或 Telegram Bot 與 Chat ID 組合去重。Live Feed 合併同一公告的來源，選單與關鍵字各顯示一個觸發標籤。

依臺北時間，早於今天往前 10 天的公告只補登，不通知，置頂也不例外。剛好 10 天仍可通知。未知或無法解析的日期不填入今天，另列為日期未知，仍可觸發。

Actions 摘要按管道匿名統計平台接受、失敗、結果不明與同輪重試次數，不跨排程補發。重試條件與投遞邊界詳見[設定維護指南](CONFIG_MAINTENANCE.md#訂閱與推播驗證)。

目前支援：

- Discord Webhook
- Telegram Bot API

尚未完成：

- Email 通知
- RSS 輸出

## 專案結構

```text
UniSync/
├── .github/workflows/
│   ├── ci.yml                        # 設定驗證、Python 測試與語法檢查
│   ├── observation.yml               # 七天觀察期唯讀統計報告
│   └── scrape.yml                    # 每小時自動爬蟲與手動唯讀抽查
├── config/university-config.json     # 公告來源、selector preset 與前端選單設定
├── css/style.css                     # 前端樣式
├── js/
│   ├── auth.js                       # 登入、通知偏好、訂閱同步
│   ├── keywords.js                   # 全域關鍵字管理
│   ├── main.js                       # 選單、預覽、Live Feed
│   └── menu-data.js                  # 載入選單設定
├── scripts/
│   ├── check_all_sources.py          # 實站唯讀健康檢查
│   ├── observation_report.py         # 七天排程與健康快照統計
│   ├── refresh_category_previews.py  # 更新指定分類預覽快取
│   ├── sync_category_previews.py     # 增刪分類後對齊預覽結構
│   ├── test_telegram_notification.py # Telegram 本機實送測試
│   └── validate_config.py            # 設定檔與預覽結構驗證
├── src/
│   ├── main.py                       # 爬蟲同步主流程入口
│   ├── config_loader.py              # 設定讀取與 preset 展開
│   ├── source_runner.py              # 按主機分組並行與穩定排序
│   ├── source_health.py              # 來源健康判定與 Actions 摘要
│   ├── scraper.py                    # 解析器分派
│   ├── scraper_http.py               # HTTP 連線與 TLS 處理
│   ├── scraper_parsing.py            # 共用 HTML 欄位與置頂解析
│   ├── scrapers/                     # 通用與各站專用解析器
│   ├── announcement_identity.py      # 公告 URL 正規化與跨分類合併
│   ├── announcement_repository.py    # Supabase 批次查重與分類寫入
│   ├── notifier.py                   # 訂閱／關鍵字比對與通知組裝
│   ├── delivery.py                   # 接收端單次重試與匿名結果統計
│   ├── preview_writer.py             # 預覽快取輸出與失敗保護
│   └── date_utils.py                 # 日期正規化與新鮮度計算
├── tests/                            # Python pytest 測試與前端 Playwright 隔離測試
├── AGENTS.md                         # AI 代理與開發者接手守則
├── HANDOFF.md                        # 開發交接主檔與待驗收清單
├── CONFIG_MAINTENANCE.md             # 設定與日常維運操作指南
├── SCRAPER_REPORT.md                 # 爬蟲可靠性與效能專項驗收報告
├── category-previews.json            # 前端各分類最新公告預覽快取
├── source-health.json                # 各分類最新健康狀態與連續失敗紀錄
├── index.html                        # 正式靜態前端入口
└── Dashboard_Preview.html            # 早期獨立 UI 原型
```

## 已知限制

- 各單位網站格式不一致，部分來源需要客製 parser。
- 有些網站顯示的是活動日期而非發布日期，可能不適合作為公告通知來源。
- 有些校內網站連線較慢或 SSL 設定較舊，GitHub runner 可能比本機更容易 timeout。
- 目前 GitHub Actions 仍需要在大量來源下控制執行時間。
- 前端是靜態頁，敏感操作依賴 Supabase RLS 與 service role key 分離。

## 未來可擴充方向

- 將爬蟲分批執行，降低單次 GitHub Actions 負擔。
- 增加 Email 通知。
- 提供 RSS feed。
- 在後台顯示各來源健康狀態與最近爬取時間。
- 增加使用者端通知測試按鈕。
- 將前端瀏覽器隔離測試納入 CI，並補齊可重建空資料庫的初始化 SQL 腳本。

## 專案定位

UniSync 不是單純的爬蟲練習，而是一個把「資料擷取、資料庫、登入權限、通知推播、前端體驗、自動化部署」串在一起的校園資訊同步工具。它的核心價值是降低使用者追公告的成本，讓公告從「需要每天自己去找」變成「有重要更新時主動通知」。
