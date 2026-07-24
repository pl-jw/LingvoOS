"""
Этап 4б: сборка русской дорожки по тайм-кодам + отчёт о таймингах.

Реплики длиннее своего интервала до 10 % мягко ускоряются (atempo);
длиннее — попадают в timing_report.md с пометкой «сократить текст»:
регламент запрещает неестественное ускорение голоса.
"""
import subprocess
import wave

import numpy as np
from loguru import logger

from tools.dubbing.adapt import parse_script
from tools.dubbing.project import DubbingProject
from tools.dubbing.synthesize import seg_path
from tools.dubbing.timefmt import fmt_ts

SAMPLE_RATE = 48000
MAX_SPEEDUP = 1.1


def probe_duration(path) -> float:
    result = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(path),
        ],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe не смог прочитать {path}")
    return float(result.stdout.strip())


def plan_timing(segments: list[dict], durations: list[float]) -> list[dict]:
    """Чистая логика таймингов: ускорение и проблемы для каждой реплики.

    Реплике доступен её интервал плюс пауза до начала следующей реплики —
    закадровый перевод традиционно дозвучивает в паузу оригинала.
    Возвращает [{atempo, fits}]: atempo — коэффициент ускорения (1.0 = не менять),
    fits=False — реплика не помещается даже с допустимым ускорением.
    """
    plan = []
    for i, (seg, dur) in enumerate(zip(segments, durations)):
        start = seg["start"]
        slot = seg["end"] - start
        if i + 1 < len(segments):
            available = max(slot, segments[i + 1]["start"] - start)
        else:
            available = max(slot, dur)  # последняя реплика может спокойно дозвучать
        atempo = 1.0
        fits = True
        if available <= 0:
            fits = False
        elif dur > available:
            atempo = dur / available
            if atempo > MAX_SPEEDUP:
                atempo = MAX_SPEEDUP
                fits = False
        plan.append({"atempo": round(atempo, 3), "fits": fits, "available": round(available, 3)})
    return plan


# edge-tts кладёт тишину в начало и конец клипа — на коротких репликах это
# съедает до секунды, поэтому обрезаем её с обеих сторон при декодировании
_TRIM = (
    "silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
    "silenceremove=start_periods=1:start_threshold=-45dB,areverse"
)


def _decode_segment(path, atempo: float) -> np.ndarray:
    """MP3 → PCM 48 кГц моно (float32), без краевой тишины, с ускорением при необходимости."""
    filters = _TRIM + (f",atempo={atempo}" if atempo > 1.001 else "")
    cmd = [
        "ffmpeg", "-v", "error", "-i", str(path),
        "-filter:a", filters,
        "-f", "s16le", "-ac", "1", "-ar", str(SAMPLE_RATE), "-",
    ]
    result = subprocess.run(cmd, capture_output=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg не смог декодировать {path}")
    return np.frombuffer(result.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def assemble_track(project: DubbingProject) -> None:
    segments = parse_script(project.script_final.read_text(encoding="utf-8"))
    missing = [i for i in range(len(segments)) if not seg_path(project, i).is_file()]
    if missing:
        raise RuntimeError(
            f"Нет озвучки для реплик {[i + 1 for i in missing[:10]]} — "
            "сначала запустите этап synth"
        )

    # Сначала декодируем всё без ускорения: длительность считаем по звуку
    # уже без краевой тишины edge-tts, иначе планировщик завышает длину реплик
    clips = [_decode_segment(seg_path(project, i), 1.0) for i in range(len(segments))]
    durations = [len(c) / SAMPLE_RATE for c in clips]
    plan = plan_timing(segments, durations)

    total = probe_duration(project.original_wav) if project.original_wav.is_file() else 0.0
    total = max(total, segments[-1]["end"] + 2.0)
    track = np.zeros(int(total * SAMPLE_RATE), dtype=np.float32)

    logger.info(f"Собираю дорожку {fmt_ts(total)} из {len(segments)} реплик…")
    for i, (seg, item) in enumerate(zip(segments, plan)):
        audio = clips[i]
        if item["atempo"] > 1.001:
            audio = _decode_segment(seg_path(project, i), item["atempo"])
        offset = int(seg["start"] * SAMPLE_RATE)
        end = min(offset + len(audio), len(track))
        track[offset:end] += audio[: end - offset]

    np.clip(track, -1.0, 1.0, out=track)
    with wave.open(str(project.russian_track), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes((track * 32767).astype(np.int16).tobytes())

    _write_report(project, segments, durations, plan)
    project.mark_done("assemble")
    logger.info(f"Дорожка: {project.russian_track}")
    logger.info(f"Отчёт по таймингам: {project.timing_report}")


def _write_report(project, segments, durations, plan) -> None:
    problems = []
    for i, (seg, dur, item) in enumerate(zip(segments, durations, plan)):
        if not item["fits"]:
            problems.append(
                f"| {i + 1} | {fmt_ts(seg['start'])} | {item['available']:.1f} с | {dur:.1f} с "
                f"| {item['atempo']} | не помещается — сократить текст и пересоздать реплику |"
            )
    if problems:
        text = (
            "# Отчёт по таймингам\n\n"
            "Как исправить: сократите текст реплики в script_final.txt, удалите её\n"
            "файл voice/seg_NNN.mp3 и запустите synth и assemble заново.\n\n"
            "| № | Начало | Интервал | Длительность | Ускорение | Проблема |\n"
            "|---|--------|----------|--------------|-----------|----------|\n"
            + "\n".join(problems)
            + "\n"
        )
    else:
        text = "# Отчёт по таймингам\n\nВсе реплики помещаются в свои интервалы. ✔\n"
    project.timing_report.write_text(text, encoding="utf-8")
    if problems:
        logger.warning(f"Проблемных реплик: {len(problems)} — см. timing_report.md")
