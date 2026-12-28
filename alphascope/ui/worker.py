"""背景工作：網路與重運算一律丟到 QThreadPool，結果用訊號送回主執行緒，GUI 不會卡住。

用法：
    run_async(self, fn, *args, on_done=self._show, on_error=self._fail)
owner（通常是頁面）被刪掉時結果會被丟棄；同一個 owner 連續觸發時，用 generation 只採用最新一次的結果。
"""
from __future__ import annotations

import traceback

from PyQt6.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal

_pool = QThreadPool.globalInstance()
_pool.setMaxThreadCount(4)          # 安靜模式：最多 4 條背景執行緒，不把 CPU 吃滿
_alive: set = set()


class _Signals(QObject):
    done = pyqtSignal(object)
    failed = pyqtSignal(str)


class _Job(QRunnable):
    def __init__(self, fn, args, kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs
        self.signals = _Signals()
        self.setAutoDelete(True)

    def run(self):
        try:
            res = self.fn(*self.args, **self.kwargs)
        except Exception as e:      # 背景錯誤一律轉成訊息送回主執行緒顯示
            msg = str(e) or e.__class__.__name__
            if not getattr(e, "user_facing", False) and e.__class__.__name__ not in ("NetError", "ValueError"):
                msg = f"{msg}\n\n{traceback.format_exc(limit=4)}"
            try:
                self.signals.failed.emit(msg)
            except RuntimeError:
                pass
            return
        try:
            self.signals.done.emit(res)
        except RuntimeError:
            pass


def run_async(owner, fn, *args, on_done=None, on_error=None, key: str = "default", **kwargs) -> int:
    """在背景執行 fn(*args, **kwargs)。回傳這次的 generation 編號。"""
    gens = owner.__dict__.setdefault("_async_gens", {})
    gen = gens.get(key, 0) + 1
    gens[key] = gen
    job = _Job(fn, args, kwargs)
    sig = job.signals
    _alive.add(sig)

    def _ok(res):
        _alive.discard(sig)
        if owner.__dict__.get("_async_gens", {}).get(key) != gen:
            return                  # 已經有更新的請求，這個結果過期了
        if on_done is not None:
            try:
                on_done(res)
            except RuntimeError:
                pass

    def _bad(msg):
        _alive.discard(sig)
        if owner.__dict__.get("_async_gens", {}).get(key) != gen:
            return
        if on_error is not None:
            try:
                on_error(msg)
            except RuntimeError:
                pass

    sig.done.connect(_ok)
    sig.failed.connect(_bad)
    _pool.start(job)
    return gen


def stop_all(ms: int = 1500) -> bool:
    """關閉程式用：丟掉還沒開始的工作，稍等正在跑的。回傳 False＝還有工作沒跑完。

    背景工作只抓資料、寫快取（SQLite 交易、先寫暫存檔再改名），中途結束不會弄壞檔案。
    """
    _pool.clear()
    return _pool.waitForDone(ms)


def wait_all(ms: int = 30000) -> bool:
    """測試用：等所有背景工作結束。"""
    return _pool.waitForDone(ms)
