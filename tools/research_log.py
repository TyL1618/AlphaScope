"""把研究用的公開資料存進 research-log 分支的工作目錄（DEVDOC 2.6）。由 export_web.py 呼叫，也可單獨試跑：

    python tools/research_log.py <資料夾>

跟候選紀錄同一個原則：只增不改，同一個資料日只記第一次看到的。單一來源失敗只警告，不影響網站部署。
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from alphascope.data import disclosures                            # noqa: E402
from alphascope.data.net import NetError                           # noqa: E402
from alphascope.data.service import now_tpe                        # noqa: E402

ETF_FORMAT = 1        # 欄位意思改了就 +1，並在 DEVDOC 2.6 記下
TDCC_FORMAT = 1
TDCC_RECHECK_DAYS = 5  # 集保每週一次：離上一份不到這麼多天就不用下載（一次 2.4 MB）


def warn(msg: str) -> None:
    """在 GitHub Actions 會變成執行結果頁上的黃色警告（這些資料漏了不一定補得回來，不能只留在 log 裡）。"""
    print(("::warning title=research-log::" if os.environ.get("GITHUB_ACTIONS") else "WARN ") + msg.replace("\n", " "))


def save_once(path: Path, record: dict) -> bool:
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n",
                    encoding="utf-8")
    return True


def check_date(date: str, today: dt.date) -> None:
    if not today - dt.timedelta(days=21) <= dt.date.fromisoformat(date) <= today:
        raise ValueError(f"資料日 {date} 不合理")


def save_holdings(root: Path, now: dt.datetime, fetch=disclosures.fetch_holdings) -> int:
    """etf/代號/日期.json。回傳這次新增幾份。"""
    got, errors = fetch()
    for msg in errors:
        warn("ETF 持股 " + msg)
    saved = 0
    for code, h in got.items():
        try:
            check_date(h["date"], now.date())
        except ValueError as e:
            warn(f"ETF 持股 {code}：{e}")
            continue
        saved += save_once(root / "etf" / code / f"{h['date']}.json",
                           {"format": ETF_FORMAT, "fetched_at": now.isoformat(timespec="minutes"), **h})
    return saved


def save_tdcc(root: Path, now: dt.datetime, fetch=disclosures.fetch_tdcc) -> int:
    """tdcc/日期.json。回傳這次新增幾份。"""
    have = sorted(p.stem for p in (root / "tdcc").glob("*.json"))
    if have and (now.date() - dt.date.fromisoformat(have[-1])).days < TDCC_RECHECK_DAYS:
        return 0
    d = fetch()
    check_date(d["date"], now.date())
    return int(save_once(root / "tdcc" / f"{d['date']}.json",
                         {"format": TDCC_FORMAT, "fetched_at": now.isoformat(timespec="minutes"), **d}))


def collect(root: Path, now: dt.datetime | None = None) -> None:
    now = now or now_tpe()
    for name, job in (("主動式 ETF 持股", save_holdings), ("集保股權分散", save_tdcc)):
        try:
            print(f"{name}：新增 {job(root, now)} 份")
        except (NetError, ValueError, KeyError, IndexError, OSError) as e:
            warn(f"{name} {type(e).__name__} {e}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    collect(Path(sys.argv[1]))
