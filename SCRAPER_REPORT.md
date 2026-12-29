# UniSync 爬蟲可靠性驗收

2026-12-29，本機分支 `codex/scraper-reliability`，基準 `origin/main@1bce0ea`。本次只讀取公開公告、在隔離測試中模擬寫入，未執行正式同步、推播、合併或推送。

## 結論

保留全部 768 個分類 ID。修復 23 個原本抓不到公告的分類。最終 **732 個有公告、34 個有明確空白證據、2 個異常**，可用率 766 / 768 = **99.74%**。即使只計有公告的分類，也有 732 個，超過 730 個目標。這是本機當日檢查結果，不是近期排程的成功率或通知送達率。

| 觀測 | 修改前 | 修改後 |
| --- | ---: | ---: |
| 有公告 | 710 | 732 |
| 候選公告，未跨分類去重 | 3,386 | 3,488 |
| 空白 | 舊工具依設定標示 32 個，未逐項驗證 | 34 個確認空白 |
| 其他異常 | 舊工具列 26 個未預期零筆 | 1 個無法判讀、1 個憑證過期 |

兩次全量檢查皆使用三個工作執行緒、無額外空白重試。第二輪原始結果為 733 個有資料、34 個確認空白、1 個解析失敗。之後取消微奈米中心原有的憑證驗證例外，重測該站與 `cve_competition`、`mtc_news`、`ilo_news`，以上最終數字以這四項結果覆蓋第二輪，並非又發出 768 次請求。修改前後同時有公告的 709 個分類，筆數與首筆標題、網址、日期均相同。未逐篇人工比對所有外部公告。

## 來源修復

