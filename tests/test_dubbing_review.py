"""
Тесты тайм-кодов, review-файла (round-trip) и присвоения спикеров.
"""
import pytest

from tools.dubbing.diarize import assign_speakers
from tools.dubbing.project import DubbingProject
from tools.dubbing.review import export_review, import_review, load_transcript
from tools.dubbing.timefmt import fmt_ts, parse_ts


@pytest.fixture
def project(tmp_path):
    video = tmp_path / "talk.mp4"
    video.write_bytes(b"fake")
    return DubbingProject.create(video, "he", tmp_path / "work")


SEGMENTS = [
    {"start": 0.0, "end": 2.5, "speaker": "SPEAKER_00", "text": "Шалом, мир"},
    {"start": 3.0, "end": 65.123, "speaker": "SPEAKER_01", "text": "Ответ | с палкой"},
]


def test_fmt_parse_ts_roundtrip():
    assert fmt_ts(0) == "00:00:00.000"
    assert fmt_ts(3661.5) == "01:01:01.500"
    assert parse_ts("01:01:01.500") == pytest.approx(3661.5)
    assert parse_ts(fmt_ts(65.123)) == pytest.approx(65.123)


def test_review_roundtrip(project):
    export_review(project, SEGMENTS)
    loaded = import_review(project.transcript_review)
    assert len(loaded) == 2
    assert loaded[0]["text"] == "Шалом, мир"
    assert loaded[0]["speaker"] == "SPEAKER_00"
    assert loaded[1]["start"] == pytest.approx(3.0)
    assert loaded[1]["end"] == pytest.approx(65.123)
    # вертикальная черта в тексте заменяется, чтобы не ломать таблицу
    assert "палкой" in loaded[1]["text"]


def test_review_edit_survives(project):
    export_review(project, SEGMENTS)
    text = project.transcript_review.read_text(encoding="utf-8")
    text = text.replace("Шалом, мир", "[неразборчиво]")
    project.transcript_review.write_text(text, encoding="utf-8")

    loaded = load_transcript(project)
    assert loaded[0]["text"] == "[неразборчиво]"


def test_import_review_empty_raises(project):
    project.transcript_review.write_text("# пусто\n", encoding="utf-8")
    with pytest.raises(ValueError):
        import_review(project.transcript_review)


def test_assign_speakers_by_overlap():
    segments = [
        {"start": 0.0, "end": 2.0, "speaker": "", "text": "а"},
        {"start": 2.0, "end": 4.0, "speaker": "", "text": "б"},
    ]
    turns = [
        {"start": 0.0, "end": 1.9, "speaker": "SPEAKER_00"},
        {"start": 1.9, "end": 4.0, "speaker": "SPEAKER_01"},
    ]
    assign_speakers(segments, turns)
    assert segments[0]["speaker"] == "SPEAKER_00"
    assert segments[1]["speaker"] == "SPEAKER_01"


def test_assign_speakers_gap_inherits_previous():
    segments = [
        {"start": 0.0, "end": 2.0, "speaker": "", "text": "а"},
        {"start": 10.0, "end": 12.0, "speaker": "", "text": "музыка кончилась"},
    ]
    turns = [{"start": 0.0, "end": 2.0, "speaker": "SPEAKER_01"}]
    assign_speakers(segments, turns)
    assert segments[1]["speaker"] == "SPEAKER_01"
