"""16:9 視窗比例（winstyle.fix_aspect_rect / fit_16_9）。"""
import pytest

from alphascope import winstyle as ws

FW, FH = 16, 39      # 外框 + 標題列


def client(rect):
    l, t, r, b = rect
    return r - l - FW, b - t - FH


@pytest.mark.parametrize("edge", [ws.WMSZ_LEFT, ws.WMSZ_RIGHT, ws.WMSZ_TOP, ws.WMSZ_BOTTOM,
                                  ws.WMSZ_TOPLEFT, ws.WMSZ_TOPRIGHT, ws.WMSZ_BOTTOMLEFT, ws.WMSZ_BOTTOMRIGHT])
def test_every_edge_keeps_16_9(edge):
    rect = ws.fix_aspect_rect(edge, 100, 100, 100 + 1400 + FW, 100 + 700 + FH, FW, FH)
    cw, ch = client(rect)
    assert abs(cw / ch - 16 / 9) < 0.01


def test_min_width_enforced():
    rect = ws.fix_aspect_rect(ws.WMSZ_RIGHT, 0, 0, 300, 300, FW, FH, min_cw=1152)
    cw, ch = client(rect)
    assert cw == 1152 and ch == 648


def test_left_drag_keeps_right_edge_fixed():
    l, t, r, b = ws.fix_aspect_rect(ws.WMSZ_LEFT, 50, 0, 1666, 700, FW, FH)
    assert r == 1666


def test_fit_16_9_respects_screen():
    assert ws.fit_16_9(3000, 3000, 1600, 900) == (1600, 900)
    w, h = ws.fit_16_9(1280, 600, 1600, 900)      # 螢幕太矮：以高度為限
    assert h <= 600 and abs(w / h - 16 / 9) < 0.01


def test_colorref():
    assert ws.colorref("#112233") == 0x332211
