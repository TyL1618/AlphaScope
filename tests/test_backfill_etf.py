"""回補歷史持股：日期對應、續抓、不把別天的資料記成這天。不連網。"""
import datetime as dt
import json

import pytest

from alphascope.data import disclosures as ds
from alphascope.data.net import NetError
from tools import backfill_etf as bf

DAYS = [dt.date(2026, 12, d) for d in (21, 22, 23, 24, 28)]
LAST = dt.date(2026, 12, 24)


def _h(day):
    return {"date": str(day), "nav": 1.0, "units": 1.0, "rows": [["2330", "甲", 5, 9.0]]}


def test_same_day_and_announcement_day_issuers_map_to_the_holding_day(tmp_path):
    asked = []

    def same(issuer, fund_id, day):
        asked.append(day)
        return _h(day)

    def previous(issuer, fund_id, day):
        asked.append(day)
        return _h(DAYS[DAYS.index(day) - 1])

    want = ["2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24"]
    a = bf.backfill(("A", "甲", "ctbc", "1"), DAYS, LAST, tmp_path, same, 0)
    assert sorted(a["days"]) == want and DAYS[-1] not in asked
    b = bf.backfill(("B", "乙", "capital", "1"), DAYS, LAST, tmp_path, previous, 0)
    assert sorted(b["days"]) == want and not b["empty"]


def test_other_days_data_is_not_recorded_and_network_errors_are_retried_next_time(tmp_path):
    fund = ("A", "甲", "ctbc", "1")

    def flaky(issuer, fund_id, day):
        if day == DAYS[2]:
            raise NetError("斷線")
        return _h(DAYS[0] if day == DAYS[1] else day)     # 22 日沒公布，官網回 21 日的

    rec = bf.backfill(fund, DAYS, LAST, tmp_path, flaky, 0)
    assert sorted(rec["days"]) == ["2026-12-21", "2026-12-24"] and list(rec["empty"]) == ["2026-12-22"]

    asked = []
    bf.backfill(fund, DAYS, LAST, tmp_path, lambda i, f, day: asked.append(day) or _h(day), 0)
    assert asked == [DAYS[2]]                              # 只補上次斷線的那天
    saved = json.loads((tmp_path / "A.json").read_text(encoding="utf-8"))
    assert saved["backfill"] is True and list(saved["days"]) == ["2026-12-21", "2026-12-23", "2026-12-24"]


def test_stops_after_a_long_gap_and_when_the_site_is_down(tmp_path):
    days = [dt.date(2026, 1, 1) + dt.timedelta(days=i) for i in range(60)]
    asked = []

    def before_launch(issuer, fund_id, day):
        asked.append(day)
        if day < days[50]:
            raise ValueError("沒資料")
        return _h(day)

    bf.backfill(("A", "甲", "ctbc", "1"), days, days[-1], tmp_path, before_launch, 0)
    assert len(asked) == 10 + bf.STOP_AFTER
    asked.clear()

    def down(issuer, fund_id, day):
        asked.append(day)
        raise NetError("掛了")

    bf.backfill(("B", "乙", "ctbc", "1"), days, days[-1], tmp_path, down, 0)
    assert len(asked) == bf.MAX_NET_ERRORS


def test_calendar_is_not_taken_from_0050(monkeypatch):
    """0050 在 2025-06-11～17 分割停牌，拿它當日曆會漏掉 5 個交易日。"""
    asked = []
    monkeypatch.setattr(bf.sources, "finmind", lambda *a, **k: asked.append(k["data_id"]) or [{"date": "2025-06-11"}])
    assert bf.trading_days("2025-06-01") == [dt.date(2025, 6, 11)] and asked == ["2330"]


def test_issuers_without_history_refuse_a_date():
    with pytest.raises(ValueError):
        ds.fetch_holding("uni", "49YTW", LAST)
