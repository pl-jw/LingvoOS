"""
Тесты пакетов для ChatGPT и парсера финального сценария.
"""
import json

import pytest

from tools.dubbing.adapt import build_prompts, parse_script
from tools.dubbing.project import DubbingProject
from tools.dubbing.transcribe import save_transcript


@pytest.fixture
def project(tmp_path):
    video = tmp_path / "talk.mp4"
    video.write_bytes(b"fake")
    return DubbingProject.create(video, "he", tmp_path / "work")


def test_build_prompts_single_chunk(project):
    save_transcript(
        project,
        [
            {"start": 0.0, "end": 2.0, "speaker": "SPEAKER_00", "text": "שלום"},
            {"start": 3.0, "end": 5.0, "speaker": "SPEAKER_01", "text": "מה נשמע"},
        ],
    )
    assert build_prompts(project) == 1
    text = (project.prompts_dir / "chunk_01.txt").read_text(encoding="utf-8")
    assert "שלום" in text
    assert "SPEAKER_01" in text
    assert "Чернового перевода нет" in text  # иврит идёт без DeepL


def test_build_prompts_splits_by_ten_minutes(project):
    segments = [
        {"start": i * 400.0, "end": i * 400.0 + 5, "speaker": "SPEAKER_00", "text": f"фраза {i}"}
        for i in range(4)  # 0, 400, 800, 1200 сек → куски [0,400], [800,1200]
    ]
    save_transcript(project, segments)
    assert build_prompts(project) == 2


def test_build_prompts_includes_deepl_draft(project):
    save_transcript(
        project, [{"start": 0.0, "end": 2.0, "speaker": "SPEAKER_00", "text": "hello"}]
    )
    project.draft_translation.write_text(
        json.dumps(
            [{"start": 0.0, "end": 2.0, "speaker": "SPEAKER_00", "text": "привет"}],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    build_prompts(project)
    text = (project.prompts_dir / "chunk_01.txt").read_text(encoding="utf-8")
    assert "привет" in text
    assert "Черновой перевод DeepL" in text


def test_parse_script_full_line():
    script = "[00:00:01.000–00:00:03.500] [SPEAKER_00] [спокойно, средний темп] Привет всем!"
    segments = parse_script(script)
    assert len(segments) == 1
    assert segments[0]["start"] == pytest.approx(1.0)
    assert segments[0]["end"] == pytest.approx(3.5)
    assert segments[0]["speaker"] == "SPEAKER_00"
    assert segments[0]["emotion"] == "спокойно, средний темп"
    assert segments[0]["text"] == "Привет всем!"


def test_parse_script_without_emotion_and_dash_variants():
    script = (
        "[00:00:01.000-00:00:02.000] [Автор] Первая фраза\n"
        "\n"
        "[00:00:03.000—00:00:04.000] [Гость] [весело] Вторая фраза\n"
    )
    segments = parse_script(script)
    assert len(segments) == 2
    assert segments[0]["emotion"] == ""
    assert segments[1]["speaker"] == "Гость"


def test_parse_script_bad_line_raises():
    with pytest.raises(ValueError, match="строка 1"):
        parse_script("это просто текст без тайм-кода")


def test_parse_script_empty_raises():
    with pytest.raises(ValueError):
        parse_script("\n\n")
