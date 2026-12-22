"""基本面 / 籌碼整理、設定的介面倍率、市場判讀。"""
import settings
from alphascope.analysis import fundamentals as fd
from alphascope.analysis import market as mk


def test_revenue_yoy_mom():
    rows = [{"revenue_year": 2025, "revenue_month": 11, "revenue": 100},
            {"revenue_year": 2025, "revenue_month": 12, "revenue": 110},
            {"revenue_year": 2024, "revenue_month": 12, "revenue": 100}]
    last = fd.revenue_table(rows)[-1]
    assert last["ym"] == "2025/12"
    assert abs(last["yoy"] - 0.10) < 1e-9 and abs(last["mom"] - 0.10) < 1e-9


def test_institutional_groups_and_streak():
    rows = []
    for d, fb in (("2026-12-17", -1000), ("2026-12-18", 2000), ("2026-12-19", 3000)):
        rows.append({"date": d, "name": "Foreign_Investor", "buy": max(fb, 0) * 1000, "sell": max(-fb, 0) * 1000})
        rows.append({"date": d, "name": "Investment_Trust", "buy": 0, "sell": 5000})
    r = fd.institutional(rows)
    assert r["sums"]["外資"] == 4000
    assert r["streak"]["外資"] == 2          # 連 2 買
    assert r["streak"]["投信"] == -3         # 連 3 賣


def test_ui_scale_clamped():
    assert settings.ui_scale({"ui_scale": 1.25}) == 1.25
    assert settings.ui_scale({"ui_scale": 9}) == 1.5
    assert settings.ui_scale({"ui_scale": "abc"}) == 1.0
    assert settings.ui_scale({}) == 1.0


def test_futures_summary_picks_near_month_and_night():
    rows = [
        {"date": "2026-12-21", "trading_session": "position", "contract_date": "202612", "close": 100, "volume": 9,
         "spread": 1},
        {"date": "2026-12-21", "trading_session": "position", "contract_date": "202701", "close": 101, "volume": 1},
        {"date": "2026-12-21", "trading_session": "position", "contract_date": "202612/202701", "close": 1, "volume": 99},
        {"date": "2026-12-22", "trading_session": "after_market", "contract_date": "202612", "close": 98,
         "volume": 5, "spread": -2, "spread_per": -2.0},
    ]
    f = mk.futures_summary(rows, [])
    assert f["day_close"] == 100 and f["night_close"] == 98
    assert f["night_is_latest"] and abs(f["night_chg_pct"] + 0.02) < 1e-9