| 來源與分類 | 問題及處理 | 本機結果 |
| --- | --- | --- |
| 教育學院學士班 `tpicoe_news` | 舊站逾時，依[校方學術單位表](https://www.ntnu.edu.tw/static.php?id=colleges)改用 [GETI 最新消息](https://www.geti.ntnu.edu.tw/index.php/category/uncategorized/) | 1 個恢復 |
| LOHAS-EMBA `csremba_*` | 原數字路徑 404，改用[最新消息](https://www.csremba.ntnu.edu.tw/index.php/category/news-zh/)及最新公告、師生榮耀、活動剪輯子分類 | 4 個恢復 |
| 表演藝術 `bdppa_*`、`gipa_recruitment` | 原學程 403、研究所徵才 404。[官方整併說明](https://www.gipa.ntnu.edu.tw/index.php/about/)及[最新消息](https://www.gipa.ntnu.edu.tw/index.php/latest-news/)確認改用同一網站。保留兩組訂閱 ID，學士班排除只標碩士班的文章，保留共通和雙標籤公告。研究所既有選單仍按系網分類。 | 8 個恢復 |
| 歐洲文化與觀光所 `giect_news`、資訊中心 `itc_bulletin` | 404 改用[歐文所最新消息](https://www.giect.ntnu.edu.tw/index.php/news/)和[資訊中心最新消息](https://www.itc.ntnu.edu.tw/?cat=1)。保留 ITC 原文的查詢參數 | 2 個恢復 |
| 國際產學聯盟 `ilo_*` | 舊憑證指紋已不符。[現行網站](https://ilo.acad.ntnu.edu.tw/tw/news)使用標準 CA 鏈與主機名稱驗證成功，移除過時的固定指紋設定，未關閉驗證 | 5 個恢復 |
| 永續所 `gismee_news`、`gismee_affairs` | [最新消息](https://www.gismee.ntnu.edu.tw/zh_tw/news)和所務訊息改用卡片，招生仍用表格。標題、日期與置頂分開取，避免把分類文字拼入標題 | 2 個恢復 |
| 管理所 `mba_internship` | 舊頁無內容，改用[實習經驗談](https://www.mba.ntnu.edu.tw/實習經驗談)的標題、原文連結與日期區塊 | 1 個恢復 |

- [國語教學中心](https://mtc.ntnu.edu.tw/news.htm) 先前五個分類在 GitHub 回報簽發者驗證失敗。本機標準 CA 驗證成功，最新消息和行政公布有資料，另三頁有明確的 `#nodata`。仍需 runner 驗證，不能算成已修復的 GitHub 問題。
- `pgs_affairs`、`tecs_act_curriculum`、`honorscollege_honorscollege` 均經公開頁核對，分別為明示沒有文章、表頭存在但無資料列、找不到符合條件的內容。設定明確空白條件後，下次完整同步會清除這三類已失效的舊預覽。
- 先前單輪逾時的數學教育中心、天文與重力中心、全球華文寫作中心及國際臺灣學研究中心共 18 個分類，本機檢查有資料。保留原規則。

## 尚未恢復

| 分類 | 證據與後續 |
| --- | --- |
| `cve_competition` 公民教育與活動領導學系競賽活動 | [原分類](https://cve.ntnu.edu.tw/cve/include/index.php?Page=A-2&Cate01=%E7%AB%B6%E8%B3%BD%E6%B4%BB%E5%8B%95) 回應 200，但只有無標題、無日期、無公告 ID 的空白列。[列表](https://cve.ntnu.edu.tw/cve/include/index.php?Page=A-2) 已無同名選單。保留 ID 並列為解析失敗，待系方確認是否停刊或提供替代連結。未改接無關的活動花絮。 |
| `mndirc_news` 微奈米元件檢測研究中心 | [原頁](https://mndirc.cot.ntnu.edu.tw/news.php) 標準驗證回報 `certificate has expired`。原本跳過 TLS 驗證，現已恢復驗證並禁止設定檔關閉。等網站換證後再測；目前保留舊預覽，不將它視為成功。 |

在下一次有權限的 GitHub 驗收時重查這兩項；一週後仍異常則請站方確認。未經確認不移除分類。唯讀全站指令遇到異常會回傳 1，應先看報告的失敗 ID。

## 效能與行為驗證

| 指標 | 觀測 | 解讀 |
| --- | --- | --- |
| 相同 18 個分類，先循序再三組並行 | 24.032 秒降至 7.206 秒，縮短 **70.0%** | 使用相同設定、舊正式循序方式與新執行器各跑一次。兩次 103 筆合併公告、來源集合、內容及 18 份預覽完全一致。樣本達 30% 目標；單輪對照受網路與快取影響。 |
| 全站三組並行唯讀檢查 | 修改前後分類累計 823.469 秒與 603.655 秒，減少 26.7%；第二輪實際經過 209.632 秒 | 舊唯讀工具本就並行，舊正式同步則循序。分類累計會重疊，舊工具無完整經過時間，不能推算正式環境改善百分比。 |
| 查重模擬 | 版本庫預覽取 2,936 個正規化唯一網址，全部已存在時由逐筆 2,936 次降為 92 次批次查詢 | 以模擬 Supabase 回應量測請求數。批次只快取明確命中，未命中、過長或含特殊字元仍逐筆查詢及比對別名。未量測正式資料庫延遲。 |

效能樣本 ID：`math_news`、`sls_news`、`gipa_news`、`gipa_scholarship`、`gismee_admission`、`hsnu_students`、`cla_emi`、`gise_news`、`gcwc_all`、`mest_news`、`cag_seminars`、`ime_academic_exchange`、`cos_announcement`、`cos_focal_point`、`itc_bulletin`、`assistance_news`、`assistance_admin`、`hsnu_important`。

## 分段驗收紀錄

| 本機 commit | 內容 | 測試 |
| --- | --- | --- |
| `6e89591` | 健康狀態、預覽保護和 Actions 摘要 | 73 項通過 |
| `d685903` | 修復來源、空白證據及設定檢查 | 79 項通過 |
| `1448f3c` | 依主機排程、重用連線與列表、穩定合併順序 | 82 項通過 |
| `7f3e302` | 批次查重、保留逐筆回退、階段計時 | 86 項通過 |
| `4920a17` | 恢復憑證驗證及分類錯誤原因 | 87 項通過 |
| `1ae8778` | 整合測試，檢查錯誤狀態、快取、摘要和 API 空白證據 | 90 項通過，另有 15 個子測試 |

### 上線前

1. 先依[維護指南](CONFIG_MAINTENANCE.md)抽查 `mtc_news`、`ilo_news`、`bdppa_news` 和兩項未恢復分類。未授權推送，因此這次未從 GitHub runner 重測。
2. 新站網址與舊站可能不同。首次正式同步前先比對近期公告與既有資料，避免換網址的舊文被當成新文；未知日期仍可能通知。測試帳號驗收分類、全域關鍵字和兩種接收端後再上線。
3. 上線後觀察連續 5 輪的擷取與合併、查重、寫入、推播和總耗時，再追蹤 7 天排程缺口。此次沒有調整排程頻率、超時上限、用戶資料或通知條件。
