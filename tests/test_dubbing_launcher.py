"""Тесты автозапуска dubbing-сервера (src.core.dubbing_launcher)."""
from src.core import dubbing_launcher as dl


def test_is_server_running_false_on_free_port():
    assert dl.is_server_running(59999) is False


def test_start_server_skips_when_already_running(monkeypatch):
    monkeypatch.setattr(dl, "is_server_running", lambda port=8765: True)
    assert dl.start_server() is None


def test_start_server_skips_when_tools_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "is_server_running", lambda port=8765: False)
    monkeypatch.setattr(dl, "_project_root", lambda: tmp_path)  # без tools/dubbing
    assert dl.start_server() is None


def test_start_server_skips_when_no_venv_python(tmp_path, monkeypatch):
    (tmp_path / "tools" / "dubbing").mkdir(parents=True)
    monkeypatch.setattr(dl, "is_server_running", lambda port=8765: False)
    monkeypatch.setattr(dl, "_project_root", lambda: tmp_path)
    monkeypatch.setattr(dl, "_python_for_server", lambda: None)  # нет python из venv
    assert dl.start_server() is None


def test_start_server_launches_when_ready(tmp_path, monkeypatch):
    (tmp_path / "tools" / "dubbing").mkdir(parents=True)
    monkeypatch.setattr(dl, "is_server_running", lambda port=8765: False)
    monkeypatch.setattr(dl, "_project_root", lambda: tmp_path)
    monkeypatch.setattr(dl, "_python_for_server", lambda: tmp_path / "python.exe")

    class FakePopen:
        def __init__(self, *a, **k):
            self.pid = 123

        def poll(self):
            return None

    monkeypatch.setattr(dl.subprocess, "Popen", FakePopen)
    assert isinstance(dl.start_server(), FakePopen)


def test_stop_server_none_ok():
    dl.stop_server(None)  # не должно падать


def test_stop_server_terminates():
    class FakeProc:
        def __init__(self):
            self.terminated = False

        def poll(self):
            return None

        def terminate(self):
            self.terminated = True

        def wait(self, timeout=None):
            pass

    p = FakeProc()
    dl.stop_server(p)
    assert p.terminated is True
