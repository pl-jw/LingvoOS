@echo off
rem Сервер закадрового перевода LingvoOS для браузерного расширения.
rem Держите это окно открытым, пока смотрите видео с озвучкой.
title LingvoOS — сервер закадрового перевода (не закрывать)
cd /d "%~dp0"
echo Запускаю сервер LingvoOS на http://127.0.0.1:8765 ...
echo Проверка в браузере: http://127.0.0.1:8765/health  (должно показать {"ok": true})
echo.
venv\Scripts\python.exe -m tools.dubbing serve
echo.
echo Сервер остановился. Окно можно закрыть.
pause
