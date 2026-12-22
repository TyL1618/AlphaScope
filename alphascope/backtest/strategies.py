"""策略模板。每個策略 = 白話說明 + 參數規格 + 一個純函式（PriceData, params -> 每日目標部位 0/1）。

規則：函式在第 t 天只能用到第 t 天收盤（含）以前的資料（指標本身已保證），引擎會在 t+1 開盤才執行。
`warmup(params)` 告訴引擎前幾天指標還沒算出來、不要交易。
新增策略：在 STRATEGIES 補一筆即可，GUI 會自動長出參數欄位。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from alphascope.analysis import indicators as ind
from alphascope.data.prices import PriceData


@dataclass
class Param:
    key: str
    label: str
    default: float
    lo: float
    hi: float
    step: float = 1
    is_int: bool = True
    term: str = ""


@dataclass
class Strategy:
    id: str
    name: str
    one_liner: str
    logic: str               # 白話的進出場規則
    good_for: str            # 適合什麼行情
    weakness: str            # 弱點
    params: list[Param] = field(default_factory=list)
    fn: Callable = None
    warmup: Callable = lambda p: 0
    terms: list[str] = field(default_factory=list)

    def defaults(self) -> dict:
        return {p.key: p.default for p in self.params}

    def signal(self, pd: PriceData, params: dict | None = None) -> np.ndarray:
        p = self.defaults() | (params or {})
        for prm in self.params:
            if prm.is_int:
                p[prm.key] = int(round(p[prm.key]))
        return self.fn(pd, p)


def _stateful(enter: np.ndarray, exit_: np.ndarray) -> np.ndarray:
    """進場條件成立就持有，直到出場條件成立（中間不管）。"""
    n = len(enter)
    pos = np.zeros(n)
    on = False
    for i in range(n):
        if not on and enter[i]:
            on = True
        elif on and exit_[i]:
            on = False
        pos[i] = 1.0 if on else 0.0
    return pos


def _cross_up(a, b):
    prev = np.concatenate([[np.nan], (a - b)[:-1]])
    return (a - b > 0) & (prev <= 0)


def _cross_down(a, b):
    prev = np.concatenate([[np.nan], (a - b)[:-1]])
    return (a - b < 0) & (prev >= 0)


def s_buy_hold(pd, p):
    return np.ones(len(pd))


def s_ma_cross(pd, p):
    f, s = ind.sma(pd.close, p["fast"]), ind.sma(pd.close, p["slow"])
    return np.where(np.isnan(s), 0.0, (f > s).astype(float))


def s_trend(pd, p):
    m = ind.sma(pd.close, p["n"])
    return np.where(np.isnan(m), 0.0, (pd.close > m).astype(float))


def s_rsi(pd, p):
    r = ind.rsi(pd.close, p["n"])
    return _stateful(np.nan_to_num(r, nan=50) < p["low"], np.nan_to_num(r, nan=50) > p["high"])


def s_breakout(pd, p):
    hi = ind.rolling_max(pd.high, p["entry"])
    lo = ind.rolling_min(pd.low, p["exit"])
    hi_prev = np.concatenate([[np.nan], hi[:-1]])     # 「前 N 天」的高點，不含今天
    lo_prev = np.concatenate([[np.nan], lo[:-1]])
    return _stateful(np.nan_to_num(pd.close > hi_prev), np.nan_to_num(pd.close < lo_prev))


def s_bollinger(pd, p):
    mid, up, dn = ind.bollinger(pd.close, p["n"], p["k"])
    return _stateful(np.nan_to_num(pd.close < dn), np.nan_to_num(pd.close > mid))


def s_kd(pd, p):
    k, d = ind.kd(pd.high, pd.low, pd.close, p["n"])
    k0, d0 = np.nan_to_num(k, nan=50), np.nan_to_num(d, nan=50)
    enter = _cross_up(k0, d0) & (k0 < p["low"])
    exit_ = _cross_down(k0, d0) & (k0 > p["high"])
    return _stateful(enter, exit_)


def s_macd(pd, p):
    dif, sig, _ = ind.macd(pd.close, p["fast"], p["slow"], p["signal"])
    return np.where(np.isnan(sig), 0.0, (dif > sig).astype(float))


def s_momentum(pd, p):
    n = p["n"]
    c = pd.close
    past = np.concatenate([np.full(n, np.nan), c[:-n]]) if len(c) > n else np.full(len(c), np.nan)
    return np.where(np.isnan(past), 0.0, (c > past).astype(float))


STRATEGIES: list[Strategy] = [
    Strategy("buy_hold", "買進持有", "第一天買進，之後什麼都不做。",
             "開始日買進，一路抱到最後，股利照領。",
             "長期向上的大盤型 ETF。", "遇到空頭會整段吃下跌，帳面回撤可能很深。",
             [], s_buy_hold, lambda p: 0, ["buy_hold"]),
    Strategy("ma_cross", "均線交叉", "短均線在長均線上面就持有，跌破就出場。",
             "短天期均線 > 長天期均線（黃金交叉後）持有；短均線跌破長均線（死亡交叉）出場。",
             "有明顯大趨勢的行情。", "盤整時會反覆進出、被手續費和假訊號吃掉。",
             [Param("fast", "短均線天數", 20, 3, 120, 1, term="ma"),
              Param("slow", "長均線天數", 60, 10, 300, 5, term="ma")],
             s_ma_cross, lambda p: int(p["slow"]), ["ma", "golden_cross"]),
    Strategy("trend", "趨勢濾網", "股價在長均線上面才持有。",
             "收盤價 > N 日均線就持有，跌破就出場。最簡單的「順勢」做法。",
             "躲開大空頭（例如 2008、2022）。", "假跌破很多，盤整時一直進進出出。",
             [Param("n", "均線天數", 120, 20, 300, 5, term="ma")],
             s_trend, lambda p: int(p["n"]), ["ma", "trend"]),
    Strategy("rsi", "RSI 超賣反彈", "跌太兇（RSI 很低）時買，漲回來（RSI 很高）賣。",
             "RSI 低於「買進門檻」進場，RSI 高於「賣出門檻」出場。賭的是「跌過頭會彈回來」。",
             "在區間內上下震盪的股票。", "遇到一路崩跌的股票會越攤越深（RSI 低了還能更低）。",
             [Param("n", "RSI 天數", 14, 2, 40, 1, term="rsi"),
              Param("low", "買進門檻（RSI 低於）", 30, 5, 50, 1, term="rsi"),
              Param("high", "賣出門檻（RSI 高於）", 70, 50, 95, 1, term="rsi")],
             s_rsi, lambda p: int(p["n"]) + 1, ["rsi", "mean_reversion"]),
    Strategy("breakout", "突破新高（海龜法）", "創 N 日新高就追進，跌破 M 日新低就出場。",
             "收盤價突破「前 N 天最高價」進場；收盤價跌破「前 M 天最低價」出場。",
             "大波段趨勢行情（強勢股、原物料）。", "假突破多，勝率通常偏低，靠少數大賺撐全場。",
             [Param("entry", "突破天數 N", 55, 5, 250, 5, term="breakout"),
              Param("exit", "出場天數 M", 20, 3, 120, 1, term="breakout")],
             s_breakout, lambda p: int(max(p["entry"], p["exit"])) + 1, ["breakout"]),
    Strategy("bollinger", "布林通道反彈", "跌破布林下軌買，回到中軌賣。",
             "收盤價跌破下軌（統計上偏低）進場，回到中軌（均線）出場。",
             "波動穩定、沒有大趨勢的股票。", "趨勢往下時會一路接刀。",
             [Param("n", "通道天數", 20, 5, 120, 1, term="bollinger"),
              Param("k", "通道寬度（幾倍標準差）", 2.0, 1.0, 3.5, 0.1, is_int=False, term="bollinger")],
             s_bollinger, lambda p: int(p["n"]), ["bollinger", "mean_reversion"]),
    Strategy("kd", "KD 低檔黃金交叉", "K 在低檔往上穿過 D 時買，高檔往下穿時賣。",
             "K 值低於「低檔門檻」且 K 由下往上穿過 D 進場；K 高於「高檔門檻」且往下穿過 D 出場。",
             "短線震盪行情。", "訊號很敏感、交易次數多，手續費影響大。",
             [Param("n", "KD 天數", 9, 3, 30, 1, term="kd"),
              Param("low", "低檔門檻", 20, 5, 50, 1, term="kd"),
              Param("high", "高檔門檻", 80, 50, 95, 1, term="kd")],
             s_kd, lambda p: int(p["n"]), ["kd"]),
    Strategy("macd", "MACD 多空", "DIF 在訊號線上面持有，跌破就出場。",
             "MACD 的快線（DIF）> 慢線（訊號線）持有，反之出場。",
             "中期趨勢明確的行情。", "反應慢半拍，轉折時常買在半山腰。",
             [Param("fast", "快線天數", 12, 3, 50, 1, term="macd"),
              Param("slow", "慢線天數", 26, 10, 120, 1, term="macd"),
              Param("signal", "訊號線天數", 9, 3, 30, 1, term="macd")],
             s_macd, lambda p: int(p["slow"]) + int(p["signal"]), ["macd"]),
    Strategy("momentum", "動能", "現在比 N 天前貴就持有（強者恆強）。",
             "今天收盤價 > N 天前收盤價就持有，否則出場。",
             "趨勢延續的行情；學術研究上動能效應很常見。", "急跌急漲的 V 型反轉會被甩出去。",
             [Param("n", "回看天數", 120, 10, 300, 5, term="momentum")],
             s_momentum, lambda p: int(p["n"]), ["momentum"]),
]

BY_ID = {s.id: s for s in STRATEGIES}
