@echo off
chcp 65001 >nul
title Creador de Time-lapse
cd /d "%~dp0"
echo.
echo Instalando o verificando los componentes necesarios...
py -m pip install --upgrade pip
py -m pip install pillow imageio imageio-ffmpeg numpy
if errorlevel 1 (
  echo.
  echo No fue posible instalar los componentes.
  echo Verifica tu conexion a internet y que Python este instalado.
  pause
  exit /b 1
)
echo.
echo Abriendo Creador de Time-lapse...
py timelapse.py
if errorlevel 1 (
  echo.
  echo Hubo un problema al iniciar el programa.
  pause
)
