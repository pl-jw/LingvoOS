"""
Этап 2а: распознавание речи через faster-whisper.

Для иврита используется модель ivrit.ai (дообученный Whisper),
для английского — стандартная large-v3.
"""
import json
import os
from pathlib import Path

from loguru import logger

from tools.dubbing.auto import whisper_prompt
from tools.dubbing.project import DubbingProject

MODELS = {
    "he": "ivrit-ai/whisper-large-v3-turbo-ct2",
    "en": "large-v3",
}


def _enable_cuda_dlls() -> None:
    # Windows: ctranslate2 ищет cublas/cudnn DLL — берём их из установленного torch
    try:
        import torch

        lib = Path(torch.__file__).parent / "lib"
        if lib.is_dir():
            os.add_dll_directory(str(lib))
    except ImportError:
        pass


def transcribe_audio(project: DubbingProject, device: str = "cuda") -> list[dict]:
    from faster_whisper import WhisperModel

    if device == "cuda":
        _enable_cuda_dlls()
    compute_type = "float16" if device == "cuda" else "int8"
    model_name = MODELS[project.lang]

    logger.info(f"Загружаю модель {model_name} ({device})…")
    model = WhisperModel(model_name, device=device, compute_type=compute_type)

    initial_prompt = whisper_prompt(project.read_glossary()) or None
    if initial_prompt:
        logger.info("Глоссарий подключён как подсказка распознаванию")

    logger.info("Распознаю речь (час аудио — несколько минут на GPU)…")
    raw_segments, info = model.transcribe(
        str(project.asr_wav),
        language=project.lang,
        vad_filter=True,
        initial_prompt=initial_prompt,
    )

    segments = []
    for seg in raw_segments:
        text = " ".join(seg.text.split())
        if not text:
            continue
        segments.append(
            {
                "start": round(seg.start, 3),
                "end": round(seg.end, 3),
                "speaker": "",
                "text": text,
            }
        )
    logger.info(f"Распознано сегментов: {len(segments)}")
    return segments


def save_transcript(project: DubbingProject, segments: list[dict]) -> None:
    project.transcript_json.write_text(
        json.dumps(segments, ensure_ascii=False, indent=2), encoding="utf-8"
    )
