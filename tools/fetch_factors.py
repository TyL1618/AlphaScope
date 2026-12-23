"""抓排名實驗要用的歷史資料：融資餘額（逐日）與每季累計 EPS。抓過的存在 tools/.cache，中斷後再跑會接著抓。

先跑過 tools/experiment_rules.py（用它的股價快取決定要哪些日期）。
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]

import experiment_rules as ex                                            # noqa: E402
from alphascope.data import earnings, exchange, net                      # noqa: E402

TWSE_MARGIN = "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN"
TPEX_MARGIN = "https://www.tpex.org.tw/www/zh-tw/margin/balance"
AVAILABLE = earnings.AVAILABLE
parse_eps = earnings.parse
eps_season = earnings.season


def rows_margin_twse(payload: dict) -> dict[str, float]:
    """{代號: 融資今日餘額（張）}。"""
    if (payload or {}).get("stat") != "OK" or not payload.get("tables"):
        return {}
    return {str(r[0]).strip(): exchange.num(r[6]) or 0.0 for r in payload["tables"][-1].get("data") or [] if len(r) > 6}


def rows_margin_tpex(payload: dict) -> dict[str, float]:
    tables = (payload or {}).get("tables") or [{}]
    return {str(r[0]).strip(): exchange.num(r[6]) or 0.0 for r in tables[0].get("data") or [] if len(r) > 6}


def margin_day(day: str) -> dict[str, float]:
    twse = rows_margin_twse(net.get_json(TWSE_MARGIN, {"date": day.replace("-", ""), "selectType": "ALL",
                                                       "response": "json"}, timeout=30))
    tpex = rows_margin_tpex(net.get_json(TPEX_MARGIN, {"date": day.replace("-", "/"), "response": "json"}, timeout=30))
    if not twse or not tpex:
        raise net.NetError(f"{day} 融資資料是空的")
    return {**twse, **tpex}


def load_eps(last: dt.date) -> list[tuple[str, int, int, dict]]:
    """[(可用日, 年, 季, {代號: 累計EPS})]，依可用日排序；多抓前一年供同期比較。"""
    out = []
    folder = ex.CACHE / "eps"
    folder.mkdir(parents=True, exist_ok=True)
    for year in range(2020, last.year + 1):
        for season in (1, 2, 3, 4):
            add, md = AVAILABLE[season]
            usable = f"{year + add}-{md}"
            if usable > last.isoformat():
                continue
            path = folder / f"{year}Q{season}.json"
            if not path.exists():
                path.write_text(json.dumps(eps_season(year, season)), encoding="utf-8")
                print(f"EPS {year}Q{season} 完成", flush=True)
            out.append((usable, year, season, json.loads(path.read_text(encoding="utf-8"))))
    return sorted(out)


def load_margin(days: list[str]) -> dict[str, dict]:
    folder = ex.CACHE / "margin"
    folder.mkdir(parents=True, exist_ok=True)
    out, fails, missing = {}, 0, []
    for k, day in enumerate(days):
        path = folder / f"{day}.json"
        if path.exists():
            out[day] = json.loads(path.read_text(encoding="utf-8"))
            continue
        try:
            out[day] = margin_day(day)
            path.write_text(json.dumps(out[day]), encoding="utf-8")
            fails = 0
        except net.NetError as e:
            missing.append(day)
            fails += 1
            print(f"{e}（休息 60 秒）", flush=True)
            if fails >= 8:
                raise SystemExit("連續失敗，晚一點再跑一次會接著抓")
            time.sleep(60)
        time.sleep(1.5)
        if k % 100 == 0:
            print(f"融資 {k}/{len(days)} {day}", flush=True)
    if len(missing) > len(days) * 0.02:
        raise SystemExit(f"缺 {len(missing)} 天（超過 2%），再跑一次補齊")
    return out


def trading_days(data: dict, before: int) -> list[str]:
    """回算期間的交易日，加上前面 before 天（算變化量用）。"""
    start = data["periods"][0][0]
    dates = data["bench"]["dates"]
    return [d for d in dates if d <= start][-before:] + [d for d in dates if d > start]


def main() -> int:
    data = ex.load_data(False)
    load_eps(dt.date.today())
    print("EPS 齊了", flush=True)
    load_margin(trading_days(data, 25))
    print("融資資料齊了", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
