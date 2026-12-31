"""抓到的資料比手上的還舊時，不可以蓋掉新的（Yahoo 半夜會暫時少最近一天）。"""
import urllib.error

import pytest

from alphascope import daily
from tools import export_web as ew


def _scan(day, at="2026-12-29T01:09+08:00"):
    return {"data_date": day, "scanned_at": at, "session": "盤前", "lists": {"top": []}}


def test_desktop_keeps_newer_list_but_updates_scan_time():
    old = {**_scan("2026-12-28", "2026-12-28T17:30+08:00"), "session": "盤後", "lists": {"top": [1]}}
    got = daily.keep_newer(old, _scan("2026-12-24"))
    assert (got["data_date"], got["lists"], got["scanned_at"], got["session"]) == \
        ("2026-12-28", {"top": [1]}, "2026-12-29T01:09+08:00", "盤前")
    for new in (_scan("2026-12-28"), _scan("2026-12-29")):                 # 同一天或更新就用新的
        assert daily.keep_newer(old, new) is new
    assert daily.keep_newer(None, old) is old


def test_site_keeps_newer_list_and_survives_a_failed_scan(monkeypatch):
    monkeypatch.setattr(ew, "build_picks", lambda s: {"data_date": s["data_date"], "built": True})
    old = {"data_date": "2026-12-28"}
    assert ew.newer_picks(_scan("2026-12-24"), old) is old
    assert ew.newer_picks(None, old) is old                                 # 掃描失敗：不要整頁空白
    assert ew.newer_picks(_scan("2026-12-28"), old)["built"] and ew.newer_picks(_scan("2026-12-24"), None)["built"]
    with pytest.raises(ValueError):
        ew.newer_picks(None, None)


def test_site_keeps_tracking_unless_there_is_a_new_batch():
    old = {"batches": [1], "last": "2026-12-28", "count": 104}
    new = lambda day, count=104: {"stocks_last": day, "count": count}
    assert ew.newer_tracking(new("2026-12-24"), old) is old and ew.newer_tracking(new(""), old) is old
    for x in (new("2026-12-28"), new("2026-12-29"), new("2026-12-24", 120)):
        assert ew.newer_tracking(x, old) is x
    assert ew.newer_tracking(new("2026-12-24"), None)["count"] == 104
    assert ew.newer_tracking(new("2026-12-24"), {"last": "2026-12-28", "count": 104})["count"] == 104      # 舊格式沒有分批


def test_unreadable_previous_page_does_not_stop_the_deploy(monkeypatch, tmp_path):
    def down(*a, **k):
        raise urllib.error.URLError("斷線")

    monkeypatch.setattr(ew.urllib.request, "urlopen", down)
    assert ew.previous_page(tmp_path, "https://example.test", "picks.json") is None
    with pytest.raises(urllib.error.URLError):                              # 名單紀錄不能當作空的，會把歷史洗掉
        ew.previous_log(tmp_path, "https://example.test")


def test_today_counts_only_after_the_close():
    import datetime as dt
    at = lambda h, m: dt.datetime(2026, 12, 30, h, m)
    assert [daily.live_day(at(*t)) for t in ((8, 0), (11, 9), (14, 29), (14, 30), (23, 0))] == ["2026-12-30"] * 3 + [""] * 2


def test_one_fresh_stock_does_not_empty_the_scan():
    import numpy as np

    def hist(*days):
        n = np.arange(len(days), dtype=float)
        return {"dates": list(days), "open": n, "close": n, "volume": n}

    old = ("2026-12-28", "2026-12-29")
    night = {**{str(i): hist(*old) for i in range(9)}, "X": hist(*old, "2026-12-30")}         # 半夜：只有 1 檔有最近一天
    day, got = daily.same_day(night)
    assert day == "2026-12-29" and len(got) == 10
    assert got["X"]["dates"] == list(old) and len(got["X"]["close"]) == 2 and len(night["X"]["dates"]) == 3
    normal = {**{str(i): hist(*old, "2026-12-30") for i in range(9)}, "S": hist(*old)}         # 平常：停牌的不列入
    assert daily.same_day(normal)[0] == "2026-12-30" and "S" not in daily.same_day(normal)[1]
    half = {**{str(i): hist(*old, "2026-12-30") for i in range(5)}, **{f"o{i}": hist(*old) for i in range(5)}}
    assert daily.same_day(half)[0] == "2026-12-30" and len(daily.same_day(half)[1]) == 5
