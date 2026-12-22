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
