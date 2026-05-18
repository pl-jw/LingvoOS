# -*- mode: python ; coding: utf-8 -*-
#
# LingvoOS.spec — конфигурация сборки PyInstaller.
#
# Собрать: pyinstaller LingvoOS.spec
# Результат: dist\LingvoOS\LingvoOS.exe
#
# После сборки скопируй .env в dist\LingvoOS\

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('.env', '.'),                          # API-ключи и настройки рядом с exe
        ('resources/icon.ico', 'resources'),    # иконка трея
    ],
    hiddenimports=[
        # pynput Windows-бэкенд (PyInstaller не находит его автоматически)
        'pynput.keyboard._win32',
        'pynput.mouse._win32',
        # phonemizer и его бэкенды
        'phonemizer',
        'phonemizer.backend',
        'phonemizer.backend.espeak',
        'phonemizer.backend.espeak.espeak',
        # edge-tts (импортируется внутри async-функции — статический анализ не видит)
        'edge_tts',
        'edge_tts.communicate',
        # deepl
        'deepl',
        # pygame подсистемы
        'pygame.mixer',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # Не нужны в сборке
        'tkinter', 'matplotlib', 'numpy', 'scipy',
        'IPython', 'jupyter',
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='LingvoOS',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,      # без консольного окна (GUI-приложение)
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='resources/icon.ico',
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='LingvoOS',
)
