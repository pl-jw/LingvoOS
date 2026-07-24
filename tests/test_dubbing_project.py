"""
Тесты DubbingProject и этапа extract (ffmpeg мокается).
"""
import pytest

from tools.dubbing import extract
from tools.dubbing.project import DubbingProject


@pytest.fixture
def video(tmp_path):
    f = tmp_path / "interview.mp4"
    f.write_bytes(b"fake video")
    return f


def test_create_makes_work_dir_and_manifest(tmp_path, video):
    project = DubbingProject.create(video, "he", tmp_path / "work")
    assert project.work_dir == tmp_path / "work" / "interview"
    assert project.manifest_path.is_file()
    assert project.lang == "he"


def test_create_rejects_unknown_lang(tmp_path, video):
    with pytest.raises(ValueError):
        DubbingProject.create(video, "fr", tmp_path / "work")


def test_create_rejects_missing_video(tmp_path):
    with pytest.raises(FileNotFoundError):
        DubbingProject.create(tmp_path / "nope.mp4", "he", tmp_path / "work")


def test_manifest_roundtrip(tmp_path, video):
    project = DubbingProject.create(video, "en", tmp_path / "work")
    project.mark_done("extract")
    project.speakers = {"SPEAKER_00": "ru-RU-DmitryNeural"}
    project.save()

    loaded = DubbingProject.load(project.work_dir)
    assert loaded.lang == "en"
    assert loaded.is_done("extract")
    assert not loaded.is_done("transcribe")
    assert loaded.speakers == {"SPEAKER_00": "ru-RU-DmitryNeural"}


def test_mark_done_rejects_unknown_stage(tmp_path, video):
    project = DubbingProject.create(video, "he", tmp_path / "work")
    with pytest.raises(ValueError):
        project.mark_done("upload")


def test_read_glossary_combines_shared_and_local(tmp_path, video):
    project = DubbingProject.create(video, "he", tmp_path / "work")
    assert project.read_glossary() == ""

    project.shared_glossary.write_text("Фишман\nКимхи", encoding="utf-8")
    project.glossary.write_text("Стефани", encoding="utf-8")
    combined = project.read_glossary()
    assert "Фишман" in combined
    assert "Стефани" in combined


def test_extract_calls_ffmpeg_twice_and_marks_done(tmp_path, video, monkeypatch):
    calls = []
    monkeypatch.setattr(extract, "_run", lambda cmd: calls.append(cmd))

    project = DubbingProject.create(video, "he", tmp_path / "work")
    extract.extract_audio(project)

    assert len(calls) == 2
    assert str(project.original_wav) in calls[0]
    assert str(project.asr_wav) in calls[1]
    assert "16000" in calls[1]
    assert project.is_done("extract")
