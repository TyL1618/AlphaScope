"""法人加分實驗：名單排序的「外資＋投信買超加 0.1 分」有沒有用（結果：沒有，v0.6.1 已移除）。只印結果。

用法：python tools/experiment_inst.py      （第一次要逐日抓法人資料，約 1～1.5 小時；中斷後再跑會接著抓）
先跑過 tools/experiment_rules.py（用它的股價與營收快取）。

比兩件事，過關標準沿用 experiment_rules.judge（跑之前就定好）：
  A. 實際做法：同樣取前 8 名，排序有加分 對 沒加分
  B. 直接比：所有符合條件的上榜股，法人買超的 對 沒買超的
法人天數跟實際掃描相同：上市合計最近 5 個交易日，上櫃只看當天。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]

import experiment_rules as ex                                            # noqa: E402
from alphascope import daily                                             # noqa: E402
from alphascope.analysis import replay, screener                         # noqa: E402
from alphascope.data import exchange, net, revenue                       # noqa: E402

CACHE = ex.CACHE / "inst"
TPEX_HIST = "https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade"


def parse_tpex_hist(payload: dict) -> dict[str, tuple[float, float]]:
    """欄位：代號、名稱，之後每三欄一組（買、賣、淨）：外資(不含自營)、外資自營、外資合計、投信…"""
    tables = payload.get("tables") or [{}]
    return {str(r[0]).strip(): (exchange.num(r[4]) or 0.0, exchange.num(r[13]) or 0.0)
            for r in tables[0].get("data") or [] if len(r) > 13}


def fetch_day(day: str) -> dict:
    twse = exchange.institutional_twse(day)
    tpex = parse_tpex_hist(net.get_json(TPEX_HIST, {"type": "Daily", "sect": "EW", "date": day.replace("-", "/"),
                                                    "response": "json"}, timeout=30))
    if not twse or not tpex:                                             # 交易日不該是空的：多半被限流
        raise net.NetError(f"{day} 法人資料是空的")
    return {"twse": twse, "tpex": tpex}


def load_inst(days: list[str]) -> dict[str, dict]:
    CACHE.mkdir(parents=True, exist_ok=True)
    out, failed_in_a_row, missing = {}, 0, []
    for k, day in enumerate(days):
        path = CACHE / f"{day}.json"
        if path.exists():
            out[day] = json.loads(path.read_text(encoding="utf-8"))
            continue
        try:
            out[day] = fetch_day(day)
            path.write_text(json.dumps(out[day]), encoding="utf-8")
            failed_in_a_row = 0
        except net.NetError as e:
            missing.append(day)
            failed_in_a_row += 1
            print(f"{e}（休息 60 秒）", flush=True)
            if failed_in_a_row >= 8:
                raise SystemExit("連續失敗，先停下來；晚一點再跑一次會接著抓")
            time.sleep(60)
        time.sleep(1.5)                                                  # 慢慢抓，別影響平常使用
        if k % 100 == 0:
            print(f"法人 {k}/{len(days)} {day}", flush=True)
    if len(missing) > len(days) * 0.02:
        raise SystemExit(f"缺 {len(missing)} 天（超過 2%），再跑一次補齊")
    print(f"法人資料齊了，缺 {len(missing)} 天", flush=True)
    return out


def buying(inst: dict[str, dict]):
    """回傳 buy(代號, 日期)：外資＋投信合計是否買超（跟 screener 加分的條件一樣）。"""
    days = sorted(inst)
    pos = {d: i for i, d in enumerate(days)}

    def buy(sid: str, day: str) -> bool:
        i = pos.get(day)
        if i is None:
            return False
        today = inst[day]
        if sid in today["twse"]:
            total = sum(sum(inst[d]["twse"].get(sid, (0, 0))) for d in days[max(0, i - daily.INST_DAYS + 1):i + 1])
        else:
            total = sum(today["tpex"].get(sid, (0, 0)))
        return total > 0

    return buy


def show(title: str, base_name: str, base: dict, new_name: str, new: dict) -> None:
    print(f"  {title}")
    for name, stats in ((base_name, base), (new_name, new)):
        line = " | ".join(f"{y} {s['excess']:+.1%}({s['n']})" for y, s in sorted(stats.items()))
        total = stats["全期"]
        print(f"    {name}: {line}  賺錢{total['win']:.0%} 平均{total['mean']:+.1%}")
    ok, why = ex.judge(base, new)
    print(f"    → {'過關' if ok else '不過'}（{why}）")


def main() -> int:
    data = ex.load_data(False)
    hist, bench = data["hist"], data["bench"]
    days = [d for d in bench["dates"] if d > data["periods"][0][0]]
    before = [d for d in bench["dates"] if d <= data["periods"][0][0]][-daily.INST_DAYS:]
    buy = buying(load_inst(before + days))
    yoy = revenue.as_of(data["revenue"])                                  # 趨勢偏強套現行 v2 的營收條件

    def run(**kw):
        return replay.signals(data["periods"], hist, days, yoy=yoy, **kw)[0]

    plain, ranked = run(), run(bonus=lambda s, d: 0.1 if buy(s, d) else 0.0)
    everything = run(per_list=10 ** 6)
    flags = [buy(sid, hist[sid]["dates"][i]) for _k, sid, i, _s in everything]
    print(f"\n資料 {days[0]} ~ {days[-1]}；扣成本，持有 {ex.HORIZON} 天，「比大盤」中位數")
    for key, (title, _rule) in screener.LISTS.items():
        print(f"\n【{title}】")
        n = int(ex.HORIZON)
        show("A. 前 8 名：加分前後", "沒加分", ex.yearly(plain, data, key, n), "有加分", ex.yearly(ranked, data, key, n))
        show("B. 全部上榜股：有沒有法人買超", "沒買超",
             ex.yearly([e for e, f in zip(everything, flags) if not f], data, key, n), "有買超",
             ex.yearly([e for e, f in zip(everything, flags) if f], data, key, n))
    return 0


if __name__ == "__main__":
    sys.exit(main())
