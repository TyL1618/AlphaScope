"""積木策略：用「條件積木」組進場與出場規則，再加停損 / 停利 / 最長持有天數。桌面版與網頁版共用。

make(spec) 會把積木組合轉成一般的 Strategy，回測引擎、防呆檢查、參數熱圖都不用另外改。

spec = {"name": str, "entry": [{"type": 積木id, "params": {...}}], "entry_mode": "all"|"any",
        "exit": [...], "exit_mode": "all"|"any", "stop_loss": %, "take_profit": %, "max_days": 天}
（停損 / 停利 / 天數填 0 代表不使用。）

每個積木在第 t 天只用第 t 天收盤（含）以前的資料；停損停利用實際買進價（訊號隔天開盤）和當天收盤比，
成立後一樣隔天開盤才賣。停損、停利或到期出場之後，要等進場條件「先消失再出現」才會再買，避免賣掉隔天又買回來。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np

from alphascope.analysis import indicators as ind
from alphascope.backtest.strategies import Param, Strategy

MAX_BLOCKS = 6
LIMITS = {"stop_loss": (0, 90), "take_profit": (0, 500), "max_days": (0, 1000)}


@dataclass
class Block:
    label: str
    params: list[Param]
    fn: Callable                     # (prices, p) -> bool 陣列
    warmup: Callable                 # p -> 需要幾天資料
    text: str                        # 白話描述，用 {參數} 代入
    term: str = ""


def _prev(x):
    return np.concatenate([[np.nan], x[:-1]])


def _ma_pair(pd, p):
    return ind.sma(pd.close, p["fast"]), ind.sma(pd.close, p["slow"])


def _cross(a, b, up: bool):
    d = a - b
    return (d > 0) & (_prev(d) <= 0) if up else (d < 0) & (_prev(d) >= 0)


def _volume_surge(pd, p):
    v = np.asarray(pd.volume, float)
    return v > _prev(ind.sma(v, p["n"])) * p["k"]


def _ret(pd, n):
    c = pd.close
    out = np.full(len(c), np.nan)
    if len(c) > n:
        out[n:] = c[n:] / c[:-n] - 1
    return out


def _kd(pd, p, up: bool):
    k, d = ind.kd(pd.high, pd.low, pd.close, p["n"])
    return _cross(k, d, up)


def _macd(pd, up: bool):
    dif, sig, _ = ind.macd(pd.close, 12, 26, 9)
    return dif > sig if up else dif < sig


def _n(default=20, lo=2, hi=300, step=1, label="天數", key="n", term=""):
    return Param(key, label, default, lo, hi, step, True, term)


def _x(default, lo, hi, step, label, key="x", is_int=False, term=""):
    return Param(key, label, default, lo, hi, step, is_int, term)


_PAIR = [_n(20, 2, 120, 1, "短均線", "fast", "ma"), _n(60, 5, 300, 5, "長均線", "slow", "ma")]
_PAIR_WARM = lambda p: p["slow"] + 1

BLOCKS: dict[str, Block] = {
    "close_above_ma": Block("收盤在均線之上", [_n(60, term="ma")], lambda pd, p: pd.close > ind.sma(pd.close, p["n"]),
                            lambda p: p["n"], "收盤價高於 {n} 日均線", "ma"),
    "close_below_ma": Block("收盤在均線之下", [_n(60, term="ma")], lambda pd, p: pd.close < ind.sma(pd.close, p["n"]),
                            lambda p: p["n"], "收盤價低於 {n} 日均線", "ma"),
    "ma_above": Block("短均線在長均線之上", _PAIR, lambda pd, p: np.subtract(*_ma_pair(pd, p)) > 0, _PAIR_WARM,
                      "{fast} 日均線高於 {slow} 日均線", "ma"),
    "ma_cross_up": Block("黃金交叉（當天）", _PAIR, lambda pd, p: _cross(*_ma_pair(pd, p), True), _PAIR_WARM,
                         "{fast} 日均線由下往上穿過 {slow} 日均線", "golden_cross"),
    "ma_cross_down": Block("死亡交叉（當天）", _PAIR, lambda pd, p: _cross(*_ma_pair(pd, p), False), _PAIR_WARM,
                           "{fast} 日均線由上往下穿過 {slow} 日均線", "golden_cross"),
    "rsi_below": Block("RSI 低於", [_n(14, 2, 40, term="rsi"), _x(30, 5, 90, 1, "門檻", is_int=True, term="rsi")],
                       lambda pd, p: ind.rsi(pd.close, p["n"]) < p["x"], lambda p: p["n"] + 1, "RSI({n}) 低於 {x}", "rsi"),
    "rsi_above": Block("RSI 高於", [_n(14, 2, 40, term="rsi"), _x(70, 10, 95, 1, "門檻", is_int=True, term="rsi")],
                       lambda pd, p: ind.rsi(pd.close, p["n"]) > p["x"], lambda p: p["n"] + 1, "RSI({n}) 高於 {x}", "rsi"),
    "break_high": Block("突破前 N 天最高價", [_n(60, 5, 250, 5, term="breakout")],
                        lambda pd, p: pd.close > _prev(ind.rolling_max(pd.high, p["n"])), lambda p: p["n"] + 1,
                        "收盤價突破前 {n} 天最高價", "breakout"),
    "break_low": Block("跌破前 N 天最低價", [_n(20, 3, 250, term="breakout")],
                       lambda pd, p: pd.close < _prev(ind.rolling_min(pd.low, p["n"])), lambda p: p["n"] + 1,
                       "收盤價跌破前 {n} 天最低價", "breakout"),
    "volume_surge": Block("成交量放大", [_n(20, 5, 120, label="均量天數"), _x(1.5, 1.1, 10, 0.1, "幾倍", "k")],
                          _volume_surge, lambda p: p["n"] + 1, "成交量超過前 {n} 天均量的 {k:g} 倍", "volume"),
    "up_more": Block("N 天漲超過", [_n(60, 1, 250, 5), _x(10, 1, 300, 1, "幅度 %")],
                     lambda pd, p: _ret(pd, p["n"]) > p["x"] / 100, lambda p: p["n"] + 1, "{n} 天內上漲超過 {x:g}%", "momentum"),
    "down_more": Block("N 天跌超過", [_n(20, 1, 250), _x(10, 1, 90, 1, "幅度 %")],
                       lambda pd, p: _ret(pd, p["n"]) < -p["x"] / 100, lambda p: p["n"] + 1, "{n} 天內下跌超過 {x:g}%", "momentum"),
    "below_band": Block("跌破布林下軌", [_n(20, 5, 120, term="bollinger"), _x(2.0, 1.0, 3.5, 0.1, "寬度", "k", term="bollinger")],
                        lambda pd, p: pd.close < ind.bollinger(pd.close, p["n"], p["k"])[2], lambda p: p["n"],
                        "收盤價跌破布林下軌（{n} 天、{k:g} 倍）", "bollinger"),
    "above_mid": Block("回到布林中軌之上", [_n(20, 5, 120, term="bollinger")],
                       lambda pd, p: pd.close > ind.sma(pd.close, p["n"]), lambda p: p["n"], "收盤價回到 {n} 日中軌之上", "bollinger"),
    "kd_cross_up": Block("KD 黃金交叉", [_n(9, 3, 30, term="kd")], lambda pd, p: _kd(pd, p, True),
                         lambda p: p["n"] + 3, "KD({n}) 的 K 由下往上穿過 D", "kd"),
    "kd_cross_down": Block("KD 死亡交叉", [_n(9, 3, 30, term="kd")], lambda pd, p: _kd(pd, p, False),
                           lambda p: p["n"] + 3, "KD({n}) 的 K 由上往下穿過 D", "kd"),
    "macd_up": Block("MACD 偏多", [], lambda pd, p: _macd(pd, True), lambda p: 35, "MACD 快線在訊號線之上", "macd"),
    "macd_down": Block("MACD 偏空", [], lambda pd, p: _macd(pd, False), lambda p: 35, "MACD 快線在訊號線之下", "macd"),
}


def _b(kind: str, **params) -> dict:
    return {"type": kind, "params": params}


PRESETS = [
    {"name": "順勢買拉回", "entry": [_b("close_above_ma", n=120), _b("rsi_below", n=14, x=40)], "entry_mode": "all",
     "exit": [_b("rsi_above", n=14, x=70), _b("close_below_ma", n=120)], "exit_mode": "any",
     "stop_loss": 10, "take_profit": 0, "max_days": 0},
    {"name": "放量突破", "entry": [_b("break_high", n=60), _b("volume_surge", n=20, k=1.5)], "entry_mode": "all",
     "exit": [_b("close_below_ma", n=20)], "exit_mode": "any", "stop_loss": 8, "take_profit": 0, "max_days": 0},
    {"name": "超跌反彈", "entry": [_b("below_band", n=20, k=2.0)], "entry_mode": "all",
     "exit": [_b("above_mid", n=20)], "exit_mode": "any", "stop_loss": 10, "take_profit": 15, "max_days": 40},
]


def clean(spec: dict) -> dict:
    """檢查並整理 spec：認不得的積木、空的進場條件丟 ValueError；超出範圍的數字夾回範圍內。"""
    def num(v, lo, hi, is_int, default):
        try:
            v = float(v)
        except (TypeError, ValueError):
            v = default
        v = min(hi, max(lo, v if np.isfinite(v) else default))
        return int(round(v)) if is_int else round(v, 4)

    def side(key: str) -> list[dict]:
        out = []
        for c in (spec.get(key) or []):
            block = BLOCKS.get(c.get("type")) if isinstance(c, dict) else None
            if block is None:
                raise ValueError("策略裡有認不得的條件積木")
            raw = c.get("params") or {}
            p = {q.key: num(raw.get(q.key, q.default), q.lo, q.hi, q.is_int, q.default) for q in block.params}
            if "fast" in p and p["fast"] >= p["slow"]:
                raise ValueError(f"「{block.label}」的短均線天數要比長均線小")
            out.append({"type": c["type"], "params": p})
        if len(out) > MAX_BLOCKS:
            raise ValueError(f"進場與出場各最多 {MAX_BLOCKS} 個條件")
        return out

    if not isinstance(spec, dict):
        raise ValueError("策略格式不對")
    out = {"name": str(spec.get("name") or "我的積木策略").strip()[:30] or "我的積木策略",
           "entry": side("entry"), "exit": side("exit"),
           "entry_mode": "any" if spec.get("entry_mode") == "any" else "all",
           "exit_mode": "all" if spec.get("exit_mode") == "all" else "any"}
    if not out["entry"]:
        raise ValueError("至少要有一個進場條件")
    for key, (lo, hi) in LIMITS.items():
        out[key] = num(spec.get(key) or 0, lo, hi, key == "max_days", 0)
    return out


def sentence(cond: dict) -> str:
    return BLOCKS[cond["type"]].text.format(**cond["params"])


def describe(spec: dict) -> str:
    join = {"all": "全部成立", "any": "任一成立"}
    text = f"進場（{join[spec['entry_mode']]}）：" + "；".join(sentence(c) for c in spec["entry"])
    exits = [sentence(c) for c in spec["exit"]]
    if len(exits) > 1:
        text += f"。出場（{join[spec['exit_mode']]}）：" + "；".join(exits)
    elif exits:
        text += "。出場：" + exits[0]
    extra = [t for t, v in ((f"停損 {spec['stop_loss']:g}%", spec["stop_loss"]),
                            (f"停利 {spec['take_profit']:g}%", spec["take_profit"]),
                            (f"最多抱 {spec['max_days']} 個交易日", spec["max_days"])) if v]
    if extra:
        text += "。" + "、".join(extra)
    if not exits and not extra:
        text += "。沒有設出場條件：買了就一直抱著"
    return text + "。"


def make(spec: dict) -> Strategy:
    spec = clean(spec)
    params = [Param(f"{side}{i}_{q.key}", f"{zh}{i + 1} {q.label}", c["params"][q.key], q.lo, q.hi, q.step, q.is_int, q.term)
              for side, zh in (("entry", "進場"), ("exit", "出場"))
              for i, c in enumerate(spec[side]) for q in BLOCKS[c["type"]].params]

    def filled(side: str, p: dict) -> list[tuple[Block, dict]]:
        return [(BLOCKS[c["type"]], {q.key: p[f"{side}{i}_{q.key}"] for q in BLOCKS[c["type"]].params})
                for i, c in enumerate(spec[side])]

    def warmup(p: dict) -> int:
        return int(max(b.warmup(q) for side in ("entry", "exit") for b, q in filled(side, p)))

    def combine(side: str, pd, p) -> np.ndarray:
        arrays = [np.asarray(b.fn(pd, q), dtype=bool) for b, q in filled(side, p)]
        if not arrays:
            return np.zeros(len(pd), dtype=bool)
        return (np.logical_and if spec[f"{side}_mode"] == "all" else np.logical_or).reduce(arrays)

    def signal(pd, p) -> np.ndarray:
        enter, leave = combine("entry", pd, p), combine("exit", pd, p)
        sl, tp, limit = spec["stop_loss"] / 100, spec["take_profit"] / 100, spec["max_days"]
        pos = np.zeros(len(pd))
        bought, armed = None, True
        for i in range(min(warmup(p), len(pd)), len(pd)):           # 指標算得出來才開始（= 回測起點）
            if bought is None:
                if not enter[i]:
                    armed = True
                elif armed:
                    bought = i
            else:
                entry_px = pd.open[bought + 1]
                gain = pd.close[i] / entry_px - 1 if entry_px > 0 else 0.0
                if (sl and gain <= -sl) or (tp and gain >= tp) or (limit and i - bought >= limit):
                    bought, armed = None, False
                elif leave[i]:
                    bought = None
            pos[i] = 0.0 if bought is None else 1.0
        return pos

    return Strategy("blocks", spec["name"], "自己組的積木策略。", describe(spec), "看你組的規則而定。",
                    "條件越多、調得越細，越容易只是剛好吻合過去；一定要看防呆警報。", params, signal, warmup, [])
