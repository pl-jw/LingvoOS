"""
Тесты проверок безопасности локального сервера.
"""
import pytest

from tools.dubbing.server import origin_allowed, validate_public_url


def test_origin_allowed_for_extension_and_local_tools():
    assert origin_allowed(None)
    assert origin_allowed("")
    assert origin_allowed("chrome-extension://abcdefgh")
    assert origin_allowed("moz-extension://abcdefgh")


def test_origin_rejected_for_websites():
    assert not origin_allowed("https://evil.example.com")
    assert not origin_allowed("http://localhost:3000")


def test_validate_public_url_accepts_public_https():
    validate_public_url("https://www.youtube.com/watch?v=jNQXAC9IVRw")


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/x",
        "https://127.0.0.1/admin",
        "http://localhost:8080/",
        "http://192.168.1.1/router",
        "http://169.254.169.254/latest/meta-data/",
        "не ссылка",
    ],
)
def test_validate_public_url_rejects_local_and_nonhttp(url):
    with pytest.raises(ValueError):
        validate_public_url(url)
