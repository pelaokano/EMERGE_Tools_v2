# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for EMERGE Tools
# Build with:  pyinstaller emerge_tools.spec

import sys
from pathlib import Path

block_cipher = None

a = Analysis(
    ['main.py'],
    pathex=['.'],
    binaries=[],
    datas=[
        ('gui_emerge_v2.py',       '.'),
        ('raw_excel_converter.py', '.'),
        ('pf_adapter',             'pf_adapter'),
        ('pf_runner',              'pf_runner'),
        ('Hosting_Capacity_Tool',  'Hosting_Capacity_Tool'),
        ('Optimal_Storage_Placement_Tool', 'Optimal_Storage_Placement_Tool'),
        ('examples',               'examples'),
        ('icon.png',               '.'),
        ('icon.ico',               '.'),
    ],
    hiddenimports=[
        'tkinter',
        'tkinter.ttk',
        'tkinter.scrolledtext',
        'tkinter.filedialog',
        'tkinter.messagebox',
        'matplotlib',
        'matplotlib.backends.backend_tkagg',
        'matplotlib.backends.backend_pdf',
        'matplotlib.figure',
        'networkx',
        'pandas',
        'pandas.io.formats.excel',
        'openpyxl',
        'openpyxl.styles',
        'openpyxl.utils',
        'numpy',
        'scipy',
        'scipy.sparse',
        'scipy.sparse.linalg',
        'scipy.linalg',
        'rich',
        'tqdm',
        'sqlite3',
        'contextlib',
        'threading',
        'queue',
        'tempfile',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['pytest', 'IPython', 'jupyter'],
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
    name='EmergeTools',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,          # no terminal window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='icon.ico',
)
