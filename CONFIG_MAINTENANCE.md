# UniSync 設定維護指南

`config/university-config.json` 目前仍是支援單位、公告分類、公告網址、爬蟲 selector，以及前端選單結構的主要資料來源。

這份專案暫時不把爬蟲來源搬到 SQL。原因是這些設定比較像「版本化的爬蟲規則」，需要透過 Git commit、review、validation 來追蹤變更；Supabase 比較適合放公告資料、訂閱資料與通知紀錄。

## Selector Presets

當某個公告分類使用常見爬蟲結構時，請優先使用 `selectorPreset`，不要重複貼整組 `selectors`。

範例：

```json
{
  "label": "最新消息",
  "owner": "範例單位",
  "url": "https://example.ntnu.edu.tw/news/",
  "selectorPreset": "wordpress_broad"
}
```

如果某個網站大致符合 preset，但只有少數欄位需要調整，可以同時保留 `selectorPreset` 並加入少量 `selectors` override：

```json
{
  "label": "最新消息",
  "owner": "範例單位",
  "url": "https://example.ntnu.edu.tw/news/",
  "selectorPreset": "wordpress_broad",
  "selectors": {
    "pinned": ".is-sticky"
  }
}
```

Python 的 config loader 會在爬蟲前自動展開 preset，所以 `src/main.py` 和 debug 工具拿到的仍然會是完整 `selectors` 物件。

## Inline Selectors

只有在網站結構很特殊、沒有和其他分類共用時，才直接寫 inline `selectors`。

如果同一組 inline selector 出現在三個以上分類，建議提升成 `selectorPresets`，降低後續維護成本。

## 設定驗證

以下命令在啟用專案虛擬環境後執行。若分類 ID 有增刪，先用 `python scripts/sync_category_previews.py` 對齊項目，再執行：

```powershell
python scripts\validate_config.py
```

驗證器會檢查：

- `selectorPreset` 是否存在，主要 CSS 選擇器是否能編譯，是否禁止關閉 TLS 驗證
- category 是否缺少 `url`、`label`、`owner`
- schema 選單裡的 `value` 是否都有對應 category
- 每個 category 是否都有 `category-previews.json` 預覽項目
- 預覽項目是否包含 `announcements` 清單
- config 或 preview 檔案是否混入 `????` 亂碼標記

GitHub Actions 在執行爬蟲前也會先跑這個驗證。

## 實站來源檢查

需要確認所有來源仍能讀取時，可執行不連接 Supabase、不發通知、也不改預覽的健康檢查：

```powershell
python scripts\check_all_sources.py --category-id math_news --category-id ilo_news
python scripts\check_all_sources.py --workers 3 --output source-health-report.json
```

第一行是抽查，第二行是完整檢查，擇一即可。結束碼 1 代表存在異常，仍會寫出指定的檢查報告；讀取 `summary` 與 `results` 即可定位問題。需要重試時才加 `--retry-empty 1`，僅重試解析失敗、非預期空白、逾時和網路錯誤。

手動執行 UniSync Auto Scraper 時，在 `category_id` 填入分類 ID 可唯讀抽查，填 `all` 則唯讀檢查全部來源（不額外重試）。有任何異常時會顯示失敗，請看 Actions 摘要確認分類與原因。

**留空會寫入正式資料庫。** 首次部署或來源遷移時可勾選 `silent`，同樣寫入公告和預覽，但略過所有通知（包含未知日期）。下輪只通知新發現的公告，不會補發靜默寫入的內容。Actions 若未讀到非空的 `source-health.json`，會自動靜默；成功提交後後續排程自動恢復。請勿隨意刪除該檔。本機需明確執行 `python src/main.py --silent` 才是靜默模式。

正式同步與檢查共用同一個執行器。不同主機最多三組同時執行，調低負載時可用 `--workers 1` 或 `2` 檢查。同主機各分類循序開始，間隔至少 0.3 秒。單輪重複的成功列表 GET 可共用回應，但不同分頁參數仍獨立請求。結果依設定順序合併，保留原本跨分類公告的標題選擇與去重順序。

## 來源健康

| 狀態 | 判斷與處理 |
| --- | --- |
| `ok` | 有可用資料。仍需抽查發布日期、置頂與連結，未知日期不代表今天。 |
| `expected_empty` | 已允許空白，且找到經人工核對的空列表標記，或對應 API 明確提供空清單。預覽可清空。 |
| `unexpected_empty`、`parse_error`、`invalid` | 不預期空白、解析失敗或欄位不完整。核對原頁、選擇器和 API 結構。 |
| `http_error`、`timeout`、`network_error`、`tls_error`、`error` | HTTP、逾時、網路、憑證或其他異常。核對官方網址及執行環境，勿關閉驗證或將失敗改為允許空白。 |

