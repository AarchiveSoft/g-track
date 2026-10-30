# -*- mode: python ; coding: utf-8 -*-
# Build: .venv\Scripts\pyinstaller GTrackDesktop.spec   ->  dist\GTrack\GTrack.exe (+ _internal\)
# Then the installer: installer\build_installer.cmd
#
# A folder build, not one file: one process (the scheduled task can end it cleanly, the firewall
# rule matches it) and no unpacking to %TEMP% on every start.


a = Analysis(
    ['gtrack_desktop.py'],
    pathex=[],
    binaries=[],
    datas=[('assets', 'assets')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['PIL', 'tkinter'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='GTrack',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets\\icons\\icon.ico'],
    # The data folder in ProgramData and the background task are admin-only.
    uac_admin=True,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='GTrack',
)
