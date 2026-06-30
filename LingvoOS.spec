# -*- mode: python ; coding: utf-8 -*-
#
# LingvoOS.spec — конфигурация сборки PyInstaller.
#
# Собрать: pyinstaller LingvoOS.spec -y
# Результат: dist\LingvoOS.exe  (один файл)
#
# После сборки положи .env рядом с LingvoOS.exe

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('resources/icon.ico', 'resources'),    # иконка трея (→ sys._MEIPASS/resources/)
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
        # OCR (Pillow + pytesseract) — для двойного Ctrl+C фолбека
        'PIL',
        'PIL.Image',
        'PIL.ImageGrab',
        'pytesseract',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter', 'matplotlib', 'numpy', 'scipy',
        'IPython', 'jupyter',
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    name='LingvoOS',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    console=False,      # без консольного окна (GUI-приложение)
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='resources/icon.ico',
    onefile=True,
)
