"""手機版（PWA）：資料匯出格式、外殼檔案齊全、版本一致。不連網。"""
import json
import re
from pathlib import Path

import numpy as np

from alphascope.data.store import PriceData
from tools import export_web

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


class FakeService:
    def __init__(self, fail=()):
        self.fail = set(fail)

    def get_prices(self, sym):
        if sym in self.fail:
            raise OSError("offline")
        c = np.linspace(100, 130, 400)
        dates = [str(np.datetime64("2025-01-01") + i) for i in range(400)]
        return PriceData(sym, dates, c, c, c, c, np.ones(400))

    def futures_overview(self):
        return {"tx": [], "tx_inst": [], "errors": []}


def test_payload_is_strict_json(tmp_path):
    payload = export_web.build_payload(FakeService(fail=["^VIX"]))
    assert export_web.usable(payload)
    text = export_web.write(payload, tmp_path).read_text(encoding="utf-8")
    assert "NaN" not in text and "Infinity" not in text
    d = json.loads(text)
    vix = next(q for q in d["quotes"] if q["sym"] == "^VIX")
    assert vix["last"] is None
    assert d["errors"] and d["terms"]["sox"]["short"]


def test_mostly_failed_export_is_rejected():
    syms = [s for s, *_ in export_web.GLOBAL_SYMBOLS]
    assert not export_web.usable(export_web.build_payload(FakeService(fail=syms[:8])))


def test_all_terms_exist():
    d = export_web.build_payload(FakeService())
    assert set(export_web.TERM_IDS) == set(d["terms"])


def test_shell_files_and_icons_exist():
    manifest = json.loads((WEB / "manifest.json").read_text(encoding="utf-8"))
    for icon in manifest["icons"]:
        assert (WEB / icon["src"]).is_file()
    sw = (WEB / "sw.js").read_text(encoding="utf-8")
    shell = re.search(r"const SHELL = \[(.*?)\]", sw).group(1)
    for name in re.findall(r'"([^"]+)"', shell):
        assert name == "./" or (WEB / name).is_file(), name
    html = (WEB / "index.html").read_text(encoding="utf-8")
    for ref in re.findall(r'(?:href|src)="([^"#:]+)"', html):
        assert (WEB / ref).is_file(), ref


def test_web_requirements_match_main():
    pins = lambda f: {l.split("#")[0].strip() for l in (ROOT / f).read_text(encoding="utf-8").splitlines()
                      if "==" in l and not l.startswith("#")}
    assert pins("requirements-web.txt") <= pins("requirements.txt")


def test_picks_and_events_payloads(tmp_path, monkeypatch, capsys):
    scan = {"scanned_at": "2026-12-21T15:00+08:00", "session": "盤後", "data_date": "2026-12-21", "analysed": 1,
            "lists": {"trend": [{"id": "2330", "close": float("nan"), "reasons": [], "risks": []}]}}
    picks = export_web.build_picks(scan)
    assert [x["key"] for x in picks["lists"]] == ["top", "trend", "pullback", "breakout"]
    assert picks["lists"][1]["items"][0]["close"] is None and "不是推薦後的成績" in picks["timing"]
    ev = export_web.build_events(__import__("datetime").date(2027, 1, 1), [], [])
    assert ev["items"] and ev["items"][0]["label"]

    def boom():
        raise OSError("blocked")

    export_web.optional(tmp_path, "picks.json", boom)        # 失敗只警告
    assert not (tmp_path / "picks.json").exists() and "WARN" in capsys.readouterr().out


def test_every_script_is_cached_for_offline():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    sw = (WEB / "sw.js").read_text(encoding="utf-8")
    for script in re.findall(r'<script src="([^"]+)"', html):
        assert f'"{script}"' in sw, script


def test_version_changes_only_with_code(tmp_path, monkeypatch):
    (tmp_path / "web" / "data").mkdir(parents=True)
    (tmp_path / "web" / "app.js").write_text("a", encoding="utf-8")
    monkeypatch.setattr(export_web, "ROOT", tmp_path)
    monkeypatch.setattr(export_web, "BUNDLE", [])
    first = export_web.build_version()
    (tmp_path / "web" / "data" / "picks.json").write_text("new data", encoding="utf-8")
    assert export_web.build_version() == first           # 每天的資料不算新版
    (tmp_path / "web" / "app.js").write_text("b", encoding="utf-8")
    assert export_web.build_version() != first


def test_web_scripts_do_not_redeclare_globals():
    """網頁的 .js 共用同一個全域範圍：兩個檔案宣告同名 const，整個頁面就停擺（node --check 查不出來）。"""
    import re
    from collections import Counter
    from pathlib import Path

    web = Path(__file__).resolve().parent.parent / "web"
    loaded = re.findall(r'<script[^>]+src="([^"]+\.js)"', (web / "index.html").read_text(encoding="utf-8"))
    assert "app.js" in [Path(x).name for x in loaded]
    names = Counter()
    for src in loaded:
        text = (web / Path(src).name).read_text(encoding="utf-8")
        names.update(re.findall(r"^(?:const|let|var|class|(?:async )?function) +([A-Za-z_$][\w$]*)", text, re.M))
    assert [n for n, c in names.items() if c > 1] == []


def test_pool_record_is_written_once_per_data_day(tmp_path):
    pool = [{"id": "2330", "market": "twse", "rsi": float("nan"), "lists": [], "rank": None}]
    scan = {"complete": False, "data_date": "2026-12-28", "scanned_at": "2026-12-28T14:40+08:00",
            "rules": {"top": "v2"}, "pool": pool}
    assert export_web.build_pool_record(scan) is None                 # 還沒收盤定案不記
    scan["complete"] = True
    rec = export_web.build_pool_record(scan)
    assert rec["format"] == export_web.POOL_FORMAT and rec["pool"][0]["rsi"] is None
    p = export_web.save_pool(rec, tmp_path)
    assert p == tmp_path / "2026" / "2026-12-28.json"
    first = p.read_text(encoding="utf-8")
    assert json.loads(first)["data_date"] == "2026-12-28"
    later = dict(rec, pool=[dict(pool[0], id="2317")])
    assert export_web.save_pool(later, tmp_path) is None and p.read_text(encoding="utf-8") == first   # 同一天不能改
    assert export_web.save_pool(None, tmp_path) is None


def test_research_log_only_appends_to_its_own_branch():
    flow = (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
    assert "git push origin HEAD:refs/heads/research-log" in flow
    assert "--force" not in flow and " -f " not in flow and "push origin main" not in flow
