@echo off
setlocal
cd /d "%~dp0"
python -m pip install -r requirements.txt || exit /b 1
python -m unittest discover -s tests || exit /b 1
python build_windows.py || exit /b 1
echo Done: dist\GAZYAVA_VPN.exe
