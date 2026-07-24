"""
Тесты логики таймингов и назначения голосов.
"""
import pytest

from tools.dubbing.assemble import plan_timing
from tools.dubbing.project import DubbingProject
from tools.dubbing.synthesize import DEFAULT_VOICES, assign_voices, parse_voice_spec


def _seg(start, end):
    return {"start": start, "end": end, "speaker": "S", "emotion": "", "text": "т"}


def test_plan_timing_fits_without_speedup():
    plan = plan_timing([_seg(0.0, 5.0), _seg(6.0, 7.0)], [4.0, 0.5])
    assert plan[0]["atempo"] == 1.0
    assert plan[0]["fits"] is True


def test_plan_timing_spills_into_pause():
    # Реплика длиннее своего интервала, но пауза до следующей всё вмещает
    plan = plan_timing([_seg(0.0, 3.0), _seg(7.0, 8.0)], [6.0, 0.5])
    assert plan[0]["atempo"] == 1.0
    assert plan[0]["fits"] is True


def test_plan_timing_mild_speedup():
    # 5.9 с звука на 5.5 с доступного места — лёгкое ускорение
    plan = plan_timing([_seg(0.0, 5.0), _seg(5.5, 7.0)], [5.9, 0.5])
    assert plan[0]["fits"] is True
    assert plan[0]["atempo"] == pytest.approx(5.9 / 5.5, abs=0.001)


def test_plan_timing_too_long_flagged():
    # 6 с звука на 4 с места — не маскируем чрезмерным ускорением
    plan = plan_timing([_seg(0.0, 3.0), _seg(4.0, 5.0)], [6.0, 0.5])
    assert plan[0]["fits"] is False
    assert plan[0]["atempo"] == 1.1


def test_plan_timing_last_segment_always_fits():
    plan = plan_timing([_seg(0.0, 1.0)], [3.0])
    assert plan[0]["fits"] is True
    assert plan[0]["atempo"] == 1.0


def test_parse_voice_spec_variants():
    assert parse_voice_spec("ru-RU-DmitryNeural") == ("ru-RU-DmitryNeural", {})
    assert parse_voice_spec("ru-RU-DmitryNeural@-20Hz") == (
        "ru-RU-DmitryNeural", {"pitch": "-20Hz"}
    )
    assert parse_voice_spec("en-US-BrianMultilingualNeural@+10%") == (
        "en-US-BrianMultilingualNeural", {"rate": "+10%"}
    )
    assert parse_voice_spec("x@+10%,-20Hz") == ("x", {"rate": "+10%", "pitch": "-20Hz"})


def test_assign_voices_cycles_and_persists(tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")
    project = DubbingProject.create(video, "he", tmp_path / "work")
    segments = [
        {"start": 0, "end": 1, "speaker": "SPEAKER_00", "text": "а"},
        {"start": 1, "end": 2, "speaker": "SPEAKER_01", "text": "б"},
        {"start": 2, "end": 3, "speaker": "SPEAKER_00", "text": "в"},
    ]
    assign_voices(project, segments)
    assert project.speakers["SPEAKER_00"] == DEFAULT_VOICES[0]
    assert project.speakers["SPEAKER_01"] == DEFAULT_VOICES[1]

    # ручная правка в манифесте переживает повторный запуск
    project.speakers["SPEAKER_00"] = "ru-RU-SvetlanaNeural"
    project.save()
    reloaded = DubbingProject.load(project.work_dir)
    assign_voices(reloaded, segments)
    assert reloaded.speakers["SPEAKER_00"] == "ru-RU-SvetlanaNeural"
