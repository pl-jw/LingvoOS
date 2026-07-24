"""
Рабочая папка одного видео: пути к файлам этапов и манифест состояния.
"""
import json
from datetime import datetime
from pathlib import Path

from loguru import logger

STAGES = ["extract", "transcribe", "translate", "prompts", "synth", "assemble"]
LANGS = ["he", "en"]


class DubbingProject:
    """Папка dubbing_work/<имя-видео>/ с manifest.json."""

    def __init__(self, work_dir: Path, video: Path, lang: str) -> None:
        self.work_dir = work_dir
        self.video = video
        self.lang = lang
        self.done: dict[str, str] = {}  # этап → ISO-время завершения
        self.speakers: dict[str, str] = {}  # спикер → голос edge-tts

    # --- пути к файлам этапов ---

    @property
    def manifest_path(self) -> Path:
        return self.work_dir / "manifest.json"

    @property
    def original_wav(self) -> Path:
        return self.work_dir / "audio" / "original.wav"

    @property
    def asr_wav(self) -> Path:
        return self.work_dir / "audio" / "asr.wav"

    @property
    def transcript_json(self) -> Path:
        return self.work_dir / "transcript.json"

    @property
    def transcript_review(self) -> Path:
        return self.work_dir / "transcript_review.md"

    @property
    def draft_translation(self) -> Path:
        return self.work_dir / "draft_translation.json"

    @property
    def prompts_dir(self) -> Path:
        return self.work_dir / "prompts"

    @property
    def script_final(self) -> Path:
        return self.work_dir / "script_final.txt"

    @property
    def voice_dir(self) -> Path:
        return self.work_dir / "voice"

    @property
    def russian_track(self) -> Path:
        return self.work_dir / "russian_track.wav"

    @property
    def timing_report(self) -> Path:
        return self.work_dir / "timing_report.md"

    @property
    def glossary(self) -> Path:
        return self.work_dir / "glossary.txt"

    @property
    def shared_glossary(self) -> Path:
        # Общий для всех видео: dubbing_work/glossary.txt
        return self.work_dir.parent / "glossary.txt"

    def read_glossary(self) -> str:
        """Объединяет общий глоссарий и глоссарий этого видео."""
        parts = []
        for path in (self.shared_glossary, self.glossary):
            if path.is_file():
                text = path.read_text(encoding="utf-8").strip()
                if text:
                    parts.append(text)
        return "\n".join(parts)

    # --- состояние этапов ---

    def mark_done(self, stage: str) -> None:
        if stage not in STAGES:
            raise ValueError(f"Неизвестный этап: {stage}")
        self.done[stage] = datetime.now().isoformat(timespec="seconds")
        self.save()

    def is_done(self, stage: str) -> bool:
        return stage in self.done

    # --- создание / загрузка ---

    @classmethod
    def create(cls, video: Path, lang: str, root: Path) -> "DubbingProject":
        if lang not in LANGS:
            raise ValueError(f"Язык должен быть одним из {LANGS}, получен: {lang}")
        if not video.is_file():
            raise FileNotFoundError(f"Видео не найдено: {video}")
        work_dir = root / video.stem
        work_dir.mkdir(parents=True, exist_ok=True)
        project = cls(work_dir, video.resolve(), lang)
        project.save()
        logger.info(f"Рабочая папка: {work_dir}")
        return project

    @classmethod
    def load(cls, work_dir: Path) -> "DubbingProject":
        manifest = work_dir / "manifest.json"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        project = cls(work_dir, Path(data["video"]), data["lang"])
        project.done = {k: v for k, v in data.get("done", {}).items() if k in STAGES}
        project.speakers = data.get("speakers", {})
        return project

    def save(self) -> None:
        data = {
            "video": str(self.video),
            "lang": self.lang,
            "done": self.done,
            "speakers": self.speakers,
        }
        self.manifest_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
