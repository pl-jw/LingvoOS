# LingvoOS

**Translate text from any Windows app, hear it pronounced, and learn new words without switching windows.**

LingvoOS is a Windows desktop translation and language-learning assistant built with Python and PyQt6. Copy a word or sentence, press a shortcut, and get a floating translation window with pronunciation and IPA transcription.

[Quick start](#quick-start-windows) · [Features](#features) · [Русский](#русский)

## Translation popup

| Dark theme | Light theme |
| --- | --- |
| ![LingvoOS dark translation popup with English source, Russian translation, IPA and audio controls](docs/images/popup-dark.png) | ![The same LingvoOS translation popup in light theme](docs/images/popup-light.png) |

*Screenshots rendered from the application's actual Qt popup component with sample text. Translation and audio services were not called for these previews. The current interface uses Russian labels.*

## Features

- **Instant desktop translation:** copy selected text and use the global shortcut `Ctrl+Shift+Q`.
- **Pronunciation and IPA:** listen to the original and translated text with Edge TTS; see IPA transcription using eSpeak NG.
- **Flexible translation engines:** DeepL, Gemini, Google and an optional local Argos setup.
- **Image and screen translation:** extract text with Tesseract OCR; use `Ctrl+Shift+O` to select a screen area.
- **Document translation:** work with supported text, Word and PDF files.
- **Language learning:** save vocabulary, review flashcards and track progress; browse translation history and statistics.
- **Personalize the experience:** light/dark themes, fonts, target language and configurable shortcuts.

The repository also includes experimental live translation and [video dubbing tools](tools/dubbing/README.md). These need additional setup and are not required for basic text translation.

## Quick start (Windows)

### 1. Prerequisites

- Windows 10 or 11
- [Python 3.11 or newer](https://www.python.org/downloads/) (64-bit recommended)
- [Git](https://git-scm.com/download/win)
- Internet access and a [DeepL API key](https://www.deepl.com/pro-api) for the default translation engine. Gemini is optional.

### 2. Install from source

Open PowerShell and run:

```powershell
git clone https://github.com/pl-jw/LingvoOS.git
cd LingvoOS
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
```

In the `.env` file, set your own `DEEPL_API_KEY`. You can also set `GEMINI_API_KEY` if you want to use Gemini. Keep the file private; never commit API keys to GitHub.

### 3. Launch

```powershell
.\venv\Scripts\python.exe main.py
```

Look for the LingvoOS icon in the Windows system tray (including hidden icons). Select text, copy it with `Ctrl+C`, then press `Ctrl+Shift+Q`. The popup shows the translation; audio and IPA appear when available. The tray menu lets you change the target language and translation engine.

### Optional: pronunciation and OCR

Install [eSpeak NG](https://github.com/espeak-ng/espeak-ng/releases) for IPA and [Tesseract OCR](https://github.com/UB-Mannheim/tesseract/wiki) for image and screen text recognition. Install the relevant OCR language data for the languages you want to recognize.

```powershell
winget install --id eSpeak-NG.eSpeak-NG -e
winget install --id UB-Mannheim.TesseractOCR -e
```

These components are optional; text translation can work without them.

### Troubleshooting

- **No translation:** check the API key, internet connection and selected engine in the tray menu. If you have no DeepL key, try selecting Google manually; it uses an online service and availability can vary.
- **No IPA or OCR:** verify the corresponding optional program is installed and restart LingvoOS.
- **No popup:** copy the text first and check the configured hotkey.
- **Dependency issues:** use a 64-bit Python installation and the project's virtual environment.

Cloud translation and online speech services may send selected text to their providers. Avoid translating sensitive information without understanding the provider's privacy terms.

## Development and feedback

```powershell
.\venv\Scripts\python.exe -m pytest
```

Bug reports and feature ideas are welcome in [GitHub Issues](https://github.com/pl-jw/LingvoOS/issues). Please include your Windows/Python version, the steps to reproduce the issue and any relevant error message (without API keys or personal text).

If LingvoOS helps you learn a language or translate more conveniently, consider giving the repository a star ⭐.

## Русский

**LingvoOS** — помощник для перевода и изучения языков на Windows 10/11. Переводит скопированный текст в отдельном всплывающем окне, показывает транскрипцию IPA и озвучивает оригинал и перевод.

- Выделите текст в любом приложении, нажмите `Ctrl+C`, затем `Ctrl+Shift+Q`.
- Для перевода области экрана нажмите `Ctrl+Shift+O` (нужен Tesseract OCR).
- В главном окне доступны перевод текста, изображений и файлов, словарь, карточки, история и статистика.
- Установку смотрите в разделе [Quick start](#quick-start-windows). В файле `.env` укажите свой ключ DeepL; Gemini можно подключить дополнительно. Для IPA установите eSpeak NG.
- Запуск: `.\venv\Scripts\python.exe main.py`.

Сообщения об ошибках и предложения: [GitHub Issues](https://github.com/pl-jw/LingvoOS/issues).
