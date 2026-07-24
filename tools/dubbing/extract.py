"""
Этап 1: извлечение звука из видео через ffmpeg.

original.wav — без пережатия, для финального сведения и прослушивания.
asr.wav — 16 кГц моно, вход для распознавания речи.
"""
import subprocess
from pathlib import Path

from loguru import logger

from tools.dubbing.project import DubbingProject


def _run(cmd: list[str]) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        tail = (result.stderr or "")[-800:]
        raise RuntimeError(f"ffmpeg завершился с ошибкой {result.returncode}:\n{tail}")


def extract_audio(project: DubbingProject) -> None:
    video = project.video
    if not video.is_file():
        raise FileNotFoundError(f"Видео не найдено: {video}")
    project.original_wav.parent.mkdir(parents=True, exist_ok=True)

    logger.info("Извлекаю original.wav (PCM без пережатия)…")
    _run([
        "ffmpeg", "-y", "-i", str(video),
        "-vn", "-acodec", "pcm_s16le",
        str(project.original_wav),
    ])

    logger.info("Извлекаю asr.wav (16 кГц моно)…")
    _run([
        "ffmpeg", "-y", "-i", str(video),
        "-vn", "-ac", "1", "-ar", "16000", "-acodec", "pcm_s16le",
        str(project.asr_wav),
    ])

    project.mark_done("extract")
    logger.info(f"Готово: {project.original_wav} и {project.asr_wav}")
