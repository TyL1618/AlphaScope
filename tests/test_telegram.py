import json
import urllib.error

import pytest

from alphascope import webapi
from alphascope.analysis import digest
from alphascope.data import telegram
from alphascope.ui import notify

TOKEN = "123456:" + "A" * 35

SCAN = {"data_date": "2026-03-02", "session": "盤後", "complete": True,
        "lists": {"trend": [{"id": str(2300 + i), "name": "測試", "close": 100.0, "chg_pct": 0.01,
                             "plan": {"exit_price": 90.0}} for i in range(5)], "pullback": [], "breakout": []}}


def test_digest_accepts_both_scan_and_web_payload():
    text = digest.compose(SCAN)
    assert "2300" in text and "2302" in text and "2303" not in text and "理由失效價 90.00" in text
    web = {**SCAN, "lists": [{"key": k, "items": v} for k, v in SCAN["lists"].items()]}
    assert digest.compose(web) == text
    report = {"ok": True, "warnings": [{"level": "bad", "title": "單一持股太重", "text": "x"}]}
    assert "單一持股太重" in json.loads(webapi.digest_text(json.dumps(web), json.dumps(report)))["text"]
    assert "持股提醒" not in json.loads(webapi.digest_text(json.dumps(web), "null"))["text"]


def test_long_text_is_split():
    parts = telegram.chunks("\n".join(["x" * 100] * 100), 1000)
    assert len(parts) > 9 and all(len(p) <= 1000 for p in parts) and "".join(parts).count("x") == 10_000


def test_errors_never_contain_the_token(monkeypatch):
    def boom(req, timeout):
        raise urllib.error.URLError(f"cannot reach {req.full_url}")

    monkeypatch.setattr(telegram.urllib.request, "urlopen", boom)
    for token, chat in ((TOKEN, "1"), ("abc", "1"), (TOKEN, "")):
        with pytest.raises(telegram.TelegramError) as e:
            telegram.send(token, chat, "hi")
        assert TOKEN not in str(e.value) and e.value.__cause__ is None


def test_auto_push_once_per_data_date(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "send_digest", lambda owner, ctx, scan, on_done=None, on_error=None: (sent.append(1), on_done()))

    class Ctx:
        cfg = {"telegram_auto": True, "telegram_token": TOKEN, "telegram_chat": "1", "telegram_last": ""}
        save = lambda self: None
        status = lambda self, *a: None

    ctx = Ctx()
    notify.auto_send(None, ctx, {**SCAN, "complete": False})
    notify.auto_send(None, ctx, SCAN)
    notify.auto_send(None, ctx, SCAN)
    assert sent == [1] and ctx.cfg["telegram_last"] == "2026-03-02"
