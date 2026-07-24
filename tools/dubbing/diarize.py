"""
Этап 2б: разделение спикеров (pyannote) и присвоение спикера сегментам.

Нужен токен HuggingFace (HF_TOKEN в .env) и принятые условия моделей
pyannote/speaker-diarization-3.1 и pyannote/segmentation-3.0.
"""
from pathlib import Path

from loguru import logger

from tools.dubbing.envfile import read_env_value
from tools.dubbing.project import DubbingProject


def read_hf_token() -> str:
    token = read_env_value("HF_TOKEN")
    if not token:
        raise RuntimeError(
            "Не найден HF_TOKEN. Добавьте в .env строку HF_TOKEN=hf_… "
            "(токен с huggingface.co/settings/tokens) и примите условия моделей "
            "pyannote/speaker-diarization-3.1 и pyannote/segmentation-3.0."
        )
    return token


def _load_waveform(path: Path) -> dict:
    # Читаем WAV сами: torchcodec из pyannote несовместим с нашей сборкой torch.
    # asr.wav всегда 16-бит PCM моно (создаётся этапом extract).
    import wave

    import numpy as np
    import torch

    with wave.open(str(path), "rb") as wf:
        sample_rate = wf.getframerate()
        data = wf.readframes(wf.getnframes())
    audio = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
    return {"waveform": torch.from_numpy(audio).unsqueeze(0), "sample_rate": sample_rate}


def diarize_audio(project: DubbingProject, num_speakers: int | None = None) -> list[dict]:
    """Возвращает интервалы речи спикеров: [{start, end, speaker}]."""
    import torch
    from pyannote.audio import Pipeline

    logger.info("Загружаю pyannote/speaker-diarization-3.1…")
    pipeline = Pipeline.from_pretrained(
        "pyannote/speaker-diarization-3.1", token=read_hf_token()
    )
    if torch.cuda.is_available():
        pipeline.to(torch.device("cuda"))

    logger.info("Разделяю спикеров…")
    kwargs = {"num_speakers": num_speakers} if num_speakers else {}
    result = pipeline(_load_waveform(project.asr_wav), **kwargs)
    # pyannote 4.x возвращает DiarizeOutput с полем speaker_diarization, 3.x — Annotation
    annotation = getattr(result, "speaker_diarization", result)

    turns = [
        {"start": turn.start, "end": turn.end, "speaker": speaker}
        for turn, _, speaker in annotation.itertracks(yield_label=True)
    ]
    logger.info(f"Интервалов речи: {len(turns)}, спикеров: {len({t['speaker'] for t in turns})}")
    return turns


def _overlap(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    return max(0.0, min(a_end, b_end) - max(a_start, b_start))


def assign_speakers(segments: list[dict], turns: list[dict]) -> None:
    """Каждому сегменту — спикер с максимальным пересечением по времени.

    Если пересечений нет (пауза, музыка), сегмент наследует спикера
    предыдущей реплики — обрыв диалога чаще продолжает тот же голос.
    """
    previous = "SPEAKER_00"
    for seg in segments:
        best_speaker = ""
        best_overlap = 0.0
        for turn in turns:
            ov = _overlap(seg["start"], seg["end"], turn["start"], turn["end"])
            if ov > best_overlap:
                best_overlap = ov
                best_speaker = turn["speaker"]
        seg["speaker"] = best_speaker or previous
        previous = seg["speaker"]
