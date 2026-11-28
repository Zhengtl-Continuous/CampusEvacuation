@echo off
chcp 65001 >nul
cd /d %~dp0
rem 打包成 dist\EvacSim\EvacSim.exe，需要先 pip install pyinstaller
rem 项目路径太长时 Windows 会报找不到文件（超过 260 个字符），把项目放到短一点的目录再打包
python -m PyInstaller --noconfirm --clean --windowed --name EvacSim --collect-submodules mesa --exclude-module tkinter main.py
if errorlevel 1 goto end
xcopy /E /I /Y templates dist\EvacSim\templates >nul
copy /Y README.md dist\EvacSim\ >nul
echo 打包完成：dist\EvacSim\EvacSim.exe
:end
pause
