# AlphaScope 量化研究室 開發文件（DEVDOC）

> 給自己 / 接手者看：架構、模組、資料結構、踩過的坑、開發排程。由 ProjectScaffold 於 2026-12-22 產生（類型：`pyqt-gui`）。
> 加了功能就更新對應章節；章節編號別重排（CLAUDE.md 會引用）。

## 1. 專案概觀
個人與朋友自用的台股量化研究平台，目標使用者是**股市新手**：所有數字旁邊都有白話說明與名詞解釋，
用歷史資料回答「這支股票最近怎麼了」「定期定額存下去大概會怎樣」「這個買賣規則是真的有效還是運氣」。

主要頁面（左側導覽）：

| 頁面 | 做什麼 |
|---|---|
| 推薦個股 | 成交金額前 150 檔照三種固定規則（趨勢偏強 / 多頭中回檔 / 放量創新高）篩出觀察名單，附理由與風險；盤前 / 盤中 / 盤後自動掃描；績效追蹤 |
| 持股體檢 | 輸入持股 → 集中度、相關係數、波動、Beta、歷史最大回撤、風險值與白話警示 |
| 事件日曆 | 60 天內除權息、休市、營收 / 財報期限、台指期結算、FOMC |
| 市場總覽 | 盤前氣氛（費半 / ADR / 美股 / 夜盤加權）、台指期日夜盤、外資台指期淨部位、大盤多空（200 日線）、國際行情磚、加權指數圖；盤中每 15 分鐘自動更新 |
| 個股分析 | 輸入代號或名稱（模糊搜尋 3200 檔）→ K 線 + 均線 + 成交量、關鍵數字、白話體檢卡、相似歷史情境、估值 / 月營收 / 三大法人 / 融資券、配息與股數事件 |
| 績效試算 | 一次投入 / 定期定額（含每年加碼、股利再投入）→ 過去實績（XIRR、最慘帳面）、未來 P10–P90 區間（區塊自助法蒙地卡羅）、歷史壓力測試（任一天開始持有 N 年） |
| 策略回測 | 9 種策略模板 + 積木式自訂策略，參數欄位自動產生 → 權益曲線對照買進持有、防呆警報（樣本數 / 隨機對照 / 樣本外 / 參數敏感度 / 前視偏差 / 倖存者偏差）、參數熱圖、買賣點與逐筆明細、逐年報酬 |
| 模擬交易 | 假錢帳戶、下一個開盤價成交、理由與心情必填、檢討、帳戶走勢對照大盤、匯出 / 匯入 |
| 名詞百科 | 約 85 個名詞，每個五層解釋（一句話 / 比喻 / 詳細 / 怎麼看 / 常見誤會），任何頁面的「?」與底線名詞都會跳到這裡 |
| 設定 | 主題、介面大小 100/125/150%、手續費折扣 / 最低手續費 / 滑價、FinMind token、Telegram 推播、資料夾 |

