# PyInstaller spec for TabsLite PC — one-file, cross-platform (Linux/macOS/Windows).
# Build with:  pyinstaller tabslitepc.spec
# Output:      dist/TabsLitePC[.exe]   (a single self-contained executable)

block_cipher = None

# Ship the bundled fonts so the PDF export (and the font dropdown) work in the
# frozen app. The target dir mirrors the source layout so tabslite.asset_path()
# resolves it under sys._MEIPASS.
datas = [("tabslite/assets", "tabslite/assets")]

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="TabsLitePC",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # avoid UPX: not on CI runners and can trigger AV false positives
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,        # GUI app: no terminal window
    disable_windowed_traceback=False,
    argv_emulation=False,  # set True only if you want macOS file-open events
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)
