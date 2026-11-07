# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['C:/GiVideo/src/app.py'],
    pathex=[],
    binaries=[('C:/GiVideo/tools/ffmpeg.exe', '.')],
    datas=[('C:/GiVideo/assets/icon.ico', 'assets'), ('C:/GiVideo/assets/ca_extras.pem', 'assets')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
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
    name='givideo',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['C:/GiVideo/assets/icon.ico'],
)
