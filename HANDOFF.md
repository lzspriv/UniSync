# UniSync 開發交接

更新：2026-12-30 06:23（台北時間，UTC+8）。程式基準 [`02e65c5`](https://github.com/lzspriv/UniSync/commit/02e65c5)，觀察快照 [`6f589cd`](https://github.com/lzspriv/UniSync/commit/6f589cd)。這是開發決策紀錄，不是即時監控。

**現在先查排程間隔，再決定是否開放試用。** [儀表板](https://lzspriv.github.io/UniSync/) 已上線，目標是使用者設定一次訂閱，就能靠 Discord 或 Telegram 收到符合條件的校園公告。目前維持自用，尚未完成小規模試用驗收。

## 接手先做

1. **確認排程缺口。** 在 [Auto Scraper](https://github.com/lzspriv/UniSync/actions/workflows/scrape.yml) 比較定時工作的建立、啟動、完成時間，區分未觸發、等待 runner、爬取過慢或取消。每小時整點是設定值，不是實際送達承諾。不要用手動補跑掩蓋缺口。
2. **讀七天報告。** [Seven-Day Report](https://github.com/lzspriv/UniSync/actions/workflows/observation.yml) 由 GitHub 執行，不必開本機。觀察窗為 2026-12-29 22:32:47 至 2027-01-05 22:32:47，預定 1 月 5 日 23:47 結算。打開該輪 **Summary**，把結果與連結補到本檔。若未執行或紀錄不齊，在這個報告工作流程選 **Run workflow → main**；不要誤選爬蟲。首次[試跑](https://github.com/lzspriv/UniSync/actions/runs/52544432683)只驗證了報告能產生。
3. **補真實帳號驗收。** 取得同意後用專用測試帳號完成 Google 登入、勾選共用分類與兩個關鍵字、儲存、重新登入及 Live Feed 核對。同篇新公告應合併來源，兩個測試管道各實收一次；重跑不重送。取消分類與關鍵字後重新登入，再用另一篇公告確認兩端均未收件。不以正式訂閱者試送。
4. **確認兩個異常來源。** `cve_competition` 仍是解析失敗，先確認原分類是否停刊或移站；`mndirc_news` 憑證過期，待站方換證後重測，保留舊預覽。不要把失敗改成允許空白或關閉 TLS 驗證。見[原始診斷](SCRAPER_REPORT.md#尚未恢復)。

## 已驗證與未驗證

| 項目 | 已有證據 | 還不能推論 |
| --- | --- | --- |
| 爬蟲與快取 | [PR #4](https://github.com/lzspriv/UniSync/pull/4) 後[靜默同步](https://github.com/lzspriv/UniSync/actions/runs/52532321861)成功；失敗分類保留舊預覽 | 舊預覽可見不代表此次抓取成功 |
| 訂閱與通知 | [PR #5](https://github.com/lzspriv/UniSync/pull/5) 已部署。桌機與手機匿名測試均全選 768；取消共用分類後為 767。儲存、重登入與失敗重試已用模擬服務測試 | 正式 OAuth、資料庫權限與兩端實收仍待驗收 |
| 正式排程 | [首輪正常同步](https://github.com/lzspriv/UniSync/actions/runs/52587027947)於 12 月 30 日 02:40:39 完成。732 個有公告、34 個確認空白、2 個異常。2,968 篇已知公告補了 104 個分類關聯，沒有新公告，推播 0 次 | 證明補標籤未觸發重送，不能證明新通知可送達 |
| 觀察報告 | [PR #6](https://github.com/lzspriv/UniSync/pull/6) 已合併。[前一次成功排程](https://github.com/lzspriv/UniSync/actions/runs/52431271322)完成於 12 月 29 日 10:50:06，至首次正常同步相隔 **15 小時 50 分 33 秒** | 依既定邊界計算，這一窗已超過 6 小時門檻；其餘週統計仍待結算 |

試用門檻：七天自動排程成功率至少 95%、逾時取消 0 次、最長成功間隔不超過 6 小時，且至少 95% 的成功輪次在原 768 個分類中有 730 個以上可用。還須通過真實帳號與收件驗收。未達標先定位及修復，再開新觀察窗，通過後才邀請 3 至 5 人試用。

**這不是滾動週報。** 重跑只會重算原區間；若未達標需重開新觀察窗，請先在本檔保留舊結果，再依[維護指南](CONFIG_MAINTENANCE.md#七天觀察報告)一併更新報告程式、工作流程與測試的區間設定。

## 從哪裡改

| 任務 | 入口與不可破壞的行為 |
| --- | --- |
| 調整來源 | [設定檔](config/university-config.json) 同時供選單和爬蟲使用。保留分類 ID；先重用 selector preset，需特例再看[分派入口](src/scraper.py)與[註冊表](src/scrapers/registry.py)。新增、移除及快取同步依[維護指南](CONFIG_MAINTENANCE.md)。 |
| 抓取與預覽 | [主流程](src/main.py) → [按主機排程](src/source_runner.py) → [健康判定](src/source_health.py) → [預覽寫入](src/preview_writer.py)。確認空白與解析失敗必須分開。不要手改產生的 JSON 來修解析問題。 |
| 訂閱與 Live Feed | [選單](js/main.js)、[認證及儲存](js/auth.js)、[全域關鍵字](js/keywords.js)。`ed_news`、`gipa_news`、`ba_news`、`gbs_news` 各有兩個入口，依 ID 連動。儲存先新增後移除，不是單一交易；中斷可重試。 |
| 查重與通知 | [網址識別](src/announcement_identity.py) → [分類寫入](src/announcement_repository.py) → [接收端合併](src/notifier.py) → [傳送](src/delivery.py)。已知網址後來多出分類，只補關聯，不通知任何人。超過 10 天只補登；剛好 10 天或日期未知仍可通知，置頂不例外。 |
| 投遞異常 | 同輪只對建立連線逾時或短期限流的目標重試一次。已寫入後若中斷，沒有跨輪補發佇列。分辨平台接受、失敗、結果不明與訂閱查詢異常；不要刪公告來觸發重送。 |

資料庫依賴既有 Supabase 的 `profiles`、`user_subscriptions`、`announcements` 與 `(url, category_id)` 唯一約束。前端優先使用 `get_user_feed`，失敗時改查資料表。完整初始化腳本尚未納入版本控制；公開試用前要另驗證空庫重建及帳號間資料隔離。2026-12-31 已完成全庫 Git 歷史清查：未曾洩漏後端私鑰或推播憑證，但歷史已刪除物件含課程個資且尚缺開源基礎檔；完整清單存於本機 `docs/archive/OPEN_SOURCE_AUDIT.md`，如需改寫歷史須等 2027-01-05 七天觀察報告結算後再執行。Email、RSS 和設定檔搬入 SQL 暫緩。

## 安全接手

在儲存庫根目錄執行。先看本機變更，再比對遠端；排程會自行提交快取，勿覆蓋其他人的工作。環境安裝見 [README](README.md#本機開發)。

```powershell
git status -sb
git fetch origin main
git log -5 --oneline origin/main
.\.venv\Scripts\python.exe scripts\validate_config.py
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests
```

- [CI](.github/workflows/ci.yml) 涵蓋 Python 測試與設定檢查。PR #6 本機基準：117 項測試、15 項子測試通過。改前端另跑 `node --test tests/subscriptions.test.cjs`，需 Playwright 和瀏覽器，見[測試說明](CONFIG_MAINTENANCE.md#訂閱與推播驗證)。
- 唯讀抽查：`.\.venv\Scripts\python.exe scripts\check_all_sources.py --category-id cve_competition --category-id mndirc_news`。會連校網；異常回傳 1，不寫資料庫或推播。
- **正式寫入需先確認。** 手動執行爬蟲時，`category_id` 有值才是唯讀；留空或執行 `src/main.py` 都會寫入且可能通知。`--silent` 仍寫入且不補發。`scripts/test_telegram_notification.py` 會實送。

## 維護這份文件

每次完成一個里程碑，更新頂端時間、基準、下一步與驗證證據。用「日期、PR 或執行連結、結果、仍待驗收」取代過期描述。不要逐輪抄錄快取、憑證或用戶資料。操作細節放維護指南，歷史實驗留在[爬蟲驗收報告](SCRAPER_REPORT.md)。舊版 Gemini 交接、早期盤點、穩定化計畫與開源前歷史清查報告已封存於本機 `docs/archive/`（未納版控），僅供參考，不是目前的部署或驗收結論。
