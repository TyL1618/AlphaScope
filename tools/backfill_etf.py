"""回補主動式 ETF 的歷史持股（只有官網能查過去日期的投信，見 disclosures.HISTORY）。

    python tools/backfill_etf.py <輸出資料夾> [起始日 2025-04-01] [最後持股日 2026-12-24]

- 一檔 ETF 一個檔案，從最後持股日往回抓；抓過的日子不重抓，中斷後重跑會接著抓。
- 這是事後補抓的，跟 research-log 每天記的 etf/ 分開放，不可以混在一起：每日紀錄的 fetched_at 證明當時看得到，
  回補的只能證明「官網現在說當天是這樣」。拿來回測時，持股日收盤後才公布，最早只能用下一個交易日之後的價格。
- 各投信同時抓，但同一家一次只問一檔、每次隔一秒，不要調快。
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from alphascope.data import disclosures, sources                    # noqa: E402
from alphascope.data.net import NetError                            # noqa: E402
from alphascope.data.service import now_tpe                         # noqa: E402

FORMAT = 1
PAUSE = 1.0
STOP_AFTER = 10       # 連續這麼多個交易日沒資料，就當作還沒成立
MAX_NET_ERRORS = 5    # 連續連不上就先停，不要一直敲


def trading_days(start: str) -> list[dt.date]:
    """用台積電有成交的日子當交易日曆。不能用 0050：2025-06-11～17 因為分割停止買賣，會少 5 天。"""
    rows = sources.finmind("TaiwanStockPrice", data_id="2330", start_date=start)
    return sorted({dt.date.fromisoformat(r["date"]) for r in rows})


def load(path: Path, fund) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    code, name, issuer, _ = fund
    return {"format": FORMAT, "id": code, "name": name, "issuer": issuer, "backfill": True, "days": {}, "empty": {}}


def save(path: Path, rec: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rec = {**rec, "days": dict(sorted(rec["days"].items())), "empty": dict(sorted(rec["empty"].items()))}
    tmp = path.with_suffix(".tmp")                       # 寫到一半中斷也不會弄壞已抓的
    tmp.write_text(json.dumps(rec, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n", encoding="utf-8")
    tmp.replace(path)


def backfill(fund, days: list[dt.date], last: dt.date, out: Path,
             fetch=disclosures.fetch_holding, pause: float = PAUSE) -> dict:
    """days：交易日（要含 last 的下一個交易日，公告日制的投信才查得到 last）。"""
    code, _, issuer, fund_id = fund
    path = out / f"{code}.json"
    rec = load(path, fund)
    same_day = disclosures.HISTORY[issuer]
    misses = net_errors = 0
    try:
        for i in range(len(days) - 1, -1, -1):
            day = days[i]
            key = str(day)
            if day > last or (not same_day and i + 1 >= len(days)):
                continue
            if key in rec["days"]:
                misses = 0
                continue
            if key not in rec["empty"]:
                time.sleep(pause)
                try:
                    h = fetch(issuer, fund_id, day if same_day else days[i + 1])
                    net_errors = 0
                    if h["date"] != key:                 # 沒公布的日子有的會回別天的，不能記成這天
                        raise ValueError(f"回的是 {h['date']}")
                    rec["days"][key] = {"fetched_at": now_tpe().isoformat(timespec="minutes"),
                                        "nav": h["nav"], "units": h["units"], "rows": h["rows"]}
                    misses = 0
                    if len(rec["days"]) % 20 == 0:
                        save(path, rec)
                    continue
                except NetError as e:                    # 連線問題不記成「沒資料」，下次重跑會再試
                    net_errors += 1
                    print(f"{code} {key} {e}", flush=True)
                    if net_errors >= MAX_NET_ERRORS:
                        break
                    continue
                except (ValueError, KeyError, IndexError, TypeError, StopIteration, AttributeError) as e:
                    rec["empty"][key] = f"{type(e).__name__} {e}"[:120]
            misses += 1
            if misses >= STOP_AFTER:
                break
    finally:
        save(path, rec)
    got = sorted(rec["days"])
    print(f"{code} {fund[1]}：{len(got)} 天 {got[0] if got else '-'}～{got[-1] if got else '-'}，沒資料 {len(rec['empty'])} 天",
          flush=True)
    return rec


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 1
    out = Path(argv[1])
    days = trading_days(argv[2] if len(argv) > 2 else "2025-04-01")
    last = dt.date.fromisoformat(argv[3]) if len(argv) > 3 else days[-2]
    groups: dict[str, list] = {}
    for f in disclosures.FUNDS:
        if f[2] in disclosures.HISTORY:
            groups.setdefault(f[2], []).append(f)
    with ThreadPoolExecutor(max_workers=len(groups)) as pool:
        list(pool.map(lambda fs: [backfill(f, days, last, out) for f in fs], groups.values()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
