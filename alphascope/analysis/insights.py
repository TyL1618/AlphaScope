"""白話體檢：把一檔股票的數字翻成「小白看得懂的一句話 + 比喻 + 用今天實際數字舉例」。

每張卡片（Insight）都連到名詞百科的 term，GUI 點一下就能看完整解釋。
語氣是「描述現況 + 歷史上類似狀態的意義」，不是「明天一定漲 / 跌」。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from alphascope.analysis import indicators as ind
from alphascope.data.prices import PriceData


@dataclass
class Insight:
    key: str
    title: str
    value: str          # 主要數字（例如 "RSI 72"）
    tone: str           # "up"（偏多 / 正面）/ "down"（偏空 / 注意）/ "neutral"
    headline: str       # 一句話結論
    detail: str         # 用今天實際數字說明
    terms: list[str] = field(default_factory=list)


def _fmt_pct(x: float, digits: int = 1) -> str:
    return "—" if x != x else f"{x * 100:+.{digits}f}%"


def snapshot(pd: PriceData) -> dict:
    """個股頁上方的關鍵數字。"""
    c = pd.close
    n = len(c)
    if n == 0:
        return {}
    last = float(c[-1])
    prev = float(c[-2]) if n > 1 else last
    div = pd.dividend_array()
    year = c[-252:] if n >= 252 else c
    d_year = pd.dates[-252:] if n >= 252 else pd.dates
    last_year_div = float(div[-252:].sum()) if n else 0.0
    ret = lambda k: (last / float(c[-1 - k]) - 1) if n > k else float("nan")
    return {
        "date": str(pd.dates[-1]), "close": last, "change": last - prev,
        "change_pct": last / prev - 1 if prev else float("nan"),
        "open": float(pd.open[-1]), "high": float(pd.high[-1]), "low": float(pd.low[-1]),
        "volume": float(pd.volume[-1]),
        "hi52": float(year.max()), "lo52": float(year.min()),
        "hi52_date": str(d_year[int(np.argmax(year))]), "lo52_date": str(d_year[int(np.argmin(year))]),
        "pos52": (last - year.min()) / (year.max() - year.min()) if year.max() > year.min() else 0.5,
        "r1w": ret(5), "r1m": ret(21), "r3m": ret(63), "r1y": ret(252),
        "div_1y": last_year_div, "yield_1y": last_year_div / last if last else float("nan"),
    }


def build(pd: PriceData, kind: str = "stock", intraday: bool = False) -> list[Insight]:
    """intraday=True：最後一根是盤中還沒收盤的 K 棒（成交量是累計到現在，不能跟整天均量直接比）。"""
    c, h, l, v = pd.close, pd.high, pd.low, pd.volume
    n = len(c)
    out: list[Insight] = []
    if n < 30:
        return out
    last = float(c[-1])

    # 1. 趨勢：股價 vs 月線 / 季線 / 年線
    ma20, ma60, ma240 = (ind.last_valid(ind.sma(c, k)) for k in (20, 60, 240))
    above = [name for name, m in (("月線", ma20), ("季線", ma60), ("年線", ma240)) if m == m and last > m]
    below = [name for name, m in (("月線", ma20), ("季線", ma60), ("年線", ma240)) if m == m and last <= m]
    total = len(above) + len(below)
    if total:
        if len(above) == total:
            tone, head = "up", "多頭排列：股價站在所有均線之上"
        elif len(below) == total:
            tone, head = "down", "空頭排列：股價在所有均線之下"
        else:
            tone, head = "neutral", f"多空拉鋸：在{'、'.join(above)}之上，但在{'、'.join(below)}之下"
        parts = []
        for name, m in (("月線(20日)", ma20), ("季線(60日)", ma60), ("年線(240日)", ma240)):
            if m == m:
                parts.append(f"{name} {m:,.2f}（股價{'高' if last > m else '低'} {abs(last / m - 1):.1%}）")
        out.append(Insight("trend", "趨勢", f"{len(above)}/{total} 條均線之上", tone, head,
                           f"現價 {last:,.2f}。" + "；".join(parts) + "。均線像「最近一段時間大家的平均成本」，站在上面代表最近買的人多數是賺錢的。",
                           ["ma", "trend"]))

    # 2. 動能：RSI
    r = ind.last_valid(ind.rsi(c, 14))
    if r == r:
        hist = ind.rsi(c, 14)
        pr = ind.pct_rank(hist, r)
        if r >= 70:
            tone, head = "down", "短線漲很急（過熱區）"
            extra = "像跑步衝刺太久，容易喘口氣（但強勢股可以過熱很久，不等於馬上跌）。"
        elif r <= 30:
            tone, head = "up", "短線跌很兇（超賣區）"
            extra = "像橡皮筋拉太緊，常會反彈一下（但崩跌的股票可以一直超賣）。"
        else:
            tone, head = "neutral", "短線力道普通"
            extra = "不算過熱也不算超賣。"
        out.append(Insight("rsi", "短線力道 RSI", f"RSI {r:.0f}", tone, head,
                           f"RSI(14) = {r:.1f}，比這支股票歷史上 {pr:.0f}% 的日子還高。{extra}", ["rsi"]))

    # 3. 52 週位置
    year = c[-252:]
    lo, hi = float(year.min()), float(year.max())
    if hi > lo:
        pos = (last - lo) / (hi - lo)
        if pos >= 0.85:
            tone, head = "up", "接近一年來的最高價"
        elif pos <= 0.15:
            tone, head = "down", "接近一年來的最低價"
        else:
            tone, head = "neutral", f"位在一年區間的 {pos:.0%} 位置"
        out.append(Insight("pos52", "一年高低位置", f"{pos:.0%}", tone, head,
                           f"過去一年最低 {lo:,.2f}、最高 {hi:,.2f}，現價 {last:,.2f}。距離高點 {_fmt_pct(last / hi - 1)}，距離低點 {_fmt_pct(last / lo - 1)}。",
                           ["hi52"]))

    # 4. 波動度
    vol = ind.volatility(c, 20)
    vnow = ind.last_valid(vol)
    if vnow == vnow:
        vr = ind.pct_rank(vol, vnow)
        daily = vnow / np.sqrt(252)
        tone = "down" if vr >= 80 else ("up" if vr <= 30 else "neutral")
        head = "最近震盪特別大" if vr >= 80 else ("最近很平靜" if vr <= 30 else "波動正常")
        out.append(Insight("vol", "波動度", f"年化 {vnow:.0%}", tone, head,
                           f"最近 20 天的年化波動度 {vnow:.1%}，換算成一天大約上下 {daily:.1%}（{last * daily:,.2f} 元）屬於「正常晃動」。比這支股票歷史上 {vr:.0f}% 的時候還晃。",
                           ["volatility"]))

    # 5. 回撤
    tri = ind.total_return_index(c, pd.dividend_array())
    dd = ind.drawdown(tri)
    dnow = float(dd[-1])
    mdd = float(dd.min())
    tone = "down" if dnow <= -0.2 else ("up" if dnow >= -0.05 else "neutral")
    head = "離歷史高點很近" if dnow >= -0.05 else ("還在深度回檔中" if dnow <= -0.2 else "從高點小幅回落")
    out.append(Insight("dd", "距離歷史高點", _fmt_pct(dnow), tone, head,
                       f"含股利計算，現在比歷史最高點低 {abs(dnow):.1%}。這支股票史上最慘曾經從高點跌掉 {abs(mdd):.0%}——如果你買了，要有可能經歷這種帳面損失的心理準備。",
                       ["drawdown", "adjusted_price"]))

    # 6. 量能
    if kind != "index" and (v[-25:] > 0).sum() >= 20:
        v20 = float(np.mean(v[-21:-1]))
        if v20 > 0:
            ratio = float(v[-1]) / v20
            tone = "neutral"
            unit = 1000
            if intraday:
                head = "盤中累計量（尚未收盤）"
                detail = (f"到目前為止成交 {v[-1] / unit:,.0f} 張，過去 20 天平均一整天 {v20 / unit:,.0f} 張。"
                          "盤中的量只累計到現在，比整天均量少是正常的，收盤後再看比較準。")
            else:
                head = "今天爆量" if ratio >= 2 else ("今天量縮" if ratio <= 0.5 else "成交量正常")
                detail = (f"今天成交 {v[-1] / unit:,.0f} 張，過去 20 天平均 {v20 / unit:,.0f} 張。"
                          "量是「參與的人有多少」，價格變動配上大量比較有說服力。")
            out.append(Insight("volume", "成交量", f"{ratio:.1f} 倍均量", tone, head, detail, ["volume"]))

    # 7. KD + MACD 簡述
    k, d = ind.kd(h, l, c)
    kn, dn = ind.last_valid(k), ind.last_valid(d)
    dif, sig, osc = ind.macd(c)
    on = ind.last_valid(osc)
    if kn == kn and on == on:
        kd_txt = "K 在 D 上方（短線偏多）" if kn > dn else "K 在 D 下方（短線偏弱）"
        macd_txt = "MACD 柱狀體為正（中期偏多）" if on > 0 else "MACD 柱狀體為負（中期偏弱）"
        agree = (kn > dn) == (on > 0)
        tone = ("up" if on > 0 else "down") if agree else "neutral"
        out.append(Insight("osc", "KD / MACD", f"K {kn:.0f}｜D {dn:.0f}", tone,
                           "短中期方向一致" if agree else "短中期訊號打架",
                           f"KD：K={kn:.1f}、D={dn:.1f}，{kd_txt}。MACD：柱狀體 {on:+.2f}，{macd_txt}。兩者一致時訊號比較可靠。",
                           ["kd", "macd"]))
    return out
