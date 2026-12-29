# AlphaScope

> 給股市新手的台股量化研究平台（PyQt6 + pyqtgraph + numpy，onefile exe）：市場總覽、個股白話分析、定期定額試算、策略回測與防呆警報、名詞百科。私人自用（PyQt6，不需 PySide6）。

## 開工 / 收工（兩台電腦輪流開發，靠 git 交接）
兩邊的 Claude 看不到對方的對話與本機記憶，**只有推上 GitHub 的內容對方才知道**。
- 開工第一件事：`git fetch`，工作目錄乾淨且落後就 `git pull --ff-only`；再讀 DEVDOC 第 11 章「目前進度與交接」和落後期間的 commit。兩邊各自有新 commit（分岔）或有沒 commit 的改動時，先告訴使用者，不要自己覆蓋、丟棄或 force push。
- 收工前：更新 DEVDOC 第 11 章（現況、等什麼結果、下一步、使用者做過的決定），跟程式一起 commit；沒推上去的要明講「家裡 / 公司那台看不到」。沒做完就換電腦，先問使用者要不要推到另一個分支。
- 使用者決定的事、試過失敗的做法、用掉的資料期間，都要寫進 repo，不能只存在本機記憶。
- 第 11 章跟本機記憶或舊對話不一致時，以 repo 最新內容為準；看不懂或互相矛盾就問使用者。
- repo 是公開的：不寫使用者的個人資料、資金與投資計畫，也不寫公司或其他私人專案名稱。

## 怎麼跑
- 一律用專案自己的 `.venv`：`setup_env.bat` 會用 `py -3.14` 建立並照 `requirements.txt` 安裝。
- 開發執行：`.venv\Scripts\python.exe main.py`
- 在這個環境執行 bat 要寫 `.\xxx.bat`。

## 怎麼測 / 打包
- 測試：`$env:NO_PAUSE=1; .\run_tests.bat`（或 `.venv\Scripts\python.exe -m pytest`）。
- 打包：`$env:BUILD_YES=1; .\build_exe.bat` → `dist\AlphaScope.exe`（onefile）。bat 結尾有 `pause`，自動化請加 `< NUL`。
- `tests/test_packaging.py` 守打包規範（onefile、icon 三處、requirements 全 `==`），改壞會紅燈。

