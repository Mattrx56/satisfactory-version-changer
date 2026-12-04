@echo off
rem Builds "dist\Satisfactory Version Changer.exe" (needs: pip install pyinstaller)
rem icon.ico comes from make_icon.py (needs Pillow); it's already in the repo.
cd /d "%~dp0"
python -m PyInstaller --noconfirm --onefile --windowed --name "Satisfactory Version Changer" --icon icon.ico --add-data "icon.ico;." --add-data "icon.png;." satisfactory_version_changer.py
