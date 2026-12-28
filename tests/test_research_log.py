"""研究紀錄的公開揭露資料：解析、檢查、只增不改。不連網。"""
import datetime as dt
import html
import json

import pytest

from alphascope.data import disclosures as ds
from alphascope.data.net import NetError
from tools import research_log as rl

NOW = dt.datetime(2026, 12, 28, 18, 0)
CODES = [str(2300 + i) for i in range(12)]


def test_each_issuer_format_parses_to_the_same_shape():
    uni = [{"AssetCode": "NAV", "Value": 100.0}, {"AssetCode": "OUT_UNIT", "Value": 10.0},
           {"AssetCode": "ST", "Details": [{"TranDate": "2026-12-24T00:00:00", "DetailCode": c, "DetailName": "甲",
                                            "Share": 1000.0, "NavRate": 8.0} for c in CODES]}]
    page = f'<div id="DataAsset" data-content="{html.escape(json.dumps(uni))}"></div>'
    capital = {"data": {"pcf": {"date1": "2026-12-28", "date2": "2026-12-24", "nav": 100.0, "totUnit": 10.0},
                        "stocks": [{"stocNo": c, "stocName": "甲", "share": 1000.0, "weight": 8.0} for c in CODES]}}
    nomura = {"Entries": {"Data": {"FundAsset": {"Aum": "100", "Units": "10", "NavDate": "2026/12/24"},
                                   "Table": [{"TableTitle": "", "Rows": [["現金", "1"]]},
                                             {"TableTitle": "股票", "Rows": [[c, "甲", "1000", "8.0"] for c in CODES]}]}}}
    fuhwa = {"result": [{"dDate": "2026/12/24", "pcf_FundNav": "100", "pcf_FundQissue": "10",
                         "detail": [{"ftype": "股票", "stockid": c, "stockname": "甲", "qshare": "1,000",
                                     "prate_addaccint": "8.000%"} for c in CODES]
                         + [{"ftype": "期貨", "stockid": "TX", "stockname": "x", "qshare": "1", "prate_addaccint": "2%"}]}]}
    want = {"date": "2026-12-24", "nav": 100.0, "units": 10.0, "rows": [[c, "甲", 1000, 8.0] for c in CODES]}
    assert ds.parse_uni(page) == ds.parse_capital(capital) == ds.parse_nomura(nomura) == ds.parse_fuhwa(fuhwa) == want
    first = {"d": json.dumps([{"sdate": "2026-12-24", "group": "1", "A": c, "B": "甲", "C": "8.00", "D": "1,000"}
                              for c in CODES] + [{"sdate": "2026-12-24", "group": "4", "A": "現金", "B": "", "C": "4", "D": ""}])}
    assert ds.parse_first(first) == {**want, "nav": None, "units": None}


def test_broken_pages_are_rejected_not_recorded():
    rows = [(c, "甲", 1000, 8.0) for c in CODES]
    with pytest.raises(ValueError):
        ds._holding("2026-12-24", 1, 1, rows[:3])                        # 檔數太少
    with pytest.raises(ValueError):
        ds._holding("2026-12-24", 1, 1, [(c, n, s, 0.08) for c, n, s, _ in rows])   # 權重單位變了
    with pytest.raises(ValueError):
        ds._holding("2026-12-24", 1, 1, rows + rows[:1])                 # 重複
    with pytest.raises(ValueError):
        ds.parse_uni("<html>維護中</html>")


def test_fuhwa_walks_back_to_the_last_published_day():
    asked = []

    def fetch(url, params, retries):
        asked.append(params["qDate"])
        if params["qDate"] != "2026/12/24":
            return {"result": [{"dDate": None, "detail": None}]}
        return {"result": [{"dDate": "2026/12/24", "pcf_FundNav": "1", "pcf_FundQissue": "1",
                            "detail": [{"ftype": "股票", "stockid": c, "stockname": "甲", "qshare": "1",
                                        "prate_addaccint": "8%"} for c in CODES]}]}

    assert ds._latest_fuhwa("ETF23", dt.date(2026, 12, 28), fetch)["date"] == "2026-12-24"
    assert asked == ["2026/12/28", "2026/12/25", "2026/12/24"]           # 跳過週末


