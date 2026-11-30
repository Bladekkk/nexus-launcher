@echo off
cd /d "%~dp0"

if not exist .venv\Scripts\python.exe (
    py -m venv .venv
    .venv\Scripts\python.exe -m pip install -q -r requirements.txt
)

.venv\Scripts\python.exe make_icon.py
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name NexusLauncher ^
    --icon nexus.ico ^
    --add-data "nexus.ico;." ^
    --exclude-module tkinter.test ^
    --exclude-module unittest ^
    --exclude-module pydoc ^
    --exclude-module lib2to3 ^
    --exclude-module pdb ^
    --exclude-module doctest ^
    --exclude-module test ^
    main.py

echo.
echo Готово: dist\NexusLauncher.exe
pause