HTML 來源必須同時符合 `allowEmpty: true` 與 `selectors.empty_selector` 才能視為正常空白。例如師培活動看板需確認列表表頭存在且對應內容區為空。不可用整個頁面或單純找不到公告作為空白證據。國際事務處 JSON 需有明確的 `highlights: []`；缺少欄位是解析失敗。新增專用解析器時，請回傳有效公告、明確空白或具體錯誤，並補上缺少結構的反例。

完整同步產生 `source-health.json`，以分類 ID 紀錄本輪狀態、原因、筆數、`checked_at`、`last_success`（均為 UTC）和 `consecutive_failures`。初次失敗且無歷史時，最後成功時間為 null。成功取得資料或確認空白會重設連續失敗次數。唯讀檢查不更新這份歷史；排程取消或提交失敗也不會把該輪狀態帶到下次 runner。

Actions 摘要包含異常 ID、原因、最後成功時間、失敗次數、沿用預覽數與各階段耗時。分類累計耗時會重疊，請使用「擷取與合併」看實際經過時間。健康檔含時間戳，因此即使預覽未變，成功排程也可能產生新提交。

各分類目前最新狀態請查閱 [source-health.json](source-health.json)；近期排程基準與待追蹤異常來源見[開發交接](HANDOFF.md)，來源修復背景見[爬蟲驗收報告](SCRAPER_REPORT.md)。

## 七天觀察報告