## 規範（來自全域 CLAUDE.md，別破壞）
- 只用 `==` 釘死版本；新 `import` 第三方套件要同步補進 `requirements.txt`。
- 打包一律 `pyinstaller AlphaScope.spec ...`，不要把 `--onefile --add-data` 寫進 bat。
- 使用者設定 / log / DB 不放 exe 旁：exe 模式 `%AppData%\AlphaScope\`、開發模式專案資料夾（見 `app_paths.py`）。
- `main()` 必須在建立視窗前呼叫 `SetCurrentProcessExplicitAppUserModelID`；icon 走 `resource_path()`。
- bat 的 `REM` 行只寫 ASCII；巢狀 `if/else` 內不放中文 `echo`（用 `goto`）。
- 技術文件命名為 `DEVDOC.md`，不要另開 TECHNICAL.md 等。

## 地雷 / 刻意不做
- 台股價格一律以 FinMind 官方原始價 + `alphascope/data/adjust.py` 自算調整；Yahoo 只當備援與盤中即時（Yahoo 的 0050 舊資料沒做分割調整）。Yahoo 不要用 `range=max`（會降成月 K）。
- 回測時序：第 t 天收盤決定、第 t+1 天開盤成交；新指標 / 新策略不能用到未來資料（`tests/test_indicators.py` 有守）。
- 台股配色紅漲綠跌：一律用 `theme.change_color()`，不要自己寫顏色。
- `MainWindow.nativeEvent` 不可呼叫 `super().nativeEvent()`（PyQt6 6.11 會閃退）。
- pyqtgraph 曲線不要 `setClipToView(True)`；圖上的矩形 pen 要 `setCosmetic(True)`。
- QSS 不能用透明邊框畫三角形；箭頭用 `theme._arrow_files()` 產生的 PNG。
- 新增名詞引用（`term_link` / `HelpButton` / `term=`）前先在 `glossary.py` 補名詞，否則 `test_glossary.py` 會紅燈。
- 頁面耗時工作一律走 `ui/worker.run_async()`，不要在主執行緒連網。
- 績效追蹤的正式統計只有 5／20／60 天；自訂天數與「目前」只看狀況，不可以加進統計，也不可以拿來挑最好的天數。
- 「如果當時買了」的結果一定要同時列出「整批都買」和「都買 0050」，預設全選，不可以只顯示使用者自己挑的。
- 還沒收盤的價格不可以進正式統計（`tracking.evaluate()` 的 `live_day`），只能顯示在「目前」、逐批紀錄與試算。
- 名單績效追蹤三原則：只記收盤定案、同一資料日只記第一次、隔天開盤進場（`data/userdata.py`、`analysis/tracking.py`）。
- 連證交所 / 櫃買要走 `net.ssl_context()`，不要整個關掉憑證驗證。
- `userdata.db` 是使用者資料（持股、名單紀錄），不可當快取清掉。
- 功能要兩邊一起做（桌面版與網頁版一致），計算寫在共用模組。
- 簡易版是給沒接觸過股市的人：不放專有名詞、不標名次；「不保證會漲、排名未通過驗證、機率是過去紀錄」的提醒要留著。
- 分頁名稱四個字；網頁版的次要說明用 `fold()` 收合，不要攤開長段文字。
- 網頁版靠 `data/version.json` 自動更新、`sw.js` 先連網：不要改回快取優先；新增 `web/*.js` 要加進 `sw.js` 的 `SHELL`。
- Telegram token 在網址裡：錯誤訊息、log、備份檔都不可以帶到 token。
- 網頁版的分析走 `alphascope/webapi.py`：不要在 JavaScript 重寫計算（例外只有 `app.js` 的 `position()` / `ladder()` 與 `whatif.js`，都有測試比對）；新依賴模組要加進 `tools/export_web.py` 的 `BUNDLE`。
- 不做放空 / 槓桿 / 當沖；畫面只描述歷史統計，不下「買 / 賣」指令。
- 名單規則（screener 的 LISTS / features / match / 排序）一改就把 `screener.RULES` 裡那份清單的版本 +1（舊版要對照就像 `trend_v1` 另外記）；新條件先用 `tools/experiment_rules.py` 比過再說。
- 綜合分排名**沒有通過** 2016～2022 保留期驗證（`research/2026-12-audit/`）。這段資料已經用掉，不可以看著它調因子再拿它當樣本外；`screener.TOP_WARNING` 不可拿掉。
- 「營收加速」（近 3 個月營收年增 > 近 12 個月）用 2009～2015 年驗證過（`research/2026-12-accel/`）：比沒加速的好，但**沒有贏 0050**，只能當標記，不可寫成會贏大盤。這段資料也用掉了，不可以在上面改參數再試。
- 績效追蹤的對照是「同期買 0050（含息）」（`tracking.BENCH`），不要改回加權指數（不含股利、買不到）；歷史回算 `replay.py` 仍是跟加權指數比，兩邊數字不能直接對照。
- 主動式 ETF 加碼測過、**沒過**（`research/2026-12-etf/`）：不放進名單，也不要在 2025-06～2026-11 這段資料上換參數再試。
- 剔除波動大／漲太多的股票測過、**沒過**（`research/2026-12-avoid/`）：大賠和大賺一起變少，平均沒變好，不要在 2022-10～2026-11 上換參數再試。
- 交易日曆不要用 0050：它在 2025-06-11～17 因分割停止買賣，會少 5 天；要用台積電（2330）。Yahoo 還會在沒開市的日子補零成交量的假資料（例如 2026-10-23）。
- 研究紀錄（DEVDOC 2.6）在 `research-log` 分支：只增不改、不准 force push、欄位只能加不能改意思（改了 `export_web.POOL_FORMAT` +1）。
- `research/` 是當時的原始檔，不要改；`2026-12-audit` 要重跑用版本 `25619ef`，`2026-12-accel` 用 `c92c82d`，`2026-12-etf` 用 `d6b29bd`。

## DEVDOC 索引
- 1 概觀｜2 檔案結構（2.1 資料流、2.2 頁面約定、2.3 網頁版、2.4 名單與價位機率、2.5 積木策略、2.6 研究紀錄）｜3 環境與相依（3.1 資料來源、3.2 時間規則）｜4 打包｜5 Icon｜6 使用者資料｜7 測試｜8 踩雷｜9 變更紀錄｜10 開發排程｜**11 目前進度與交接**
