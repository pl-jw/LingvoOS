import socket

from src.utils.net import prefer_ipv4


def test_prefer_ipv4_moves_ipv4_ahead_and_keeps_ipv6(monkeypatch):
    def entry(family, ip):
        return (family, socket.SOCK_STREAM, 6, "", (ip, 443))

    answer = [entry(socket.AF_INET6, "v6a"), entry(socket.AF_INET, "v4a"),
              entry(socket.AF_INET6, "v6b"), entry(socket.AF_INET, "v4b")]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: answer)

    prefer_ipv4()
    prefer_ipv4()   # повторный вызов не оборачивает дважды

    order = [ai[4][0] for ai in socket.getaddrinfo("generativelanguage.googleapis.com", 443)]
    assert order == ["v4a", "v4b", "v6a", "v6b"]


def test_app_prefers_ipv4_before_any_network_request():
    """main() включает IPv4 вперёд сразу после логгера — до создания переводчика."""
    from pathlib import Path

    source = Path(__file__).resolve().parents[1].joinpath("main.py").read_text(encoding="utf-8")
    body = source[source.index("def main()"):]
    assert body.index("prefer_ipv4()") < body.index("Translator(")
