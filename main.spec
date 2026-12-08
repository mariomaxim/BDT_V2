# -*- mode: python ; coding: utf-8 -*-
# Build with:  pyinstaller main.spec   ->  dist\BatteryDurabilityTester.exe

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[('icon.ico', '.'), ('test.mp4', '.')],
    hiddenimports=['bdt', 'bdt.winsys', 'bdt.session', 'bdt.report', 'bdt.frappe',
                   'wmi', 'win32com', 'win32com.client', 'pythoncom', 'pywintypes', 'openpyxl', 'requests'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'matplotlib', 'PyQt5.QtWebEngineWidgets', 'PyQt5.QtWebEngineCore', 'PyQt5.QtMultimedia'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='BatteryDurabilityTester',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['icon.ico'],
)
