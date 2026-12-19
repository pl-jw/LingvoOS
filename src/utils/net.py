"""Сетевые настройки процесса приложения."""
import socket


def prefer_ipv4() -> None:
    """IPv4-адреса — вперёд IPv6 при разрешении имён, для всего процесса.

    На машине пользователя IPv6 настроен, но до Gemini и Microsoft не работает.
    requests перебирает адреса по одному и на каждом ждёт таймаут соединения,
    поэтому перевод фразы через Gemini шёл ~170 с вместо 1–4 с (замер). Браузер
    и curl этого не замечают: они пробуют IPv4 и IPv6 параллельно. IPv6
    остаётся запасным — если IPv4 нет, запросы пойдут по нему, как раньше.
    """
    if getattr(socket.getaddrinfo, "ipv4_first", False):
        return
    original = socket.getaddrinfo

    def getaddrinfo(*args, **kwargs):
        return sorted(original(*args, **kwargs), key=lambda ai: ai[0] != socket.AF_INET)

    getaddrinfo.ipv4_first = True
    socket.getaddrinfo = getaddrinfo
