# -*- mode: python ; coding: utf-8 -*-
#
# AlphaScope.spec -- PyInstaller 打包設定（onefile 單一 exe）
#
# 使用方式：雙擊 build_exe.bat（內部跑 pyinstaller AlphaScope.spec --noconfirm --clean）
# 產出：dist\AlphaScope.exe
#
# icon.ico 除了當 exe 檔案圖示（EXE(icon=...)），也要附進包裡讓 main.py 執行期
# 讀得到（視窗左上角 / Alt-Tab）。icon 由 tools/make_icon.py 產生（K 線 + 全息走勢線 + 放大鏡）。
# 規範（全域 CLAUDE.md）：onefile、不要 COLLECT、console=False、upx=False。

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[('icon.ico', '.'), ('alphascope/picks_history.json', 'alphascope'), ('alphascope/reach_table.json', 'alphascope')],
    # pyqtgraph 內部大量 lazy import，PyInstaller 靜態分析抓不全
    hiddenimports=[
        'pyqtgraph',
        'pyqtgraph.graphicsItems',
        'pyqtgraph.graphicsItems.ViewBox',
        'pyqtgraph.graphicsItems.AxisItem',
        'pyqtgraph.graphicsItems.PlotItem',
        'pyqtgraph.widgets',
        'pyqtgraph.widgets.PlotWidget',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # PIL 只有 tools/make_icon.py 開發期用；其餘是 pyqtgraph 可選依賴，執行期用不到，排除可縮小 exe
    excludes=['tkinter', 'PIL', 'matplotlib', 'PyQt5', 'PySide2', 'PySide6', 'scipy', 'pandas',
              'IPython', 'OpenGL', 'pyqtgraph.opengl', 'pyqtgraph.examples', 'pyqtgraph.jupyter'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

# onefile 啟動要先解壓縮約 5 秒：先顯示 splash.png（tools/make_splash.py 產生），main.py 在主視窗出現後關掉
splash = Splash(
    'splash.png',
    binaries=a.binaries,
    datas=a.datas,
    text_pos=None,
    always_on_top=True,
)

exe = EXE(
    pyz,
    splash,
    splash.binaries,
    a.scripts,
    a.binaries,      # onefile：直接把 binaries / datas 塞進 EXE，不用 COLLECT
    a.datas,
    [],
    name='AlphaScope',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,       # 未簽章 exe 被 UPX 壓過容易被防毒誤判
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,   # GUI 程式不彈黑窗
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='icon.ico',
)
