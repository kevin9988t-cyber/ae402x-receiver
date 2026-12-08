# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['C:/Users/RyanChang/Desktop/連線程式/02.4060/01_程式/ax4060_receiver_gui.pyw'],
    pathex=['C:/Users/RyanChang/Desktop/連線程式/02.4060/01_程式'],
    binaries=[],
    datas=[],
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
    name='AX4060連線程式',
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
)

