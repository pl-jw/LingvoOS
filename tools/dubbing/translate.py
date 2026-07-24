"""
Этап 3а: черновой перевод DeepL (только для английского).

Для иврита этап пропускается: DeepL не поддерживает иврит, перевод
делает ChatGPT на этапе адаптации напрямую с оригинала.
"""
import json

from loguru import logger

from tools.dubbing.envfile import read_env_value
from tools.dubbing.project import DubbingProject
from tools.dubbing.review import load_transcript


def translate_draft(project: DubbingProject) -> bool:
    """Возвращает True, если черновик создан; False — этап не нужен (иврит)."""
    if project.lang != "en":
        logger.info("Язык не английский — черновик DeepL пропускается, переведёт ChatGPT")
        return False

    api_key = read_env_value("DEEPL_API_KEY")
    if not api_key:
        raise RuntimeError("Не найден DEEPL_API_KEY в .env")

    import deepl

    segments = load_transcript(project)
    translator = deepl.Translator(api_key)
    logger.info(f"Перевожу {len(segments)} сегментов через DeepL…")
    results = translator.translate_text(
        [s["text"] for s in segments], source_lang="EN", target_lang="RU"
    )
    draft = [
        {"start": s["start"], "end": s["end"], "speaker": s["speaker"], "text": r.text}
        for s, r in zip(segments, results)
    ]
    project.draft_translation.write_text(
        json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info(f"Черновик сохранён: {project.draft_translation}")
    return True