def test_one_failing_fund_does_not_stop_the_others():
    def fetch(issuer, fund_id):
        if issuer == "uni":
            raise NetError("斷線")
        return {"date": "2026-12-24", "nav": 1, "units": 1, "rows": []}

    got, errors = ds.fetch_holdings(fetch)
    n = sum(f[2] == "uni" for f in ds.FUNDS)
    assert len(errors) == n and len(got) == len(ds.FUNDS) - n
    assert len({f[0] for f in ds.FUNDS}) == len(ds.FUNDS)


def test_holdings_are_saved_once_per_fund_and_day(tmp_path, capsys):
    h = {"id": "00981A", "name": "x", "date": "2026-12-24", "nav": 1.0, "units": 1.0, "rows": [["2330", "甲", 5, 9.0]]}
    assert rl.save_holdings(tmp_path, NOW, lambda: ({"00981A": h}, [])) == 1
    p = tmp_path / "etf" / "00981A" / "2026-12-24.json"
    first = p.read_text(encoding="utf-8")
    assert json.loads(first)["format"] == rl.ETF_FORMAT
    assert rl.save_holdings(tmp_path, NOW, lambda: ({"00981A": {**h, "nav": 2.0}}, [])) == 0
    assert p.read_text(encoding="utf-8") == first                        # 不覆寫
    assert rl.save_holdings(tmp_path, NOW, lambda: ({"00981A": {**h, "date": "2027-01-05"}}, ["壞了"])) == 0
    out = capsys.readouterr().out
    assert "2027-01-05" in out and "壞了" in out                          # 未來日期不收，而且要看得到


def _tdcc_csv(n=ds.TDCC_MIN_STOCKS, date="20261224"):
    lines = ["\ufeff資料日期,證券代號,持股分級,人數,股數,占集保庫存數比例%", f"{date},00981A,1,5,5,0.1"]
    for i in range(n):
        lines += [f"{date},{1101 + i}  ,{k},{k},{k * 10},0.1" for k in range(1, 18)]
    return "\n".join(lines)


def test_tdcc_keeps_common_stocks_with_all_levels():
    d = ds.parse_tdcc(_tdcc_csv())
    assert d["date"] == "2026-12-24" and "00981A" not in d["rows"]
    assert d["rows"]["1101"] == [list(range(1, 18)), [k * 10 for k in range(1, 18)]]
    with pytest.raises(ValueError):
        ds.parse_tdcc(_tdcc_csv(20))


def test_tdcc_is_downloaded_only_when_a_new_week_is_due(tmp_path):
    calls = []

    def fetch(date):
        return lambda: calls.append(date) or {"date": date, "rows": {}}

    assert rl.save_tdcc(tmp_path, NOW, fetch("2026-12-24")) == 1
    assert rl.save_tdcc(tmp_path, NOW, fetch("2026-12-24")) == 0 and len(calls) == 1      # 才 4 天：不下載
    later = NOW + dt.timedelta(days=4)
    assert rl.save_tdcc(tmp_path, later, fetch("2026-12-31")) == 1 and len(calls) == 2
    assert sorted(p.name for p in (tmp_path / "tdcc").iterdir()) == ["2026-12-24.json", "2026-12-31.json"]


def test_collect_survives_a_dead_source_and_flags_it(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")

    def boom():
        raise NetError("集保\n掛了")

    monkeypatch.setattr(rl.save_tdcc, "__defaults__", (boom,))
    monkeypatch.setattr(rl.save_holdings, "__defaults__", (lambda: ({}, []),))
    rl.collect(tmp_path, NOW)
    assert "::warning title=research-log::集保股權分散 NetError 集保 掛了" in capsys.readouterr().out
