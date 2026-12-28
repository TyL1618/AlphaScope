"""事後檢查（看過正式結果之後才做，不影響判定）：營收晚幾天才看得到、拿掉 Yahoo 價格有問題的日子，結論還在不在。

用法：python posthoc.py <AlphaScope 專案資料夾> <快取資料夾>
"""
import datetime as dt
import importlib.util
import json
import pickle
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.argv = [sys.argv[0], *sys.argv[1:3], "check"]
spec = importlib.util.spec_from_file_location("accel_test", HERE / "test.py")
t = importlib.util.module_from_spec(spec)
spec.loader.exec_module(t)

rev = t.load_revenue()
_periods, hist, bench = t.load()
rows = pickle.loads((t.CACHE / "rows.pkl").read_bytes())
keep = [(r, x) for r in rows if isinstance(x := t.trade(hist[r["sid"]], r["i"], 20), tuple)]
value = np.array([x[0] for _, x in keep])
names, day = np.unique([r["day"] for r, _ in keep], return_inverse=True)
late = lambda d, n: (dt.date.fromisoformat(d) + dt.timedelta(days=n)).isoformat()
out = {}
for n in (0, 5, 10):
    dates = [late(d, n) for d, _ in rev]
    flag = np.array([rev[int(np.searchsorted(dates, r["day"], side="right")) - 1][1].get(r["sid"], (None, None))[1] is True
                     for r, _ in keep])
    ok, a, b = t.daily_diff(day, flag, value, len(names))
    out[f"營收晚 {n} 天"] = t.nw(a - b)
    if n == 0:
        bad = lambda d: "2010-06-25" <= d <= "2010-07-05" or "2011-12-28" <= d <= "2012-01-10"
        good = np.array([not bad(x[1]) and not bad(x[2]) for _, x in keep])
        _, a, b = t.daily_diff(day[good], flag[good], value[good], len(names))
        out["拿掉價格有問題的日子"] = t.nw(a - b)
        # 每 20 個交易日才取一天：完全不重疊的樣本
        diff = np.full(len(names), np.nan)
        _, a, b = t.daily_diff(day, flag, value, len(names))
        diff[ok] = a - b
        ts = []
        for s in range(20):
            v = diff[s::20][~np.isnan(diff[s::20])]
            ts.append(float(v.mean() / v.std(ddof=1) * np.sqrt(len(v))))
        out["不重疊樣本 20 種起點的 t"] = [min(ts), float(np.median(ts)), max(ts)]
print(json.dumps(out, ensure_ascii=False, indent=1))
(HERE / "posthoc.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
