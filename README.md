# LingvoOS

Desktop AI-помощник для перевода и изучения языков.

## Требования

- Python 3.11+
- Windows 10/11
- DeepL API ключ (бесплатный)

## Установка

```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
# Открыть .env и вставить свой DeepL ключ
```

## Запуск

```bash
python main.py
```

## Использование

1. Выдели любой английский текст в любом приложении
2. Скопируй его (Ctrl+C)
3. Нажми Ctrl+Shift+Q
4. Появится popup с переводом, IPA и озвучкой
