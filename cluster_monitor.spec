# cluster_monitor.spec — PyInstaller build config
# Run: pyinstaller cluster_monitor.spec

import os
import sys

# Source directory (original project) - hardcoded for reliability
SRC = r"C:\Users\tahan\OneDrive\Desktop\My Python\cluster_monitor"

block_cipher = None

a = Analysis(
    [os.path.join(SRC, 'main.py')],
    pathex=[SRC],
    binaries=[],
    datas=[
        (os.path.join(SRC, 'lights'), 'lights'),
        (os.path.join(SRC, 'Dash_Lights'), 'Dash_Lights'),
        (os.path.join(SRC, 'cluster_306_base.png'), '.'),
        (os.path.join(SRC, 'cluster_306_night.png'), '.'),
        (os.path.join(SRC, 'layout.py'), '.'),
        (os.path.join(SRC, 'renderer.py'), '.'),
        (os.path.join(SRC, 'sensors.py'), '.'),
        (os.path.join(SRC, 'lights.py'), '.'),
        (os.path.join(SRC, 'lights.json'), '.'),
        (os.path.join(SRC, 'settings.json'), '.'),
        (os.path.join(SRC, 'fonts'), 'fonts'),
        # About tab embedded files
        (os.path.join(SRC, 'README.md'), '.'),
        (os.path.join(SRC, 'cluster_monitor.spec'), '.'),
        (os.path.join(SRC, 'LICENSE'), '.'),
        (os.path.join(SRC, '.github', 'workflows', 'build.yml'), os.path.join('.github', 'workflows')),
    ],
    hiddenimports=[
        'psutil',
        'pynvml',
        'PIL',
        'PySide6.QtCore',
        'PySide6.QtGui',
        'PySide6.QtWidgets',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter', 'matplotlib', 'numpy', 'scipy',
        'jupyter', 'notebook', 'IPython',
        'pytest', 'unittest', 'doctest',
    ],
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
    name='cluster_monitor',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,          # No console window (GUI app)
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=os.path.join(SRC, 'Dash_Lights', 'Overall.ico') if os.path.exists(os.path.join(SRC, 'Dash_Lights', 'Overall.ico')) else None,
)