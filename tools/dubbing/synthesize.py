"""
Этап 4а: озвучка финального сценария по одной реплике через edge-tts.

Каждая реплика — отдельный файл voice/seg_NNN.mp3: неудачную фразу можно
пересоздать, просто удалив её файл и запустив synth заново.
"""
import asyncio

from loguru import logger

from tools.dubbing.adapt import parse_script
from tools.dubbing.project import DubbingProject

# Голос хранится как "имя" с модификаторами после @: тон (…Hz) и/или темп (…%),
# через запятую. Например "ru-RU-SvetlanaNeural@-15Hz" или "…@+10%,-20Hz".
# Мужские — многоязычные (говорят по-русски): выбор Павла после прослушивания.
# Многоязычные голоса медленнее Дмитрия, поэтому им задан темп +10%.
DEFAULT_VOICES = [
    "en-US-BrianMultilingualNeural@+10%",
    "ru-RU-SvetlanaNeural",
    "de-DE-FlorianMultilingualNeural@+10%",
    "fr-FR-RemyMultilingualNeural@+10%",
]


def parse_voice_spec(spec: str) -> tuple[str, dict]:
    """"имя@-20Hz,+10%" → ("имя", {"pitch": "-20Hz", "rate": "+10%"})."""
    voice, _, mods = spec.partition("@")
    kwargs = {}
    for mod in mods.split(","):
        mod = mod.strip()
        if mod.endswith("Hz"):
            kwargs["pitch"] = mod
        elif mod.endswith("%"):
            kwargs["rate"] = mod
    return voice, kwargs


def assign_voices(project: DubbingProject, segments: list[dict]) -> None:
    """Спикерам без голоса выдаёт голоса по кругу; карта сохраняется в манифест."""
    order = []
    for seg in segments:
        if seg["speaker"] not in order:
            order.append(seg["speaker"])
    for i, speaker in enumerate(order):
        if speaker not in project.speakers:
            project.speakers[speaker] = DEFAULT_VOICES[i % len(DEFAULT_VOICES)]
    project.save()
    logger.info(f"Голоса: {project.speakers} (правится в manifest.json)")


def seg_path(project: DubbingProject, index: int):
    return project.voice_dir / f"seg_{index:03d}.mp3"


async def _synth_one(text: str, voice_spec: str, out_path) -> None:
    import edge_tts

    voice, kwargs = parse_voice_spec(voice_spec)
    communicate = edge_tts.Communicate(text, voice, **kwargs)
    await communicate.save(str(out_path))


def synthesize_script(project: DubbingProject) -> int:
    """Озвучивает реплики; возвращает число созданных файлов (существующие пропускаются)."""
    segments = parse_script(project.script_final.read_text(encoding="utf-8"))
    assign_voices(project, segments)
    project.voice_dir.mkdir(parents=True, exist_ok=True)

    created = 0
    for i, seg in enumerate(segments):
        out = seg_path(project, i)
        if out.is_file():
            continue
        voice_spec = project.speakers[seg["speaker"]]
        logger.info(f"Озвучиваю {i + 1}/{len(segments)}: [{seg['speaker']}] {seg['text'][:40]}…")
        asyncio.run(_synth_one(seg["text"], voice_spec, out))
        created += 1

    logger.info(f"Готово: создано {created}, всего реплик {len(segments)}")
    return created