[UniSync Seven-Day Report](https://github.com/lzspriv/UniSync/actions/workflows/observation.yml) 僅讀取 GitHub Actions 執行紀錄和 Git 歷史，不連 Supabase、不爬校網、不推播，也不需要本機開機。結果在該次執行的 **Summary**。報告工作成功代表已產生結果，是否達標請看摘要。

- 觀察窗固定為台北時間 2026-12-29 22:32:47 至 2027-01-05 22:32:47，不含結束時間。只算 `main` 上 `scrape.yml` 由排程建立的首次執行；重跑、手動同步和唯讀檢查均不抵銷缺口。最大間隔包含觀察開始前[最後一次成功排程](https://github.com/lzspriv/UniSync/actions/runs/52431271322)至首輪成功的時間，以及尾端空窗。
- 預定台北時間 2027-01-05 23:47 結算，讓最後一輪有時間完成。若排程延遲、未啟動或仍有未完成工作，選 **Run workflow**，指定 `main` 重新產生同一區間的報告。提前執行只會顯示截至當時的資料。排程不支援指定年份，工作流程限制僅 2027 年自動產生報告；結算後可移除 `schedule`。
- 成功率目標 95%、逾時取消 0 次、最大間隔 6 小時，且至少 95% 成功輪次在原 768 個分類中有 730 個可用。只計原 ID 與來源網址未變且狀態是 `ok` 或 `expected_empty` 的分類。每輪依執行紀錄中實際產生的快取 commit 讀取快照，不拿最新快照替代歷史資料。
- 請在 GitHub 保留紀錄期間執行。缺少工作紀錄、快照或推播摘要會標為待驗收；未確認真實收件及登入的項目，仍須另行核對。
- **重設觀察窗**：此工具評估固定區間而非滾動週報，重跑只會重算原區間。若需開啟新一輪七天觀察，請先在 [HANDOFF.md](HANDOFF.md) 保留舊輪結果，再一併更新 [scripts/observation_report.py](scripts/observation_report.py)（基準 commit、起訖時間、觀察前最後一次成功時間）、[.github/workflows/observation.yml](.github/workflows/observation.yml)（排程日期與年份判斷）、[tests/test_observation_report.py](tests/test_observation_report.py) 與本節說明。

## 訂閱與推播驗證

- **共用分類**：`ed_news`、`gipa_news`、`ba_news`、`gbs_news` 各有兩個入口。以分類 ID 計算，不要用勾選框總數當作訂閱數。儲存時先新增，再分批移除這次選單可見範圍內取消的 ID（搜尋隱藏的項目也算）。這不是單筆交易；若中斷，保留畫面選取並再次儲存，會重新查詢差異。
- **跨輪分類**：`announcements` 需要 `(url, category_id)` 唯一約束。同篇公告這輪新增分類時，沿用已儲存的網址補上關聯，不修改舊列，也不通知任何接收端，包含只訂閱新分類的人。新網址若無法對應既有別名，仍視為新公告。
- **推播結果**：每篇公告按接收端去重。推播嘗試數是目標數，等於兩個管道的接受、失敗、結果不明合計，重試次數另外統計。訂閱查詢異常代表目標清單可能不完整；即使推播嘗試為零，也不能直接判定沒人訂閱。
- **同輪重試**：連線建立逾時，或平台限流且要求等待不超過 5 秒，只重試該目標一次。讀取逾時、斷線或 HTTP 5xx 可能發生在平台收到訊息之後，列為結果不明，不自動重送。明確拒絕、要求長時間等待或無法判讀的等待值也不重送。
- **限制**：只記錄各管道的合計，不在 Git 或 Actions 摘要保存接收端識別資訊。沒有跨輪投遞佇列；公告寫入後若程序中斷或通知失敗，下輪不會補發。不要藉由刪除公告觸發重送。

本機隔離測試不需正式帳號或接收端。Python 測試模擬資料庫與 HTTP；瀏覽器測試攔截頁面請求，使用本機選單與模擬登入，需另備 Node.js、Playwright 及 Chromium（若使用本機 Chrome，將環境變數 `CHROME_CHANNEL` 設成 `chrome`）：

```powershell
python -m pytest -q -p no:cacheprovider tests
node --test tests/subscriptions.test.cjs
```

瀏覽器測試需另外執行，不包含在 Python CI。Google 登入、正式資料庫寫入與實際收件仍須以獲准的測試帳號和專用接收端驗收。

## 預覽快取

`category-previews.json` 是產生出來的快取檔，不建議手動編輯。

如果只是調整 config 結構，請避免把無關的 `category-previews.json` 大量 diff 混進同一個 commit。若真的需要更新預覽，請透過爬蟲流程或針對特定分類的預覽產生腳本來更新。

只增刪分類而需要同步預覽項目時，可執行 `scripts/sync_category_previews.py`。它會保留仍存在分類的快取內容、移除多餘項目，並替新分類建立空清單。

## 建議維護流程

1. 新增或調整分類時，先找是否已有合適的 `selectorPreset`。
2. 若沒有合適 preset，再寫 inline `selectors`。
3. 增刪分類後先同步預覽項目，再跑 `python scripts/validate_config.py` 與 `python -m pytest -q tests`。
4. 用 `check_all_sources.py --category-id 分類ID` 抽查。確認後才用 `python scripts/refresh_category_previews.py --category-id 分類ID` 更新目標預覽。
5. 分開 commit：設定結構、預覽快取、UI 或 scraper 行為盡量不要混在同一個 commit。

## Supabase 欄位維護

Telegram 通知會使用 `profiles` 表的兩個欄位。首次部署此功能前，請在 Supabase SQL Editor 執行：

```sql
ALTER TABLE public.profiles
    ADD COLUMN IF NOT EXISTS telegram_bot_token text,
    ADD COLUMN IF NOT EXISTS telegram_chat_id text;
```

`telegram_bot_token` 與 `telegram_chat_id` 都有值時，後端才會送出 Telegram 通知。未填 Telegram 的使用者會維持原本 Discord 通知流程。

`get_user_feed` 是 `SECURITY DEFINER` RPC。建立或更新函式後，建議一併收斂執行權限：

```sql
REVOKE EXECUTE ON FUNCTION public.get_user_feed(uuid, integer, integer, integer, integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.get_user_feed(uuid, integer, integer, integer, integer) TO authenticated;
```

RPC 內部仍需保留 `auth.uid() = p_user_id` 檢查，避免使用者用別人的 `user_id` 讀取訂閱動態。

## Telegram 測試通知

設定 Telegram 後，可以先用本機測試腳本確認 Bot Token 與 Chat ID 是否可用：

```powershell
$env:TELEGRAM_BOT_TOKEN="你的 Bot Token"
$env:TELEGRAM_CHAT_ID="你的 Chat ID"
python scripts\test_telegram_notification.py
```

腳本只會在 log 顯示成功或 HTTP 狀態碼，不會輸出 Bot Token。

## 中文輸出與亂碼

專案檔案使用 UTF-8。GitHub Actions 已設定 `PYTHONUTF8=1` 與 `PYTHONIOENCODING=utf-8`，`src/main.py` 也會在同步入口重新設定 stdout/stderr。

如果在 Windows PowerShell 直接讀檔仍看到亂碼，通常是終端輸出編碼問題，可先執行：

```powershell
chcp 65001
```
