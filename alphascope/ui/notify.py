"""桌面版的 Telegram 推播：組訊息、背景送出、每個資料日自動推一次。"""
from __future__ import annotations

from alphascope.analysis import digest, portfolio
from alphascope.data import telegram
from alphascope.ui.pages.portfolio_page import analyse_holdings
from alphascope.ui.worker import run_async


def configured(cfg: dict) -> bool:
    return bool(cfg.get("telegram_token") and cfg.get("telegram_chat"))


def send_digest(owner, ctx, scan: dict, on_done=None, on_error=None):
    token, chat = ctx.cfg.get("telegram_token", ""), ctx.cfg.get("telegram_chat", "")
    holdings = ctx.userdata.holdings() if ctx.cfg.get("telegram_portfolio") else []

    def work():
        report = None
        if holdings:
            report = analyse_holdings(ctx.service, holdings)
            report["warnings"] = portfolio.warnings(report)
        telegram.send(token, chat, digest.compose(scan, report))

    run_async(owner, work, on_done=(lambda _=None: on_done()) if on_done else None, on_error=on_error, key="telegram")


def auto_send(owner, ctx, scan: dict):
    """收盤定案的資料、這個資料日還沒推過才送。送成功才記下來，失敗下次掃描再試。"""
    cfg = ctx.cfg
    if not (cfg.get("telegram_auto") and configured(cfg) and scan.get("complete")
            and cfg.get("telegram_last") != scan["data_date"]):
        return

    def done():
        cfg["telegram_last"] = scan["data_date"]
        ctx.save()
        ctx.status("已把今天的名單推播到 Telegram", 8000)

    send_digest(owner, ctx, scan, on_done=done,
                on_error=lambda m: ctx.status("Telegram 推播失敗：" + m.splitlines()[0], 10000))
