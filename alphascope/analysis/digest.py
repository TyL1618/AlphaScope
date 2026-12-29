"""推播用的文字摘要（桌面版、網頁版、GitHub Actions 共用）。純文字，不用任何標記語法。"""
from __future__ import annotations

from alphascope.analysis import screener

TOP = 3
FOOTER = "名單是照固定規則篩出的研究清單，回算沒有比隨便挑一天買好，不是買賣建議。"


def compose(scan: dict, portfolio: dict | None = None, top: int = TOP) -> str:
    """scan：daily.run_scan() 的結果，或網頁版的 picks.json（lists 是 [{key, items}]）。
    portfolio：portfolio.analyse() 的結果加上 warnings（選填）。"""
    lists = scan["lists"]
    if isinstance(lists, list):
        lists = {x["key"]: x["items"] for x in lists}
    lines = ["AlphaScope 推薦個股", f"資料日期 {scan['data_date']}（{scan.get('session', '')}掃描）"]
    ranked = lists.get("top") or []
    if ranked:
        lines += ["", f"【{screener.TOP_TITLE}】前 {min(len(ranked), 5)} 名", screener.TOP_WARNING]
        lines += [f"{n}. {p['id']} {p['name']}　{p['close']:,.2f}（當天 {p['chg_pct']:+.1%}）" for n, p in enumerate(ranked[:5], 1)]
    for key, (title, _rule) in screener.LISTS.items():
        items = lists.get(key) or []
        lines += ["", f"【{title}】{len(items)} 檔" + (f"，列前 {top}" if len(items) > top else "")]
        if not items:
            lines.append("沒有符合條件的股票")
        for p in items[:top]:
            lines.append(f"・{p['id']} {p['name']}　{p['close']:,.2f}（當天 {p['chg_pct']:+.1%}）")
            if p.get("plan"):
                lines.append(f"　理由失效價 {p['plan']['exit_price']:,.2f}")
    if portfolio and portfolio.get("ok"):
        notes = [w for w in portfolio.get("warnings", []) if w["level"] in ("bad", "warn")]
        lines += ["", "【持股提醒】"] + ([f"・{w['title']}：{w['text']}" for w in notes] or ["目前沒有需要注意的項目"])
    lines += ["", FOOTER]
    return "\n".join(lines)
