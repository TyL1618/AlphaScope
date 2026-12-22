"""視窗外觀（DWM 染色）＋ 16:9 固定比例。

1. 標題列與整圈視窗外框：用 Windows 11 的 DWM 屬性染成程式配色（跟著暗色 / 亮色切換）。
   只改顏色不改版面：拖曳、貼邊分割、Win+方向鍵、雙擊最大化等系統行為全部照舊。
   Windows 10 / 舊版 Win11 不支援的屬性會被系統忽略，標題列維持預設樣子。
2. 16:9：攔 WM_SIZING，使用者拖邊框時即時把「客戶區」（不含標題列）校正成 16:9。
   最大化 / 貼邊分割不經過 WM_SIZING，不強制（那時畫面只會更大，版面不會擠壓）。
"""
from __future__ import annotations

import sys

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_BORDER_COLOR = 34
DWMWA_CAPTION_COLOR = 35
DWMWA_TEXT_COLOR = 36

WM_SIZING = 0x0214
WMSZ_LEFT, WMSZ_RIGHT, WMSZ_TOP, WMSZ_TOPLEFT, WMSZ_TOPRIGHT = 1, 2, 3, 4, 5
WMSZ_BOTTOM, WMSZ_BOTTOMLEFT, WMSZ_BOTTOMRIGHT = 6, 7, 8

ASPECT_W, ASPECT_H = 16, 9


def colorref(hex_color: str) -> int:
    """'#rrggbb' -> Windows COLORREF（0x00BBGGRR）。"""
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return (b << 16) | (g << 8) | r


def style_titlebar(hwnd: int, caption: str, text: str, border: str, dark: bool) -> None:
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes
    dwm = ctypes.windll.dwmapi
    dwm.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    for attr, value in ((DWMWA_USE_IMMERSIVE_DARK_MODE, 1 if dark else 0),
                        (DWMWA_CAPTION_COLOR, colorref(caption)),
                        (DWMWA_TEXT_COLOR, colorref(text)),
                        (DWMWA_BORDER_COLOR, colorref(border))):
        v = ctypes.c_int(value)
        dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), attr, ctypes.byref(v), ctypes.sizeof(v))


def apply_window_chrome(widget) -> None:
    """依目前主題替一個頂層視窗染標題列與外框。任何失敗都吞掉（純裝飾，不能影響程式）。"""
    from alphascope.theme import Colors, theme_manager
    try:
        style_titlebar(int(widget.winId()), Colors.BG_SIDEBAR, Colors.TEXT_PRIMARY,
                       Colors.ACCENT_DARK if theme_manager.is_dark else Colors.BORDER_BRIGHT,
                       theme_manager.is_dark)
    except Exception:
        pass


def fix_aspect_rect(edge: int, left: int, top: int, right: int, bottom: int,
                    frame_w: int, frame_h: int, min_cw: int = 0) -> tuple[int, int, int, int]:
    """拖曳中的視窗矩形（含外框）-> 校正後矩形，讓客戶區維持 16:9。純函式，方便測試。

    frame_w / frame_h：外框與標題列佔掉的寬高（視窗矩形 - 客戶區）。
    拖左右邊：以寬度為準調整高度（往下長）；拖上下邊：以高度為準調整寬度（往右長）；
    拖角落：以寬度為準，調整被拖的那條水平邊。
    """
    cw = max(1, right - left - frame_w, min_cw)
    ch = max(1, bottom - top - frame_h)
    if edge in (WMSZ_TOP, WMSZ_BOTTOM):
        cw = round(ch * ASPECT_W / ASPECT_H)
        if cw < min_cw:
            cw = min_cw
            ch = round(cw * ASPECT_H / ASPECT_W)
            if edge == WMSZ_TOP:
                top = bottom - ch - frame_h
            else:
                bottom = top + ch + frame_h
        right = left + cw + frame_w
        return left, top, right, bottom
    ch = round(cw * ASPECT_H / ASPECT_W)
    if edge in (WMSZ_LEFT, WMSZ_TOPLEFT, WMSZ_BOTTOMLEFT):
        left = right - cw - frame_w
    else:
        right = left + cw + frame_w
    if edge in (WMSZ_TOPLEFT, WMSZ_TOPRIGHT):
        top = bottom - ch - frame_h
    else:
        bottom = top + ch + frame_h
    return left, top, right, bottom


def handle_sizing(hwnd: int, wparam: int, lparam: int, min_client_w_px: int) -> bool:
    """在 nativeEvent 收到 WM_SIZING 時呼叫：就地改寫 lParam 指向的 RECT。回傳是否處理。"""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    wr, cr = wintypes.RECT(), wintypes.RECT()
    if not user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(wr)):
        return False
    if not user32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(cr)):
        return False
    frame_w = (wr.right - wr.left) - (cr.right - cr.left)
    frame_h = (wr.bottom - wr.top) - (cr.bottom - cr.top)
    rect = wintypes.RECT.from_address(lparam)
    l, t, r, b = fix_aspect_rect(int(wparam), rect.left, rect.top, rect.right, rect.bottom,
                                 frame_w, frame_h, min_client_w_px)
    rect.left, rect.top, rect.right, rect.bottom = l, t, r, b
    return True


# 版面設計的最小客戶區（邏輯像素，未乘介面倍率）。所有頁面都以此尺寸驗過不擠壓；
# 比這更小的螢幕會改成出現捲軸，而不是把元件壓扁（見 app.MainWindow._apply_min_size）。
BASE_MIN_W, BASE_MIN_H = 1152, 648


def fit_16_9(avail_w: int, avail_h: int, want_w: int, want_h: int) -> tuple[int, int]:
    """在可用範圍內取最大的 16:9，但不超過想要的大小。"""
    w = min(want_w, avail_w, round(avail_h * ASPECT_W / ASPECT_H))
    return w, round(w * ASPECT_H / ASPECT_W)
