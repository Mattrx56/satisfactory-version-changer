@echo off
rem Builds "dist\Satisfactory Version Changer.exe" (needs: pip install pyinstaller)
cd /d "%~dp0"
python -m PyInstaller --noconfirm --onefile --windowed --name "Satisfactory Version Changer" satisfactory_version_changer.py
