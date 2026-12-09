@echo off
setlocal
cd /d "%~dp0"
set "VER=1.12.12"
where python >nul 2>nul || goto :fail
python -m pip install "PyQt6>=6.6,<7" "pyinstaller>=6.11,<7" pillow "numpy>=1.26,<3" || goto :fail
if not exist sing-box.exe goto :download_core
sing-box.exe version | findstr /C:"sing-box version %VER%" >nul
if errorlevel 1 goto :download_core
goto :assets
:download_core
if exist sing-box.exe move /Y sing-box.exe sing-box.exe.backup >nul
if exist sb rmdir /s /q sb
curl -fL --retry 2 -o sb.zip https://github.com/SagerNet/sing-box/releases/download/v%VER%/sing-box-%VER%-windows-amd64.zip || goto :fail
powershell -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; Expand-Archive -Force 'sb.zip' 'sb'; Copy-Item 'sb\*\sing-box.exe' '.'; Get-ChildItem 'sb' -Filter 'wintun.dll' -Recurse | Select-Object -First 1 | ForEach-Object { Copy-Item $_.FullName '.' -Force }" || goto :fail
rmdir /s /q sb
del sb.zip
sing-box.exe version | findstr /C:"sing-box version %VER%" >nul || goto :fail
:assets
if not exist xray.exe python fetch_xray.py || goto :fail
xray.exe version | findstr /C:"Xray 26.10.21" >nul || goto :fail
if not exist logo.png (
  curl -fL --retry 2 -o logo.png https://raw.githubusercontent.com/bul6enk0/GAZYAVA-VPN/main/logo.png || goto :fail
)
python -c "from PIL import Image; Image.open('logo.png').convert('RGBA').save('logo.ico', sizes=[(16,16),(32,32),(48,48),(64,64),(256,256)])" || goto :fail
if not exist flags mkdir flags
if not exist flags\README.txt echo Flag images from flagcdn.com>flags\README.txt
for %%c in (de nl fi se us gb fr pl tr kz ru ch at lv lt ee jp sg hk ae ca es it cz am ge vn kg) do if not exist flags\%%c.png curl -fsL --connect-timeout 4 --max-time 10 -o flags\%%c.png https://flagcdn.com/w80/%%c.png
python -m py_compile main.py core_manager.py parser.py database.py updater.py theme.py promocodes.py promo_extra.py audio_fx.py xray_backend.py openvpn_backend.py || goto :fail
set "EXTRA="
if exist xray.exe set EXTRA=--add-binary "xray.exe;."
if exist wintun.dll set EXTRA=%EXTRA% --add-binary "wintun.dll;."
python -m PyInstaller --noconfirm --clean --onefile --noconsole --uac-admin --name GAZYAVA_VPN --icon logo.ico --add-data "logo.png;." --add-data "flags;flags" --add-binary "sing-box.exe;." %EXTRA% main.py || goto :fail
echo.
echo Done: dist\GAZYAVA_VPN.exe
if /I not "%~1"=="--ci" pause
exit /b 0
:fail
echo Build failed. See the messages above.
if /I not "%~1"=="--ci" pause
exit /b 1
