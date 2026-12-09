@echo off
chcp 65001 >nul
title ASCII Video
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
    echo Python bulunamadi. https://www.python.org/downloads/ adresinden Python'u kur,
    echo kurarken "Add python.exe to PATH" kutusunu isaretle, sonra bu dosyayi tekrar ac.
    pause
    exit /b 1
)
rem Ilk acilista eksik paketleri kur (sonraki acilislarda hemen gecer)
python -c "import cv2, numpy, yt_dlp, imageio_ffmpeg, sounddevice, PIL" >nul 2>nul
if errorlevel 1 (
    echo Ilk kurulum yapiliyor, bu bir kac dakika surebilir...
    python -m pip install --quiet --disable-pip-version-check opencv-python numpy yt-dlp imageio-ffmpeg sounddevice pillow
)
rem Pencereli arayuzu konsol penceresi olmadan ac
start "" pythonw ascii_video_gui.py
