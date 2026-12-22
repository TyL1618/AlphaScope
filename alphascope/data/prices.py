"""日 K 資料結構。獨立成一個模組（只依賴 numpy），網頁版在瀏覽器裡跑分析時不需要 SQLite。"""
from __future__ import annotations

import numpy as np


class PriceData:
    """一檔商品的日 K（numpy 陣列）＋配息。dates 是 'YYYY-MM-DD' 字串陣列。"""
    __slots__ = ("sym", "dates", "open", "high", "low", "close", "volume", "dividends", "splits")

    def __init__(self, sym, dates, o, h, l, c, v, dividends=None, splits=None):
        self.sym = sym
        self.dates = np.asarray(dates, dtype=object)
        self.open = np.asarray(o, dtype=float)
        self.high = np.asarray(h, dtype=float)
        self.low = np.asarray(l, dtype=float)
        self.close = np.asarray(c, dtype=float)
        self.volume = np.asarray(v, dtype=float)
        self.dividends = list(dividends or [])   # [(date, amount)]
        self.splits = list(splits or [])

    def __len__(self):
        return len(self.close)

    @property
    def empty(self) -> bool:
        return len(self.close) == 0

    def slice(self, start: int, end: int | None = None) -> "PriceData":
        s = slice(start, end)
        d0 = self.dates[start] if len(self.dates) and start < len(self.dates) else "9999"
        d1 = self.dates[(end or len(self.dates)) - 1] if len(self.dates) else "0000"
        return PriceData(self.sym, self.dates[s], self.open[s], self.high[s], self.low[s],
                         self.close[s], self.volume[s],
                         [x for x in self.dividends if d0 <= x[0] <= d1],
                         [x for x in self.splits if d0 <= x[0] <= d1])

    def dividend_array(self) -> np.ndarray:
        """每個交易日的每股現金股利（除息日當天有值，其他為 0）。

        配息日若剛好不是交易日（資料源偶爾會這樣），掛到之後最近的交易日。
        """
        out = np.zeros(len(self.close))
        if not self.dividends or self.empty:
            return out
        idx = np.searchsorted(self.dates.astype(str), np.array([d for d, _ in self.dividends], dtype=str))
        for (d, amt), i in zip(self.dividends, idx):
            if i < len(out):
                out[i] += amt
        return out
