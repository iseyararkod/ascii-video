@echo off
chcp 65001 >nul
title ASCII Video
cd /d "%~dp0"
python ascii_video.py %*
if errorlevel 1 pause