## 2. 檔案結構
| 檔案 | 用途 |
|---|---|
| `main.py` | 進入點：AppUserModelID → 介面倍率（`QT_SCALE_FACTOR`）→ QApplication → 主題 → 主視窗；全域 excepthook 寫 `error.log` |
| `version.py` | `APP_NAME` / `APP_TITLE` / `APP_ID` / `APP_VERSION` 單一來源 |
| `app_paths.py` | `resource_path()`、`user_data_dir()`（exe：`%AppData%\AlphaScope\`）、`data_dir()`（資料庫；`ALPHASCOPE_DATA` 環境變數可覆寫，測試用） |
| `settings.py` | `config.json` 讀寫（`DEFAULTS` 補缺欄位、先寫 .tmp 再換名）、介面倍率、舊版設定搬家 |
| `alphascope/theme.py` | 暗 / 亮色盤（`Colors` 就地改寫）、全域 QSS、`register_themed` / `register_theme_callback`（weakref） |
| `alphascope/winstyle.py` | DWM 標題列 / 外框染色、16:9 拖曳校正 `fix_aspect_rect`、`fit_16_9` |
| `alphascope/glossary.py` | 名詞百科資料（`TERMS`、`CATS`）與 HTML 輸出 |
| `alphascope/data/net.py` | urllib 下載（gzip、各主機最小間隔、重試退避）、`NetError` |
| `alphascope/data/sources.py` | Yahoo chart API、FinMind API 的請求與解析 |
| `alphascope/data/store.py` | SQLite（WAL、每執行緒一條連線）：symbols / prices / dividends / splits / meta / cache；`PriceData` |
| `alphascope/data/adjust.py` | 官方原始價 → 除權息 / 分割 / 減資調整（純函式） |
| `alphascope/data/service.py` | `DataService`：台股以 FinMind 為主、Yahoo 備援；增量更新、盤中即時 K 棒、快取、期貨、基本面 |
| `alphascope/analysis/` | `indicators`（MA/EMA/RSI/MACD/KD/布林/ATR/波動/回撤）、`insights`（白話體檢）、`analog`（相似情境）、`market`（行情判讀）、`fundamentals`（估值 / 營收 / 法人 / 融資券整理） |
| `alphascope/backtest/` | `costs`（台股手續費 / 證交稅 / 滑價）、`engine`（回測）、`metrics`（CAGR / MDD / Sharpe / XIRR）、`strategies`（模板）、`invest`（定期定額 / 蒙地卡羅 / 壓力測試）、`guards`（防呆） |
| `alphascope/ui/app.py` | `MainWindow`：側邊欄、頁面堆疊（每頁包在 QScrollArea）、16:9、DWM 重染、`Ctx`（頁面共用環境） |
| `alphascope/ui/charts.py` | pyqtgraph 圖表：`PriceChart`、`LineChart`、`HistChart`、`HeatmapChart`、`Sparkline`、各種座標軸 |
| `alphascope/ui/pages/lite_page.py`、`web/lite.js` | 簡易版（見 2.3 前的說明） |
| `alphascope/ui/widgets.py` | 名詞彈窗 / 連結、`Card`、`StatTile`、`InsightCard`、`PageHeader`、`SymbolSearch` |
| `alphascope/ui/worker.py` | `run_async`：QThreadPool 背景執行，generation 機制丟棄過期結果 |
| `alphascope/ui/pages/*.py` | 各頁面 |
| `alphascope/ui/block_dialog.py`、`notify.py` | 積木策略編輯視窗；Telegram 推播（背景送出、每個資料日自動一次） |
| `alphascope/data/telegram.py`、`analysis/digest.py` | Bot API（錯誤訊息不含 token）；推播文字（三邊共用） |
| `alphascope/daily.py` | 每日掃描流程與場次 / 重掃規則（桌面版與 Actions 共用） |
| `alphascope/data/exchange.py` | 證交所 / 櫃買：全市場行情、估值、三大法人、除權息預告、休市日 |
| `alphascope/data/revenue.py` | 月營收年增：抓取、解析、「哪天起看得到」（次月 12 日），掃描與回算共用 |
| `alphascope/data/userdata.py` | `userdata.db`：持股、歷史名單（跟股價快取分開） |
| `alphascope/analysis/screener.py`、`tracking.py`、`events.py`、`portfolio.py` | 篩選規則、名單績效、事件日曆、持股風險（皆為純函式） |
| `tools/make_icon.py` | 產生 `icon.ico`（16–256 七種尺寸，小尺寸自動簡化）與 `icon.png` |
| `tools/make_splash.py` | 產生 `splash.png`（打包時的啟動畫面，build_exe.bat 每次自動跑） |
| `tests/` | 見第 7 章 |

### 2.1 資料流
```
FinMind / Yahoo ──net.py──> sources.py ──> service.py ──> store.py (SQLite)
                                              │  adjust.apply_events（讀取時才調整，資料庫存原始價）
                                              ▼
                                         PriceData ──> analysis/*、backtest/* ──> ui/pages/*（背景執行緒算，主執行緒畫）
```
- 資料庫存**官方原始價**與事件；調整在 `load_prices()` 時即時計算，事件資料更新後不用重抓價格。
- 頁面一律用 `run_async()` 在背景抓資料與計算，完成後回主執行緒更新畫面；同一個 key 的舊請求結果會被丟棄。

### 簡易版 / 完整版

- 簡易版是「同一份掃描結果的另一種看法」，不自己算東西：機率在 `daily.run_scan()` 由 `reach.odds()` 寫進 `lists.top[].odds`（文字也在 Python 產生），金額用 `CostModel`（網頁版用 `position()` / `ladder()`）。共用文字在 `screener.LITE_*`，網頁版由 `export_web.build_picks()` 帶進 `picks.json` 的 `lite`。
- 只列排行前 `LITE_COUNT`（5）檔、不標名次（排名沒通過驗證）。「曾經碰到」不是期滿價格，漲跌兩邊不互斥；這兩點和「偏多頭資料、漲的那邊可能偏樂觀」要留在畫面上。
- 桌面版：`settings` 的 `simple` 決定打開看哪版，只有切換鈕會改它；「看詳細」暫時進完整版並選中那檔。網頁版：`localStorage.mode`，網址沒有 `#` 且為簡易版時顯示清單，按返回回到清單。
- 完整版的「推薦排行」在寬螢幕是左清單右明細（桌面 `PickItem` + `PickRow(detail=True)`；網頁 `.split`，手機仍是卡片）。
- 桌面分頁用 `FitTabs`：Qt 預設拿最高分頁的換行高度，短分頁下面會出現大片空白。
- 原本的「小白模式 / 進階模式」開關已拿掉，白話說明固定顯示。

### 2.2 頁面約定
- 建構子收 `Ctx`（`service`、`cfg`、`costs()`、`status()`、`go()`）。
- 可選 `on_show(**kwargs)`（導覽進入時；例如 `go("calc", symbol="2330")`）與 `on_symbols(symbols)`（股票清單載入後）。
- 頁面要設 `setMinimumSize`，確保縮小時出捲軸而不是擠壓。

### 2.3 手機版（PWA）
靜態網站，部署在 GitHub Pages：<https://tyl1618.github.io/AlphaScope/>。同一個網址手機與電腦都能用（寬度 900px 以上改多欄版面）。

| 檔案 | 用途 |
|---|---|
| `web/` | 靜態外殼（index.html / app.js / app.css / sw.js / manifest.json / icons） |
| `web/analysis.js`、`charts.js` | 個股分析、績效試算的畫面與 canvas 圖表 |
| `web/paper.js`、`portfolio.js`、`lab.js`、`glossary.js`、`settings.js` | 模擬交易、持股體檢、策略實驗室（含積木）、名詞百科、設定 / 備份 / Telegram |
| `web/shell.js` | 漢堡選單、返回鍵、禁止選取複製、有新版自動重新載入 |
| `web/sw.js` | 一律先連網（跳過 HTTP 快取），沒網路才用快取 |
| `web/worker.js` | 模組式 Web Worker：Pyodide（jsdelivr，版本釘在檔案開頭）＋ numpy ＋ `data/py.zip` |
| `alphascope/webapi.py` | 網頁版計算入口（`analyse`、`calculate`、`lab_run`、`paper_run`、`portfolio_run`、`check_backup`…），跟桌面版共用同一套模組 |
| `tools/export_web.py` | 產生 `web/data/`：market / picks / picks_log / tracking / events / glossary / symbols / version.json、py.zip（不需 Qt；不進版控） |
| `.github/workflows/pages.yml` | 平日 07:30 / 14:30 / 17:30（台北）產資料並部署；push 相關檔案也會跑 |
| `requirements-web.txt` | Actions 只裝 numpy（版本須與 requirements.txt 一致） |

**網頁版外殼規則**
- 自動更新：`export_web.build_version()` 對「網頁外殼＋BUNDLE 模組」取雜湊寫進 `data/version.json`（每天更新資料不算新版）。`shell.js` 每分鐘與切回前景時比對，不同就重新載入；正在打字、開著對話框或選單、有未存文字、計算中則延後。分頁記在網址 `#`，重新載入後停在原頁。
- `sw.js` 不可改回「先給快取」：GitHub Pages 有 10 分鐘 HTTP 快取，加上舊快取會讓使用者得手動清除。`sw.js` 升版（改 `CACHE`）時會讓開著的頁面重新載入一次。
- 沉浸式：manifest `display: fullscreen`＋安全區留白；iOS 沒有全螢幕模式，靠 `black-translucent`。已安裝的 App 要套用新的顯示模式，可能得重裝一次。
- 次要說明一律用 `fold()`（▶ 收合）；全是白話說明的收合區在進階模式整塊隱藏。新畫面不要把長段說明直接攤開。
- 分頁名稱四個字，兩邊一致。

**功能一致性原則**：新功能要桌面版與網頁版一起做；計算寫在共用模組（`analysis/`、`backtest/`），兩邊只負責畫面。

**網頁版的使用者資料**存在 localStorage：`holdings`、`paper`、`blocks`、`settings`、`theme`。全部備份格式 `{"type":"alphascope-backup", holdings, paper, blocks, settings}`（不含任何 token）；桌面版的持股與模擬交易也能匯入它。

**名單紀錄（績效追蹤）**：網站沒有資料庫，`export_web.previous_log()` 每次部署先讀回上一版的 `data/picks_log.json` 再接上今天的。404 代表第一次；其他錯誤讓部署失敗（寧可保留舊版，不要把紀錄洗掉）。

**個股 / 試算怎麼跑**：瀏覽器直接向 FinMind 抓原始資料（FinMind 有開 CORS；Yahoo、證交所沒有，所以網頁版沒有盤中價、沒有指數分析）→ 交給 worker 裡的 `webapi` 計算。任何代號都能查，不受每日匯出範圍限制。同一批資料下，價格與試算結果跟桌面版完全一致（`tests/test_webapi.py`）。

- 新增 `webapi` 會 import 的模組時，要加進 `export_web.BUNDLE`，且該模組只能依賴 numpy（`PriceData` 因此獨立到 `data/prices.py`，避免帶進 sqlite3）。
- 這版 Pyodide 在傳統 worker 用 `importScripts` 會失敗，必須用模組式 worker + `import(pyodide.mjs)`。
- `loadPackage` 失敗不會丟例外，只呼叫 `errorCallback`。實測（無視窗 Edge）先抓完股價資料時第一次下載 numpy 會被中止（ERR_ABORTED），原因未查明；`worker.js` 重試最多 3 次，且一開分頁就先啟動引擎。
- Claude 桌面版的內建瀏覽器面板載不到 jsdelivr，要驗證個股 / 試算請用一般瀏覽器。

- 抓到的行情少於一半就讓工作失敗，網站保留上一版。`picks.json`、`events.json` 失敗只警告，不擋部署。
- 網頁版做不到：盤中價（資料源沒開 CORS）、跨裝置自動同步（沒有帳號 / 伺服器）、網頁關閉時推播個人資料。
- 網站排程的 Telegram 推播：repo Secrets 有 `TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID` 才會送，每個資料日一次、只含公開名單。
- 首次建 Pages 時，`github-pages` 環境預設只允許 `master` 部署，需把 `main` 加進 Deployment branches。
- GitHub 排程常延遲；**公開 repo 超過 60 天沒有任何活動，排程會被自動停用**（到 Actions 頁重新啟用）。
- FinMind 匿名額度依 IP 計，Actions 主機共用 IP 可能被限流：到 repo Settings → Secrets 加 `FINMIND_TOKEN`。
- 行情資料版權屬原資料源，僅供自己與朋友參考。
- 本機預覽：`python tools/export_web.py` 後用任一靜態伺服器開 `web/`。

### 排名的保留期驗證（2026-12-24，`research/2026-12-audit/`）

事前登記後用 2016～2022-09（沒用來挑過條件）跑一次，10 天持有：Rank IC 0.014（t 1.3）、最低分組沒有明顯較差、
前 5 名沒有明顯贏過全部候選，**三關都沒過**。前 5 名年化 -5.1%、MDD -58%（加權指數 +7.8%、-29%）。
2022-10 之後看到的 IC 0.067 沒有重現。這段資料已用掉；之後要驗證新想法只能靠線上紀錄或另一段沒看過的資料。
`tools/experiment_rank.py` 的 EPS 仍是舊算法（分割前視偏差），重用前要先修。

### 營收加速的驗證（2026-12-28，`research/2026-12-accel/`）

事前登記後用 2009-01～2015-11（沒用過的資料、含下市股）跑一次，持有 20 天：候選股裡營收加速的比沒加速的多 1.11%（t 3.5，5/7 年為正），
賺錢比例多 3.8 個百分點（t 2.6）；但跟同期 0050（含息）比是 -0.44%（t -1.1）。依事前約定只能當標記，不能宣稱贏 0050。

v0.11.0 依此加上標記，**不影響上榜與排名**：
- 計算：`revenue.recent_growth()` 取看得到的最近 12 個月（含「當月」與「去年當月」兩欄），`growth()` 算近 3／12 個月合計年增率，`screener.acceleration()` 判斷。定義要跟驗證時一致，不要改；資料不滿 12 個月算沒加速。
- 快取：過去的月份一個月一個檔，存了不覆寫；最新一期會有公司補申報，每次重抓、不存。桌面版在 `data/revenue/`，網站在 `research-log` 分支的 `revenue/`。第一次要多抓約 44 頁（約一分鐘）。
- 抓不到時 `accel` 是 None：不標、不分組，名單照常，錯誤寫進 `errors`。
- 追蹤：名單紀錄多一欄 `accel`（桌面版 `picks` 資料表、網站 `picks_log.json`），`tracking.by_acceleration()` 把所有名單的股票分成有／沒有兩組，同一天同一檔只算一次、不含舊規則對照組。v0.11.0 以前的紀錄沒有這欄，不補。

### 2.4 名單的觀察期、失效價、歷史回算與價位機率

| 檔案 | 用途 |
|---|---|
| `analysis/screener.py` 的 `PLANS` / `plan()` | 每個型態的觀察期（一般抓法，不是算出來的最佳天數）與失效價（季線 / 半年線 / 突破價） |
| `analysis/replay.py` | 把三條規則逐日套到過去；`summary()` / `headline()` 是桌面版與網頁版共用的顯示內容 |
| `tools/backtest_picks.py` | 重算 `alphascope/picks_history.json`（約 5 分鐘，**建議每季跑一次並 commit**） |

- 股票池用每季開始時的成交金額排行（證交所 / 櫃買歷史行情），只套用在之後的日子，避免拿今天的熱門股回放。已下市的股票 Yahoo 抓不到，仍有少量存活者偏差。
- 持有期間單日變動超過 11% 的交易整筆剔除（減資 / 分割未調整）。不含股利；即時掃描與回算都不用法人排名。趨勢偏強套用月營收條件（同樣只用當天看得到的那一期）。
- **2022-10～2026-12 的結果：三個名單持有 5 / 20 / 60 天都沒有明顯贏過同一股票池的任意日買進，中位數落後加權指數；照失效價出場會降低賺錢比例（突破型 60 天 52% → 22%），換到較小的最差一成虧損。** 介面必須照實顯示，不要挑好看的天數當建議。改篩選條件後要重跑回算；反覆調條件到回算變好看就是過度最佳化。

**價位機率表**（`analysis/reach.py` → `alphascope/reach_table.json`，同一支 `backtest_picks.py` 產生）：依「最近 20 天年化波動」分 5 組，統計買進（隔天開盤）後 5 / 15 / 60 個交易日內最高 / 最低價碰到各幅度的比例，以及「到價就賣」的賺錢比例與平均報酬。
- 校準：只用 2025 年以前估、之後驗證，平均差與最大差寫在表裡並顯示在畫面上。高波動組近兩年實際比估的高約 10 個百分點。
- **結論（2022-10～2026-12）：停利價設低會提高賺錢次數，但平均報酬沒有比抱著不動好。** 所以介面只列機率與對照，不給「該賣的價位」。

### 2.5 積木策略
`backtest/blocks.py`：`make(spec)` 把條件積木轉成一般的 `Strategy`，回測 / 防呆 / 熱圖不用另外改。停損停利看收盤價、隔天開盤成交；被停損 / 停利 / 到期出場後，進場條件要先消失再出現才會再買。新增積木只要在 `BLOCKS` 加一筆（兩邊介面自動長出來），`tests/test_blocks.py` 會檢查它不偷看未來。

### 2.6 研究紀錄（完整候選與因子值）
回應 `research/2026-12-audit/reply2.md` 五-B-1：之後要用上線資料驗證排名（Rank IC）或測新因子，需要**當天看得到的全部候選與因子值**，不能事後重算（資料源會修訂、會偷看未來）。

- 產生：`daily.run_scan()` 把 `screener.screen(..., pool=[])` 收集的每一檔掃過的股票（約 150 檔）放進 `scan["pool"]`；`tools/export_web.py` 的 `build_pool_record()` / `save_pool()` 寫成一天一個 JSON（約 70 KB）。
- 存放：GitHub Actions（`pages.yml`）推到 **`research-log` 分支**的 `年/日期.json`。不放 main（不會每天多 commit、不會跟兩台電腦的開發衝突），也不只放網站（部署失敗或重建就沒了）。**只增不改**：已有檔案不覆寫、流程裡不准 force push（`tests/test_web.py` 有守），commit 時間就是當天記下的證明。
- 規則跟名單追蹤一樣：收盤定案才記、同一資料日只記第一次。14:30 那次通常就定案，所以**當天的法人買賣超多半還沒公布**，`foreign` / `trust` 是前幾天的累計，天數看 `inst_days`。
- 欄位（`format` 1）：每列是 `screener.features()` 的全部值（`close`、`chg_pct`、`ma20/60/120`、`ma60_up`、`rsi`、`r3m`、`from_high60`、`new_high60`、`prior_high60`、`vol_ratio`、`vol_ann`）加上 `turnover_rank`（當天成交金額名次）、`value20`、`yoy`、`eps`、`eps_up`、`eps_ratio`、`foreign`、`trust`、`inst_days`、`matched`（股價型態符合哪些）、`lists`（含營收條件後符合哪些名單）、`score` / `rank`（綜合分與名次，候選股才有）、`skip`（`no_history` / `bad_data` / `illiquid`）。檔頭有 `rules`、`revenue_month`、`eps_season`、`excluded`（處置 / 全額交割）、`errors`、`app_version`、`commit`。
- v0.11.0 起每列多 `rev3`、`rev12`（近 3／12 個月營收合計年增率，比例）與 `accel`（true／false；整批抓不到是 null）。
- 同一個分支的 `revenue/年-月.json` 是各月營收 `{代號: [當月, 去年當月]}`（千元），等下一期公布後才存，供計算營收加速，也只寫一次。
- **欄位只能加不能改意思**；真的要改就把 `export_web.POOL_FORMAT` +1，並在這裡記下從哪天起。
- 讀取：`git fetch origin research-log` 後 `git worktree add ../AlphaScope-log origin/research-log`。報酬事後用價格算（隔天開盤進場），紀錄本身不含未來資料。
- 同一個分支另外存兩種公開揭露資料（v0.10.0；`alphascope/data/disclosures.py` 抓、`tools/research_log.py` 存）。**只收集，不影響名單、排名與畫面**，之後要拿來當條件得先另外驗證：
  - `etf/代號/日期.json`：主要投資台股的主動式 ETF 每日持股（`disclosures.FUNDS`，25 檔、15 家投信；2026-12-28 前只有 12 檔、5 家）。`rows` 是 `[代號, 名稱, 股數, 權重%]`；`nav` 規模、`units` 單位數（用來扣掉申購贖回造成的等比例增減；第一金沒有提供，為 null）；`date` 是持股資料日、`fetched_at` 是第一次看到的時間（**回測只能用 `fetched_at` 之後的價格**）。新掛牌的 ETF 要自己加進 `FUNDS`。
  - `tdcc/日期.json`：集保戶股權分散表，四碼股票，`rows` 是 `{代號: [各級距人數, 各級距股數]}`，各 17 格（1～15 級距，15＝1,000 張以上；16 差異數調整；17 合計）。每週一份，約 570 KB。**集保的整批檔案只有最近一週，漏抓就補不回來。**
  - 持股檔數、權重合計、日期不合理就不存；來源失敗在 Actions 執行結果頁顯示黃色警告（`::warning`），不影響部署。
  - 來源一律用投信官網；MoneyDJ 的 robots.txt 禁止資料探勘，不要用。投信網頁改版時解析會壞，看到警告就修 `parse_*`。
  - **刻意不收**：富邦（00405A）、聯博（00404A、00425A）——放持股的主機 robots.txt 禁止抓取。主要投資國外的主動式 ETF 也不收。00417A 主動中信台灣聚焦（官網代號 E0041）2026-12-28 還沒有持股，掛牌後加進 `FUNDS`。
  - 投信頁面上常有兩個日期：公告日＝適用的申購日，持股是前一個交易日的。一律記**持股日**。加新投信時用「權重 × 規模 ÷ 股數」反推股價，跟當天收盤價比（誤差應在 0.1% 上下），確認日期沒認錯。玉山當天收盤後就公布當天持股，其他多半隔一個交易日。
  - 表頭跟預期不同就當作改版、不收，不猜欄位。
  - `etf-backfill/代號.json`：**事後回補**的歷史持股，14 檔、7 家（群益、野村、復華、第一金、中信、國泰、凱基），各檔成立後～2026-12-24，共 2,902 天，2026-12-28 用 `tools/backfill_etf.py` 抓的。一檔一個檔案，`days` 是 `{持股日: {fetched_at, nav, units, rows}}`，`empty` 是查過但沒資料的日子（多半是成立前或剛成立還沒買滿 30%）。
    - 跟每天記的 `etf/` 分開放、不可以混用：每日紀錄能證明當時看得到，回補的只代表官網事後的版本。回測時持股日收盤後才公布，最早只能用**下一個交易日之後**的價格。
    - 驗證：每一天都用權重 × 規模 ÷ 股數反推股價跟收盤價比，誤差最大 0.2%（第一金沒有規模，改用持股之間的比例）；12-24 跟每日紀錄完全相同。
    - 只有還活著的 ETF、期間多半是 2026 年，時間短又是同一段行情，**不夠當樣本外驗證**，只能探索。
- 桌面版的掃描也會產生 `pool`（存在掃描快取裡），但**不另外存檔**：正式紀錄只有 research-log 這一份，避免兩份對不起來。

## 3. 環境與相依
- 一律用專案自己的 `.venv`（`setup_env.bat` 用 `py -3.14` 建立）；**不依賴電腦全域 Python / 套件**。
- `requirements.txt` 全部用 `==` 釘死：PyQt6 6.11.0、pyqtgraph 0.14.0、numpy 2.4.4、pyinstaller 6.20.0、pillow 12.2.0（只給 make_icon）、pytest 9.0.3。
- 刻意不用 pandas / requests：numpy + 標準庫 urllib / sqlite3 足夠，exe 較小、啟動較快。
- 新 `import` 了第三方套件就要同步補進 `requirements.txt`。換 Python 版本：改 `setup_env.bat` 的 `PYVER`、刪 `.venv` 後重跑。

### 3.1 資料來源（2026-12 實測可連）
| 來源 | 用途 | 備註 |
|---|---|---|
| FinMind `TaiwanStockPrice` | 台股 / ETF 日 K（官方原始價，完整歷史） | 主來源 |
| FinMind `TaiwanStockDividendResult`、`TaiwanStockSplitPrice` | 除權息、分割前後參考價 | 12 小時快取 |
| FinMind `TaiwanStockInfo` | 股票清單（上市 / 上櫃 / 興櫃 / ETF） | 7 天更新一次 |
| FinMind `TaiwanStockPER`、`MonthRevenue`、`MarginPurchaseShortSale`、`InstitutionalInvestorsBuySell` | 估值、月營收、融資券、三大法人 | 起始日對齊月初，讓快取鍵一個月內固定 |
| FinMind `TaiwanFuturesDaily`、`TaiwanFuturesInstitutionalInvestors` | 台指期日夜盤、外資未平倉 | |
| 公開資訊觀測站 `t21sc03` 彙總表 | 全市場月營收年增（名單規則與回算） | 一個市場一個月一頁；短時間抓太多會切斷連線，回算時每月存檔在 `tools/.cache/revenue/` |
| 各投信官網（統一、群益、野村、復華、第一金、中信、安聯、台新、國泰、摩根、凱基、永豐、玉山、施羅德、兆豐） | 主動式 ETF 每日持股（只收集） | 統一要帶 cookie；復華、國泰一定要指定日期；中信、安聯要先拿官網發的臨時 token；群益、野村、復華、第一金、中信、國泰、凱基可查歷史（凱基給的是公告日，持股是前一個交易日）；安聯給日期仍回最新一期；其餘沒試出來。查過去日期用 `disclosures.fetch_holding(…, day)`，能查的列在 `disclosures.HISTORY`；群益、第一金跟凱基一樣是公告日制 |
| 集保 `getOD.ashx?id=1-5` | 每週股權分散表（只收集） | 只有最近一週 |
| Yahoo chart API | 國際指數、ADR、匯率、台股盤中即時 K 棒、台股備援 | |

- FinMind 免費版不帶 token 也能用；額度用完回 HTTP 402，設定頁可貼 token。`TaiwanStockPriceAdj`、`CapitalReductionReferencePrice` 是付費資料集，未使用。
- 證交所 / 櫃買 OpenAPI：`STOCK_DAY_ALL`、`tpex_mainboard_daily_close_quotes`（全市場行情）、`BWIBBU_ALL`（估值，僅上市）、`T86` 與 `tpex_3insti_daily_trading`（法人；櫃買只有最近一日）、`TWT48U_ALL` 與 `tpex_exright_prepost`（除權息預告）、`holidaySchedule`。日期是民國格式。
- 每日掃描的一年日 K 用 Yahoo（150 檔約 40 秒）；任何一天漲跌超過 11% 的股票整檔剔除（資料錯誤或股數事件）。
- FOMC 日期寫死在 `analysis/events.py`（來源 federalreserve.gov，2026-12-22 抓取），**2028 年前要補**。美國 CPI 公布日未收錄（BLS 網站拒絕程式抓取）。法說會沒有公開 API，未收錄。
- 對外請求只帶股票代號與日期，不帶任何個人資料。

### 3.2 時間規則（台北時間）
- 盤中 = 平日 09:00–13:35，價格 15 分鐘過期；盤後只要在最近一次 14:30 之後抓過就不重抓。
- 盤中 FinMind 還沒有當天資料，用 Yahoo 最近一根 K 棒暫時接在最後（只放快取，不進資料庫），畫面標示「盤中即時，尚未收盤」。
- 台指期夜盤：FinMind `trading_session="after_market"` 且 `date=D` 的那筆，是前一交易日 15:00 到 D 日 05:00 的夜盤，漲跌是對前一日結算價。

## 4. 打包
- `build_exe.bat` 流程：`setup_env` → 顯示版號問 Y/N（設 `BUILD_YES=1` 可跳過，給自動化用）→ 刪舊 exe → 確認 icon → `pyinstaller AlphaScope.spec --noconfirm --clean`（低優先權）→ **先檢查 errorlevel 再檢查 exe 存在**。
- 輸出固定 `dist\AlphaScope.exe`；onefile、`console=False`、`upx=False`。
- spec 的 `hiddenimports` 列了 pyqtgraph 的 lazy import 模組；`excludes` 排除 PIL、PyQt5/PySide、scipy、pandas、pyqtgraph.opengl 等執行期用不到的套件。
- onefile 啟動要先解壓縮：spec 用 `Splash('splash.png')` 先顯示啟動畫面（約 2 秒出現），主視窗約 5 秒出現後 `main.py` 呼叫 `pyi_splash.close()`。`splash.png` 由 `tools/make_splash.py` 每次打包前重新產生。不要改回 onedir。
- 不自動開 dist 資料夾（Explorer 會搶焦點）。

## 5. Icon（三處都要生效）
1. exe 檔案：spec 的 `EXE(icon='icon.ico')`
2. 視窗左上角 / Alt-Tab：`MainWindow` 讀 `resource_path('icon.ico')`；spec 的 `datas` 把 icon 附進包裡
3. 工作列：`main()` 在建立任何視窗前呼叫 `SetCurrentProcessExplicitAppUserModelID(APP_ID)`
- 圖案：深色圓角方塊 + K 棒（台股紅漲綠跌）+ 藍紫粉全息走勢線 + 放大鏡。改 `tools/make_icon.py` 後執行一次並提交 `icon.ico` / `icon.png`。

## 6. 使用者資料
- exe 模式：`%AppData%\AlphaScope\config.json`、`error.log`；資料庫 `%AppData%\AlphaScope\data\alphascope.db`。
- 開發模式：專案資料夾的 `config.json`、`data\alphascope.db`（皆不進版控）。
- 資料庫可隨時刪除（關閉程式後），下次重新下載；設定頁「清除快取」只清暫存表，不刪股價。
- 舊版 exe 旁若有 `config.json`，第一次啟動會搬過去（`settings.migrate_legacy_config()`）。

### 6.1 config.json 欄位
持股與歷史名單在 `data\userdata.db`，**刪除會遺失**（跟可重新下載的 `alphascope.db` 不同）。

模擬帳戶（`docs.paper`）與積木策略（`docs.blocks`）也在 `userdata.db`。

`theme`（dark/light）、`ui_scale`（1.0/1.25/1.5）、`simple`、`lite_days`（5/15/60）、`fee_discount`（0.28 = 2.8 折）、`min_fee`、`odd_min_fee`、`slippage`、`finmind_token`、`telegram_token`、`telegram_chat`、`telegram_auto`、`telegram_portfolio`、`telegram_last`（token 以明文存在本機設定檔）、`last_symbol`、`window`（[x,y,w,h]）、`launch_count`。缺的欄位由 `settings.DEFAULTS` 補。

## 7. 測試
- `run_tests.bat`（或 `.venv\Scripts\python.exe -m pytest`）。`NO_PAUSE=1` 可跳過結尾 pause。測試不連網。
- `test_packaging.py`：**規範守門員**（onefile / 無 COLLECT / `console=False` / `upx=False`、bat 用 spec 打包且先查 errorlevel、REM 行純 ASCII、requirements 全 `==`、ico 內含全部尺寸、`.gitignore` 沒忽略 `*.spec`）。
- `test_adjust.py`：分割 / 跳空偵測 / 股利換算 / 漲跌幅限制日期。
- `test_indicators.py`：指標正確性，且**改動未來價格不影響過去指標值**（防前視偏差）。
- `test_backtest.py`：第 t 天訊號在第 t+1 天開盤成交、手續費下限與證交稅、股利入帳、XIRR、定期定額扣款次數、蒙地卡羅固定 seed、所有策略可跑。
- `test_winstyle.py`：8 個拖曳方向都維持 16:9、最小寬度、`fit_16_9`。
- `test_glossary.py`：程式碼裡引用的每個名詞 id 都存在、相關連結有效、每個名詞都有解釋。
- `test_fundamentals.py`：營收年增 / 月增、法人連買連賣、介面倍率夾值、台指期近月與夜盤判斷。
- `test_phase2.py`：交易所資料解析、篩選規則、追蹤進場時點與不可覆寫、事件順延、持股風險、SSL 放寬範圍。
- `test_web.py`：匯出為合法 JSON、外殼檔案齊全、requirements-web 版本一致。
- `test_paper.py`、`test_blocks.py`、`test_reach.py`、`test_telegram.py`、`test_webapi.py`：模擬交易規則、積木不偷看未來與停損停利、價位機率算法、推播不外洩 token、網頁版入口與打包清單完整。
- `test_window.py`：offscreen 建主視窗（不 show 就不連網）、16:9 與最小尺寸、主題切換、名詞跳轉。

## 8. 踩雷與刻意不做的事
- bat 陷阱：①`REM` 註解行只寫 ASCII，中文只能放 `echo` 行；②巢狀 `if/else` 裡不要放中文 `echo`，改用 `goto :label`；③開頭 `chcp 65001 >nul`。在這個環境執行 bat 要寫 `.\xxx.bat`。
- **Yahoo 台股資料不可信**：0050 在 2014 年以前沒做分割調整（出現假的 -75%）、分割停牌期間有成交量 0 的假 K 棒、舊股利缺漏；修正前買進持有 CAGR 6.3% / MDD -75.7%，改用 FinMind 官方原始價 + `adjust.py` 後為 11.0% / -49.6%。台股一律以 FinMind 為主，Yahoo 只當備援與盤中即時。
- **Yahoo `range=max` 會把日 K 降成月 K**：整段重抓一律用 `period1`（從 1995 年起）。
- **PyQt6 6.11：Python 覆寫 `nativeEvent` 時呼叫 `super().nativeEvent()` 會 access violation 閃退**。`MainWindow.nativeEvent` 直接回傳 `(False, 0)`（等同預設實作）。
- **pyqtgraph 0.14：`setClipToView(True)` 的曲線被 `removeItem` 時會丟 `AttributeError: autoRangeEnabled`**。不使用 clipToView，只用 peak 下採樣（8000 根 K 棒仍流暢）。
- **QSS 不支援 CSS 的「透明邊框畫三角形」**（會畫成實心方塊）：下拉 / 微調箭頭改成執行時畫 PNG（`theme._arrow_files`，放系統暫存資料夾）。
- **pyqtgraph 裡 QGraphicsRectItem 的 pen 寬度是資料單位**：寬度 1 = 一整格，會蓋掉熱圖格子；格線一律 `setCosmetic(True)`。
- **還沒放進版面（沒有 parent）的 widget 不可 `setVisible(True)`**：會變成獨立的小視窗，exe 啟動時在螢幕上閃一下。`ExplainLabel._set_shown()` 沒 parent 時只做隱藏。
- 自訂座標軸（`PctAxis`、`MoneyAxis`）要 `enableAutoSIPrefix(False)`，否則 pyqtgraph 會在軸標題自動加「(x0.001)」。
- **Python 3.14 連證交所 / 櫃買會 `CERTIFICATE_VERIFY_FAILED: Missing Subject Key Identifier`**：3.13 起預設開 `VERIFY_X509_STRICT`。`net.ssl_context()` 只對這兩個網域關掉該旗標，憑證鏈與主機名稱照常驗證。
- 名單只依股價、成交量、月營收（法人買賣超只顯示；不含新聞 / 語言模型）。趨勢偏強要求最新月營收年增 > 0（`screener.allowed`）；抓不到營收時退回 v1 並在畫面標明。舊規則另記在 `trend_v1`，只進追蹤。改篩選條件時，`screener.reasons()`、`rank_note()`、`method_steps()` 與 `LISTS` 的規則文字要一起改，畫面上的說明才不會跟實際行為不一致。
- 績效追蹤的原則：只記收盤定案的名單、同一資料日只記第一次、進場價用隔天開盤。改規則時不要破壞這三點。
- 側邊欄項目多，150% 縮放下視窗高度僅約 470：`MainWindow.resizeEvent` 切換緊湊間距，導覽列另包 QScrollArea。
- **`.bat` 一定要 CRLF**：LF 換行加上中文，cmd.exe 會把行切碎當指令執行。用腳本改寫 bat 時要保留換行；`.gitattributes` 與 `test_packaging.py` 有守。
- 盤中成交量是累計到目前為止，不能拿來跟整天均量比；體檢卡在盤中改標「盤中累計量」。
- `register_theme_callback` 遇到 Qt 內建方法（如 `widget.update`）不能用 `WeakMethod`，改用 weakref 包裝。
- 自訂內容的 `QPushButton`（`PickItem`）要覆寫 `sizeHint()`，否則高度只照按鈕文字算、內容被壓扁。
- 刻意不做：放空、槓桿、當沖回測（目標使用者是新手長期投資）；不使用 FinMind 付費資料集；不在畫面上給「買 / 賣」指令式建議，只列出符合條件的觀察名單與歷史統計；不做「把今天的熱門股回放過去」的假績效（倖存者偏差太大）。

## 9. 變更紀錄
- 2026-12-22：由 ProjectScaffold 產生初版骨架。
- 2026-12-22：v0.1.0 第 1 階段完成——資料層（FinMind + Yahoo、除權息自算調整）、分析 / 回測 / 試算 / 防呆、名詞百科、六個頁面、暗 / 亮主題、16:9、介面倍率、icon、測試、onefile 打包。
- 2026-12-22：PWA 準備（唯讀市場總覽 + GitHub Actions 部署），公開 repo。
- 2026-12-22：網頁版補上個股分析與績效試算（Pyodide 在瀏覽器跑同一套 Python）。
- 2026-12-22：v0.2.0 第 2 階段——每日推薦與績效追蹤、事件日曆、持股風險體檢；手機版加觀察名單與日曆。
- 2026-12-22：v0.3.0 名單加觀察期、理由失效價與歷史回算（「要抱多久」）。
- 2026-12-22：v0.4.0 第 3 階段——模擬交易、積木策略、Telegram 推播、價位機率表；網頁版補齊所有頁面（功能與桌面版一致）。
- 2026-12-22：v0.5.0 網頁版改漢堡選單、沉浸式全螢幕、禁止選取複製、次要說明收合、部署後自動更新；兩邊分頁名稱改四字（推薦個股、策略回測、系統設定）。
- 2026-12-22：v0.5.1 價位機率表改欄名（賺錢機率 / 平均賺賠）；碰到機率不到 5% 的目標顯示「—」（等於抱到期，列數字會被誤讀）。
- 2026-12-22：v0.5.2 價位機率主表只留漲幅 / 價位 / 機率；「到價就賣」的比較（最後有賺、平均每次）收合起來。把停利比較跟到價機率放同一張表，使用者看不懂。
- 2026-12-22：追蹤紀錄加 `rules` 欄位（各清單版本在 `screener.RULES`）。名單規則一改就要 +1。
- 2026-12-22：v0.6.0 趨勢偏強改 v2（加月營收年增 > 0），v1 同時記錄做對照（清單代號 `trend_v1`）。
- 2026-12-23：v0.6.1 移除法人買超的排名加分（實驗沒過關），法人買賣超只顯示在理由與風險。部署步驟失敗時自動重試一次。
- 2026-12-23：v0.7.0 推薦排行（綜合分數）、剔除處置 / 全額交割 / 量能不足、EPS 入理由與風險、預算可買股數、持股跌破季線與虧損提醒。
- 2026-12-24：v0.7.1 推薦個股加「賺賠試算」（各漲跌幅賺賠金額，`CostModel.ladder`）與「計入手續費與稅」開關，兩邊一致。
- 2026-12-28：v0.11.0 名單標出「營收加速」，績效追蹤加「有／沒有營收加速」兩組，研究紀錄加對應欄位；上榜與排名規則沒變。關閉視窗時不再等背景掃描跑完（`worker.stop_all()`）；視窗測試不再真的連網掃描。依據是同日的驗證（`research/2026-12-accel/`）。
- 2026-12-28：v0.10.0 績效追蹤改跟「同期買 0050（含息）」比，股票報酬也計入持有期間的現金股利；彙總表加平均賺、平均賠、贏 0050 的比例（共用說明 `tracking.METHOD`）。研究紀錄加主動式 ETF 每日持股與集保股權分散（見 2.6）。名單規則沒變。
- 2026-12-27：v0.9.1 研究紀錄：每天完整候選（約 150 檔）與因子值推到 `research-log` 分支（見 2.6）；GitHub Actions 權限改 `contents: write`。名單規則沒變。
- 2026-12-24：v0.9.0 簡易版（5 檔、金額試算、漲跌機率）、推薦排行左清單右明細、以「簡易 / 完整」取代小白模式。
- 2026-12-24：v0.8.0 排名標示「未通過歷史驗證」（`screener.TOP_WARNING`，排行 v2）；夏普值改每日超額報酬算法
  （`metrics.sharpe_ratio`）；追蹤 / 回算成本改用 `CostModel.round_trip_rate`（0.585% → 0.685%，含滑價）；EPS 換到目前股數
  基準（`earnings.restate`，修分割後的誤判）；修網頁寬螢幕版面（排行卡被擠到第三欄）；研究檔案放進 `research/`。

### 名單規則實驗（`tools/experiment_rules.py`，資料 2022-10～2026-12，持有 20 天）

「比大盤」為中位數。過關標準寫在工具開頭。隨便挑一天買（同一股票池）：比大盤 -2.7%、賺錢 49%、平均 +1.4%。

| 清單 | 原規則 | 大盤在 200 日線上 | 月營收年增 | 兩個都加 |
|---|---|---|---|---|
| 趨勢偏強 | -3.1% | -3.1%（不過） | -2.5%（過） | -2.5%（過） |
| 多頭中回檔 | -3.2% | -3.0%（不過） | -3.6%（不過） | -3.4%（不過） |
| 放量創新高 | -2.9% | -3.1%（不過） | -2.8%（過） | -3.1%（過） |

結論：只有「趨勢偏強＋月營收年增」的改善稍有份量（4 年都贏原規則），但也只是跟隨便挑差不多，沒有贏大盤。放量創新高的 0.1 個百分點視為雜訊（過關標準沒設最小改善幅度，之後要加）。v0.6.0 只把營收條件加到趨勢偏強。

### 法人加分實驗（`tools/experiment_inst.py`，同期間，持有 20 天，「比大盤」中位數）

| 清單 | 前 8 名沒加分 | 前 8 名有加分 | 全部上榜股沒買超 | 有買超 |
|---|---|---|---|---|
| 趨勢偏強（含營收條件） | -2.5% | -2.8%（4 年全輸） | -2.9% | -2.7% |
| 多頭中回檔 | -3.2% | -3.3% | -3.0% | -3.9% |
| 放量創新高 | -2.9% | -2.8% | -3.1% | -3.1% |

結論：三份清單都沒過關，沒有證據顯示法人買超有幫助。v0.6.1 移除原本的 +0.1 加分（`trend` v3、`pullback` / `breakout` v2），實際掃描與回算一致。2026-12-22 那一天的紀錄是含加分的排序。
過關標準自 2026-12-23 起加上「全期中位數至少進步 0.3 個百分點」。

### 排名實驗（`tools/experiment_rank.py`，資料 2022-10～2026-12，持有 20 天）

每天的候選股用不同方式排序取前 5 名，跟「全部候選」比（中位數 -3.1%、平均 +0.5%、賺錢 45%）。過關標準同上。

| 排序 | 比大盤中位數 | 平均報酬 | 結果 |
|---|---|---|---|
| 波動小 | -1.8% | +1.4% | 過 |
| 成交熱絡 | -2.3% | +2.7% | 過 |
| 營收年增高 | -2.5% | +1.8% | 過 |
| EPS 成長多 | -2.7% | +1.9% | 過 |
| 股價高 | -2.6% | +0.7% | 勉強過，不採用（價位本身沒有道理） |
| 融資增加少 | -3.1% | +1.6% | 不過 |
| 股價低 / 波動大 / 產業強 / 漲幅大 | -2.8%～-3.6% | | 不過 |
| **綜合四項（採用）** | **-1.9%** | **+2.1%** | 過 |

過濾條件（EPS 為正、EPS 成長、量值 1 億、強勢產業）都沒有差別。股價分級（50 以下～500 以上）賺錢比例 42～47%，沒有「低價股比較好」這回事。

注意：綜合分數是看過單項結果才組的（同一份資料），數字偏樂觀；一次比了十幾種，也有碰巧過關的可能。仍然沒有贏大盤。

- 排名程式在 `screener.composite()`（實驗裡「程式用的排名」數字要跟「綜合四項」一樣）。
- 追蹤紀錄清單代號 `top`，只記前 5 名（`screener.TRACKED`）。
- 危險股（`exchange.trading_warnings`）沒有歷史清單，無法回算，純粹是避開買了賣不掉。
- 網頁版的「預算可買股數」在 `web/app.js` 的 `position()` 重寫了一份 `CostModel.position`（名單頁不想為此載入 10 MB 引擎）；`tests/test_replay.py` 比對兩邊結果。
- 融資（`tools/fetch_factors.py` 抓 1047 天）：「融資增加少的排前面」中位數 -3.1%、「20 天增加超過 10% 的剔除」-2.9%，都不過，不加進程式。融券沒有測。
- 2026-12-28：主動式 ETF 持股多收 10 家投信、13 檔（中信、安聯、台新、國泰、摩根、凱基、永豐、玉山、施羅德、兆豐），共 25 檔。`net.get_bytes` / `get_json` 的 `cookies` 可以給 CookieJar，跨請求共用。只收集，名單與畫面沒變，所以沒有升版號。
- 2026-12-28：修正連線傳到一半中斷（`IncompleteRead`）不會重試、直接讓整次推薦掃描失敗的問題（`net.get_bytes`；當天 15:18 那次部署因此沒有 `picks.json`，推薦頁空白約半小時）。
- 2026-12-28：回補 14 檔主動式 ETF 的歷史持股到 `research-log` 的 `etf-backfill/`（見 2.6），新增 `tools/backfill_etf.py`。名單與畫面沒變。
- 2026-12-28：測「主動式 ETF 加碼的股票後來有沒有比較好」，**沒過**，不放進名單（`research/2026-12-etf/`）：20 天 +0.94%、t 1.6，隨機換股票也有 47% 機會一樣好。過程中發現回補用 0050 當交易日曆會漏掉 2025-06-11～17（分割停牌），改用台積電並補抓 11 天。**交易日曆不要用 0050。**
- 2026-12-28：v0.12.0 績效追蹤的明細改成「逐批紀錄」（桌面版、網頁版都有）：可自訂看抱 1～60 天、加「目前」欄、還沒到期的顯示哪天會有、每批附平均與同期 0050。
  - 修正：網頁版明細原本只列最新 60 筆，每天新增約 30 筆，舊批次在滿 5 天前就被擠掉，永遠看不到結果。現在留最近 65 批（`tracking.BATCHES`，要大於 60）。
  - 計算都在 `tracking.py`：`path()` 每天的報酬、`batches()` 分批、`upcoming()`／`due()` 到期日（照證交所休市表；沒公布的年份加「約」）。網頁的 `app.js` 只挑第 N 個來顯示。
  - 正式統計仍只有 5／20／60 天。自訂天數只看狀況，不可以拿來挑「哪個天數最好」。
  - 算天數時會略過 Yahoo 在沒開市日子補的假 K 棒（零成交量且價格照抄前一天），不然會早一天到期。
- 2026-12-29：修正名單會退回舊日期。12-28 的排程延遲到半夜 1 點、4 點才跑，Yahoo 個股當時少了最近一天，網站名單從 12-28 變回 12-24（名單紀錄沒受影響）。現在資料比手上的舊、或掃描失敗，就沿用上一份：網站 `export_web.newer_picks()`／`newer_tracking()`，桌面版 `daily.keep_newer()`。
- 2026-12-29：逐批紀錄的平均把 12-22 的舊規則名單算進去。那天推薦的就是舊規則挑的 8 檔（全部賠錢），原本當成對照組排除，平均看起來比實際好。現在只排除記錄時就是對照組（`trend_v1`）的。
- 2026-12-29：測「先剔除波動大或漲太多的三分之一」，**沒過**（`research/2026-12-avoid/`）：大賠比例從 16% 降到 9%，但大賺也變少，平均沒有變好（四種剔除法 t -0.5～-1.3）。名單沒變。
- 2026-12-29：v0.13.0 新增「如果當時買了」（桌面版、網頁版，簡易版與完整版都有）：選一天的推薦、勾股票、改買進價與股數，看抱到某一天賺賠多少。
  - 結果固定跟「整批都買」和「都買 0050」放在一起，預設全選，並提醒事後挑股票很容易只挑到漲的。**這三行不可以拿掉**：目的是讓人看清楚準不準，不是讓人更相信。
  - 計算：`CostModel.held()`（一筆買賣）、`tracking.what_if()`（加總與對照）、`tracking.what_if_items()`（只能勾當天真的推薦過的；簡易版只給推薦排行，12-22 還沒有排行所以全部給）。網頁在 `web/whatif.js` 有同一份，`tests/test_what_if.py` 比對兩邊。
  - `tracking.json` 每檔多了 `entry`（隔天開盤）、`close`（每天收盤）、`cash`（累計股利，沒有就省略）、`top`。桌面版是 `ui/pages/whatif_card.py`，簡易版點開才抓股價。
  - 股票分割後 Yahoo 會調整過去的價格，買進價會跟當時看到的不同，賺賠百分比仍正確。
- 2026-12-29：正式統計（5／20／60 天）只算已收盤的日子。原本盤中更新網站時，會把當時的價格當成第 5 天收盤。現在 14:30 以前今天的價格（`daily.live_day()`）不進 `r5`／`x5` 等欄位，只留在「目前」、逐批紀錄和試算，畫面會註明（`tracking.LIVE_NOTE`）。
- 2026-12-29：v0.13.1「如果當時買了」標出每檔當天的名次，並照名次排。名單紀錄（`picks_log.json`、`userdata.db`）從這版起多存 `rank`。
  - 以前只存了排行前 5 名（照名次順序），其他的顯示「5 名外」，**不可以用推測的補**。12-22 還沒有排行，不顯示名次。
  - 網站部署時會用 research-log 當天的完整候選補名次（`tracking.fill_ranks()`），但前 5 名順序要跟當天記的完全一樣才補：12-28 補得到；12-24 那份是 12-27 才掃的，對不上，不補。桌面版沒有研究紀錄，舊的只有前 5 名。
  - 正式統計的「推薦排行」仍然只算前 5 名（`TRACKED`），沒有改。
  - 畫面固定註明名次沒有通過歷史驗證，不可以拿掉。
- 2026-12-29：v0.13.2 推薦清單寫清楚每個數字的時間（原本漲跌常被誤會成推薦後的成績）。
  - 清單上方固定顯示「依哪天的價格挑選、最早哪天開盤能買」（`tracking.timing_note()`；`scan["next_open"]` 照休市表算，抓不到休市表會標「約」）。還沒收盤定案時改成提醒名單會變。
  - 漲跌前面一律加「當天」，Telegram 推播也是。
  - 前一批也上榜的，多一行「前次 12/28 也上榜：12/29 開盤 → 現在」（`tracking.mark_previous()`，從隔天開盤算起）。**這行只看得到還留在榜上的，會偏好看**，所以說明裡固定提醒整批成績要看「如果當時買了」，不可以拿這行當成績。
- 2026-12-30：v0.14.0「如果當時買了」可以改用金額買：每檔買不超過這個金額（含手續費）的最多股數（`CostModel.max_shares()`，網頁用 `position()`），會記住上次選的方式。
- 2026-12-30：修正同期 0050 對錯天。Yahoo 把 0050 的 12-29 回成空值，原本照 0050 自己的日期數天數，後面每天都錯一格。
  - `tracking.calendar()`：過半數股票都有的日期才算開市日；`market_path()` 照它對齊，缺的那天留空，不拿隔天的頂。
  - `daily.fill_gaps()`：缺的日子用 FinMind 補，前一天收盤價對得上才補，一次最多 8 檔。績效追蹤一律用 `daily.tracking_histories()`。
- 2026-12-30：查「只買第 1 名，3 天內就會賺」。2022-10～2026-12，隔天開盤買、扣成本，3 天內至少有一天收盤賺：第 1 名 55.7%（1,018 筆）、第 2～5 名 56.3%、股票池隨便挑 54.7%；抱滿 3 天第 1 名平均 -0.83%。**沒有比隨便挑好**，只是描述，沒有改規則。
- 2026-12-31：修正半夜掃描名單變空。資料日原本取「最新的那一檔」，12-31 凌晨 Yahoo 只有 1 檔有 12-30，其他全被剔除。改成至少一半股票都有的最新日期（`daily.same_day()`）；比手上的舊時照樣沿用上一份。12-30 的正式紀錄是前一天下午 148 檔記的，沒受影響。

## 10. 開發排程
| 階段 | 內容 | 狀態 |
|---|---|---|
| 1 | 資料層、個股分析、績效試算（DCA / 蒙地卡羅 / 壓力測試）、策略實驗室（9 模板 + 防呆 + 熱圖）、市場總覽、名詞百科、設定、exe 打包 | 完成（v0.1.0） |
| 2 | 每日推薦（盤前 / 盤中 / 盤後掃描，證交所 + 櫃買全市場盤後資料）與**推薦績效追蹤**（推薦後 5 / 20 / 60 日實際表現，避免自我感覺良好）；事件日曆（除權息、財報、FOMC；法說會與 CPI 未收錄）；持股風險體檢（集中度、相關性、最大可能虧損） | 完成（v0.2.0） |
| 3 | 紙上交易 + 交易日記（每筆記錄理由與情緒，事後檢討）；積木式策略編輯器（條件積木組合，取代固定模板）；Telegram 推播（推薦清單、持股提醒） | 完成（v0.4.0） |
| 4 | PWA（Android / iOS 朋友用手機看）：靜態網頁 + GitHub Actions 每日產生 JSON 資料，部署 GitHub Pages；v0.4.0 起功能與桌面版一致 | 完成 |
| 5 | 機器學習（LightGBM，嚴格 walk-forward 驗證、特徵重要度白話化）；美股支援 | 待做 |

## 11. 目前進度與交接
兩台電腦共用的唯一交接處，規則在 `CLAUDE.md`「開工 / 收工」。**這裡只寫現況，過時的直接改掉**；歷史看第 9 章。

最後更新：2026-12-31 上午（公司電腦），程式 v0.14.1（修正半夜掃描名單變空；前一版 v0.14.0 加了試算用金額買、修正 0050 缺一天時比較對錯天）。exe 要另外打包，看 `dist` 的版號。沒有做到一半的東西。

### 12-28 這天做了什麼（細節在第 9 章）
1. v0.10.0、v0.11.0：績效改跟 0050（含息）比、名單標「營收加速」並分組追蹤。
2. 主動式 ETF 持股從 12 檔擴到 25 檔，每天自動收；回補 14 檔歷史（`research-log` 的 `etf-backfill/`，2,902 天）。
3. 測「ETF 加碼」當條件：**沒過**，名單沒變。
4. 修正抓資料傳到一半斷線不會重試（`a42e2ff`）。v0.11.0 的 exe 沒有這個修正，v0.12.0 起才有。
5. v0.12.0：績效明細可自訂天數、看目前漲跌與到期日。

### 正在等的結果（不用寫程式）
| 什麼時候 | 看什麼 |
|---|---|
| 2026-12-30 收盤後 | 第 1 批名單（12-22）滿 5 個交易日，績效追蹤第一次有數字 |
| 2027-01-05 收盤後 | 第 1 批有「營收加速」標記的名單（12-28）滿 5 個交易日，開始有分組比較 |
| 2027-01-26 前後 | 同一批滿 20 個交易日；當初驗證的就是 20 天，這個才對得上 |
| 2027-06 底 | `research-log` 約滿 6 個月，才夠重新檢驗排名或新因子 |

樣本少的時候差距多半是運氣：不要因為前幾批的好壞去改規則。

### 要定期看
- Actions 執行結果有沒有 `research-log` 黃色警告（投信改版、集保漏抓）。集保每週一份，錯過補不回來。
- `tools/backtest_picks.py` 每季重跑一次（下次 2027 年 1 月）。
- 網站名單停在舊日期時：先看 Actions 紀錄有沒有 `WARN scan`（掃描失敗）或 `WARN picks 沿用上一份`（Yahoo 資料比較舊），兩種都會先沿用上一份。重跑部署或等下一次排程就會更新；名單紀錄不受影響。
- Actions 提醒 Node.js 20 已淘汰，`pages.yml` 用的幾個 action 之後要換新版。目前照常執行，不急。

### 已決定的事
- 名單是觀察清單；目標是提高短線勝率，但一律同時看平均賺賠與有沒有贏 0050，不只追勝率。
- 「營收加速」只當標記，不參與上榜與排名。線上結果要改變這點，也要先寫好標準再看。
- 測新條件的順序：先寫死過關標準 → 用沒碰過的資料 → 只跑一次 → 沒過就不加，也不在同一段資料上改參數再試。
- 主動式 ETF 持股與集保大戶目前只收集。累積夠了要當條件，也走上面的順序。
- 回補的 `etf-backfill/` 到 2026-12-24 為止，之後靠每日紀錄 `etf/` 接續，兩者分開放。只有 `disclosures.HISTORY` 裡的 7 家查得到過去；安聯、摩根試過只給最新一期，其他家沒找到方法。富邦、聯博網站禁止抓取，不收。
- commit、push、打包前都先問使用者。

### 試過沒過，不要重做
法人買超加分、融資因子、綜合分排名（2016～2022-09 驗證沒過）、抱 10 天加停利停損。數字在第 9 章與 `research/2026-12-audit/`。

主動式 ETF 加碼（2025-06～2026-11，5 天內加碼、抱 20 天）也沒過，見 `research/2026-12-etf/`。不要在同一段資料上換參數再試；每日收集照舊，2027 年之後的新資料才可以再測一次。

剔除波動大、漲太多、離月線太遠的股票（2022-10～2026-11）沒過，見 `research/2026-12-avoid/`：只會讓結果比較穩，不會比較賺。2009～2015 沒有拿來看這個問題。

### 已經用掉的歷史資料
| 期間 | 用途 |
|---|---|
| 2009-01～2015-11 | 驗證營收加速 |
| 2016-01～2022-09 | 驗證綜合分排名 |
| 2022-10～2026-12 | 探索、挑規則 |

等於近年沒有乾淨的歷史可以再驗證，新想法主要靠 `research-log` 往後累積。

### 下一步候選（使用者還沒決定，動手前先問）
1. 第 10 章第 5 階段：機器學習、美股。使用者說之後再做。

### 只在單一電腦、git 裡沒有的東西
- `dist/AlphaScope.exe`：各自打包，pull 之後要重跑 `build_exe.bat` 才是新版。
- `tools/.cache/`：下載快取，刪掉可重抓（營收加速與 ETF 加碼測試的股價在公司電腦）。ETF 歷史持股不用重抓，從 `research-log` 分支取：`git fetch` 後 `git worktree add <暫存資料夾> origin/research-log`，用完 `git worktree remove`。
- 桌面版的 `data/`（持股、桌面版名單紀錄）：兩台各記各的。**正式的線上追蹤以網站與 `research-log` 為準。**
