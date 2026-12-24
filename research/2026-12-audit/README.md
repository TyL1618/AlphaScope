# 2026-12 量化審查與排名驗證

外部審查（另一個 AI）與回覆用的腳本、事前登記和原始數字。

**結論：綜合分排名沒有通過歷史驗證。** 詳見 `reply3.md`。

## 檔案

| 檔案 | 內容 |
|---|---|
| `report.md`、`reply2.md`、`reply3.md` | 三輪回覆（依序閱讀；後面的更正前面的） |
| `audit.py`、`leak_check.py`、`check_data.py`、`questions.py` | 前兩輪的分析腳本 |
| `*.json`、`*.csv` | 上述腳本的輸出（`trades_*.csv` 的 `cost` 欄是買進金額，不是交易成本） |
| `holdout/prereg.md` | 保留期驗證的事前登記（含修訂一）；`prereg_original.md` 是修訂前版本 |
| `holdout/fetch.py`、`adjust.py`、`datacheck.py`、`test.py` | 抓資料、股數還原、完整性檢查、驗證本體 |
| `holdout/result_holdout.json` | 保留期結果（只跑一次） |
| `holdout/result_check*.json`、`test_before_fix.py` | 用探索期資料檢查測試程式（修正前後） |

## 重現

腳本是針對**修改前的版本** `25619ef`（v0.7.1）寫的；之後的版本改了成本、Sharpe 與 EPS 算法，數字會不同。

```powershell
git worktree add ../AlphaScope-baseline 25619ef
```

保留期驗證（在 `holdout/`，`B` 是上面那個資料夾，需要能連網；抓資料約半小時）：

```powershell
python fetch.py B cache
python adjust.py B cache
python test.py B cache tmp holdout
```

`check` 模式與前兩輪腳本另外需要 `audit.py` 產生的中間檔。

限制：原始行情來自 Yahoo / FinMind / 公開資訊觀測站，未附在 repo；資料源事後修訂會使數字略有出入。
