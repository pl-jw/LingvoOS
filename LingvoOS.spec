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
        ('dubbing_work/glossary.txt', 'dubbing_work'),  # глоссарий для Gemini (→ _MEIPASS/dubbing_work/)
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
        # deep-translator (Google-фолбэк для иврита; импорт внутри метода — не виден статически)
        'deep_translator',
        # Gemini-переводчик (запасной; импортируется лениво внутри Translator)
        'src.core.gemini_translate',
        'requests',
        # Вкладки Изображения/Файлы импортируются лениво внутри main_window._build_ui
        'src.ui.image_tab',
        'src.ui.file_tab',
        'src.core.documents',
        # Автозапуск dubbing-сервера (импорт лениво внутри main)
        'src.core.dubbing_launcher',
        # Автозапуск при старте Windows (импорт лениво внутри main)
        'src.core.autostart',
        # pygame подсистемы
        'pygame.mixer',
        # OCR (Pillow + pytesseract) — для двойного Ctrl+C фолбека
        'PIL',
        'PIL.Image',
        'PIL.ImageGrab',
        'pytesseract',
        # Перевод документов (вкладка «Файлы»): docx и pdf читаются лениво
        'docx',
        'pypdf',
        # Вкладка «Живой перевод» (импорты ленивые: внутри main_window и потока перевода)
        'src.ui.live_tab',
        'src.core.live_translate',
        'websockets.asyncio.client',
        'pyaudiowpatch',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # pandas исключён ВМЕСТЕ с numpy намеренно: pandas без numpy бросает
        # «голый» ImportError, а pytesseract ловит только ModuleNotFoundError —
        # из-за этого падал весь `import pytesseract` и OCR считался «не
        # установленным», хотя tesseract.exe был на месте. В коде pandas не нужен.
        'tkinter', 'matplotlib', 'numpy', 'pandas', 'scipy',
        'IPython', 'jupyter',
        # Локальный переводчик Argos живёт в venv, а НЕ в exe (сотни МБ: модели,
        # ctranslate2, stanza, spacy). Приложение зовёт его по HTTP у своего
        # локального сервера — см. Translator._translate_via_argos.
        'argostranslate', 'ctranslate2', 'stanza', 'spacy', 'sentencepiece',
        'sacremoses', 'thinc', 'blis', 'torch', 'torchaudio',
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
