@echo off
if "%CHIPRSI_PYTHON%"=="" (set CHIPRSI_PYTHON=python)
"%CHIPRSI_PYTHON%" "%~dp0..\chiprsi.py" %*
