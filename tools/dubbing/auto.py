"""
Автоматический режим для браузерного расширения: URL видео → русские реплики.

Без ручных контрольных точек: скачивание (yt-dlp) → распознавание (faster-whisper)
→ перевод (DeepL для en, Google для остальных). Компромисс по качеству —
для максимального качества есть ручной CLI-конвейер.
"""
import subprocess
from pathlib import Path
from typing import Callable

from loguru import logger

from tools.dubbing.envfile import read_env_value

StatusCb = Callable[[str, str], None]  # (status, message)


def download_audio(url: str, work_dir: Path) -> Path:
    """Скачивает звук видео и приводит к 16 кГц моно WAV."""
    import yt_dlp

    raw = work_dir / "source_audio"
    with yt_dlp.YoutubeDL(
        {
            "format": "bestaudio/best",
            "outtmpl": str(raw) + ".%(ext)s",
            "quiet": True,
            "noplaylist": True,
        }
    ) as ydl:
        ydl.download([url])

    downloaded = next(work_dir.glob("source_audio.*"))
    asr = work_dir / "asr.wav"
    result = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(downloaded),
         "-vn", "-ac", "1", "-ar", "16000", "-acodec", "pcm_s16le", str(asr)],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg: {result.stderr[-400:]}")
    return asr


def transcribe_auto(asr_wav: Path, lang: str, device: str = "cuda") -> tuple[list[dict], str]:
    """Распознаёт речь; при lang='auto' определяет язык. Возвращает (сегменты, язык)."""
    from faster_whisper import WhisperModel

    from tools.dubbing.transcribe import MODELS, _enable_cuda_dlls

    if device == "cuda":
        _enable_cuda_dlls()
    compute_type = "float16" if device == "cuda" else "int8"

    model_name = MODELS.get(lang, "large-v3")
    model = WhisperModel(model_name, device=device, compute_type=compute_type)
    raw_segments, info = model.transcribe(
        str(asr_wav), language=None if lang == "auto" else lang, vad_filter=True
    )
    detected = info.language

    # Автоопределение нашло иврит — повторяем моделью ivrit.ai, она точнее
    if lang == "auto" and detected == "he":
        logger.info("Определён иврит — переключаюсь на модель ivrit.ai")
        model = WhisperModel(MODELS["he"], device=device, compute_type=compute_type)
        raw_segments, info = model.transcribe(str(asr_wav), language="he", vad_filter=True)

    segments = [
        {"start": round(s.start, 3), "end": round(s.end, 3), "text": s.text.strip()}
        for s in raw_segments
        if s.text.strip()
    ]
    return segments, detected


def translate_auto(segments: list[dict], source_lang: str) -> None:
    """Добавляет каждому сегменту поле translated с русским переводом."""
    texts = [s["text"] for s in segments]

    if source_lang == "en":
        api_key = read_env_value("DEEPL_API_KEY")
        if api_key:
            import deepl

            translator = deepl.Translator(api_key)
            results = translator.translate_text(texts, source_lang="EN", target_lang="RU")
            for seg, r in zip(segments, results):
                seg["translated"] = r.text
            return

    # Иврит и все остальные языки (или нет ключа DeepL) — Google
    from deep_translator import GoogleTranslator

    translator = GoogleTranslator(source="iw" if source_lang == "he" else "auto", target="ru")
    for seg in segments:
        seg["translated"] = translator.translate(seg["text"]) or seg["text"]


def run_auto_job(url: str, lang: str, work_dir: Path, status_cb: StatusCb) -> list[dict]:
    """Полный автоматический прогон. Возвращает реплики [{start, end, text}] на русском."""
    work_dir.mkdir(parents=True, exist_ok=True)

    status_cb("downloading", "Скачиваю звук видео…")
    asr_wav = download_audio(url, work_dir)

    status_cb("transcribing", "Распознаю речь (Whisper)…")
    segments, detected = transcribe_auto(asr_wav, lang)
    if not segments:
        raise RuntimeError("Речь в видео не найдена")
    logger.info(f"Распознано {len(segments)} сегментов, язык: {detected}")

    status_cb("translating", f"Перевожу {len(segments)} реплик…")
    translate_auto(segments, detected)
    return segments
