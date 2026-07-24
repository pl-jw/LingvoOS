# Конвейер закадрового перевода (he/en → ru)

Реализация регламента из `docs/superpowers/specs/plan_kachestvennogo_za_kadrovogo_perevoda.md`.
Бесплатный стек: ffmpeg → faster-whisper (ivrit.ai для иврита) → pyannote →
DeepL (черновик, только английский) → ChatGPT вручную → edge-tts → дорожка для DaVinci Resolve.

## Разовая настройка

1. Зависимости (в venv проекта):
   ```
   pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu128
   pip install -r requirements-dubbing.txt
   ```
2. Для разделения спикеров — токен HuggingFace:
   - зарегистрироваться на https://huggingface.co;
   - создать токен (Settings → Access Tokens → New token, тип Read);
   - на страницах моделей нажать «Agree and access repository»:
     - https://huggingface.co/pyannote/speaker-diarization-3.1
     - https://huggingface.co/pyannote/segmentation-3.0
     - https://huggingface.co/pyannote/speaker-diarization-community-1
       (нужна pyannote 4.x — пайплайн 3.1 подтягивает её внутри)
   - добавить в `.env` проекта строку: `HF_TOKEN=hf_...`

## Порядок работы

```
python -m tools.dubbing extract <видео.mp4> --lang he      # he или en
python -m tools.dubbing transcribe dubbing_work/<имя> --speakers 2
        → проверить и поправить transcript_review.md (спорное — [неразборчиво])
python -m tools.dubbing translate dubbing_work/<имя>       # en: DeepL; he: пропускается
python -m tools.dubbing prompts dubbing_work/<имя>
        → каждый prompts/chunk_NN.txt вставить в ChatGPT,
          ответы сохранить подряд в script_final.txt
python -m tools.dubbing synth dubbing_work/<имя>
python -m tools.dubbing assemble dubbing_work/<имя>
        → russian_track.wav импортировать в DaVinci Resolve,
          проверить timing_report.md
python -m tools.dubbing status dubbing_work/<имя>          # состояние этапов
```

Глоссарий имён и терминов (по желанию), подключается подсказкой к распознаванию
и вкладывается в промпты ChatGPT:
- `dubbing_work/glossary.txt` — общий, действует на все видео;
- `dubbing_work/<имя>/glossary.txt` — дополнение для конкретного видео.
