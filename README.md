# 明報 JUMP 小學英文科教師職位自動推送機械人

每日自動從 [明報 JUMP](https://jump.mingpao.com) 篩選**香港小學英文科學位教師（APSM / PSM / GM）**職位，並透過 Telegram Bot 推送最合適的 **3 個職位**。

---

## 功能特色

* **精準職位過濾（六重關卡）**：
  * 鎖定正式教學職位（`APSM`、`PSM`、`GM`、小學學位教師、常額／合約英文科教師），排除文書、行政、社工等非教席。
  * 自動剔除教學助理／支援／導師類非學位職位（`TA`、`ELTA`、教學助理、教師助理、課室助理、支援教師、活動導師等），同時保留明確招聘 `APSM`/`PSM` 的聯合招聘廣告。
  * 自動剔除代課（日薪／短期代課、`Supply`、`Substitute`）及外籍英語教師（`NET`、`Native-English-speaking Teacher`、外籍英語教師）。
  * 剔除以英語授課的其他科目（例如 `PE in English`、`Mathematics using English as the MOI`、`Subject Teachers (taught in English)`）及非本科活動職位（例如 `Director of English Musical`）。
  * 嚴格限定香港小學，排除中學／`DSE`／`Sec. Section`（即使由直資「中小學」發佈）、補習／國際課程中心、社福機構及內地學校；特殊學校會保留並標註 `🏷 特殊學校`。
  * 標題未標明科目時，必須在職位詳情內文出現明確任教英文科訊號（單純要求 `good command of English` 會被排除）。
* **學校類別與 18 區識別**：
  * 正確區分**官立、直資、私立／國際、津貼小學**（不會因直資／私立名校含「聖」等宗教字眼而誤判為津貼小學）。
  * 地區依序由「精準學校對照表 → 本地快取 → 內建地區字典 → Tavily API（選填）」取得，不抓取容易誤判的網站導覽列 HTML。
* **智慧時間窗與補足機制**：
  * 優先推送未發送過的新職位（`24h → 48h → 72h → 7d → 14d → 30d` 逐步放寬），按評分及刊登日期排序並優先每校只選 1 個。
  * 新職位不足 3 個時，自動以近期仍有效的已發過職位補足並標註 `🔁 已發過`。
* **高可靠性排程與故障監察**：
  * GitHub Actions 每日於香港時間 **10:17、11:17、12:17** 三重排程觸發，並設有 `concurrency` 並發鎖（避免同時共用同一 Surfshark WireGuard 金鑰斷線）與前置快檢（當日已發送時 2 秒內結束，無須重裝依賴及連線 VPN）。
  * 遇 HTTP `403`（例如 Cloudflare 反爬蟲驗證）時**快速終止**（不再浪費 7 分鐘重試 48 次），以非零狀態碼標記 Workflow 失敗，並在 [last_run.json](last_run.json) 記錄異常狀態；首次進入故障狀態時會發送**單次** Telegram 異常提醒（不會重複刷屏），待連線恢復正常發送後自動重置。

---

## 檔案結構

| 檔案 | 用途 |
| :--- | :--- |
| `mingpao_jobs.py` | 主爬蟲、過濾管線、學校分類與 Telegram 推送程式 |
| `test_filters.py` | 離線單元測試（覆蓋過濾規則、學校類別／地區及阻擋偵測） |
| `.github/workflows/mingpao.yml` | 每日排程 Workflow（含 Surfshark 香港 WireGuard VPN 及自動回寫狀態檔） |
| `.github/workflows/tests.yml` | 推送程式碼時自動執行離線單元測試的 CI Workflow |
| `last_run.json` | 每日防重複發送守衛與單次故障通知狀態 |
| `mingpao_sent_jobs.json` | 已發送職位 URL 紀錄（按順序儲存並設上限，保持 Git diff 精簡） |
| `school_district_cache.json` | 香港學校對應 18 區快取（按字母排序） |
| `requirements.txt` | Python 套件清單（`requests`、`beautifulsoup4`、`urllib3`） |

---

## GitHub Secrets 設定

請於 Repository 的 **Settings → Secrets and variables → Actions** 設定以下密鑰：

| Secret 名稱 | 必要性 | 說明 |
| :--- | :---: | :--- |
| `TELEGRAM_BOT_TOKEN` | 必填 | Telegram Bot Token |
| `TELEGRAM_CHAT_ID` | 必填 | 接收職位通知的 Telegram Chat ID |
| `WG_PRIVATE_KEY` | 必填 | Surfshark WireGuard 客戶端私鑰（用於香港出口 IP） |
| `TAVILY_API_KEY` | 選填 | 僅在學校不在本地字典及快取時查詢香港 18 區 |

---

## 本地開發與測試

```bash
# 建立虛擬環境並安裝依賴
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 執行完整離線單元測試（無須網路或 Secrets）
.venv/bin/python test_filters.py

# 預覽模式（僅抓取並列印結果，不發送 Telegram、不寫入狀態檔）
DRY_RUN=true .venv/bin/python mingpao_jobs.py
```

---

## 已知外部限制

自 `2026-11-19` 後，`jump.mingpao.com` 對自動化 HTTP 請求啟用了 Cloudflare 反機械人驗證（`HTTP 403` / `Cf-Mitigated: challenge`）。當此保護生效時，程式會立即快速失敗並於 GitHub Actions 明確標示失敗（不再靜默顯示綠燈），同時只發送一次 Telegram 異常提示；一旦來源網站恢復一般 HTTP 存取，排程即會自動恢復每日推送。
