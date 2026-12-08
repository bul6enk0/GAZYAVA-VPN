@echo off
cd /d "%~dp0"
set VER=1.12.12
python -m pip install PyQt6 pyinstaller pillow || goto :fail
if not exist sing-box.exe (
  curl -fL -o sb.zip https://github.com/SagerNet/sing-box/releases/download/v%VER%/sing-box-%VER%-windows-amd64.zip || goto :fail
  powershell -NoProfile -Command "Expand-Archive -Force sb.zip sb; Copy-Item sb\*\sing-box.exe ." || goto :fail
  rmdir /s /q sb
  del sb.zip
)
python -c "from PIL import Image; Image.open('logo.png').save('logo.ico', sizes=[(16,16),(32,32),(48,48),(256,256)])" || goto :fail
if not exist flags mkdir flags
for %%c in (de nl fi se us gb fr pl tr kz ru ch at lv lt ee jp sg hk ae ca es it cz am ge) do if not exist flags\%%c.png curl -fsL -o flags\%%c.png https://flagcdn.com/w80/%%c.png
python -m PyInstaller --noconfirm --clean --onefile --noconsole --uac-admin --name GAZYAVA_VPN --icon logo.ico --add-data "logo.png;." --add-data "flags;flags" --add-binary "sing-box.exe;." main.py || goto :fail
echo.
echo Done: dist\GAZYAVA_VPN.exe
pause
exit /b 0
:fail
echo Build failed. See the messages above.
pause
exit /b 1
